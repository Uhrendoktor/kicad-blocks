"""Regressions at the boundary between the native browser and its IPC worker."""

import runpy
import sys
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
    assert {row[0] for row in menu} == {item[2] for _, group in plugin.action_groups() for item in group}
    command("manage-library")
    command("place")
    ui.error.assert_not_called()
    (args,) = native.launch_worker.call_args.args
    assert args == [
        "place", editor.path(), "/root/child", "", str(block.path),
        block.manifest["block_id"], block.manifest["revision"], "",
    ]
    place = Mock()
    monkeypatch.setattr(plugin, "place_library_record", place)
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    worker._catalog_action(None, None, "place", *args[4:])
    assert place.call_args.args[0].path == block.path
    for stale in (4, 5, 6):
        altered = args.copy()
        altered[stale] += "-changed"
        with pytest.raises(RuntimeError, match="Refresh"):
            worker._catalog_action(None, None, "place", *altered[4:])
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
