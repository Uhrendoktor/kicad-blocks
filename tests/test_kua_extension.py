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
    command, validator, menu = native.Editor.call_args.args
    assert validator("kicad_blocks_cfg_field_invalid", "bad") is False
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


def test_instance_configuration_snapshot_only_returns_declared_fields(monkeypatch, tmp_path):
    instance = SimpleNamespace(
        id=SimpleNamespace(value="selected-instance"),
        user_fields=[
            SimpleNamespace(name=plugin.VARIANT_FIELD_NAME, text=SimpleNamespace(value="variant-low")),
            SimpleNamespace(name=plugin.PROFILE_FIELD_NAME, text=SimpleNamespace(value="profile-quiet")),
            SimpleNamespace(
                name=plugin.parameter_field_name("frequency"),
                text=SimpleNamespace(value="250 kHz"),
            ),
            SimpleNamespace(name="UNRELATED_SECRET", text=SimpleNamespace(value="must-not-leak")),
        ],
    )
    block = SimpleNamespace(
        name="Buck Converter",
        manifest={
            "block_id": "block-123",
            "revision": "revision-456",
            "variants": [{"value": "low"}],
            "profiles": [{"id": "quiet"}],
            "parameters": [{"name": "frequency", "label": "Switching frequency"}],
        },
    )
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    monkeypatch.setattr(plugin, "_layout_choices", lambda _block: [])

    snapshot = plugin._instance_configuration_snapshot(
        object(), tmp_path, [], "SELECTED-INSTANCE"
    )

    assert snapshot["item_uuid"] == "selected-instance"
    assert snapshot["block_id"] == "block-123"
    assert snapshot["revision"] == "revision-456"
    assert snapshot["block_name"] == "Buck Converter"
    assert snapshot["fields"] == [
        {
            "field_name": plugin.VARIANT_FIELD_NAME,
            "label": "Implementation variant",
            "value": "variant-low",
        },
        {
            "field_name": plugin.PROFILE_FIELD_NAME,
            "label": "Configuration profile",
            "value": "profile-quiet",
        },
        {
            "field_name": plugin.parameter_field_name("frequency"),
            "label": "Parameter · Switching frequency",
            "value": "250 kHz",
        },
    ]


def test_instance_configuration_worker_result_is_bounded_and_request_scoped(monkeypatch, tmp_path):
    import json

    request_id = "0123456789abcdef0123456789abcdef"
    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    result_path = tmp_path / f"kicad-blocks-instance-config-{request_id}.json"

    target = worker._configuration_result_path(request_id, str(result_path))
    worker._write_configuration_result(target, {"request_id": request_id, "ok": True, "fields": []})

    assert json.loads(result_path.read_text(encoding="utf-8")) == {
        "request_id": request_id,
        "ok": True,
        "fields": [],
    }
    assert not result_path.with_name(result_path.name + ".tmp").exists()

    with pytest.raises(ValueError, match="request identifier"):
        worker._configuration_result_path("../outside", str(tmp_path / "outside.json"))
    with pytest.raises(ValueError, match="temporary location"):
        worker._configuration_result_path(
            request_id, str(tmp_path.parent / f"kicad-blocks-instance-config-{request_id}.json")
        )
    with pytest.raises(ValueError, match="64 KiB"):
        worker._write_configuration_result(target, {"payload": "x" * (64 * 1024)})
