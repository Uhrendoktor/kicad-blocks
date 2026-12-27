"""One-shot official-IPC worker packaged by KUA as the archive's __main__.py.

This process has its own interpreter and KiCad IPC client; it has no KUA host,
wxWidgets window or reference to the editor's embedded-Python objects. The
native UI launches it asynchronously so Eeschema/PCB Editor can continue
servicing IPC requests. Every schematic mutating/catalog operation revalidates the open document,
full sheet-instance identity, selection and (when applicable) block ID/revision
before it acts. Imported PCB layout placement uses its dedicated board-editor
path. The KiCad client is context-managed and closed on every exit path.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

from kicad_blocks import plugin


@contextmanager
def _scoped_client(path, sheet_path, selected):
    """Yield a KiCad client only after revalidating the editor request.

    Args:
        path: Absolute schematic file captured by the native UI.
        sheet_path: Full KIID_PATH string captured from the active editor.
        selected: Sorted case-folded item UUIDs captured from the selection.

    The IPC server must expose exactly one open schematic. This helper checks
    the active instance when available, resolves the full hierarchy path (also
    for repeated instances of one screen), verifies the backing file and
    compares the live selection before yielding. The client context is closed
    when the action completes or raises.
    """
    from kipy import KiCad
    from kipy.kicad import DocumentType

    expected = tuple(part.casefold() for part in sheet_path.split("/") if part)
    if not expected:
        raise ValueError("No schematic sheet identity was supplied.")

    class EditorClient(KiCad):
        def get_schematic(self):
            """Return the requested active sheet instance, never an ambiguous project snapshot.

            KiCad.get_schematic() clears the active sheet path for whole-project
            queries. Verify the current instance first, including repeated
            instances of one screen, then bind the result to the matching
            hierarchy occurrence and confirm its source file.
            """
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
        if sorted(item.id.value.casefold() for item in items) != selected:
            raise RuntimeError("The selection changed before the Blocks action started.")
        yield client, schematic


def _asset(record, filename, suffix):
    """Resolve a block asset and reject paths escaping its library folder.

    The expected suffix and on-disk file are checked before the path is passed
    to KiCad. This is a containment check, not a content-format validator.
    """
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def run(action, filename, sheet_path="", selection="", *choice):
    """Execute one serialized native-UI request in this worker process.

    Imported PCB layout placement has its own board-editor flow. Schematic
    actions first enter _scoped_client(); catalog operations then perform the
    additional block identity/revision check in _catalog_action().
    """
    path = Path(filename)
    if action == "place-imported-layout":
        from kicad_blocks.pcb_action import main
        main(expected_board=path)
        return

    selected = sorted(filter(None, selection.casefold().split(",")))
    with _scoped_client(path, sheet_path, selected) as (client, schematic):
        if choice:
            _catalog_action(client, schematic, action, *choice)
        else:
            plugin.run_action(action, client=client)


def _catalog_action(client, schematic, action, folder, block_id, revision, option):
    """Resolve a browser selection against the current catalog before acting.

    The folder, stable block ID and manifest revision form a stale-selection
    guard. A renamed, replaced or republished block is rejected rather than
    silently applying a choice made against older browser data.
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
