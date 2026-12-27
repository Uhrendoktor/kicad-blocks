"""One-shot IPC worker packaged by KUA as the archive's __main__.py.

This process has its own interpreter and no KUA host. Verify the live editor
and library before acting because either can change while Python starts.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from kicad_blocks import plugin


@contextmanager
def _scoped_client(path, sheet_path, selected):
    """Yield an IPC client only after revalidating the requested live schematic.

    The document path, hierarchy instance path and sorted selected UUIDs are
    compared with the values copied by the native editor callback. The context
    keeps the client open for the duration of one action and closes it on every
    success or exception path.
    """
    from kipy import KiCad
    from kipy.kicad import DocumentType

    expected = tuple(part.casefold() for part in sheet_path.split("/") if part)
    if not expected:
        raise ValueError("No schematic sheet identity was supplied.")

    class EditorClient(KiCad):
        def get_schematic(self):
            # KiCad.get_schematic() clears the active sheet path for whole-project
            # queries. Verify it first, including repeated instances of one screen.
            docs = self.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC)
            if len(docs) != 1:
                raise RuntimeError("The schematic editor is missing or ambiguous.")
            active = plugin._sheet_path_ids(docs[0].sheet_path)
            if active and active != expected:
                raise RuntimeError("The active sheet changed before the action started.")
            schematic = super().get_schematic()
            hierarchy = schematic.get_hierarchy()
            matches = [
                sheet for sheet in plugin._walk_sheet_instances(hierarchy.root)
                if plugin._sheet_path_ids(sheet.path) == expected
            ]
            if len(matches) != 1 or (not active and len(expected) > 1):
                raise RuntimeError("KiCad could not confirm the requested sheet instance.")
            schematic = schematic.for_sheet(matches[0])
            actual, _ = plugin._active_sheet_source(schematic, plugin.project_directory(schematic))
            if actual != path.resolve():
                raise RuntimeError("The active schematic file changed.")
            return schematic

    with EditorClient(timeout_ms=30000) as client:
        schematic = client.get_schematic()
        items = plugin._safe_schematic_selection(schematic)
        actual = sorted(
            str(getattr(getattr(item, "id", None), "value", "")).casefold()
            for item in items
        )
        if actual != selected:
            document = getattr(schematic, "document", None)
            actual_sheet_path = plugin._sheet_path_ids(
                getattr(document, "sheet_path", None)
            )
            raise RuntimeError(
                "The selection changed before the Blocks action started "
                f"(expected {len(selected)} UUID(s): {selected!r}; "
                f"observed {len(actual)} UUID(s): {actual!r}; "
                f"active sheet path: {actual_sheet_path!r}; expected path: {expected!r})."
            )
        yield client, schematic


def _asset(record, filename, suffix):
    """Resolve a block asset while rejecting traversal, wrong types and missing files."""
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def _configuration_result_path(request_id: str, output_path: str) -> Path:
    """Accept only this request's uniquely named JSON file in the system temp directory."""
    if not re.fullmatch(r"[0-9a-f]{32}", request_id):
        raise ValueError("Invalid instance-configuration request identifier.")
    target = Path(output_path).expanduser()
    if not target.is_absolute():
        raise ValueError("Instance-configuration result path must be absolute.")
    temporary = Path(tempfile.gettempdir()).resolve()
    resolved_parent = target.parent.resolve()
    if resolved_parent != temporary or target.name != f"kicad-blocks-instance-config-{request_id}.json":
        raise ValueError("Instance-configuration result path is outside the expected temporary location.")
    return temporary / target.name


def _write_configuration_result(target: Path, payload: dict) -> None:
    """Atomically publish a bounded JSON result for the native editor watcher."""
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > 64 * 1024:
        raise ValueError("Instance-configuration result exceeds the 64 KiB limit.")
    temporary = target.with_name(target.name + ".tmp")
    temporary.unlink(missing_ok=True)
    target.unlink(missing_ok=True)
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)


def _read_instance_configuration(
    filename: Path, sheet_path: str, selected: list[str], request_id: str, output_path: str
) -> None:
    """Read declared Blocks custom fields in the worker and return copied values."""
    target = _configuration_result_path(request_id, output_path)
    payload = {
        "request_id": request_id,
        "ok": False,
        "document_path": str(filename.resolve()),
        "sheet_path": sheet_path,
        "item_uuid": selected[0] if len(selected) == 1 else "",
    }
    try:
        if len(selected) != 1:
            raise ValueError("Select exactly one block instance to view its configuration.")
        with _scoped_client(filename, sheet_path, selected) as (_client, schematic):
            project_dir = plugin.project_directory(schematic)
            snapshot = plugin._instance_configuration_snapshot(
                schematic, project_dir, plugin.configured_library_roots(), selected[0]
            )
        payload.update(snapshot)
        payload["ok"] = True
    except Exception as error:  # noqa: BLE001 - return a bounded error to the editor UI.
        payload["error"] = str(error)[:4096]
    _write_configuration_result(target, payload)


def _configuration_snapshot_with_updates(snapshot: dict | None, updates: dict[str, str]) -> dict:
    """Reconstruct copied field values after a committed write when read-back fails.

    The caller invokes this only after the transactional writer returns. It
    preserves the pre-write manifest metadata and overlays the accepted
    normalized field update map; it never claims that an uncommitted edit was
    saved.
    """
    result = dict(snapshot) if isinstance(snapshot, dict) else {}
    source_fields = result.get("fields")
    fields = []
    observed = set()
    if isinstance(source_fields, list):
        for raw_field in source_fields:
            if not isinstance(raw_field, dict):
                continue
            field = dict(raw_field)
            name = field.get("field_name")
            if isinstance(name, str) and name in updates:
                field["value"] = str(updates[name])
                observed.add(name)
            fields.append(field)
    result["fields"] = fields
    missing = sorted(set(updates) - observed)
    if missing:
        result["warning"] = (
            "The committed update contains fields absent from the previous snapshot: "
            + ", ".join(missing[:8])
        )
    return result


def _write_instance_configuration_request(
    filename: Path,
    sheet_path: str,
    selected: list[str],
    request_id: str,
    output_path: str,
    expected_block_id: str,
    expected_revision: str,
    field_name: str,
    proposed_value: str,
) -> None:
    """Apply one validated field edit as an undoable KiCad IPC transaction."""
    target = _configuration_result_path(request_id, output_path)
    payload = {
        "request_id": request_id,
        "ok": False,
        "document_path": str(filename.resolve()),
        "sheet_path": sheet_path,
        "item_uuid": selected[0] if len(selected) == 1 else "",
    }
    snapshot = None
    updates: dict[str, str] = {}
    block_name = ""
    actual_block_id = ""
    actual_revision = ""
    write_committed = False
    save_error = None
    try:
        if len(selected) != 1:
            raise ValueError("Select exactly one block instance to edit its configuration.")
        with _scoped_client(filename, sheet_path, selected) as (_client, schematic):
            project_dir = plugin.project_directory(schematic)
            library_roots = plugin.configured_library_roots()
            instance = plugin._selected_symbol(schematic)
            block = plugin._block_record_for_instance(library_roots, project_dir, instance)
            manifest = block.manifest
            actual_block_id = str(manifest.get("block_id") or "")
            actual_revision = str(manifest.get("revision") or "")
            payload.update({"block_id": actual_block_id, "revision": actual_revision})
            if actual_block_id != expected_block_id or actual_revision != expected_revision:
                snapshot = plugin._instance_configuration_snapshot(
                    schematic, project_dir, library_roots, selected[0]
                )
                payload.update(snapshot)
                # The manifest identity is authoritative for optimistic concurrency.
                payload["block_id"] = actual_block_id
                payload["revision"] = actual_revision
                raise RuntimeError(
                    "The selected block library revision changed. The configuration was not saved."
                )
            block_name = str(getattr(block, "name", "") or "")
            snapshot = plugin._instance_configuration_snapshot(
                schematic, project_dir, library_roots, selected[0]
            )
            updates = plugin._configuration_updates_for_field(
                schematic, instance, block, field_name, proposed_value
            )
            try:
                plugin._write_instance_configuration(schematic, instance, updates)
            except plugin._InstanceConfigurationSaveError as error:
                # push_commit() succeeded; only persistence to disk is uncertain.
                write_committed = True
                save_error = error
            else:
                write_committed = True

            warnings = []
            if save_error is None:
                saved = True
            else:
                saved = False
                warnings.append(
                    "The configuration is active in KiCad and remains undoable, but its "
                    "save to disk could not be confirmed. Save the schematic in KiCad. "
                    f"{str(save_error)[:1800]}"
                )
            try:
                snapshot = plugin._instance_configuration_snapshot(
                    schematic, project_dir, library_roots, selected[0]
                )
            except Exception as refresh_error:  # noqa: BLE001 - preserve an applied edit on read-back failure.
                snapshot = _configuration_snapshot_with_updates(snapshot, updates)
                warnings.append(
                    "The updated Properties values could not be read back: "
                    f"{str(refresh_error)[:1800]}"
                )
        payload.update(snapshot)
        payload["ok"] = True
        payload["saved"] = saved
        snapshot_warning = payload.get("warning")
        if isinstance(snapshot_warning, str) and snapshot_warning:
            warnings.insert(0, snapshot_warning[:1800])
        if warnings:
            payload["warning"] = " ".join(warnings)[:4096]
    except Exception as error:  # noqa: BLE001 - distinguish transaction failure from post-commit worker failure.
        if write_committed:
            snapshot = _configuration_snapshot_with_updates(snapshot, updates)
            if not snapshot.get("block_name"):
                snapshot["block_name"] = block_name
            snapshot.setdefault("block_id", expected_block_id)
            snapshot.setdefault("revision", expected_revision)
            payload.update(snapshot)
            payload["ok"] = True
            payload["saved"] = save_error is None
            warning_parts = []
            snapshot_warning = payload.get("warning")
            if isinstance(snapshot_warning, str) and snapshot_warning:
                warning_parts.append(snapshot_warning[:1800])
            if save_error is not None:
                warning_parts.append(
                    "The configuration is active in KiCad and remains undoable, but its "
                    "save to disk could not be confirmed. Save the schematic in KiCad. "
                    f"{str(save_error)[:1800]}"
                )
            warning_parts.append(
                "The worker could not complete its refreshed read-back: "
                f"{str(error)[:1800]}"
            )
            payload["warning"] = " ".join(warning_parts)[:4096]
        else:
            payload["error"] = str(error)[:4096]
            if snapshot is not None:
                payload.update(snapshot)
            if actual_block_id:
                # A best-effort snapshot must not overwrite the live manifest version.
                payload["block_id"] = actual_block_id
                payload["revision"] = actual_revision
    _write_configuration_result(target, payload)


def run(action, filename, sheet_path="", selection="", *choice):
    """Dispatch one worker command after checking its copied editor identity.

    Imported PCB layout placement uses the PCB workflow directly. Schematic
    commands verify the current sheet and selection before either invoking an
    ordinary plugin action or resolving a revision-bound library operation.
    """
    path = Path(filename)
    selected = sorted(filter(None, selection.casefold().split(",")))
    if action == "read-instance-configuration":
        if len(choice) != 2:
            raise ValueError("Configuration snapshot requires a request ID and result path.")
        request_id, output_path = choice
        _read_instance_configuration(path, sheet_path, selected, request_id, output_path)
        return
    if action == "write-instance-configuration":
        if len(choice) != 6:
            raise ValueError("Configuration write requires a request ID, result path, block revision and field value.")
        request_id, output_path, block_id, revision, field_name, proposed_value = choice
        _write_instance_configuration_request(
            path, sheet_path, selected, request_id, output_path,
            block_id, revision, field_name, proposed_value,
        )
        return
    if action == "place-imported-layout":
        from kicad_blocks.pcb_action import main
        main(expected_board=path)
        return

    with _scoped_client(path, sheet_path, selected) as (client, schematic):
        if choice:
            _catalog_action(client, schematic, action, *choice)
        else:
            plugin.run_action(action, client=client)


def _catalog_action(client, schematic, action, folder, block_id, revision, option):
    """Apply one browser action only to the same library revision the user chose.

    The worker resolves the folder again and compares the stable block ID and
    revision before opening assets, placing a facade or publishing changes.
    """
    roots = plugin.configured_library_roots()
    record = next((r for r in plugin._list_library_records(roots) if str(r.path) == folder), None)
    if record is None or (record.manifest["block_id"], record.manifest["revision"]) != (block_id, revision):
        raise RuntimeError("The block changed in the library. Refresh the browser and try again.")
    project = plugin.project_directory(schematic)
    if action == "manage-block":
        plugin.run_action("manage-library", client=client, initial_record=record)
    elif action == "place":
        if plugin.place_library_record(record, client, project, roots) is None:
            raise RuntimeError(plugin._LAST_LIBRARY_RELOAD_WARNING or "Eeschema could not reload the library.")
    elif action == "implementation":
        name = plugin.resolve_variant_implementation(record.manifest, option)
        asset = _asset(record, name, ".kicad_sch")
        plugin._register_implementation_catalog(record, roots)
        plugin._launch_block_asset(client, asset, "implementation schematic")
    elif action == "layout":
        if option not in {layout["file"] for layout in plugin._layout_choices(record)}:
            raise RuntimeError("The chosen PCB layout changed. Refresh the browser and try again.")
        plugin._launch_block_asset(client, _asset(record, option, ".kicad_pcb"), "PCB layout")
    elif action == "publish":
        result = plugin._publish_record(roots, record, client, project, schematic)
        if result["sync_error"]:
            raise RuntimeError(result["sync_error"])
    else:
        raise ValueError(f"Unknown catalog action {action!r}")


if __name__ == "__main__":
    try:
        run(*sys.argv[1:])
    except Exception as error:  # noqa: BLE001 - catch at the UI boundary.
        from kicad_blocks.pcb_action import _show_error
        _show_error(error, title="KiCad Blocks")
        sys.exit(1)
