"""Regressions at the boundary between the native browser and its IPC worker."""

import json
import runpy
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native"))

from kicad_blocks import editor_actions as plugin
from kicad_blocks.model import parse_parameters, parse_pins
from kicad_blocks.repository import create_block

from native.bridge import ipc_worker as worker


def test_browser_hands_off_exact_catalog_choice_and_rejects_stale_records(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    block = create_block(root, "Buck", parse_pins("VIN:input, VOUT:output"))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.sheet_path.return_value = "/root/child"
    editor.selection.return_value = []
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.show_browser.return_value = ""
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, menu = native.Editor.call_args.args
    assert {row[0] for row in menu} == {
        item[2] for _, group in plugin.action_groups() for item in group
    } | {"libraries", "library-symbol", "library-implementations", "library-parameters",
         "library-layouts", "library-profiles"}
    command("manage-library")
    browser["_select"](block)
    command("place")
    ui.error.assert_not_called()
    (args,) = native.launch_worker.call_args.args
    assert args[:8] == [
        "place", editor.path(), "/root/child", "", str(block.path),
        block.manifest["block_id"], block.manifest["revision"], "",
    ]
    assert args[8] == "--result-file"
    assert Path(args[9]).name == "result.json"
    place = Mock()
    monkeypatch.setattr(plugin, "place_library_record", place)
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    worker._catalog_action(None, None, "place", *args[4:8])
    assert place.call_args.args[0].path == block.path
    for stale in (4, 5, 6):
        altered = args.copy()
        altered[stale] += "-changed"
        with pytest.raises(RuntimeError, match="Refresh"):
            worker._catalog_action(None, None, "place", *altered[4:8])
    place.assert_called_once()
    browser["on_editor_reset"]()
    command("place")
    native.launch_worker.assert_called_once()
    ui.close.assert_called_once()



def test_native_selection_context_updates_with_live_selection(monkeypatch):
    first = SimpleNamespace(
        uuid="symbol-uuid",
        item_class="SCH_SYMBOL",
        document_uuid="root-document",
        sheet_path="/root",
    )
    second = SimpleNamespace(
        uuid="track-uuid",
        item_class="PCB_TRACK",
        document_uuid="board-document",
        sheet_path="",
    )
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.selection.return_value = [first]
    editor.path.return_value = "/tmp/root.kicad_sch"
    editor.document_uuid.return_value = first.document_uuid
    editor.sheet_path.return_value = first.sheet_path
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))

    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    ui.selection.assert_called_with(1, 1, False)
    summary = ui.details.call_args.args[0]
    assert "Current KiCad selection" in summary
    assert "Type: SCH_SYMBOL" in summary
    assert "Item UUID: symbol-uuid" in summary
    assert "Document UUID: root-document" in summary
    assert "Sheet path: /root" in summary

    editor.selection.return_value = [first, second]
    browser["on_selection_changed"]()
    ui.selection.assert_called_with(2, 1, False)
    summary = ui.details.call_args.args[0]
    assert "2 items selected" in summary
    assert "SCH_SYMBOL × 1" in summary
    assert "PCB_TRACK × 1" in summary
    assert "track-uuid" in summary

    editor.selection.return_value = []
    browser["on_selection_changed"]()
    ui.selection.assert_called_with(0, 0, False)
    assert "No items selected." in ui.details.call_args.args[0]

    editor.selection.side_effect = RuntimeError("selection temporarily unavailable")
    browser["on_selection_changed"]()
    ui.selection.assert_called_with(0, 0, False)
    assert "temporarily unavailable" in ui.details.call_args.args[0]

    browser["on_editor_reset"]()
    ui.close.assert_called_once()

def test_refuse_a_different_sheet_instance_or_selection(monkeypatch, tmp_path):
    kipy = pytest.importorskip("kipy")
    source = tmp_path / "reused.kicad_sch"
    source.touch()
    child = SimpleNamespace(path=["root", "second"], filename=source.name)
    root = SimpleNamespace(path=["root"], children=[child])
    schematic = Mock()
    schematic.for_sheet.return_value = schematic
    schematic.document.sheet_path = child.path
    schematic.get_hierarchy.return_value.root = root
    schematic.get_project.return_value.path = str(tmp_path)
    schematic.get_selection.return_value = [SimpleNamespace(id=SimpleNamespace(value="changed"))]
    monkeypatch.setattr(kipy.KiCad, "__init__", lambda self, **_: None)
    monkeypatch.setattr(kipy.KiCad, "close", lambda self: None)
    monkeypatch.setattr(kipy.KiCad, "get_open_documents", lambda *_: [schematic.document])
    monkeypatch.setattr(kipy.KiCad, "get_schematic", lambda *_: schematic)
    with pytest.raises(RuntimeError, match="sheet changed"):
        worker.run("create-block", source, "/root/first", "changed")
    with pytest.raises(RuntimeError, match="selection changed"):
        worker.run("create-block", source, "/root/second", "old")
    with pytest.raises(RuntimeError, match="file changed"):
        worker.run("create-block", tmp_path / "other.kicad_sch", "/root/second", "changed")


def test_assets_cannot_escape_the_library_block(tmp_path):
    block = create_block(tmp_path, "Filter", parse_pins("IN:input, OUT:output"))
    outside = tmp_path / "other.kicad_pcb"
    outside.touch()
    with pytest.raises(ValueError, match="outside"):
        plugin.block_asset(block, "../other.kicad_pcb", ".kicad_pcb")


def test_open_implementation_uses_the_checked_occurrence_without_tk(monkeypatch, tmp_path):
    root = tmp_path / "library"
    source = tmp_path / "alternate.kicad_sch"
    source.write_text("(kicad_sch)")
    block = create_block(root, "Power", parse_pins("VIN:input"),
                         variant_files=[{"value": "alt", "path": source}])
    local = plugin.make_local_copy(block, tmp_path)
    plugin.link_instance_to_local_copy(tmp_path, "x1", local)
    variant = SimpleNamespace(value="${RAIL}")
    instance = SimpleNamespace(id="x1", definition=block, user_fields=[
        SimpleNamespace(name="KB_VARIANT", text=variant),
    ])
    project = SimpleNamespace(path=tmp_path, expand_text_variables=lambda s: s.replace("${RAIL}", "alt"))
    schematic = SimpleNamespace(get_project=lambda: project)
    items = [instance]
    monkeypatch.setattr(worker, "_scoped_client", lambda *_: nullcontext((None, schematic, items)))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    launch = Mock()
    monkeypatch.setattr(plugin, "_launch_block_asset", launch)
    args = ("open-implementation", tmp_path / "project.kicad_sch", "/root", "x1")
    worker.run(*args)
    expected = local.path / local.manifest["variants"][0]["file"]
    launch.assert_called_once_with(None, expected, "implementation schematic")
    variant.value = "missing"
    with pytest.raises(ValueError, match="Unknown KB_VARIANT"):
        worker.run(*args)
    items.append(object())
    with pytest.raises(ValueError, match="exactly one"):
        worker.run(*args)
    launch.assert_called_once()



def test_native_worker_delivers_choices_without_worker_ui(monkeypatch, tmp_path):
    editor = SimpleNamespace(kind=lambda: "pcb", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.choose.return_value = 1
    browser["initialize"](native)
    browser["on_editor_created"]()

    class OwnedTemporaryDirectory:
        def __init__(self):
            self.path = tmp_path / "completed-worker"
            self.path.mkdir()
            self.cleaned = False

        def cleanup(self):
            self.cleaned = True

    directory = OwnedTemporaryDirectory()
    result_file = directory.path / "result.json"
    result_file.write_text(
        json.dumps({
            "ok": True,
            "choice_request": {
                "title": "Place Imported Block Layout",
                "prompt": "Choose a group",
                "choices": [
                    {"id": "X1", "label": "X1 — Buck / Compact (4 board objects)"},
                    {"id": "X2", "label": "X2 — Filter / Standard (6 board objects)"},
                ],
            },
        }),
        encoding="utf-8",
    )
    browser["_workers"].append((
        directory,
        result_file,
        time.monotonic(),
        ["place-imported-layout", "/tmp/board.kicad_pcb"],
    ))

    browser["_poll_workers"]()

    ui.choose.assert_called_once_with(
        "Place Imported Block Layout",
        "Choose a group",
        [
            "X1 — Buck / Compact (4 board objects)",
            "X2 — Filter / Standard (6 board objects)",
        ],
    )
    native.launch_worker.assert_called_once()
    (worker_args,) = native.launch_worker.call_args.args
    assert worker_args[:3] == [
        "place-imported-layout",
        "/tmp/board.kicad_pcb",
        "X2",
    ]
    assert worker_args[3] == "--result-file"
    assert directory.cleaned
    assert len(browser["_workers"]) == 1
    assert browser["_workers"][0][3] == [
        "place-imported-layout", "/tmp/board.kicad_pcb", "X2"
    ]


def test_native_worker_main_returns_structured_choice_data(monkeypatch, tmp_path):
    result_file = tmp_path / "result.json"
    request = {
        "choice_request": {
            "title": "Select layout",
            "prompt": "Choose one",
            "choices": [{"id": "X1", "label": "X1 — Compact"}],
        }
    }
    monkeypatch.setattr(worker, "run", lambda *args: request)

    status = worker.main([
        "place-imported-layout",
        "/tmp/board.kicad_pcb",
        "--result-file",
        str(result_file),
    ])

    assert status == 0
    assert json.loads(result_file.read_text(encoding="utf-8")) == {
        "ok": True,
        **request,
    }


def test_native_create_block_worker_runs_domain_operation_without_tk(monkeypatch, tmp_path):
    source = tmp_path / "project.kicad_sch"
    source.touch()
    schematic = object()
    client = object()
    operation = Mock()
    monkeypatch.setattr(worker, "_scoped_client", lambda *_: nullcontext((client, schematic, [])))
    monkeypatch.setattr(plugin, "default_library_root", lambda: tmp_path / "Blocks")
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [tmp_path / "Blocks"])
    operation.return_value = {"name": "Filter", "source": {}}
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "_create_and_place", operation)

    worker.run("create-block", source, "/root", "")

    operation.assert_called_once_with(tmp_path / "Blocks", schematic, client, tmp_path, None,
                                      review_only=True, creation=None)


def test_pcb_native_placement_returns_choice_model_without_tk(monkeypatch, tmp_path):
    from kicad_blocks import pcb_action

    board_path = tmp_path / "project.kicad_pcb"
    board_path.touch()
    board = SimpleNamespace(
        document=SimpleNamespace(
            board_filename=str(board_path),
            project=SimpleNamespace(path=str(tmp_path)),
        )
    )
    placements = [
        {
            "id": reference,
            "instance_reference": reference,
            "block": block,
            "layout_name": layout,
            "item_uuids": ["item-" + reference],
        }
        for reference, block, layout in (
            ("X1", "Buck", "Compact"),
            ("X2", "Filter", "Standard"),
        )
    ]
    monkeypatch.setitem(
        sys.modules,
        "kipy",
        SimpleNamespace(
            KiCad=lambda: SimpleNamespace(get_board=lambda: board, close=lambda: None)
        ),
    )
    monkeypatch.setattr(
        pcb_action,
        "read_pcb_placement_manifest",
        lambda _path: {"placements": placements},
    )
    monkeypatch.setattr(
        pcb_action,
        "move_placement_at_cursor",
        lambda *_args: pytest.fail("A choice is required before moving multiple groups"),
    )

    result = pcb_action.run_native_placement(expected_board=board_path)

    assert result == {
        "choice_request": {
            "title": "Place Imported Block Layout",
            "prompt": "Select the imported block group to move with KiCad's cursor tool:",
            "choices": [
                {"id": "X1", "label": "X1 — Buck / Compact (1 board objects)"},
                {"id": "X2", "label": "X2 — Filter / Standard (1 board objects)"},
            ],
        }
    }
    assert "tkinter" not in pcb_action.__dict__
    assert not hasattr(pcb_action, "main")



def test_kua_production_worker_path_has_no_tk_or_legacy_dispatch():
    worker_source = (ROOT / "native" / "bridge/ipc_worker.py").read_text(encoding="utf-8")
    pcb_source = (ROOT / "native" / "kicad_blocks" / "pcb_action.py").read_text(encoding="utf-8")
    extension_source = (ROOT / "native" / "bridge/extension.py").read_text(encoding="utf-8")

    assert "import tkinter" not in worker_source
    assert "from tkinter" not in worker_source
    assert "plugin.run_action" not in worker_source
    assert "import tkinter" not in pcb_source
    assert "from tkinter" not in pcb_source
    assert '"manage-block"' not in extension_source



def test_native_implementation_manager_adds_variant_with_native_dialogs(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    block = create_block(root, "Buck", parse_pins("VIN:input, VOUT:output"))
    source = tmp_path / "alternate.kicad_sch"
    source.write_text("(kicad_sch)", encoding="utf-8")
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])

    editor = SimpleNamespace(kind=lambda: "pcb", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.manage.side_effect = [("add", 0), ("", -1)]
    ui.form.return_value = {"value": "boost", "source": "file"}
    ui.file_dialog.return_value = str(source)

    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["variants"] == [{
        "value": "boost",
        "file": "implementation_boost.kicad_sch",
    }]
    assert (block.path / "implementation_boost.kicad_sch").read_text(
        encoding="utf-8"
    ) == "(kicad_sch)"
    assert ui.form.call_args.args[0] == "Add implementation"
    assert ui.form.call_args.args[3]["source"] == "file"
    ui.file_dialog.assert_called_once_with(
        "Choose implementation schematic",
        "KiCad schematics (*.kicad_sch)|*.kicad_sch",
        "",
    )
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_pcb_layout_manager_adds_board_to_captured_block(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    block = create_block(root, "Buck", parse_pins("VIN:input, VOUT:output"))
    other = create_block(root, "Filter", parse_pins("IN:input, OUT:output"))
    source = tmp_path / "controller.kicad_pcb"
    source.write_text("(kicad_pcb)", encoding="utf-8")
    project = tmp_path / "project.kicad_sch"
    project.touch()
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])

    editor = SimpleNamespace(
        kind=lambda: "pcb",
        selection=list,
        path=lambda: str(project),
        sheet_path=lambda: "",
    )
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.form.return_value = {"name": "Controller", "source": "file", "implementation": "Default"}
    ui.file_dialog.return_value = str(source)

    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args

    command("manage-layouts")
    ui.show_layout_manager.assert_called_once()
    initial_rows = ui.layout_manager_rows.call_args.args
    assert initial_rows[0] == []
    assert initial_rows[1] == ["Default"]

    # Browser selection may change while the modeless manager remains open.
    browser["_select"](other)
    command("manage-layout-add")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["default_layout"] == "controller"
    assert manifest["layouts"] == [{
        "id": "controller",
        "name": "Controller",
        "file": "layout_controller.kicad_pcb",
        "project_file": None,
        "implementations": ["Default"],
    }]
    assert (block.path / "layout_controller.kicad_pcb").read_text(
        encoding="utf-8"
    ) == "(kicad_pcb)"
    assert read_manifest(other.path).get("layouts", []) == []

    # Opening the new PCB asset is also bound to the manager's original block.
    native.launch_worker.assert_called_once()
    worker_args = native.launch_worker.call_args.args[0]
    assert worker_args[:8] == [
        "layout",
        str(project),
        "",
        "",
        str(block.path),
        block.manifest["block_id"],
        manifest["revision"],
        "layout_controller.kicad_pcb",
    ]
    assert ui.file_dialog.call_args.args[0] == "Choose PCB layout"
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_pcb_layout_manager_assigns_defaults_and_removes_safely(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    source = tmp_path / "boost.kicad_sch"
    source.write_text("(kicad_sch)", encoding="utf-8")
    block = create_block(
        root,
        "Buck",
        parse_pins("VIN:input, VOUT:output"),
        variant_files=[{"value": "boost", "path": source}],
    )
    first_board = tmp_path / "base.kicad_pcb"
    second_board = tmp_path / "boost.kicad_pcb"
    first_board.write_text("(kicad_pcb)", encoding="utf-8")
    second_board.write_text("(kicad_pcb)", encoding="utf-8")
    block = plugin._save_block_layouts(
        block,
        [
            {"id": "base", "name": "Base", "source": str(first_board),
             "implementations": ["Default"]},
            {"id": "boost", "name": "Boost", "source": str(second_board),
             "implementations": ["boost"]},
        ],
        default_layout_id="base",
        variant_layouts={"boost": "boost"},
        layout_implementations={"base": ["Default"], "boost": ["boost"]},
    )
    project = tmp_path / "project.kicad_sch"
    project.touch()
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    editor = SimpleNamespace(
        kind=lambda: "pcb",
        selection=list,
        path=lambda: str(project),
        sheet_path=lambda: "",
    )
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.confirm.return_value = True
    ui.layout_manager_implementation.return_value = "boost"

    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    command("manage-layouts")

    # Rebuilding the menu invalidates the previously selected implementation.
    def refresh_rows(*_args):
        ui.layout_manager_implementation.return_value = ""

    ui.layout_manager_rows.side_effect = refresh_rows
    # Reassign the boost implementation to the base board.
    command("manage-layout-assign", "0")
    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["variants"][0]["layout_id"] == "base"
    assert "boost" in manifest["layouts"][0]["implementations"]
    # The layout remains available to the implementation as an alternative,
    # even though its preferred layout_id now points to Base.
    assert "boost" in manifest["layouts"][1]["implementations"]

    # Set the second board as the preferred base layout without dropping its
    # previous availability on the first board.
    command("manage-layout-default", "1")
    manifest = read_manifest(block.path)
    assert manifest["default_layout"] == "boost"
    assert "Default" in manifest["layouts"][0]["implementations"]
    assert "Default" in manifest["layouts"][1]["implementations"]
    command("manage-layout-remove", "1")
    manifest = read_manifest(block.path)
    assert manifest["default_layout"] == "base"
    assert [item["id"] for item in manifest["layouts"]] == ["base"]
    assert manifest["variants"][0]["layout_id"] == "base"
    assert set(manifest["layouts"][0]["implementations"]) == {"Default", "boost"}
    assert not (block.path / "layout_boost.kicad_pcb").exists()
    assert ui.confirm.called
    ui.error.assert_not_called()
    browser["on_editor_reset"]()



def test_native_pcb_layout_manager_first_variant_layout_is_also_default(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    variant_source = tmp_path / "boost.kicad_sch"
    variant_source.write_text("(kicad_sch)", encoding="utf-8")
    block = create_block(
        root,
        "Buck",
        parse_pins("VIN:input, VOUT:output"),
        variant_files=[{"value": "boost", "path": variant_source}],
    )
    project = tmp_path / "project.kicad_sch"
    project.touch()
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    original_blank_board = plugin._new_blank_pcb_source
    temporary_sources = []

    def make_blank_board():
        result = original_blank_board()
        temporary_sources.append(result)
        return result

    monkeypatch.setattr(plugin, "_new_blank_pcb_source", make_blank_board)
    editor = SimpleNamespace(
        kind=lambda: "pcb",
        selection=list,
        path=lambda: str(project),
        sheet_path=lambda: "",
    )
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.form.return_value = {"name": "Boost", "source": "blank", "implementation": "boost"}

    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    command("manage-layouts")
    command("manage-layout-add")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["default_layout"] == "boost"
    assert manifest["variants"][0]["layout_id"] == "boost"
    assert set(manifest["layouts"][0]["implementations"]) == {"Default", "boost"}
    assert len(temporary_sources) == 1
    assert not temporary_sources[0].exists()
    assert (block.path / "layout_boost.kicad_pcb").is_file()
    native.launch_worker.assert_called_once()
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_pcb_layout_manager_rejects_external_revision_during_add(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    block = create_block(root, "Buck", parse_pins("VIN:input, VOUT:output"))
    external_variant = tmp_path / "external.kicad_sch"
    external_variant.write_text("(kicad_sch)", encoding="utf-8")
    board = tmp_path / "Controller.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    project = tmp_path / "project.kicad_sch"
    project.touch()
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    editor = SimpleNamespace(
        kind=lambda: "pcb",
        selection=list,
        path=lambda: str(project),
        sheet_path=lambda: "",
    )
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value

    def change_block_while_prompt_is_open(*_args):
        plugin._save_block_variants(
            block,
            [{"value": "external", "source": str(external_variant)}],
            default_variant=None,
        )
        return {"name": "Controller", "source": "file", "implementation": "Default"}

    ui.form.side_effect = change_block_while_prompt_is_open
    ui.file_dialog.return_value = str(board)
    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    command("manage-layouts")
    command("manage-layout-add")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["layouts"] == []
    assert [item["value"] for item in manifest["variants"]] == ["external"]
    assert (block.path / "implementation_external.kicad_sch").is_file()
    assert not (block.path / "layout_controller.kicad_pcb").exists()
    ui.error.assert_called_once()
    assert "changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def _make_native_profile_block(tmp_path, *, profiles=None):
    root = tmp_path / "Power stages"
    variant_source = tmp_path / "fast.kicad_sch"
    variant_source.write_text("(kicad_sch)", encoding="utf-8")
    board_source = tmp_path / "base.kicad_pcb"
    board_source.write_text("(kicad_pcb)", encoding="utf-8")
    return create_block(
        root,
        "Profiled Buck",
        parse_pins("VIN:input, VOUT:output"),
        parameters=parse_parameters("GAIN:number=1.0, ENABLE:boolean=true"),
        variant_files=[{"value": "Fast", "path": variant_source, "layout_id": "base"}],
        layout_files=[{"id": "base", "name": "Base", "path": board_source}],
        profiles=profiles or [],
    )


def _native_profile_browser(monkeypatch, tmp_path, block):
    project = tmp_path / "project.kicad_sch"
    project.touch()
    root = block.path.parent
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    editor = SimpleNamespace(
        kind=lambda: "sch",
        selection=list,
        path=lambda: str(project),
        sheet_path=lambda: "/root",
    )
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    return browser, native, ui, command


def test_native_profiles_manager_adds_typed_profile_and_layout(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.form.return_value = {
        "name": "Low gain",
        "description": "Quiet low-gain profile",
        "variant": "Fast",
        "layout": "base",
        "param-GAIN": "2.5",
        "param-ENABLE": "false",
    }
    ui.manage.side_effect = [("add", -1), ("", -1)]

    command("manage-profiles")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["profiles"] == [{
        "id": "low_gain",
        "name": "Low gain",
        "description": "Quiet low-gain profile",
        "variant": "Fast",
        "parameters": {"GAIN": "2.5", "ENABLE": "false"},
        "layout": "base",
    }]
    assert dict(ui.previews.call_args.args[4][2])["Profiles · 1"] == [("Low gain", "Quiet low-gain profile · Fast · base · GAIN = 2.5 · ENABLE = false")]
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_profiles_manager_edits_and_removes_profile(monkeypatch, tmp_path):
    block = _make_native_profile_block(
        tmp_path,
        profiles=[{
            "name": "Original",
            "description": "Before edit",
            "variant": "Fast",
            "parameters": {"GAIN": "1.5"},
            "layout": "base",
        }],
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.form.return_value = {
        "name": "Updated profile",
        "description": "Updated description",
        "variant": "Fast",
        "layout": "base",
        "param-GAIN": "3.0",
        "param-ENABLE": "true",
    }
    ui.manage.side_effect = [("edit", 0), ("remove", 0), ("", -1)]
    ui.confirm.return_value = True

    command("manage-profiles")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["profiles"] == []
    assert ui.confirm.called
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_profiles_manager_rejects_external_revision_during_edit(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)


    def edit_while_open(*_args):
        external_source = tmp_path / "external.kicad_sch"
        external_source.write_text("(kicad_sch)", encoding="utf-8")
        variants = [dict(item) for item in block.manifest.get("variants", [])]
        variants.append({"value": "External", "source": str(external_source)})
        plugin._save_block_variants(block, variants, default_variant=None)
        return {"name": "Stale", "description": "", "variant": "Fast", "layout": "base",
                "param-GAIN": "2.0", "param-ENABLE": ""}

    ui.form.side_effect = edit_while_open
    ui.manage.side_effect = [("add", 0)]

    command("manage-profiles")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["profiles"] == []
    assert [item["value"] for item in manifest["variants"]] == ["Fast", "External"]
    ui.error.assert_called_once()
    assert "assets changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_native_implementation_menu_adds_typed_parameter(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.form.return_value = {
        "name": "CHANNELS",
        "type": "integer",
        "default": "4",
        "description": "Number of output channels",
    }
    ui.manage.side_effect = [("parameters", 0), ("add", 0), ("", -1), ("", -1)]

    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    channels = next(item for item in manifest["parameters"] if item["name"] == "CHANNELS")
    assert channels == {
        "name": "CHANNELS",
        "type": "integer",
        "default": "4",
        "description": "Number of output channels",
    }
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_parameter_manager_rejects_removing_profile_parameter(monkeypatch, tmp_path):
    block = _make_native_profile_block(
        tmp_path,
        profiles=[{
            "name": "Gain preset",
            "variant": "Fast",
            "parameters": {"GAIN": "1.5"},
            "layout": "base",
        }],
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.manage.side_effect = [("parameters", 0), ("remove", 0)]
    ui.confirm.return_value = True

    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert [item["name"] for item in manifest["parameters"]] == ["GAIN", "ENABLE"]
    assert manifest["profiles"][0]["parameters"] == {"GAIN": "1.5"}
    ui.error.assert_called_once()
    assert "unknown parameter" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_native_parameter_manager_rejects_stale_revision_during_prompt(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)


    def edit_while_open(*_args):
        external_source = tmp_path / "external.kicad_sch"
        external_source.write_text("(kicad_sch)", encoding="utf-8")
        variants = [dict(item) for item in block.manifest.get("variants", [])]
        variants.append({"value": "External", "source": str(external_source)})
        plugin._save_block_variants(block, variants, default_variant=None)
        return {"name": "CHANNELS", "type": "string", "default": "2", "description": ""}

    ui.form.side_effect = edit_while_open
    ui.manage.side_effect = [("parameters", 0), ("add", 0)]

    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert [item["name"] for item in manifest["parameters"]] == ["GAIN", "ENABLE"]
    assert [item["value"] for item in manifest["variants"]] == ["Fast", "External"]
    ui.error.assert_called_once()
    assert "assets changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_native_parameter_manager_edits_existing_typed_default(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.form.return_value = {
        "name": "GAIN",
        "type": "number",
        "default": "2.25",
        "description": "Updated gain default",
    }
    ui.manage.side_effect = [("parameters", 0), ("edit", 0), ("", -1), ("", -1)]

    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    gain = next(item for item in manifest["parameters"] if item["name"] == "GAIN")
    assert gain == {
        "name": "GAIN",
        "type": "number",
        "default": "2.25",
        "description": "Updated gain default",
    }
    ui.error.assert_not_called()
    browser["on_editor_reset"]()



def test_native_parameter_manager_rejects_profile_only_metadata_update(monkeypatch, tmp_path):
    block = _make_native_profile_block(
        tmp_path,
        profiles=[{
            "name": "Original",
            "description": "Original description",
            "variant": "Fast",
            "parameters": {"GAIN": "1.5"},
            "layout": "base",
        }],
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    from kicad_blocks.repository import read_manifest

    before = read_manifest(block.path)
    before_version = before["version"]
    before_revision = before["revision"]

    def edit_while_open(*_args):
        external = [dict(item) for item in before["profiles"]]
        external[0]["description"] = "External metadata update"
        plugin._save_block_profiles(
            block,
            external,
            expected_revision=before_revision,
            expected_block_id=before["block_id"],
            expected_version=before_version,
        )
        after = read_manifest(block.path)
        assert after["revision"] == before_revision
        assert after["version"] == before_version + 1
        return {"name": "CHANNELS", "type": "string", "default": "2", "description": ""}

    ui.form.side_effect = edit_while_open
    ui.manage.side_effect = [("parameters", 0), ("add", 0)]

    command("manage-implementations")

    manifest = read_manifest(block.path)
    assert [item["name"] for item in manifest["parameters"]] == ["GAIN", "ENABLE"]
    assert manifest["profiles"][0]["description"] == "External metadata update"
    assert manifest["version"] == before_version + 1
    assert manifest["revision"] == before_revision
    ui.error.assert_called_once()
    assert "metadata changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_native_parameter_manager_can_add_first_parameter_without_implementations(
    monkeypatch, tmp_path
):
    root = tmp_path / "Parameter-only"
    block = create_block(
        root,
        "Parameter-only block",
        parse_pins("IN:input, OUT:output"),
        parameters=parse_parameters("GAIN:number=1.0"),
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    details = ui.details.call_args.args
    assert details[3] is True  # A block is selected.
    assert details[4] is True  # Parameters make profiles available too.

    ui.form.return_value = {
        "name": "CHANNELS",
        "type": "integer",
        "default": "4",
        "description": "Number of channels",
    }
    ui.manage.side_effect = [("parameters", 0), ("add", -1), ("", -1), ("", -1)]

    command("manage-implementations")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    channels = next(item for item in manifest["parameters"] if item["name"] == "CHANNELS")
    assert channels == {
        "name": "CHANNELS",
        "type": "integer",
        "default": "4",
        "description": "Number of channels",
    }
    ui.error.assert_not_called()
    browser["on_editor_reset"]()



def test_native_profiles_manager_rejects_profile_only_metadata_update(monkeypatch, tmp_path):
    block = _make_native_profile_block(
        tmp_path,
        profiles=[{
            "name": "Original",
            "description": "Original description",
            "variant": "Fast",
            "parameters": {"GAIN": "1.5"},
            "layout": "base",
        }],
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    from kicad_blocks.repository import read_manifest

    before = read_manifest(block.path)
    before_version = before["version"]
    before_revision = before["revision"]

    def edit_while_open(*_args):
        external = [dict(item) for item in before["profiles"]]
        external[0]["description"] = "External metadata update"
        plugin._save_block_profiles(
            block,
            external,
            expected_revision=before_revision,
            expected_block_id=before["block_id"],
            expected_version=before_version,
        )
        after = read_manifest(block.path)
        assert after["revision"] == before_revision
        assert after["version"] == before_version + 1
        return {"name": "Stale", "description": "", "variant": "Fast", "layout": "base",
                "param-GAIN": "2.0", "param-ENABLE": ""}

    ui.form.side_effect = edit_while_open
    ui.manage.side_effect = [("edit", 0)]

    command("manage-profiles")

    manifest = read_manifest(block.path)
    assert manifest["profiles"][0]["description"] == "External metadata update"
    assert manifest["profiles"][0]["parameters"] == {"GAIN": "1.5"}
    assert manifest["version"] == before_version + 1
    assert manifest["revision"] == before_revision
    ui.error.assert_called_once()
    assert "metadata changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_native_profiles_manager_is_available_for_parameter_only_block(monkeypatch, tmp_path):
    root = tmp_path / "Parameter-only"
    block = create_block(
        root,
        "Parameter-only block",
        parse_pins("IN:input, OUT:output"),
        parameters=parse_parameters("GAIN:number=1.0"),
    )
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    details = ui.details.call_args.args
    assert details[3] is True  # A block is selected.
    assert details[4] is True  # Parameters alone are enough to define a profile.

    ui.form.return_value = {
        "name": "Quiet",
        "description": "Default gain for quiet operation",
        "param-GAIN": "0.5",
    }
    ui.manage.side_effect = [("add", -1), ("", -1)]

    command("manage-profiles")

    from kicad_blocks.repository import read_manifest

    manifest = read_manifest(block.path)
    assert manifest["profiles"][0]["variant"] is None
    assert manifest["profiles"][0]["layout"] is None
    assert manifest["profiles"][0]["parameters"] == {"GAIN": "0.5"}
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def _project_facade_catalog(tmp_path, block):
    project_dir = tmp_path
    project_file = project_dir / "project.kicad_sch"
    project_file.touch()
    catalog = project_dir / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    catalog.parent.mkdir(parents=True, exist_ok=True)
    source = block.path / block.manifest["symbol_file"]
    catalog.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return project_file, catalog


def test_open_project_symbol_from_browser_without_placing(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    monkeypatch.setattr(plugin, "_reload_symbol_library", Mock(return_value=True))
    ui.confirm.return_value = False
    command("catalog-symbol")
    native.launch_worker.assert_not_called()
    ui.confirm.return_value = True
    command("catalog-symbol")
    (args,) = native.launch_worker.call_args.args
    assert args[:4] == ["catalog-symbol", str(tmp_path / "project.kicad_sch"), "/root", ""]
    with pytest.raises(ValueError, match="facade name changed"):
        worker._catalog_action(None, None, args[0], *args[4:7], "replaced")
    result = worker._catalog_action(None, None, args[0], *args[4:8])
    catalog = tmp_path / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    assert result["catalog"] == str(catalog)
    assert block.manifest["symbol_name"] in catalog.read_text()
    assert "KBlocks" in (tmp_path / "sym-lib-table").read_text()
    assert (tmp_path / "project.kicad_sch").read_bytes() == b""
    worker._write_worker_result(Path(args[-1]), {"ok": True, **result})
    browser["_poll_workers"]()
    ui.error.assert_not_called()
    ui.edit_symbol.assert_called_once_with(plugin.LIBRARY_NICKNAME, args[7], str(catalog))
    # A registered symbol opens without another confirmation or IPC request.
    command("edit-facade")
    assert ui.edit_symbol.call_count == 2
    native.launch_worker.assert_called_once()
    (tmp_path / "sym-lib-table").unlink()
    command("catalog-symbol")
    (args,) = native.launch_worker.call_args.args
    worker._write_worker_result(Path(args[-1]), {"ok": True, **result})
    sys.modules["kua"].current_editor.path = lambda: "different.kicad_sch"
    browser["_poll_workers"]()
    assert "project or sheet changed" in ui.error.call_args.args[0]
    assert ui.edit_symbol.call_count == 2
    browser["on_editor_reset"]()


def test_symbol_editor_close_offers_only_reviewed_catalog_change(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    _, catalog = _project_facade_catalog(tmp_path, record)
    browser, native, ui, _command = _native_profile_browser(monkeypatch, tmp_path, record)
    name = record.manifest["symbol_name"]
    identity = [str(record.path), record.manifest["block_id"], record.manifest["revision"]]
    ui.symbol_editor_open.return_value = False
    browser["_open_project_symbol"](name, catalog, identity)
    browser["_poll_symbol_editor"]()
    ui.confirm.assert_not_called()
    original = catalog.read_text()
    edited = original.replace('(property "Value" "', '(property "Value" "Edited ', 1)
    assert edited != original
    browser["_open_project_symbol"](name, catalog, identity)
    catalog.write_text(edited)
    ui.symbol_editor_open.return_value = True
    browser["_poll_symbol_editor"]()
    ui.confirm.assert_not_called()
    # Switching dock targets must not retarget the eventual publish.
    browser["_select"](None)
    ui.symbol_editor_open.return_value = False
    ui.confirm.return_value = True
    browser["_poll_symbol_editor"]()
    browser["_poll_symbol_editor"]()
    ui.confirm.assert_called_once()
    native.launch_worker.assert_called_once()
    (args,) = native.launch_worker.call_args.args
    assert args[0] == "publish"
    assert args[4:7] == identity
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    catalog.write_text(original)
    with pytest.raises(ValueError, match="changed after review"):
        worker._catalog_action(None, None, "publish", *args[4:8])
    browser["on_editor_reset"]()


def test_native_facade_geometry_edits_project_catalog_and_queues_reload(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    project_file, catalog = _project_facade_catalog(tmp_path, block)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.manage.side_effect = [("edit", 0), ("", -1)]
    ui.form.return_value = {"x": "1.27", "y": "2.54", "angle": "90", "length": "2.54"}

    commands = native.Editor.call_args.args[1]
    assert any(item[0] == "edit-facade-pins" for item in commands)
    command("edit-facade-pins")

    rows, _digest = plugin._facade_pin_geometry_rows(
        catalog, block.manifest["symbol_name"]
    )
    assert ui.manage.call_args.args[2][0][3:] == ["1.27", "2.54", "90", "2.54"]
    assert (rows[0]["x"], rows[0]["y"], rows[0]["angle"], rows[0]["length"]) == (
        "1.27", "2.54", "90", "2.54"
    )
    native.launch_worker.assert_called_once()
    worker_args = native.launch_worker.call_args.args[0]
    assert worker_args[:2] == ["reload-facade-library", str(project_file)]
    assert ui.previews.call_args.args[1] == (str(catalog), block.manifest["symbol_name"], "")
    assert ui.previews.call_args.args[-1] is True
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_facade_geometry_rejects_external_catalog_change(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    _project_file, catalog = _project_facade_catalog(tmp_path, block)
    browser, _native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)

    def change_catalog_during_prompt(*_args):
        catalog.write_text(
            catalog.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        return {"x": "1.27", "y": "2.54", "angle": "90", "length": "2.54"}

    ui.manage.side_effect = [("edit", 0)]
    ui.form.side_effect = change_catalog_during_prompt

    before_rows, _before_hash = plugin._facade_pin_geometry_rows(
        catalog, block.manifest["symbol_name"]
    )
    command("edit-facade-pins")
    after_rows, _after_hash = plugin._facade_pin_geometry_rows(
        catalog, block.manifest["symbol_name"]
    )
    assert after_rows == before_rows
    ui.error.assert_called_once()
    assert "catalog changed outside" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()


def test_facade_library_reload_worker_checks_active_schematic_identity(monkeypatch, tmp_path):
    project_file = tmp_path / "project.kicad_sch"
    project_file.touch()
    other_file = tmp_path / "other.kicad_sch"
    other_file.touch()

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def get_schematic(self):
            return object()

    class KiCadFactory:
        def __new__(cls, **_kwargs):
            return Client()

    monkeypatch.setitem(sys.modules, "kipy", SimpleNamespace(KiCad=KiCadFactory))
    worker = runpy.run_path(str(ROOT / "native" / "bridge/ipc_worker.py"))
    monkeypatch.setattr(plugin, "_active_sheet_source", lambda *_args: (project_file, None))
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    reloads = []
    monkeypatch.setattr(
        plugin,
        "_reload_symbol_library",
        lambda client, nickname: reloads.append(nickname) or True,
    )

    worker["run"]("reload-facade-library", str(project_file))
    assert reloads == [plugin.LIBRARY_NICKNAME]

    reloads.clear()
    with pytest.raises(RuntimeError, match="active schematic changed"):
        worker["run"]("reload-facade-library", str(other_file))
    assert reloads == []



def test_native_library_manager_renders_registered_roots_and_permissions(monkeypatch, tmp_path):
    primary = tmp_path / "Primary"
    alternate = tmp_path / "Alternate"
    override = tmp_path / "Environment"
    for path in (primary, alternate, override):
        path.mkdir()
    roots = [override, primary, alternate]
    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", str(override))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: roots)
    monkeypatch.setattr(plugin, "default_library_root", lambda: override)
    monkeypatch.setattr(
        plugin,
        "list_blocks",
        lambda path: [object(), object()] if Path(path) == alternate else [object()],
    )

    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value

    browser["initialize"](native)
    browser["on_editor_created"]()
    command, menu = native.Editor.call_args.args
    assert {row[0] for row in menu} >= {"manage-library"}

    command("libraries")

    ui.show_library_manager.assert_called_once()
    rows, selected = ui.library_manager_rows.call_args.args
    assert selected == str(override)
    assert rows == [
        ("Environment", "—", "1", "Environment override", str(override), False, False, False),
        ("Primary", "—", "1", "Registered", str(primary), True, True, False),
        ("Alternate", "—", "2", "Registered", str(alternate), True, True, False),
    ]
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_native_library_manager_add_create_change_default_and_unregister(monkeypatch, tmp_path):
    primary = tmp_path / "Primary"
    alternate = tmp_path / "Alternate"
    new_root = tmp_path / "New"
    replacement = tmp_path / "Replacement"
    create_parent = tmp_path / "Create here"
    for path in (primary, alternate, new_root, replacement, create_parent):
        path.mkdir()
    roots = [primary, alternate]
    default = [primary]
    monkeypatch.delenv("KICAD_BLOCKS_LIBRARY", raising=False)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: list(roots))
    monkeypatch.setattr(plugin, "default_library_root", lambda: default[0])
    monkeypatch.setattr(plugin, "list_blocks", lambda _path: [])
    monkeypatch.setattr(plugin, "_list_library_records", list)
    added = []
    removed = []

    def add_root(path, *, make_default=False):
        target = Path(path).expanduser().resolve()
        assert target.is_dir()
        if target not in roots:
            roots.append(target)
        added.append(target)
        if make_default or not default[0]:
            default[0] = target
        return roots

    def remove_root(path):
        target = Path(path).expanduser().resolve()
        if target not in roots:
            raise ValueError("not registered")
        if len(roots) <= 1:
            raise ValueError("last library")
        roots.remove(target)
        removed.append(target)
        if default[0] == target:
            default[0] = roots[0]
        return roots

    def set_root(path):
        target = Path(path).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        if target not in roots:
            roots.append(target)
        default[0] = target
        return target

    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    extension_globals = browser["on_command"].__globals__
    extension_globals["add_library_root"] = add_root
    extension_globals["remove_library_root"] = remove_root
    extension_globals["set_library_root"] = set_root
    native = Mock()
    ui = native.Editor.return_value
    ui.confirm.return_value = True
    ui.directory_dialog.side_effect = [
        str(new_root),       # Add existing folder.
        str(create_parent),  # Parent for a newly-created folder.
        str(replacement),    # Replace the current default.
    ]
    ui.prompt.return_value = (True, "Created")
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args
    command("libraries")

    command("library-add")
    assert new_root in roots
    assert added[-1] == new_root

    command("library-create")
    created = create_parent / "Created"
    assert created.is_dir()
    assert created in roots
    manifest = (created / "kicad-blocks.toml").read_text()
    assert '[package]\nname = "Created"\nversion = "0.1.0"\n\n[dependencies]' in manifest
    assert any(row[:2] == ("Created", "0.1.0") for row in ui.library_manager_rows.call_args.args[0])
    assert added[-1] == created

    command("library-change", str(primary))
    assert primary not in roots
    assert replacement in roots
    assert default[0] == replacement
    assert removed[-1] == primary

    command("library-default", str(alternate))
    assert default[0] == alternate

    command("library-remove", str(created))
    assert created not in roots
    # Unregistering must leave the folder and any files untouched.
    assert created.is_dir()

    assert ui.confirm.called
    ui.error.assert_not_called()
    assert ui.library_manager_rows.call_count >= 5
    browser["on_editor_reset"]()


def test_native_library_manager_rejects_last_root_and_environment_override(monkeypatch, tmp_path):
    only_root = tmp_path / "Only"
    only_root.mkdir()
    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", str(only_root))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [only_root])
    monkeypatch.setattr(plugin, "default_library_root", lambda: only_root)
    monkeypatch.setattr(plugin, "list_blocks", lambda _path: [])

    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args

    rows, _roots, _override = browser["_library_manager_state"]()
    assert rows[0][5:] == (False, False, False)
    command("library-remove", str(only_root))
    command("library-change", str(only_root))
    command("library-default", str(only_root))

    assert ui.directory_dialog.call_count == 0
    assert ui.confirm.call_count == 0
    assert ui.error.call_count == 3
    assert all("KICAD_BLOCKS_LIBRARY" in call.args[0] or "remain" in call.args[0]
               for call in ui.error.call_args_list)
    browser["on_editor_reset"]()


def test_native_library_manager_create_validation_and_registration_rollback(monkeypatch, tmp_path):
    root = tmp_path / "Primary"
    root.mkdir()
    parent = tmp_path / "New libraries"
    parent.mkdir()
    monkeypatch.delenv("KICAD_BLOCKS_LIBRARY", raising=False)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    monkeypatch.setattr(plugin, "default_library_root", lambda: root)
    monkeypatch.setattr(plugin, "list_blocks", lambda _path: [])
    monkeypatch.setattr(plugin, "_list_library_records", list)
    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    extension_globals = browser["on_command"].__globals__

    def fail_after_gitignore(target):
        (Path(target) / ".gitignore").write_text("# generated by KiCad Blocks\\n", encoding="utf-8")
        raise RuntimeError("settings unavailable")

    extension_globals["add_library_root"] = Mock(side_effect=fail_after_gitignore)
    native = Mock()
    ui = native.Editor.return_value
    ui.directory_dialog.side_effect = [str(parent), str(parent)]
    ui.prompt.side_effect = [(True, "../escape"), (True, "Rollback")]
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args

    command("library-create")
    invalid = parent / "escape"
    assert not invalid.exists()
    assert "single folder name" in ui.error.call_args_list[-1].args[0]

    command("library-create")
    rollback = parent / "Rollback"
    assert not rollback.exists()
    assert not (rollback / ".gitignore").exists()
    assert extension_globals["add_library_root"].call_count == 1
    assert "settings unavailable" in ui.error.call_args_list[-1].args[0]
    browser["on_editor_reset"]()



def test_native_library_manager_change_folder_rolls_back_partial_default_update(
    monkeypatch, tmp_path
):
    primary = tmp_path / "Primary"
    alternate = tmp_path / "Alternate"
    replacement = tmp_path / "Replacement"
    for path in (primary, alternate, replacement):
        path.mkdir()
    roots = [primary, alternate]
    default = [primary]
    monkeypatch.delenv("KICAD_BLOCKS_LIBRARY", raising=False)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: list(roots))
    monkeypatch.setattr(plugin, "default_library_root", lambda: default[0])
    monkeypatch.setattr(plugin, "list_blocks", lambda _path: [])
    monkeypatch.setattr(plugin, "_list_library_records", list)
    removed = []

    def add_root(path, *, make_default=False):
        target = Path(path).expanduser().resolve()
        if target not in roots:
            roots.append(target)
        return roots

    def remove_root(path):
        target = Path(path).expanduser().resolve()
        if target == primary:
            raise ValueError("the old folder became unavailable")
        roots.remove(target)
        removed.append(target)
        return roots

    def set_root(path):
        target = Path(path).expanduser().resolve()
        if target not in roots:
            roots.append(target)
        default[0] = target
        return target

    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    extension_globals = browser["on_command"].__globals__
    extension_globals["add_library_root"] = add_root
    extension_globals["remove_library_root"] = remove_root
    extension_globals["set_library_root"] = set_root
    native = Mock()
    ui = native.Editor.return_value
    ui.directory_dialog.return_value = str(replacement)
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args

    command("library-change", str(primary))

    assert roots == [primary, alternate]
    assert default[0] == primary
    assert removed == [replacement]
    assert ui.error.call_count == 1
    assert "old folder became unavailable" in ui.error.call_args.args[0]
    browser["on_editor_reset"]()

def test_schematic_canvas_right_click_opens_native_context_menu(monkeypatch, tmp_path):
    monkeypatch.delenv("KICAD_BLOCKS_PYTHON", raising=False)
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.sheet_path.return_value = "/root"
    editor.selection.return_value = [SimpleNamespace(uuid="symbol-uuid", item_class="SCH_SYMBOL", document_uuid="doc", sheet_path="/root")]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    editor.document_uuid.return_value = "doc"
    canvas_kinds = SimpleNamespace(right_up="right-up")
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=kinds, CanvasEventKind=canvas_kinds),
    )

    browser = runpy.run_path(str(ROOT / "native" / "bridge/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.show_browser.return_value = ""
    ui.popup_context_menu.return_value = True
    browser["initialize"](native)
    browser["on_editor_created"]()

    on_canvas_input = browser["on_canvas_input"]
    assert on_canvas_input(
        SimpleNamespace(event_kind="right-down", screen_x=320, screen_y=480)
    ) is False
    ui.popup_context_menu.assert_not_called()

    assert on_canvas_input(
        SimpleNamespace(event_kind="right-up", modifiers=0, screen_x=320, screen_y=480)
    ) is False
    assert on_canvas_input(
        SimpleNamespace(event_kind="right-up", modifiers=1, screen_x=320, screen_y=480)
    ) is True
    commands, screen_x, screen_y = ui.popup_context_menu.call_args.args
    assert [command[0] for command in commands] == ["create-block", "manage-library"]
    assert screen_x == 320
    assert screen_y == 480

    # The popup uses the same existing action callback and IPC-worker boundary
    # as the editor menu; it does not invent a second document-operation path.
    command, _menu = native.Editor.call_args.args
    command("create-block")
    (worker_args,) = native.launch_worker.call_args.args
    assert worker_args[-2] == "--result-file"
    assert worker_args[:-2] == [
        "create-block",
        editor.path(),
        "/root",
        "symbol-uuid",
    ]

    editor.kind.return_value = "pcb"
    assert on_canvas_input(
        SimpleNamespace(event_kind="right-up", screen_x=10, screen_y=20)
    ) is False
    assert ui.popup_context_menu.call_count == 1

    browser["on_editor_reset"]()
    assert on_canvas_input(
        SimpleNamespace(event_kind="right-up", screen_x=10, screen_y=20)
    ) is False
    ui.close.assert_called_once()


def test_native_preview_paths_order_and_invalid_assets(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, _native, ui, _command = _native_profile_browser(monkeypatch, tmp_path, record)
    key, symbol, circuits, boards, _details, _reload = ui.previews.call_args.args
    assert json.loads(key)[0] == str(record.path)
    assert symbol == (str(record.symbol_library), record.manifest["symbol_name"], "")
    title, _description, groups = _details
    assert title == record.name
    assert [file for _, file in dict(groups)["Schematics"]] == [Path(asset[1]).name for asset in circuits]
    assert [file for _, file in dict(groups)["PCB layouts"]] == [Path(asset[1]).name for asset in boards]
    assert len(circuits) == len(ui.details.call_args.args[1])
    assert len(boards) == len(ui.details.call_args.args[2])
    for project, filename, error in circuits + boards:
        assert not error and Path(filename).is_file()
        assert Path(project) == Path(filename).with_suffix(".kicad_pro")
    assert circuits[0][1] == str(record.path / plugin.resolve_variant_implementation(record.manifest, ""))
    assert boards[0][1] == str(record.path / record.manifest["layouts"][0]["file"])
    record.manifest["layouts"][0]["file"] = "../base.kicad_pcb"
    bad = browser["_preview_sources"](record)[3][0]
    assert not bad[0] and not bad[1] and bad[2]
    browser["_select"](None)
    assert ui.previews.call_args.args[:4] == ("", ("", "", ""), [], [])
    browser["on_editor_reset"]()


def test_create_review_checks_live_source_before_creating(monkeypatch, tmp_path):
    original = _make_native_profile_block(tmp_path)
    source = tmp_path / "input.kicad_sch"
    source.write_bytes(original.implementation.read_bytes())
    selection = '(sheet (property "Sheetfile" "input.kicad_sch") (uuid "dddddddd-dddd-4ddd-8ddd-dddddddddddd"))'
    schematic = SimpleNamespace(get_selection_as_string=lambda: selection)
    root = tmp_path / "Destination"
    root.mkdir()
    args = (root, schematic, None, tmp_path, None)
    review = plugin._create_and_place(*args, review_only=True)
    assert [p["name"] for p in review["source"]["pins"]] == ["VIN", "VOUT"]
    assert not list(root.iterdir())
    before = source.read_bytes()
    source.write_bytes(before + b"\n")
    creation = dict(review, name="Custom block", description="Reviewed", parameters=[], profiles=[])
    with pytest.raises(ValueError, match="source changed"):
        plugin._create_and_place(*args, creation=creation)
    assert not list(root.iterdir())
    source.write_bytes(before)
    monkeypatch.setattr(plugin, "_register_block", lambda project, record, *_: record)
    monkeypatch.setattr(plugin, "synchronize_block_dependencies", lambda record, *_: {"block": record})
    monkeypatch.setattr(plugin, "find_kicad_cli", lambda: None)
    completed = plugin._create_and_place(*args, creation=creation)
    assert Path(completed["created"]).is_dir()
    assert plugin.list_blocks(root)[0].manifest["description"] == "Reviewed"
    assert source.read_bytes() == before


def test_native_cancel_review_does_not_dispatch_twice(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, block)
    command("create-block")
    result = Path(native.launch_worker.call_args.args[0][-1])
    review = {"roots": [str(block.path.parent)], "name": "Example",
              "source": {"file": "sheet.kicad_sch", "kind": "sheet", "pins": block.manifest["pins"]}}
    result.write_text(json.dumps({"ok": True, "create_review": review}), encoding="utf-8")

    def cancel(*args):
        browser["_poll_workers"]()

    ui.form.side_effect = cancel
    browser["_poll_workers"]()
    ui.form.assert_called_once()
    native.launch_worker.assert_called_once()
    assert not result.exists()
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


@pytest.mark.parametrize("count", [1, 2])
def test_native_board_copy_and_changed_layout(monkeypatch, tmp_path, count):
    import shutil
    import subprocess

    pytest.importorskip("kipy")
    from kicad_blocks import native_workflows as workflows

    minimal = runpy.run_path(str(ROOT / "tests" / "test_pcb_layout.py"))["_minimal_board"]
    target, layout = tmp_path / "main.kicad_pcb", tmp_path / "stored.kicad_pcb"
    minimal(target)
    minimal(layout)
    before = target.read_bytes()
    block = create_block(tmp_path / "Library", "Power", parse_pins("VIN:input, GND:passive"),
                         layout_files=[{"id": "test", "name": "Test", "path": layout}])
    items = [SimpleNamespace(definition=True, id=SimpleNamespace(value=str(i)), reference=f"X{i}")
             for i in range(1, count + 1)]
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_: block)
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    monkeypatch.setattr(plugin, "_field_value", lambda *_: "")
    monkeypatch.setattr(workflows.instance, "_variant", lambda *_: "")
    action = "apply-pcb-layout" if count == 1 else "apply-multiple-pcb-layouts"
    rows = workflows.apply_boards(action, None, items, None)["board_review"]
    output = tmp_path / "generated.kicad_pcb"
    entries = [{"layout": "0", "x": "100", "y": "100", "angle": "0", "net-0": "/PWR", "net-1": "GND"}
               for _ in items]
    request = {"board": str(target), "output": str(output), "entries": entries, "review": rows}
    stored = block.path / rows[0]["layouts"][0]["file"]
    saved = stored.read_bytes()
    stored.write_bytes(saved + b"\n")
    with pytest.raises(ValueError, match="changed"):
        workflows.apply_boards(action, None, items, request)
    assert not output.exists()
    stored.write_bytes(saved)
    result = workflows.apply_boards(action, None, items[::-1], request)
    assert result["board"] == str(output)
    assert target.read_bytes() == before
    assert plugin.placement_manifest_path(output).is_file()
    with pytest.raises(FileExistsError):
        workflows.apply_boards(action, None, items, request)
    if cli := shutil.which("kicad-cli-nightly") or shutil.which("kicad-cli"):
        subprocess.run([cli, "pcb", "export", "svg", "--mode-multi", "--layers", "F.Cu,B.Cu",
                        "--output", str(tmp_path / "render"), str(output)], check=True)
        assert list((tmp_path / "render").glob("*.svg"))


def test_native_pcb_review_lists_all_port_mappings_and_supports_cancel(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, _native, ui, _command = _native_profile_browser(monkeypatch, tmp_path, record)
    (tmp_path / "project.kicad_pcb").write_text('(kicad_pcb (net 0 "") (net 1 "GND") (net "/PWR,A"))')
    ui.file_dialog.return_value = str(tmp_path / "project.kicad_pcb")
    ui.save_board.return_value = str(tmp_path / "output.kicad_pcb")
    ui.form.return_value = {
        "layout": "0", "angle": "90", "x": "3", "y": "2", "net-0": "/PWR,A", "net-1": "GND",
    }
    rows = [{"reference": "X1", "layouts": [{"label": "Base"}], "preferred": 0, "pins": ["VIN", "GND"]}]
    ui.review.return_value = False
    assert browser["_board_form"](rows) is None
    assert ui.form.call_args.args[2][-1][3] == [("/PWR,A", "/PWR,A"), ("GND", "GND")]
    assert ui.review.call_args.args[3] == [
        ["X1", "Base", "3, 2", "90", "VIN", "/PWR,A"],
        ["X1", "Base", "3, 2", "90", "GND", "GND"],
    ]
    ui.review.return_value = True
    assert browser["_board_form"](rows)["entries"][0]["net-0"] == "/PWR,A"
    browser["on_editor_reset"]()


def test_symbol_editor_targets_saved_root_and_rechecks_occurrence(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    root, catalog = _project_facade_catalog(tmp_path, record)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    editor = sys.modules["kua"].current_editor
    item = SimpleNamespace(item_class="SCH_SYMBOL", document_uuid="doc", sheet_path="/root/child", uuid="one")
    symbol = SimpleNamespace(root_file=str(root), library=plugin.LIBRARY_NICKNAME,
                             name=record.manifest["symbol_name"])
    editor.path = lambda: str(tmp_path / "sub" / "child.kicad_sch")
    editor.document_uuid = lambda: "doc"
    editor.sheet_path = lambda: item.sheet_path
    editor.selection = lambda: [item]
    editor.symbol = lambda _item: symbol
    state = command.__globals__
    inspector = state["_inspector"]
    inspector.current = state["properties"].target(editor, [item])
    inspector.model = {"identity": ["saved"]}
    monkeypatch.setattr(state["properties"], "read_symbol", lambda *_: {"identity": ["saved"]})
    browser["_select"](None)
    command("edit-symbol")
    ui.edit_symbol.assert_called_once_with(plugin.LIBRARY_NICKNAME, symbol.name, str(catalog))
    ui.error.assert_not_called()
    inspector.drafts[inspector.current] = ({}, {})
    command("edit-symbol")
    inspector.drafts.clear()
    item.uuid = "replacement"
    command("edit-symbol")
    assert ui.error.call_count == 2
    assert ui.edit_symbol.call_count == 1
    native.launch_worker.assert_not_called()
    browser["on_editor_reset"]()

@pytest.mark.parametrize("with_ground", [False, True])
def test_live_capture_fixture_contains_one_resolvable_facade(tmp_path, with_ground):
    import shutil

    from kicad_blocks.sexpr import _all, _direct, parse_sexpr

    from native.tests.live_capture import placed_fixture

    if not (shutil.which("kicad-cli-nightly") or shutil.which("kicad-cli")):
        pytest.skip("Requires KiCad CLI")
    pins = "IN:input, OUT:output" + (", POWER:passive, GND:passive" if with_ground else "")
    record = create_block(tmp_path / "Library", "Amplifier", parse_pins(pins),
                          parameters=parse_parameters("BIAS:number=2.5"))
    project, uuid, catalog = placed_fixture(tmp_path / "project", record)
    schematic = parse_sexpr(project.read_text())
    embedded = _direct(_direct(schematic, "lib_symbols"), "symbol")
    alternates = [(_direct(pin, "number")[1], alt[1]) for unit in _all(embedded, "symbol")
                  for pin in _all(unit, "pin") for alt in _all(pin, "alternate")]
    assert alternates == ([("4", "AGND")] if with_ground else [])
    assert "AGND" not in catalog.read_text()
    [symbol] = _all(schematic, "symbol")
    assert _direct(symbol, "uuid")[1] == uuid
    assert _direct(symbol, "lib_id")[1] == f'KBlocks:{record.manifest["symbol_name"]}'
    fields = {prop[1]: prop[2] for prop in _all(symbol, "property")}
    assert fields["KB_PARAM_BIAS"] == "2.5"
    assert fields["Block ID"] == record.manifest["block_id"]
    assert fields["Reference"] == "X1"

def test_named_default_keeps_base_viewable_and_opens_exact_preview(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    ui.show_browser.return_value = ""
    command("manage-library")
    ui.manage.side_effect = [("default", 1), ("", -1)]
    command("manage-implementations")
    command("select", "0")
    assert ui.details.call_args.args[1] == ["Default · Fast", "Base"]
    circuits = ui.previews.call_args.args[2]
    assert [Path(asset[1]).name for asset in circuits] == [
        record.manifest["variants"][0]["file"], record.manifest["implementation_file"],
    ]
    launch = Mock()
    monkeypatch.setattr(plugin, "_launch_block_asset", launch)
    monkeypatch.setattr(plugin, "_register_implementation_catalog", Mock())
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    for i, asset in enumerate(circuits):
        command("preview-implementation", str(i))
        args = native.launch_worker.call_args.args[0]
        worker._catalog_action(None, None, args[0], *args[4:8])
        assert launch.call_args.args[1] == Path(asset[1])
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


@pytest.mark.parametrize("kind", ["blank", "0", "1"])
def test_add_implementation_opens_saved_blank_or_copy(monkeypatch, tmp_path, kind):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    ui.manage.return_value = "add", 0
    ui.form.return_value = {"value": "Slow", "source": kind}
    originals = [Path(asset[1]).read_bytes() for asset in ui.previews.call_args.args[2]]
    command("manage-implementations")
    ui.error.assert_not_called()
    filename = Path(ui.previews.call_args.args[2][-1][1])
    assert filename.parent == record.path
    if kind == "blank":
        assert b"(sheet_instances" in filename.read_bytes()
    else:
        assert filename.read_bytes() == originals[int(kind)]
    args = native.launch_worker.call_args.args[0]
    assert (args[0], args[4], args[7]) == ("implementation", str(record.path), "Slow")
    browser["on_editor_reset"]()


def test_stale_implementation_edit_is_rejected_before_copy(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    ui.manage.return_value = "add", 0
    ui.form.return_value = {"value": "Slow", "source": "blank"}
    plugin._save_block_variants(record, record.manifest["variants"], default_variant="Fast")
    command("manage-implementations")
    assert "changed while editing" in ui.error.call_args.args[0]
    assert not (record.path / "implementation_slow.kicad_sch").exists()
    native.launch_worker.assert_not_called()
    browser["on_editor_reset"]()


def test_layout_open_and_menu_shortcuts_use_the_chosen_record(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    other = create_block(record.path.parent, "Another", parse_pins("A:input, B:output"))
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, other)
    ui.manage.return_value = "select", next(
        i for i, item in enumerate(plugin._list_library_records()) if item.path == record.path
    )
    command("library-layouts")
    ui.show_layout_manager.assert_called_once_with(record.name)
    browser["_select"](other)
    command("manage-layout-open", "0")
    args = native.launch_worker.call_args.args[0]
    assert (args[0], args[4], args[7]) == ("layout", str(record.path), record.manifest["layouts"][0]["file"])
    ui.error.assert_not_called()
    command("manage-layout-open", "-1")
    ui.error.assert_called_once()
    native.launch_worker.assert_called_once()
    browser["on_editor_reset"]()


def test_tree_separates_same_named_library_roots(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, _native, ui, _command = _native_profile_browser(monkeypatch, tmp_path, record)
    other = tmp_path / "second" / record.path.parent.name
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [record.path.parent, other])
    browser["_records"][:] = [record]
    browser["_search"]("")
    labels, index, folders, groups, descriptions, scope = ui.results.call_args.args
    assert scope == -1
    assert descriptions == [record.manifest.get('description') or '']
    assert (labels, index, groups) == ([record.name], 0, [0])
    assert folders == [str(record.path.parent), str(other)]
    browser["on_command"]("scope-library", "1")
    assert ui.results.call_args.args[0] == []
    assert ui.results.call_args.args[-1] == 1
    assert not ui.details.call_args.args[3]
    browser["on_command"]("tree-view")
    assert ui.results.call_args.args[0] == labels
    browser["on_command"]("filter-libraries", "unmatched")
    assert not ui.results.call_args.args[0] and not ui.results.call_args.args[2]
    browser["on_command"]("filter-libraries", "")
    assert ui.results.call_args.args[0] == labels
    browser["on_command"]("select", "-1")
    assert not ui.details.call_args.args[3]
    browser["on_editor_reset"]()


@pytest.mark.parametrize("stale", ["", "document", "catalog", "revision"])
def test_cursor_handoff_rechecks_document_and_saved_definition(monkeypatch, tmp_path, stale):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    _, catalog = _project_facade_catalog(tmp_path, record)
    ui.has_schematic_tools.return_value = True
    ui.document_uuid.return_value = "root"
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    monkeypatch.setattr(plugin, "_ensure_project_facade_catalog", lambda *a, **k: catalog)
    command("place")
    (args,) = native.launch_worker.call_args.args
    assert args[0] == "prepare-placement"
    result = worker._catalog_action(None, None, args[0], *args[4:8])
    if stale == "document":
        ui.document_uuid.return_value = "new-root"
    if stale == "catalog":
        catalog.write_text(catalog.read_text().replace('(property "Value" "', '(property "Value" "New ', 1))
    if stale == "revision":
        monkeypatch.setattr(plugin, "_list_library_records", list)
    Path(args[-1]).write_text(json.dumps({"ok": True, **result}))
    browser["_poll_workers"]()
    native.launch_worker.assert_called_once()
    if stale:
        ui.error.assert_called_once()
        ui.place_symbol.assert_not_called()
    else:
        ui.error.assert_not_called()
        ui.place_symbol.assert_called_once_with("root", "/root", "KBlocks", record.manifest["symbol_name"],
                                                 str(catalog))
    browser["on_editor_reset"]()


def test_save_and_publish_are_separate_consent_boundaries(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    _, catalog = _project_facade_catalog(tmp_path, record)
    name = record.manifest["symbol_name"]
    identity = str(record.path), record.manifest["block_id"], record.manifest["revision"]
    ui.has_schematic_tools.return_value = ui.symbol_editor_open.return_value = True
    browser["_open_project_symbol"](name, catalog, identity)
    dirty = True

    def symbol_action(lib, symbol, path, op):
        nonlocal dirty
        assert (lib, symbol, path) == ("KBlocks", name, str(catalog))
        if op == "save":
            catalog.write_text(catalog.read_text().replace('(property "Value" "', '(property "Value" "Saved ', 1))
            dirty = False
        return 2 if dirty else 1

    ui.symbol_action.side_effect = symbol_action
    ui.confirm.side_effect = [False, True, False]
    command("save-project-symbol")
    assert dirty
    command("save-project-symbol")
    assert not dirty
    browser["_poll_symbol_editor"]()
    assert ui.confirm.call_count == 3
    native.launch_worker.assert_not_called()
    ui.error.assert_not_called()
    browser["on_editor_reset"]()


def test_canvas_miss_cannot_reuse_a_selected_instance(monkeypatch, tmp_path):
    block = _make_native_profile_block(tmp_path)
    browser, _, ui, _ = _native_profile_browser(monkeypatch, tmp_path, block)
    ui.has_schematic_tools.return_value = True
    ui.select_symbol_at.side_effect = [-1, 0]
    sys.modules["kua"].CanvasEventKind = SimpleNamespace(right_up=1)
    sys.modules["kua"].current_editor.selection = lambda: [object()]
    event = SimpleNamespace(event_kind=1, modifiers=1, world_x=2.5, world_y=-7.5, screen_x=40, screen_y=90)
    assert browser["on_canvas_input"](event)
    ui.popup_context_menu.assert_not_called()
    assert browser["on_canvas_input"](event)
    ui.select_symbol_at.assert_called_with(2.5, -7.5)
    assert [row[0] for row in ui.popup_context_menu.call_args.args[0]] == ["manage-library"]
    browser["on_editor_reset"]()


def test_editor_and_symbol_dialog_commands_recheck_the_active_occurrence(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    editor = sys.modules["kua"].current_editor
    item = SimpleNamespace(item_class="SCH_SYMBOL", document_uuid="doc", sheet_path="/root", uuid="one")
    editor.document_uuid = lambda: "doc"
    editor.selection = lambda: [item]
    state = command.__globals__
    inspector = state["_inspector"]
    inspector.current = state["properties"].target(editor, [item])
    inspector.model = {"local": False}
    inspector.tick = Mock()
    inspector.command = Mock()
    command("symbol-properties", "local-copy")
    inspector.command.assert_called_once_with("make-local-copy", "")
    inspector.model["local"] = True
    command("symbol-properties", "local-copy")
    inspector.command.assert_called_with("synchronize-local-copy", "")
    command("selected-block", "review")
    inspector.command.assert_called_with("review", "")
    command("selected-block", "configure-instance")
    ui.visible.assert_called_with(True, True)
    ui.error.assert_not_called()

    # A worker or a different sheet occurrence must not redirect an update.
    inspector.pending = True
    command("selected-block", "review")
    inspector.pending = None
    item.sheet_path = "/other"
    command("symbol-properties", "review")
    assert ui.error.call_count == 2
    assert inspector.command.call_count == 3
    native.launch_worker.assert_not_called()
    browser["on_editor_reset"]()


@pytest.mark.parametrize("outcome", ["edit", "generated", "sheet", "library", "catalog", "busy"])
def test_create_dispatch_opens_only_the_reviewed_facade(monkeypatch, tmp_path, outcome):
    from kicad_blocks.repository import build_project_symbol_catalog

    other = _make_native_profile_block(tmp_path)
    root = other.path.parent
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, other)
    command("create-block")
    review = {"roots": [str(root)], "name": "Amplifier",
              "source": {"file": "sheet.kicad_sch", "kind": "sheet", "pins": other.manifest["pins"]}}
    ui.form.return_value = {"root": str(root), "name": "Amplifier", "description": ""}
    ui.choose.return_value = 1 if outcome == "generated" else 0
    reply = Path(native.launch_worker.call_args.args[0][-1])
    reply.write_text(json.dumps({"ok": True, "create_review": review}))
    browser["_poll_workers"]()
    choices = ui.choose.call_args.args[2]
    assert choices[0] == "Create and edit facade in Symbol Editor"
    args = native.launch_worker.call_args.args[0]
    assert json.loads(Path(args[4]).read_text())["edit_facade"] == (outcome != "generated")
    created = create_block(root, "Amplifier", parse_pins("IN:input, OUT:output"))
    catalog = build_project_symbol_catalog(tmp_path, [root])
    identity = str(created.path), created.manifest["block_id"], created.manifest["revision"]
    result = {"ok": True, "created": identity[0], "block_id": identity[1], "revision": identity[2],
              "catalog": str(catalog)}
    if outcome == "sheet":
        sys.modules["kua"].current_editor.sheet_path = lambda: "/other"
    if outcome == "library":
        result["revision"] = "stale"
    if outcome == "catalog":
        catalog.write_text(catalog.read_text().replace('(name "IN"', '(name "CHANGED"'))
    ui.edit_symbol.return_value = outcome != "busy"
    Path(args[-1]).write_text(json.dumps(result))
    browser["_poll_workers"]()
    if outcome in ("edit", "busy"):
        ui.edit_symbol.assert_called_once_with("KBlocks", created.manifest["symbol_name"], str(catalog))
    else:
        ui.edit_symbol.assert_not_called()
    if outcome in ("edit", "generated"):
        ui.error.assert_not_called()
    else:
        ui.error.assert_called_once()
    assert created.path.is_dir()
    assert native.launch_worker.call_count == 2  # no placement or publication
    browser["on_editor_reset"]()


def test_saved_project_artwork_updates_preview_without_publishing(monkeypatch, tmp_path):
    record = _make_native_profile_block(tmp_path)
    _, catalog = _project_facade_catalog(tmp_path, record)
    (tmp_path / "sym-lib-table").touch()
    browser, native, ui, command = _native_profile_browser(monkeypatch, tmp_path, record)
    command("edit-facade")
    ui.edit_symbol.assert_called_once()
    before = record.symbol_library.read_bytes()
    catalog.write_text(catalog.read_text().replace('(property "Value" "', '(property "Value" "Local ', 1))
    ui.symbol_editor_open.return_value = False
    ui.confirm.return_value = False
    browser["_poll_symbol_editor"]()
    assert ui.previews.call_args.args[1] == (str(catalog), record.manifest["symbol_name"], "")
    assert ui.previews.call_args.args[-1] is True
    assert record.symbol_library.read_bytes() == before
    native.launch_worker.assert_not_called()
    browser["on_editor_reset"]()


def test_reopen_project_previews_saved_artwork_only_for_its_source(monkeypatch, tmp_path):
    from kicad_blocks.repository import build_project_symbol_catalog

    record = _make_native_profile_block(tmp_path)
    catalog = build_project_symbol_catalog(tmp_path, [record.path.parent])
    catalog.write_text(catalog.read_text().replace('(property "Value" "', '(property "Value" "Local ', 1))
    browser, _, ui, _ = _native_profile_browser(monkeypatch, tmp_path, record)
    assert ui.previews.call_args.args[1][0] == str(catalog)
    browser["on_editor_reset"]()
    # Do not silently substitute a drawing from a different published baseline.
    state = catalog.with_suffix(".sync.json")
    state.write_text(json.dumps({"symbols": {record.manifest["symbol_name"]: "other"}}))
    browser, _, ui, _ = _native_profile_browser(monkeypatch, tmp_path, record)
    assert ui.previews.call_args.args[1][0] == str(record.symbol_library)
    browser["on_editor_reset"]()
