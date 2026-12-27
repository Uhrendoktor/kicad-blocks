"""Regression tests for stale library revisions in native Properties edits."""

from __future__ import annotations

import json
import runpy
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "kicad-blocks"))

from kicad_blocks import plugin

from native import ipc_worker as worker


def _variant_snapshot(revision="revision-1", value="low"):
    return {
        "item_uuid": "selected-instance",
        "block_id": "block-1",
        "revision": revision,
        "block_name": "Buck",
        "fields": [{
            "field_name": plugin.VARIANT_FIELD_NAME,
            "label": "Implementation variant",
            "value": value,
            "kind": "variant",
            "choices": ["low", "high"],
            "editable": True,
        }],
    }


def _configure_worker(monkeypatch, tmp_path, *, live_revision, snapshot, write):
    filename = tmp_path / "project.kicad_sch"
    filename.touch()
    schematic = object()
    instance = SimpleNamespace()
    block = SimpleNamespace(manifest={"block_id": "block-1", "revision": live_revision})

    @contextmanager
    def scoped_client(_filename, _sheet_path, _selected):
        yield object(), schematic

    monkeypatch.setattr(worker, "_scoped_client", scoped_client)
    monkeypatch.setattr(plugin, "project_directory", lambda _schematic: tmp_path)
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [tmp_path])
    monkeypatch.setattr(plugin, "_selected_symbol", lambda _schematic: instance)
    monkeypatch.setattr(plugin, "_block_record_for_instance", lambda *_args: block)
    monkeypatch.setattr(plugin, "_instance_configuration_snapshot", snapshot)
    monkeypatch.setattr(
        plugin,
        "_configuration_updates_for_field",
        lambda *_args: {plugin.VARIANT_FIELD_NAME: "high"},
    )
    monkeypatch.setattr(plugin, "_write_instance_configuration", write)
    monkeypatch.setattr(worker.tempfile, "gettempdir", lambda: str(tmp_path))
    return filename


def test_stale_worker_returns_live_revision_with_restored_snapshot(monkeypatch, tmp_path):
    # The best-effort snapshot deliberately contains old metadata; the live
    # manifest remains authoritative for optimistic concurrency.
    snapshot = Mock(return_value=_variant_snapshot(revision="revision-1", value="low"))
    write = Mock()
    filename = _configure_worker(
        monkeypatch,
        tmp_path,
        live_revision="revision-2",
        snapshot=snapshot,
        write=write,
    )
    request_id = "fedcba9876543210fedcba9876543210"
    result_path = tmp_path / f"kicad-blocks-instance-config-{request_id}.json"

    worker._write_instance_configuration_request(
        filename,
        "/root/child",
        ["selected-instance"],
        request_id,
        str(result_path),
        "block-1",
        "revision-1",
        plugin.VARIANT_FIELD_NAME,
        "high",
    )

    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert "revision changed" in payload["error"]
    assert payload["block_id"] == "block-1"
    assert payload["revision"] == "revision-2"
    assert payload["fields"] == _variant_snapshot()["fields"]
    write.assert_not_called()


def test_editor_rebinds_schema_from_stale_write_snapshot(monkeypatch, tmp_path):
    editor_path = tmp_path / "project.kicad_sch"
    editor_path.touch()
    item = SimpleNamespace(
        item_class="SCH_SYMBOL",
        uuid="selected-instance",
        sheet_path="/root/child",
    )
    editor = Mock()
    editor.path.return_value = str(editor_path.resolve())
    editor.document_uuid.return_value = "document-uuid"
    editor.sheet_path.return_value = "/root/child"
    editor.selection.return_value = [item]
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(
            current_editor=editor,
            EditorKind=SimpleNamespace(schematic="sch", pcb="pcb"),
        ),
    )
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    state = browser["_handle_worker_result"].__globals__
    ui = Mock()
    state["_ui"] = ui
    state["_properties_request"] = {
        "kind": "write",
        "request_id": "0123456789abcdef0123456789abcdef",
        "document_path": str(editor_path.resolve()),
        "document_uuid": "document-uuid",
        "sheet_path": "/root/child",
        "item_uuid": "selected-instance",
        "block_id": "block-1",
        "revision": "revision-1",
    }
    state["_properties_context"] = state["_properties_request"].copy()
    state["_configuration_write_pending"] = True
    payload = {
        "request_id": "0123456789abcdef0123456789abcdef",
        "document_path": str(editor_path.resolve()),
        "sheet_path": "/root/child",
        "item_uuid": "selected-instance",
        "ok": False,
        "error": "The selected block library revision changed.",
        **_variant_snapshot(revision="revision-2", value="high"),
    }

    state["_handle_worker_result"](json.dumps(payload))

    assert state["_configuration_write_pending"] is False
    assert state["_properties_context"]["block_id"] == "block-1"
    assert state["_properties_context"]["revision"] == "revision-2"
    assert state["_properties_schema"]
    assert any(row[1] == "Library changed" for row in state["_properties_last_rows"])
    ui.configuration_fields.assert_called_once()
