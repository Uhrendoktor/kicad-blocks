"""One-shot IPC worker packaged by KUA as the archive's __main__.py.

This process has its own interpreter and no KUA host. It receives a semantic
action plus copied document path, sheet path, selection UUIDs and (for catalog
actions) block folder/ID/revision/choice values. No KUA handle, wxWidgets
pointer, KiCad C++ object or Python record crosses the process boundary.

Re-open the official KiCad IPC client and verify both the live editor state
and the selected library revision before any side effect. Keep domain rules in
the existing kicad_blocks package; this module is only the process boundary.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

from kicad_blocks import plugin


@contextmanager
def _scoped_client(path, sheet_path, selected):
    """Connect to KiCad and reject stale document, sheet or selection snapshots.

    The schematic must resolve to one open IPC document and exactly one
    hierarchy instance matching the copied path. Repeated instances of a
    shared screen remain distinct. The file path and sorted selected UUIDs
    are checked again after the worker process has started.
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
        if sorted(item.id.value.casefold() for item in items) != selected:
            raise RuntimeError("The selection changed before the Blocks action started.")
        yield client, schematic


def _asset(record, filename, suffix):
    """Resolve a block asset while enforcing folder containment and file type."""
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def run(action, filename, sheet_path="", selection="", *choice):
    """Execute one serialized native UI action in this isolated worker process.

    The imported-layout path is a PCB-specific action. All other actions use
    _scoped_client() to revalidate the active schematic and current selection
    before handing control to the existing Blocks service.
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
    """Perform a catalog operation only against the exact selected revision.

    Resolve the block again from configured roots, compare its immutable
    identity/version tuple, then delegate placement, opening, publication or
    management to the established Python domain layer.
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
