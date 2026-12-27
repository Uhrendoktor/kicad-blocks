"""One-shot KiCad IPC process packaged as the KUA worker archive's __main__.

KUA launches this module in a separate interpreter for editor operations.
The process has no KUA host, wxWidgets window, or reference to the in-process
Python extension. Its arguments are serialized paths and identities copied
by the GUI-thread callback. Before mutating a project, the worker reconnects
to KiCad and verifies the open document, active sheet instance and selection.
Library-backed commands also verify the block ID and revision so a browser
selection cannot silently target an asset that changed while the worker was
starting.

Keeping this process boundary avoids a synchronous request to KiCad's IPC
server from the GUI thread that serves that same server.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

from kicad_blocks import plugin


@contextmanager
def _scoped_client(path, sheet_path, selected):
    """Yield a KiCad client bound to the exact document/sheet/selection.

    The open-document list must be unambiguous. The active sheet's hierarchy
    path and source file are checked before yielding, and the selected KIID
    set is compared again after the IPC connection is established. This
    prevents a delayed worker from applying an action to a newly active
    document, a different instance of a reused sheet, or a changed selection.
    The client is always closed when the caller leaves the context.
    """
    from kipy import KiCad
    from kipy.kicad import DocumentType

    expected = tuple(part.casefold() for part in sheet_path.split("/") if part)
    if not expected:
        raise ValueError("No schematic sheet identity was supplied.")

    class EditorClient(KiCad):
        """Preserve the caller's sheet identity across whole-project queries."""

        def get_schematic(self):
            """Resolve and return only the sheet instance the user acted on.

            KiCad.get_schematic() clears the active sheet path for
            whole-project queries. The hierarchy scan restores the exact
            instance by its normalized path, including repeated instances of
            a shared schematic screen.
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
    """Resolve a block asset without allowing paths to escape its directory.

    Only an existing regular file with the requested extension is returned.
    The resolved-path check also rejects symlink/path traversal outside the
    selected block.
    """
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def run(action, filename, sheet_path="", selection="", *choice):
    """Execute one serialized editor command inside this worker process.

    PCB imported-layout placement uses its own action entry point. Schematic
    actions run only inside a verified _scoped_client context. Catalog
    commands include a library/block identity tuple and are dispatched to
    _catalog_action() rather than trusting a possibly stale browser index.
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
    """Run an action against the exact shared-library revision selected.

    The canonical library record is resolved again in the worker and both
    its stable block ID and revision must match the browser hand-off. Asset
    names are checked against the manifest and confined to the block folder
    before opening; publish/place operations run against the revalidated
    record and current project/schematic.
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
    """Run the worker using the serialized command-line hand-off from KUA."""
    try:
        run(*sys.argv[1:])
    except Exception as error:  # noqa: BLE001 - catch at the UI boundary.
        from kicad_blocks.pcb_action import _show_error
        _show_error(error, title="KiCad Blocks")
        sys.exit(1)
