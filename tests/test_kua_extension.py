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
sys.path.insert(0, str(ROOT / "plugin" / "kicad-blocks"))

from kicad_blocks import plugin
from kicad_blocks.model import parse_pins
from kicad_blocks.repository import create_block

from native import ipc_worker as worker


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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.show_browser.return_value = ""
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, menu = native.Editor.call_args.args
    assert {row[0] for row in menu} == {
        "manage-library", "create-block", "open-implementation", "configure-instance"
    }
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

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
    monkeypatch.setattr(plugin, "_load_tkinter", lambda: pytest.fail("unexpected Tk window"))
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "_create_and_place", operation)
    monkeypatch.setattr(plugin, "run_action", lambda *_args, **_kwargs: pytest.fail("Tk dispatcher must not run"))

    worker.run("create-block", source, "/root", "")

    operation.assert_called_once_with(tmp_path / "Blocks", schematic, client, tmp_path, None)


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



def test_kua_production_worker_path_has_no_tk_or_legacy_dispatch():
    worker_source = (ROOT / "native" / "ipc_worker.py").read_text(encoding="utf-8")
    pcb_source = (ROOT / "plugin" / "kicad-blocks" / "kicad_blocks" / "pcb_action.py").read_text(encoding="utf-8")
    extension_source = (ROOT / "native" / "extension.py").read_text(encoding="utf-8")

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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.choose.side_effect = [0, -1]
    ui.prompt.return_value = (True, "boost")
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
    ui.prompt.assert_called_once_with(
        "Add implementation",
        "Enter a unique implementation selector value:",
        "",
    )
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.prompt.return_value = (True, "Controller")
    ui.choose.side_effect = [1, 0]  # Existing board, then Default implementation.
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.confirm.return_value = True
    ui.layout_manager_implementation.return_value = "boost"

    browser["initialize"](native)
    browser["on_editor_created"]()
    browser["_select"](block)
    command, _menu = native.Editor.call_args.args
    command("manage-layouts")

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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.prompt.return_value = (True, "Boost")
    ui.choose.side_effect = [0, 1]  # Blank board, then the named variant.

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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value

    def change_block_while_prompt_is_open(_title, _message, _initial):
        plugin._save_block_variants(
            block,
            [{"value": "external", "source": str(external_variant)}],
            default_variant=None,
        )
        return True, "Controller"

    ui.prompt.side_effect = change_block_while_prompt_is_open
    ui.choose.side_effect = [1, 0]  # Existing board, then Default.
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
    assert "block changed while" in ui.error.call_args.args[0].casefold()
    browser["on_editor_reset"]()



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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value

    browser["initialize"](native)
    browser["on_editor_created"]()
    command, menu = native.Editor.call_args.args
    assert {row[0] for row in menu} >= {"manage-library"}

    command("manage-library")

    ui.show_library_manager.assert_called_once()
    rows, selected = ui.library_manager_rows.call_args.args
    assert selected == ""
    assert rows == [
        ("Environment", "1", "Environment override", str(override), False, False, False),
        ("Primary", "1", "Registered", str(primary), True, True, False),
        ("Alternate", "2", "Registered", str(alternate), True, True, False),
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
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [])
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
    command("manage-library")

    command("library-add")
    assert new_root in roots
    assert added[-1] == new_root

    command("library-create")
    created = create_parent / "Created"
    assert created.is_dir()
    assert created in roots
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args

    rows, _roots, _override = browser["_library_manager_state"]()
    assert rows[0][4:] == (False, False, False)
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
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [])
    editor = SimpleNamespace(kind=lambda: "sch", selection=list)
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(
        sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds)
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
    assert extension_globals["add_library_root"].call_count == 2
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
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [])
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
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
