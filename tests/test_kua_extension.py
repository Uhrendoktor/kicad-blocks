"""Regressions at the boundary between the native browser and its IPC worker."""

import runpy
import sys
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
        worker._asset(block, "../other.kicad_pcb", ".kicad_pcb")

def test_schematic_canvas_right_click_opens_native_context_menu(monkeypatch, tmp_path):
    monkeypatch.delenv("KICAD_BLOCKS_PYTHON", raising=False)
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.sheet_path.return_value = "/root"
    editor.selection.return_value = [SimpleNamespace(uuid="symbol-uuid", item_class="SCH_SYMBOL")]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    canvas_kinds = SimpleNamespace(right_up="right-up")
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=kinds, CanvasEventKind=canvas_kinds),
    )

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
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
        SimpleNamespace(event_kind="right-up", screen_x=320, screen_y=480)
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
    assert worker_args == [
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
