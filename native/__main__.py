"""One-shot KiCad IPC client for the editor actions in the packaged extension."""

from __future__ import annotations

import sys
from pathlib import Path

from kicad_blocks import plugin


def _scoped_client(path, sheet_path, selected):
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

    client = EditorClient(timeout_ms=30000)
    items = plugin._safe_schematic_selection(client.get_schematic())
    if sorted(str(getattr(item.id, "value", item.id)) for item in items) != selected:
        raise RuntimeError("The selection changed before the Blocks action started.")
    return client


def _asset(record, filename, suffix):
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def run(action, filename, sheet_path, selection, *choice):
    path = Path(filename)
    if action == "place-imported-layout":
        from place_imported_layout import main
        main(expected_board=path)
        return

    client = _scoped_client(path, sheet_path, sorted(filter(None, selection.split(","))))
    if not choice:
        plugin.run_action(action, client=client)
        return

    folder, block_id, revision, option = choice
    roots = plugin.configured_library_roots()
    record = next((r for r in plugin._list_library_records(roots) if str(r.path) == folder), None)
    if record is None or (record.manifest["block_id"], record.manifest["revision"]) != (block_id, revision):
        raise RuntimeError("The block changed in the library. Refresh the browser and try again.")
    schematic = client.get_schematic()
    project = plugin.project_directory(schematic)
    if action == "place":
        if plugin.place_library_record(record, client, project, roots) is None:
            raise RuntimeError(plugin._LAST_LIBRARY_RELOAD_WARNING or "Eeschema could not reload the library.")
    elif action == "implementation":
        name = plugin.resolve_variant_implementation(record.manifest, option)
        asset = _asset(record, name, ".kicad_sch")
        plugin._register_implementation_catalog(record, roots)
        plugin._launch_block_asset(client, asset, "implementation schematic")
    elif action == "layout":
        layout = plugin._layout_choices(record)[int(option)]
        plugin._launch_block_asset(client, _asset(record, layout["file"], ".kicad_pcb"), "PCB layout")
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
        from place_imported_layout import _show_error
        _show_error(error)
        sys.exit(1)
