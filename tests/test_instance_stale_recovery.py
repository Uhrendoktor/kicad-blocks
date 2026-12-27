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
    ui.render.assert_called_with("Block unavailable", [], {}, ["Library changed or unavailable"], [], False)
    ui.state.assert_called_with("Library changed or unavailable", False, False)

    inspector.command("apply", "")
    launch.assert_not_called()
    ui.values.assert_not_called()

    inspector.command("reread", "")
    assert inspector.model is None
    ui.visible.assert_called_with(False, False)
    ui.schedule.assert_called_with(100)
