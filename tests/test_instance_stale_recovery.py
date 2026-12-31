"""Stale-instance recovery contracts for the staged native Properties editor."""

from __future__ import annotations

import json
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "kicad-blocks"))

from kicad_blocks import instance as instance_service
from kicad_blocks.properties import Inspector

from native import ipc_worker


def _model(revision: str, *, block_id: str = "stable-block-id") -> dict:
    return {
        "identity": ["/library/Buck Converter", block_id, revision, {"KB_PARAM_OUTPUT_VOLTAGE": "3.3"}],
        "title": "U1 · Buck Converter",
        "local": False,
        "source": "/library/Buck Converter",
        "version": "2",
        "implementation": "3V3",
        "warning": "",
        "missing": [],
        "default": "3V3",
        "parameters": [
            {"name": "OUTPUT_VOLTAGE", "type": "number", "default": "3.3", "description": ""}
        ],
        "profiles": [],
        "variants": [],
        "layouts": [],
        "pins": [],
        "values": {"KB_PARAM_OUTPUT_VOLTAGE": "3.3"},
    }


def _editor_for(key):
    item = SimpleNamespace(
        item_class="SCH_SYMBOL",
        uuid=key[2],
        document_uuid=key[3],
        sheet_path=key[1],
    )
    editor = SimpleNamespace(
        selection=lambda: [item],
        path=lambda: key[0],
        sheet_path=lambda: key[1],
        document_uuid=lambda: key[3],
    )
    return editor


def test_execute_returns_authoritative_snapshot_when_library_revision_changes(monkeypatch, tmp_path):
    record = object()
    live = _model("revision-new")
    monkeypatch.setattr(instance_service.plugin, "configured_library_roots", list)
    monkeypatch.setattr(instance_service.plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(
        instance_service.plugin,
        "_block_record_for_instance",
        lambda *_args: record,
    )
    monkeypatch.setattr(instance_service, "snapshot", lambda *_args: live)

    request = {
        "action": "apply",
        "identity": _model("revision-old")["identity"],
        "values": live["values"],
    }
    with pytest.raises(instance_service.StaleInstanceError, match="The symbol or source changed") as caught:
        instance_service.execute(None, object(), SimpleNamespace(reference="U1", user_fields=[]), request)

    assert caught.value.reason == "Library changed"
    assert caught.value.snapshot is live


def test_execute_distinguishes_instance_changes_without_library_revision_change(monkeypatch, tmp_path):
    record = object()
    live = _model("revision-same")
    expected_identity = _model("revision-same")["identity"]
    expected_identity[3]["KB_PARAM_OUTPUT_VOLTAGE"] = "1.8"
    monkeypatch.setattr(instance_service.plugin, "configured_library_roots", list)
    monkeypatch.setattr(instance_service.plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(instance_service.plugin, "_block_record_for_instance", lambda *_args: record)
    monkeypatch.setattr(instance_service, "snapshot", lambda *_args: live)

    request = {
        "action": "apply",
        "identity": expected_identity,
        "values": live["values"],
    }
    with pytest.raises(
        instance_service.StaleInstanceError, match="The symbol or source changed"
    ) as caught:
        instance_service.execute(None, object(), SimpleNamespace(reference="U1", user_fields=[]), request)

    assert caught.value.reason == "Instance changed"
    assert caught.value.snapshot is live


def test_execute_fails_closed_when_live_library_cannot_be_resolved(monkeypatch, tmp_path):
    monkeypatch.setattr(instance_service.plugin, "configured_library_roots", list)
    monkeypatch.setattr(instance_service.plugin, "project_directory", lambda _schematic: tmp_path)

    def missing_record(*_args):
        raise FileNotFoundError("source manifest disappeared")

    monkeypatch.setattr(instance_service.plugin, "_block_record_for_instance", missing_record)
    request = {"action": "apply", "identity": _model("revision-old")["identity"], "values": {}}
    with pytest.raises(instance_service.StaleInstanceError, match="The symbol or source changed") as caught:
        instance_service.execute(None, object(), SimpleNamespace(reference="U1", user_fields=[]), request)

    assert caught.value.reason == "Library changed or unavailable"
    assert caught.value.snapshot is None


def test_ipc_worker_serializes_live_stale_snapshot(monkeypatch, tmp_path):
    directory = tmp_path / "kicad-blocks-request"
    directory.mkdir()
    (directory / "request.json").write_text(
        json.dumps({"action": "apply", "identity": _model("old")["identity"], "values": {}}),
        encoding="utf-8",
    )
    live = _model("new")
    item = SimpleNamespace(definition=object())
    monkeypatch.setattr(
        ipc_worker,
        "_scoped_client",
        lambda *_args: nullcontext((None, None, [item])),
    )

    def stale(*_args):
        raise instance_service.StaleInstanceError(
            "The symbol or source changed. Refresh before continuing.",
            snapshot=live,
            reason="Library changed",
        )

    monkeypatch.setattr(instance_service, "execute", stale)
    ipc_worker._properties_request(directory, Path("/project.kicad_sch"), "/root", "symbol-uuid")

    result = json.loads((directory / "reply.json").read_text(encoding="utf-8"))
    assert result == {
        "stale": True,
        "message": "The symbol or source changed. Refresh before continuing.",
        "reason": "Library changed",
        "snapshot": live,
    }


def test_inspector_replaces_stale_draft_with_current_schema(monkeypatch, tmp_path):
    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    old = _model("revision-old")
    live = _model("revision-new")
    ui = Mock()
    inspector = Inspector(ui, Mock())
    inspector.current = key
    inspector.model = old
    inspector.drafts[key] = (old["identity"], {"KB_PARAM_OUTPUT_VOLTAGE": "9.9"})

    directory = tempfile.TemporaryDirectory(dir=tmp_path)
    Path(directory.name, "reply.json").write_text(
        json.dumps({
            "stale": True,
            "message": "The symbol or source changed. Refresh before continuing.",
            "reason": "Library changed",
            "snapshot": live,
        }),
        encoding="utf-8",
    )
    inspector.pending = (directory, key, time.monotonic())

    inspector.tick(_editor_for(key))

    assert inspector.pending is None
    assert key not in inspector.drafts
    assert inspector.model["identity"] == live["identity"]
    assert ui.render.call_args.args[0] == "U1 · Buck Converter · Shared"
    ui.state.assert_called_with("Library changed", False, False)
    ui.visible.assert_called_with(True, False)


def test_inspector_clears_old_schema_when_library_is_unavailable(tmp_path):
    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    old = _model("revision-old")
    ui = Mock()
    launch = Mock()
    inspector = Inspector(ui, launch)
    inspector.current = key
    inspector.model = old
    inspector.drafts[key] = (old["identity"], {"KB_PARAM_OUTPUT_VOLTAGE": "9.9"})

    directory = tempfile.TemporaryDirectory(dir=tmp_path)
    Path(directory.name, "reply.json").write_text(
        json.dumps({
            "stale": True,
            "message": "The symbol or source changed. Refresh before continuing.",
            "reason": "Library changed or unavailable",
        }),
        encoding="utf-8",
    )
    inspector.pending = (directory, key, time.monotonic())

    inspector.tick(_editor_for(key))

    assert inspector.pending is None
    assert key not in inspector.drafts
    assert inspector.model == {"unavailable": True}
    ui.render.assert_called_with("Block unavailable", [], {}, ["Library changed or unavailable"], [], [], False)
    ui.state.assert_called_with("Library changed or unavailable", False, False)

    inspector.command("apply", "")
    launch.assert_not_called()
    ui.values.assert_not_called()

    inspector.command("reread", "")
    assert inspector.model is None
    ui.visible.assert_called_with(False, False)
    ui.schedule.assert_called_with(100)


def test_unavailable_source_stays_in_properties_on_selection(monkeypatch):
    from kicad_blocks import properties

    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    ui, launch = Mock(), Mock()
    inspector = Inspector(ui, launch)
    inspector.select(key)
    editor = _editor_for(key)
    editor.symbol = Mock(return_value=SimpleNamespace(
        root_file=key[0], library="KBlocks", name="Buck", reference="U1", fields=[]
    ))
    monkeypatch.setattr(properties, "read_symbol", Mock(side_effect=FileNotFoundError("Library moved")))
    inspector.tick(editor)
    ui.error.assert_not_called()
    ui.render.assert_called_once_with("Block unavailable", [], {}, ["Library moved"], [], [], False)
    inspector.command("apply", "")
    launch.assert_not_called()
    monkeypatch.setattr(properties, "read_symbol", Mock(return_value=_model("restored")))
    inspector.command("reread", "")
    inspector.tick(editor)
    assert inspector.model["identity"][2] == "restored"


def test_synchronization_review_binds_both_file_sets(tmp_path):
    from kicad_blocks.model import parse_pins
    from kicad_blocks.repository import (
        create_block,
        make_local_copy,
        publish_local_copy,
    )

    shared = create_block(tmp_path / "Library", "Buck", parse_pins("VIN:input, VOUT:output"))
    local = make_local_copy(shared, tmp_path / "Project")
    original = shared.implementation.read_bytes()
    local.implementation.write_bytes(original + b"\n")
    plan = publish_local_copy(local, review_only=True)
    assert plan["published"] == ["implementation.kicad_sch"]
    assert shared.implementation.read_bytes() == original
    local.implementation.write_bytes(original + b"\n\n")
    with pytest.raises(RuntimeError, match="changed after review"):
        publish_local_copy(local, expected_review=plan["digest"])
    assert shared.implementation.read_bytes() == original
    updated = publish_local_copy(local, review_only=True)
    publish_local_copy(local, expected_review=updated["digest"])
    assert shared.implementation.read_bytes() == local.implementation.read_bytes()


@pytest.mark.parametrize("confirm", [False, True])
def test_synchronization_confirmation_dispatches_only_reviewed_changes(tmp_path, confirm):
    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    ui, launch = Mock(), Mock()
    inspector = Inspector(ui, launch)
    inspector.current = key
    inspector.model = _model("original")
    inspector.model["local"] = True
    inspector.command("synchronize-local-copy", "")
    directory = Path(launch.call_args.args[0][-1])
    assert json.loads((directory / "request.json").read_text())["action"] == "review-sync"
    rows = [["Publish to library", "implementation.kicad_sch"]]
    (directory / "reply.json").write_text(json.dumps({"sync_review": "current", "changes": rows}))
    ui.review.return_value = confirm
    inspector.tick(_editor_for(key))
    assert ui.review.call_args.args[3] == rows
    assert launch.call_count == (2 if confirm else 1)
    if confirm:
        followup = Path(launch.call_args.args[0][-1])
        request = json.loads((followup / "request.json").read_text())
        assert request["action"] == "synchronize-local-copy" and request["review"] == "current"
    inspector.close()


def test_same_selection_external_edit_conflicts_with_draft_without_rereading_unchanged_files(monkeypatch):
    from kicad_blocks import properties

    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    ui, launch = Mock(), Mock()
    editor = _editor_for(key)
    field = "KB_PARAM_OUTPUT_VOLTAGE"
    symbol = SimpleNamespace(root_file=key[0], library="KBlocks", name="Buck",
                             reference="U1", fields=[(field, "3.3")])
    editor.symbol = lambda _item: symbol
    old, changed = _model("original"), _model("original")
    changed["identity"][3][field] = changed["values"][field] = "2.5"
    read = Mock(side_effect=[old, changed, None])
    monkeypatch.setattr(properties, "read_symbol", read)
    inspector = Inspector(ui, launch)
    inspector.select(key)
    inspector.tick(editor)
    ui.values.return_value = {field: "1.8"}
    inspector.command("draft", field)
    inspector.tick(editor)
    read.assert_called_once()
    ui.restore_summary.assert_called_once_with(["U1 · Shared", "Version 2 · original", "3V3"])
    ui.render.assert_called_once()
    assert inspector.drafts[key][1][field] == "1.8"

    symbol.fields[0] = field, "2.5"
    inspector.tick(editor)
    assert inspector.model == changed
    assert ui.render.call_args.args[-1] is False
    ui.state.assert_called_with("Source changed. Revert the old draft before editing.", True, False)
    inspector.command("apply", "")
    launch.assert_not_called()
    inspector.command("revert", "")
    assert ui.render.call_args.args[2][field] == "2.5"
    assert key not in inspector.drafts

    # An external symbol replacement can leave the same UUID selected.
    symbol.library = "Device"
    inspector.tick(editor)
    assert inspector.model is None
    ui.visible.assert_called_with(False, False)


def test_inspector_defaults_stage_parameters_and_keep_schematic_and_board():
    ui, launch = Mock(), Mock()
    inspector = Inspector(ui, launch)
    inspector.current = ("project", "/root", "uuid", "doc")
    model = _model("original")
    model["values"].update(KB_PARAM_OUTPUT_VOLTAGE="5", KB_PROFILE="fast", KB_VARIANT="A", KB_LAYOUT="compact")
    inspector._render(model)
    ui.values.return_value = dict(model["values"])
    inspector.command("defaults", "")
    values = inspector.drafts[inspector.current][1]
    assert values == dict(model["values"], KB_PARAM_OUTPUT_VOLTAGE="3.3", KB_PROFILE="")
    ui.state.assert_called_with("", True, False)
    inspector.command("revert", "")
    assert inspector.current not in inspector.drafts
    assert ui.render.call_args.args[2] == model["values"]
    launch.assert_not_called()

@pytest.mark.parametrize("confirm", [False, True])
def test_review_shows_both_pin_definitions_and_only_updates_after_acceptance(confirm):
    key = ("/project/design.kicad_sch", "/root", "symbol-uuid", "document-uuid")
    ui, launch = Mock(), Mock()
    inspector = Inspector(ui, launch)
    inspector.current = key
    inspector.model = _model("original")
    inspector.command("review", "")
    directory = Path(launch.call_args.args[0][-1])
    rows = [["1", "GND · input", "RETURN · passive"]]
    (directory / "reply.json").write_text(json.dumps({"review": "checked", "pins": rows}))
    ui.review.return_value = confirm
    inspector.tick(_editor_for(key))
    assert ui.review.call_args.args[2:] == (["Pin", "Placed symbol", "Project library"], rows, "Update")
    assert launch.call_count == (2 if confirm else 1)
    if confirm:
        followup = Path(launch.call_args.args[0][-1])
        request = json.loads((followup / "request.json").read_text())
        assert request["action"] == "update" and request["review"] == "checked"
    inspector.close()


@pytest.mark.parametrize("second_id", ["x2", "x1"])
def test_isolated_update_rejects_shared_definition_and_repeated_sheet(second_id):
    definition = SimpleNamespace(id=SimpleNamespace(library="KBlocks", name="Stage"))
    item = SimpleNamespace(definition=definition, reference="X1", id="x1")
    other = SimpleNamespace(definition=definition, reference="X2", id=second_id)
    schematic = Mock()
    schematic.iter_sheets.return_value = ["/root/a", "/root/b"]
    schematic.for_sheet.side_effect = [
        SimpleNamespace(get_symbols=lambda: [item]), SimpleNamespace(get_symbols=lambda: [other])
    ]
    client = Mock()
    with pytest.raises(ValueError, match=r"Cannot isolate.*X1, X2"):
        instance_service._review_update(client, schematic, item)
    client.get_library_symbol.assert_not_called()
    schematic.begin_commit.assert_not_called()
