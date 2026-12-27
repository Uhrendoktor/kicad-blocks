"""Regressions at the boundary between the native browser and its IPC worker."""

import os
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
            SimpleNamespace(name=plugin.LAYOUT_FIELD_NAME, text=SimpleNamespace(value="compact")),
            SimpleNamespace(
                name=plugin.parameter_field_name("frequency"),
                text=SimpleNamespace(value="250"),
            ),
            SimpleNamespace(name="UNRELATED_SECRET", text=SimpleNamespace(value="must-not-leak")),
        ],
    )
    block = SimpleNamespace(
        name="Buck Converter",
        manifest={
            "block_id": "block-123",
            "revision": "revision-456",
            "variants": [{"value": "low", "file": "low.kicad_sch"}],
            "profiles": [{"id": "quiet", "name": "Quiet"}],
            "parameters": [
                {"name": "frequency", "label": "Switching frequency", "type": "integer",
                 "default": "100", "description": "Clock frequency"},
            ],
        },
    )
    layouts = [
        {"id": "compact", "name": "Compact", "file": "compact.kicad_pcb"},
        {"id": "dense", "name": "Dense", "file": "dense.kicad_pcb"},
    ]
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    monkeypatch.setattr(plugin, "_layout_choices", lambda _block: layouts)

    snapshot = plugin._instance_configuration_snapshot(
        object(), tmp_path, [], "SELECTED-INSTANCE"
    )

    assert snapshot["item_uuid"] == "selected-instance"
    assert snapshot["block_id"] == "block-123"
    assert snapshot["revision"] == "revision-456"
    assert snapshot["block_name"] == "Buck Converter"
    fields = {item["field_name"]: item for item in snapshot["fields"]}
    assert set(fields) == {
        plugin.VARIANT_FIELD_NAME,
        plugin.PROFILE_FIELD_NAME,
        plugin.LAYOUT_FIELD_NAME,
        plugin.parameter_field_name("frequency"),
    }
    assert fields[plugin.VARIANT_FIELD_NAME]["choices"] == ["low"]
    assert fields[plugin.VARIANT_FIELD_NAME]["editable"] is True
    assert fields[plugin.VARIANT_FIELD_NAME]["kind"] == "variant"
    assert fields[plugin.PROFILE_FIELD_NAME]["choices"] == ["quiet"]
    assert fields[plugin.LAYOUT_FIELD_NAME]["choices"] == ["compact", "dense"]
    parameter = fields[plugin.parameter_field_name("frequency")]
    assert parameter["kind"] == "parameter"
    assert parameter["editable"] is True
    assert parameter["parameter"] == {
        "name": "frequency",
        "label": "Switching frequency",
        "type": "integer",
        "default": "100",
        "description": "Clock frequency",
    }
    assert all("must-not-leak" not in repr(item) for item in snapshot["fields"])

    instance.user_fields = [
        field for field in instance.user_fields
        if field.name != plugin.PROFILE_FIELD_NAME
    ]
    incomplete = plugin._instance_configuration_snapshot(
        object(), tmp_path, [], "SELECTED-INSTANCE"
    )
    assert all(not field["editable"] for field in incomplete["fields"])


def test_configuration_field_edits_expand_profile_and_validate_typed_values(monkeypatch):
    layouts = [
        {"id": "compact", "name": "Compact", "file": "compact.kicad_pcb"},
        {"id": "dense", "name": "Dense", "file": "dense.kicad_pcb"},
    ]
    block = SimpleNamespace(
        manifest={
            "implementation_file": "main.kicad_sch",
            "default_variant": "low",
            "variants": [
                {"value": "low", "file": "low.kicad_sch"},
                {"value": "high", "file": "high.kicad_sch"},
            ],
            "profiles": [
                {
                    "id": "quiet",
                    "name": "Quiet",
                    "variant": "low",
                    "parameters": {"frequency": "250"},
                    "layout": "compact",
                },
            ],
            "parameters": [
                {"name": "frequency", "type": "integer", "default": "100"},
            ],
        }
    )
    project = SimpleNamespace(
        expand_text_variables=lambda value: value.replace("${PROJECT_VARIANT}", "high")
    )
    schematic = SimpleNamespace(get_project=lambda: project)
    instance = SimpleNamespace()
    monkeypatch.setattr(plugin, "_layout_choices", lambda _block: layouts)
    monkeypatch.setattr(plugin, "_sheet_variables_for_symbol", lambda *_args: {
        "SHEET_VARIANT": "low",
    })

    profile_updates = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.PROFILE_FIELD_NAME, "quiet"
    )
    assert profile_updates == {
        plugin.PROFILE_FIELD_NAME: "quiet",
        plugin.VARIANT_FIELD_NAME: "low",
        plugin.LAYOUT_FIELD_NAME: "compact",
        plugin.parameter_field_name("frequency"): "250",
    }

    manual_parameter = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.parameter_field_name("frequency"), "300"
    )
    assert manual_parameter == {
        plugin.parameter_field_name("frequency"): "300",
        plugin.PROFILE_FIELD_NAME: "",
    }

    manual_variant = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.VARIANT_FIELD_NAME, "high"
    )
    assert manual_variant == {
        plugin.VARIANT_FIELD_NAME: "high",
        plugin.PROFILE_FIELD_NAME: "",
    }

    # The worker resolves both containing-sheet custom fields and ordinary
    # KiCad project variables, but stores the original expression on the item.
    sheet_variable = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.VARIANT_FIELD_NAME, "${SHEET_VARIANT}"
    )
    assert sheet_variable == {
        plugin.VARIANT_FIELD_NAME: "${SHEET_VARIANT}",
        plugin.PROFILE_FIELD_NAME: "",
    }
    project_variable = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.VARIANT_FIELD_NAME, "${PROJECT_VARIANT}"
    )
    assert project_variable == {
        plugin.VARIANT_FIELD_NAME: "${PROJECT_VARIANT}",
        plugin.PROFILE_FIELD_NAME: "",
    }
    with pytest.raises(ValueError, match="Could not resolve KiCad text variable"):
        plugin._configuration_updates_for_field(
            schematic, instance, block, plugin.VARIANT_FIELD_NAME, "${MISSING_VARIANT}"
        )

    # Typed layout identifiers are case-insensitive, but the committed field
    # value must use the exact canonical spelling declared by the manifest.
    manual_layout = plugin._configuration_updates_for_field(
        schematic, instance, block, plugin.LAYOUT_FIELD_NAME, "  DENSE  "
    )
    assert manual_layout == {
        plugin.LAYOUT_FIELD_NAME: "dense",
        plugin.PROFILE_FIELD_NAME: "",
    }

    with pytest.raises(ValueError, match="Unknown KB_VARIANT"):
        plugin._configuration_updates_for_field(
            schematic, instance, block, plugin.VARIANT_FIELD_NAME, "missing"
        )
    with pytest.raises(ValueError, match="PCB layout"):
        plugin._configuration_updates_for_field(
            schematic, instance, block, plugin.LAYOUT_FIELD_NAME, "missing"
        )
    with pytest.raises(ValueError, match="Unknown block profile"):
        plugin._configuration_updates_for_field(
            schematic, instance, block, plugin.PROFILE_FIELD_NAME, "missing"
        )
    with pytest.raises(ValueError, match="integer"):
        plugin._configuration_updates_for_field(
            schematic, instance, block, plugin.parameter_field_name("frequency"), "not-an-integer"
        )


def test_property_grid_worker_rows_cache_only_declared_edit_schema(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=None, EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    state = browser["_worker_result_rows"].__globals__
    state["_properties_context"] = {
        "document_path": "/tmp/project.kicad_sch",
        "document_uuid": "document-uuid",
        "sheet_path": "/root/child",
        "item_uuid": "selected-instance",
        "block_id": "block-123",
        "revision": "revision-456",
    }
    payload = {
        "block_name": "Buck Converter",
        "block_id": "block-123",
        "revision": "revision-456",
        "fields": [
            {
                "field_name": plugin.VARIANT_FIELD_NAME,
                "label": "Implementation variant",
                "value": "low",
                "kind": "variant",
                "choices": ["low", "high"],
                "editable": True,
            },
            {
                "field_name": plugin.LAYOUT_FIELD_NAME,
                "label": "PCB layout",
                "value": "compact",
                "kind": "layout",
                "choices": ["compact", "dense"],
                "editable": True,
            },
            {
                "field_name": plugin.parameter_field_name("frequency"),
                "label": "Parameter · Frequency",
                "value": "250",
                "kind": "parameter",
                "parameter": {"name": "frequency", "type": "integer", "default": "100"},
                "editable": True,
            },
            {
                "field_name": "UNRELATED_SECRET",
                "label": "Secret",
                "value": "must-not-appear",
            },
        ],
    }
    payload["fields"].pop()

    rows = browser["_worker_result_rows"](payload)
    assert len(rows) == 5
    schema = state["_properties_schema"]
    variant_row = next(name for name, *_ in rows if schema.get(name, {}).get("kind") == "variant")
    layout_row = next(name for name, *_ in rows if schema.get(name, {}).get("kind") == "layout")
    parameter_row = next(name for name, *_ in rows if schema.get(name, {}).get("kind") == "parameter")
    assert state["_validate_property_change"](variant_row, "high") is True
    assert state["_validate_property_change"](variant_row, "") is True
    assert state["_validate_property_change"](variant_row, "missing") is False
    assert state["_validate_property_change"](variant_row, "${DEVICE_VARIANT}") is True
    assert state["_validate_property_change"](variant_row, "prefix-${DEVICE_VARIANT}") is True
    assert state["_validate_property_change"](variant_row, "${DEVICE-VARIANT}") is False
    assert state["_validate_property_change"](variant_row, "${DEVICE_VARIANT") is False
    assert state["_validate_property_change"](layout_row, "dense") is True
    assert state["_validate_property_change"](layout_row, "") is False
    assert state["_validate_property_change"](parameter_row, "300") is True
    assert state["_validate_property_change"](parameter_row, "not-an-integer") is False
    assert state["_validate_property_change"](parameter_row, "1\\n2") is False
    assert set(schema) == {variant_row, layout_row, parameter_row}

    untrusted_payload = dict(payload)
    untrusted_payload["fields"] = [
        *payload["fields"],
        {
            "field_name": "UNRELATED_SECRET",
            "label": "Secret",
            "value": "must-not-appear",
        },
    ]
    with pytest.raises(ValueError, match="undeclared Blocks field"):
        browser["_worker_result_rows"](untrusted_payload)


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
    if os.name != "nt":
        import stat
        assert stat.S_IMODE(result_path.stat().st_mode) == 0o600
    assert not result_path.with_name(result_path.name + ".tmp").exists()

    with pytest.raises(ValueError, match="request identifier"):
        worker._configuration_result_path("../outside", str(tmp_path / "outside.json"))
    with pytest.raises(ValueError, match="temporary location"):
        worker._configuration_result_path(
            request_id, str(tmp_path.parent / f"kicad-blocks-instance-config-{request_id}.json")
        )
    with pytest.raises(ValueError, match="64 KiB"):
        worker._write_configuration_result(target, {"payload": "x" * (64 * 1024)})


def test_configuration_worker_checks_revision_and_returns_restored_snapshot(monkeypatch, tmp_path):
    import json
    from contextlib import contextmanager

    request_id = "abcdef0123456789abcdef0123456789"
    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    result_path = tmp_path / f"kicad-blocks-instance-config-{request_id}.json"
    filename = tmp_path / "project.kicad_sch"
    filename.touch()
    instance = SimpleNamespace(id=SimpleNamespace(value="selected-instance"))
    block = SimpleNamespace(
        manifest={"block_id": "block-123", "revision": "revision-456"}
    )
    schematic = object()

    @contextmanager
    def scoped_client(_filename, _sheet_path, _selection):
        yield object(), schematic

    monkeypatch.setattr(worker, "_scoped_client", scoped_client)
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [tmp_path])
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    monkeypatch.setattr(
        plugin,
        "_configuration_updates_for_field",
        lambda *_args: {
            plugin.VARIANT_FIELD_NAME: "high",
            plugin.PROFILE_FIELD_NAME: "",
        },
    )
    snapshots = iter([
        {
            "item_uuid": "selected-instance",
            "block_id": "block-123",
            "revision": "revision-456",
            "block_name": "Buck",
            "fields": [{"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "low"}],
        },
        {
            "item_uuid": "selected-instance",
            "block_id": "block-123",
            "revision": "revision-456",
            "block_name": "Buck",
            "fields": [{"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "high"}],
        },
    ])
    monkeypatch.setattr(
        plugin, "_instance_configuration_snapshot", lambda *_args: next(snapshots)
    )
    write = Mock()
    monkeypatch.setattr(plugin, "_write_instance_configuration", write)

    worker._write_instance_configuration_request(
        filename, "/root/child", ["selected-instance"], request_id, str(result_path),
        "block-123", "revision-456", plugin.VARIANT_FIELD_NAME, "high",
    )

    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["fields"][0]["value"] == "high"
    write.assert_called_once_with(schematic, instance, {
        plugin.VARIANT_FIELD_NAME: "high",
        plugin.PROFILE_FIELD_NAME: "",
    })

    failed_request = "0123456789abcdef0123456789abcdef"
    failed_path = tmp_path / f"kicad-blocks-instance-config-{failed_request}.json"
    before = {
        "item_uuid": "selected-instance",
        "block_id": "block-123",
        "revision": "revision-456",
        "block_name": "Buck",
        "fields": [{"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "high"}],
    }
    monkeypatch.setattr(plugin, "_instance_configuration_snapshot", lambda *_args: before)
    write.side_effect = RuntimeError("KiCad rejected the update")
    worker._write_instance_configuration_request(
        filename, "/root/child", ["selected-instance"], failed_request, str(failed_path),
        "block-123", "revision-456", plugin.VARIANT_FIELD_NAME, "low",
    )
    failed = json.loads(failed_path.read_text(encoding="utf-8"))
    assert failed["ok"] is False
    assert failed["error"] == "KiCad rejected the update"
    assert failed["fields"][0]["value"] == "high"

    stale_request = "fedcba9876543210fedcba9876543210"
    stale_path = tmp_path / f"kicad-blocks-instance-config-{stale_request}.json"
    block.manifest["revision"] = "newer-revision"
    write.reset_mock()
    worker._write_instance_configuration_request(
        filename, "/root/child", ["selected-instance"], stale_request, str(stale_path),
        "block-123", "revision-456", plugin.VARIANT_FIELD_NAME, "high",
    )
    stale = json.loads(stale_path.read_text(encoding="utf-8"))
    assert stale["ok"] is False
    assert "revision changed" in stale["error"]
    write.assert_not_called()


def test_configuration_worker_reports_committed_write_when_readback_fails(monkeypatch, tmp_path):
    import json
    from contextlib import contextmanager

    request_id = "abcdef0123456789abcdef0123456789"
    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    result_path = tmp_path / f"kicad-blocks-instance-config-{request_id}.json"
    filename = tmp_path / "project.kicad_sch"
    filename.touch()
    instance = SimpleNamespace(id=SimpleNamespace(value="selected-instance"))
    block = SimpleNamespace(
        name="Buck",
        manifest={"block_id": "block-123", "revision": "revision-456"},
    )
    schematic = object()

    @contextmanager
    def scoped_client(_filename, _sheet_path, _selection):
        yield object(), schematic

    monkeypatch.setattr(worker, "_scoped_client", scoped_client)
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [tmp_path])
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    updates = {
        plugin.VARIANT_FIELD_NAME: "high",
        plugin.PROFILE_FIELD_NAME: "",
    }
    monkeypatch.setattr(plugin, "_configuration_updates_for_field", lambda *_args: updates)
    before = {
        "item_uuid": "selected-instance",
        "block_id": "block-123",
        "revision": "revision-456",
        "block_name": "Buck",
        "fields": [
            {"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "low"},
            {"field_name": plugin.PROFILE_FIELD_NAME, "label": "Profile", "value": "standard"},
        ],
    }
    snapshot_calls = 0

    def snapshot(*_args):
        nonlocal snapshot_calls
        snapshot_calls += 1
        if snapshot_calls == 1:
            return before
        raise RuntimeError("IPC snapshot read-back unavailable")

    monkeypatch.setattr(plugin, "_instance_configuration_snapshot", snapshot)
    write = Mock()
    monkeypatch.setattr(plugin, "_write_instance_configuration", write)

    worker._write_instance_configuration_request(
        filename, "/root/child", ["selected-instance"], request_id, str(result_path),
        "block-123", "revision-456", plugin.VARIANT_FIELD_NAME, "high",
    )

    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["saved"] is True
    assert payload["block_id"] == "block-123"
    assert payload["revision"] == "revision-456"
    assert payload["fields"] == [
        {"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "high"},
        {"field_name": plugin.PROFILE_FIELD_NAME, "label": "Profile", "value": ""},
    ]
    assert "updated Properties values could not be read back" in payload["warning"]
    write.assert_called_once_with(schematic, instance, updates)


def test_configuration_worker_reports_live_write_when_save_fails(monkeypatch, tmp_path):
    import json
    from contextlib import contextmanager

    request_id = "1234567890abcdef1234567890abcdef"
    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    result_path = tmp_path / f"kicad-blocks-instance-config-{request_id}.json"
    filename = tmp_path / "project.kicad_sch"
    filename.touch()
    instance = SimpleNamespace(id=SimpleNamespace(value="selected-instance"))
    block = SimpleNamespace(
        name="Buck",
        manifest={"block_id": "block-123", "revision": "revision-456"},
    )
    schematic = object()

    @contextmanager
    def scoped_client(_filename, _sheet_path, _selection):
        yield object(), schematic

    monkeypatch.setattr(worker, "_scoped_client", scoped_client)
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [tmp_path])
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    updates = {
        plugin.VARIANT_FIELD_NAME: "high",
        plugin.PROFILE_FIELD_NAME: "",
    }
    monkeypatch.setattr(plugin, "_configuration_updates_for_field", lambda *_args: updates)
    before = {
        "item_uuid": "selected-instance",
        "block_id": "block-123",
        "revision": "revision-456",
        "block_name": "Buck",
        "fields": [
            {"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "low"},
            {"field_name": plugin.PROFILE_FIELD_NAME, "label": "Profile", "value": "standard"},
        ],
    }
    after = {
        **before,
        "fields": [
            {"field_name": plugin.VARIANT_FIELD_NAME, "label": "Variant", "value": "high"},
            {"field_name": plugin.PROFILE_FIELD_NAME, "label": "Profile", "value": ""},
        ],
    }
    snapshots = iter((before, after))
    monkeypatch.setattr(plugin, "_instance_configuration_snapshot", lambda *_args: next(snapshots))
    write = Mock(side_effect=plugin._InstanceConfigurationSaveError("disk is read-only"))
    monkeypatch.setattr(plugin, "_write_instance_configuration", write)

    worker._write_instance_configuration_request(
        filename, "/root/child", ["selected-instance"], request_id, str(result_path),
        "block-123", "revision-456", plugin.VARIANT_FIELD_NAME, "high",
    )

    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["saved"] is False
    assert payload["fields"] == after["fields"]
    assert "active in KiCad" in payload["warning"]
    assert "Save the schematic in KiCad" in payload["warning"]
    write.assert_called_once_with(schematic, instance, updates)


def test_accepted_write_survives_selection_change_and_discards_stale_result(monkeypatch):
    import json

    items = [
        SimpleNamespace(uuid="new-symbol-a", item_class="SCH_SYMBOL"),
        SimpleNamespace(uuid="new-symbol-b", item_class="SCH_SYMBOL"),
    ]
    editor = Mock()
    editor.selection.return_value = items
    editor.path.return_value = "/tmp/project.kicad_sch"
    editor.document_uuid.return_value = "document-uuid"
    editor.sheet_path.return_value = "/root/child"
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    state = browser["on_selection_changed"].__globals__
    ui = Mock()
    state["_ui"] = ui
    expected = {
        "kind": "write",
        "request_id": "0123456789abcdef0123456789abcdef",
        "document_path": "/tmp/project.kicad_sch",
        "document_uuid": "document-uuid",
        "sheet_path": "/root/child",
        "item_uuid": "old-selected-symbol",
        "block_id": "block-123",
        "revision": "revision-456",
    }
    state["_properties_request"] = expected.copy()
    state["_properties_context"] = expected.copy()
    state["_properties_schema"] = {"field": {"field_name": plugin.VARIANT_FIELD_NAME}}
    state["_configuration_write_pending"] = True

    state["on_selection_changed"]()
    ui.cancel_workers.assert_not_called()
    ui.configuration_fields.assert_called_once_with([])
    assert state["_configuration_write_pending"] is True
    assert state["_properties_request"] == expected

    payload = {
        "request_id": expected["request_id"],
        "ok": True,
        "document_path": expected["document_path"],
        "sheet_path": expected["sheet_path"],
        "item_uuid": expected["item_uuid"],
        "block_id": expected["block_id"],
        "revision": expected["revision"],
        "fields": [],
    }
    state["_handle_worker_result"](json.dumps(payload))
    assert state["_configuration_write_pending"] is False
    assert state["_properties_request"] is None
    assert state["_properties_context"] is None
    ui.cancel_workers.assert_called_once()
    # The stale result must not restore rows belonging to the previous selection.
    assert ui.configuration_fields.call_args_list[-1].args == ([],)


def test_property_grid_reports_applied_but_unconfirmed_save(monkeypatch):
    import json

    item = SimpleNamespace(item_class="SCH_SYMBOL", uuid="selected-instance")
    editor = Mock()
    editor.selection.return_value = [item]
    editor.path.return_value = "/tmp/project.kicad_sch"
    editor.document_uuid.return_value = "document-uuid"
    editor.sheet_path.return_value = "/root/child"
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    state = browser["_handle_worker_result"].__globals__
    ui = Mock()
    state["_ui"] = ui
    expected = {
        "kind": "write",
        "request_id": "0123456789abcdef0123456789abcdef",
        "document_path": "/tmp/project.kicad_sch",
        "document_uuid": "document-uuid",
        "sheet_path": "/root/child",
        "item_uuid": "selected-instance",
        "block_id": "block-123",
        "revision": "revision-456",
    }
    state["_properties_request"] = expected.copy()
    state["_configuration_write_pending"] = True

    payload = {
        "request_id": expected["request_id"],
        "ok": True,
        "saved": False,
        "document_path": expected["document_path"],
        "sheet_path": expected["sheet_path"],
        "item_uuid": expected["item_uuid"],
        "block_name": "Buck",
        "block_id": expected["block_id"],
        "revision": expected["revision"],
        "fields": [],
        "warning": "The edit is active in KiCad. Save the schematic in KiCad.",
    }
    state["_handle_worker_result"](json.dumps(payload))

    rows = ui.configuration_fields.call_args.args[0]
    status = next(row for row in rows if row[0] == "kicad_blocks_cfg_status")
    assert status[1] == "Applied; save not confirmed"
    assert "Save the schematic in KiCad" in status[2]


def test_plugin_startup_removes_only_stale_configuration_result_files(monkeypatch, tmp_path):
    import os
    import time

    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    stale = tmp_path / "kicad-blocks-instance-config-old.json"
    fresh = tmp_path / "kicad-blocks-instance-config-new.json"
    unrelated = tmp_path / "other-plugin-result.json"
    for path in (stale, fresh, unrelated):
        path.write_text("{}")
    old_time = time.time() - 2 * 24 * 60 * 60
    os.utime(stale, (old_time, old_time))

    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=Mock(), EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    browser["initialize"](Mock())

    assert not stale.exists()
    assert fresh.exists()
    assert unrelated.exists()


def test_instance_configuration_writer_uses_one_commit_and_restores_on_failure(monkeypatch):
    fields = {
        plugin.VARIANT_FIELD_NAME: SimpleNamespace(text=SimpleNamespace(value="low")),
        plugin.parameter_field_name("frequency"): SimpleNamespace(text=SimpleNamespace(value="100")),
    }
    instance = SimpleNamespace(reference="U1", user_fields=[
        SimpleNamespace(name=name, text=field.text) for name, field in fields.items()
    ])
    commit = object()
    schematic = SimpleNamespace(
        begin_commit=Mock(return_value=commit),
        push_commit=Mock(),
        save=Mock(),
        drop_commit=Mock(),
    )
    update = Mock()
    monkeypatch.setattr(plugin, "_update_schematic_item_checked", update)

    updates = {
        plugin.VARIANT_FIELD_NAME: "high",
        plugin.parameter_field_name("frequency"): "250",
    }
    plugin._write_instance_configuration(schematic, instance, updates)

    assert [field.text.value for field in instance.user_fields] == ["high", "250"]
    schematic.begin_commit.assert_called_once_with()
    update.assert_called_once_with(schematic, instance)
    schematic.push_commit.assert_called_once_with(commit, "Configure KiCad block instance")
    schematic.save.assert_called_once_with()
    schematic.drop_commit.assert_not_called()

    failed_fields = {
        plugin.VARIANT_FIELD_NAME: SimpleNamespace(text=SimpleNamespace(value="low")),
        plugin.parameter_field_name("frequency"): SimpleNamespace(text=SimpleNamespace(value="100")),
    }
    failed_instance = SimpleNamespace(reference="U1", user_fields=[
        SimpleNamespace(name=name, text=field.text) for name, field in failed_fields.items()
    ])
    failed_commit = object()
    failed_schematic = SimpleNamespace(
        begin_commit=Mock(return_value=failed_commit),
        push_commit=Mock(),
        save=Mock(),
        drop_commit=Mock(),
    )
    monkeypatch.setattr(
        plugin,
        "_update_schematic_item_checked",
        Mock(side_effect=RuntimeError("KiCad rejected the item update")),
    )

    with pytest.raises(RuntimeError, match="rejected the item update"):
        plugin._write_instance_configuration(failed_schematic, failed_instance, updates)

    assert [field.text.value for field in failed_instance.user_fields] == ["low", "100"]
    failed_schematic.begin_commit.assert_called_once_with()
    failed_schematic.drop_commit.assert_called_once_with(failed_commit)
    failed_schematic.push_commit.assert_not_called()
    failed_schematic.save.assert_not_called()


def test_instance_configuration_writer_keeps_live_edit_when_save_fails(monkeypatch):
    fields = {
        plugin.VARIANT_FIELD_NAME: SimpleNamespace(text=SimpleNamespace(value="low")),
        plugin.parameter_field_name("frequency"): SimpleNamespace(text=SimpleNamespace(value="100")),
    }
    instance = SimpleNamespace(reference="U1", user_fields=[
        SimpleNamespace(name=name, text=field.text) for name, field in fields.items()
    ])
    commit = object()
    schematic = SimpleNamespace(
        begin_commit=Mock(return_value=commit),
        push_commit=Mock(),
        save=Mock(side_effect=OSError("disk is read-only")),
        drop_commit=Mock(),
    )
    monkeypatch.setattr(plugin, "_update_schematic_item_checked", Mock())

    with pytest.raises(plugin._InstanceConfigurationSaveError, match="could not confirm"):
        plugin._write_instance_configuration(
            schematic,
            instance,
            {
                plugin.VARIANT_FIELD_NAME: "high",
                plugin.parameter_field_name("frequency"): "250",
            },
        )

    assert [field.text.value for field in instance.user_fields] == ["high", "250"]
    schematic.begin_commit.assert_called_once_with()
    schematic.push_commit.assert_called_once_with(commit, "Configure KiCad block instance")
    schematic.save.assert_called_once_with()
    schematic.drop_commit.assert_not_called()


def test_instance_configuration_writer_rejects_missing_fields_before_commit():
    instance = SimpleNamespace(
        reference="U1",
        user_fields=[
            SimpleNamespace(
                name=plugin.VARIANT_FIELD_NAME,
                text=SimpleNamespace(value="low"),
            )
        ],
    )
    schematic = SimpleNamespace(begin_commit=Mock())

    with pytest.raises(RuntimeError, match="missing configuration field"):
        plugin._write_instance_configuration(
            schematic,
            instance,
            {
                plugin.VARIANT_FIELD_NAME: "high",
                plugin.parameter_field_name("frequency"): "250",
            },
        )

    schematic.begin_commit.assert_not_called()



def test_root_sheet_instance_path_is_normalized_for_properties_worker(monkeypatch):
    editor = Mock()
    editor.path.return_value = "/tmp/project.kicad_sch"
    editor.sheet_path.return_value = "/root"
    editor.document_uuid.return_value = "root-document-uuid"
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    native.launch_worker.return_value = 2468
    browser["initialize"](native)
    state = browser["_start_instance_configuration_read"].__globals__
    ui = Mock()
    state["_ui"] = ui

    browser["_start_instance_configuration_read"](
        editor, SimpleNamespace(uuid="root-sheet-symbol", sheet_path="")
    )

    (args,) = native.launch_worker.call_args.args
    assert args[:4] == [
        "read-instance-configuration",
        "/tmp/project.kicad_sch",
        "/root",
        "root-sheet-symbol",
    ]
    assert len(args) == 6 and args[4] and args[5].endswith(".json")
    assert state["_properties_request"]["sheet_path"] == "/root"
    ui.watch_worker.assert_called_once_with(2468, args[5], args[4])
    ui.configuration_fields.assert_not_called()


def test_missing_nested_sheet_identity_is_not_inferred_for_properties_worker(monkeypatch):
    editor = Mock()
    editor.path.return_value = "/tmp/project.kicad_sch"
    editor.sheet_path.return_value = "/root/child"
    editor.document_uuid.return_value = "document-uuid"
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(current_editor=editor, EditorKind=SimpleNamespace(schematic="sch", pcb="pcb")),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    browser["initialize"](native)
    state = browser["_start_instance_configuration_read"].__globals__
    ui = Mock()
    state["_ui"] = ui

    browser["_start_instance_configuration_read"](
        editor, SimpleNamespace(uuid="nested-symbol", sheet_path="")
    )

    native.launch_worker.assert_not_called()
    ui.watch_worker.assert_not_called()
    ui.configuration_fields.assert_called_once()
    assert "root-sheet" in ui.configuration_fields.call_args.args[0][0][2]
