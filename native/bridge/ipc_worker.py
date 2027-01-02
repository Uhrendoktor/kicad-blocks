"""One-shot IPC worker packaged by KUA as the archive's __main__.py.

This process has its own interpreter and no KUA host. Verify the live editor
and library before acting because either can change while Python starts.
"""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from pathlib import Path

# PCM builds keep the compiled IPC bindings out of the embedded Python
# archive. Only load them from the managed installation beside the worker.
if __name__ == "__main__" and Path(sys.argv[0]).name == "kicad_blocks_native.python.zip":
    runtime = Path(sys.argv[0]).resolve().parent.parent / "kicad-blocks-worker"
    if (runtime / "blocks-runtime.json").is_file():
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(runtime))

from kicad_blocks import editor_actions as plugin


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
        yield client, schematic, items


def _properties_request(directory, path, sheet_path, selected):
    """Read or edit one checked facade. Publish one complete reply, never a worker dialog."""
    from kicad_blocks import instance

    try:
        request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
        with _scoped_client(path, sheet_path, selected) as (client, schematic, items):
            if len(items) != 1 or not hasattr(items[0], "definition"):
                raise ValueError("Select exactly one block instance.")
            result = instance.execute(client, schematic, items[0], request)
    except instance.StaleInstanceError as exc:
        result = {"stale": True, "message": str(exc), "reason": exc.reason}
        if exc.snapshot is not None:
            result["snapshot"] = exc.snapshot
    except plugin.InstanceSaveError as exc:
        result = {"reload": True, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - return worker errors to the editor.
        result = {"error": str(exc)}

    # Each request owns a private temporary directory. Reset may remove it
    # while the worker is finishing. Never recreate it or show a late dialog.
    try:
        pending = directory / "reply.tmp"
        pending.write_text(json.dumps(result), encoding="utf-8")
        pending.replace(directory / "reply.json")
    except FileNotFoundError:
        pass


def run(action, filename, sheet_path="", selection="", *choice):
    """Dispatch one worker command after checking its copied editor identity.

    Imported PCB layout placement uses the PCB workflow directly. Schematic
    commands verify the current sheet and selection before either invoking an
    ordinary plugin action or resolving a revision-bound library operation.
    """
    path = Path(filename)
    if action in ("install-dependencies", "update-dependencies", "clone-library"):
        from kicad_blocks.package_manager import clone, install
        from kicad_blocks.packages import describe

        request = Path(sheet_path)
        if (not path.is_absolute() or not request.is_absolute() or request.name != "request.json"
                or not request.parent.name.startswith("kicad-blocks-worker-") or request.stat().st_size > 512_000):
            raise ValueError("Invalid library package request.")
        data = json.loads(request.read_text(encoding="utf-8"))
        if action == "clone-library":
            clone(data["url"], path)
        else:
            install(path, update=action == "update-dependencies",
                    manifest_text=data.get("manifest"), original=data.get("original"))
        return {"message": f"Library ready — {path}\n{describe(path)}"}
    if action == "validate-libraries":
        from kicad_blocks.native_workflows import validate_libraries
        return validate_libraries(path)
    if action == "reload-facade-library":
        from kipy import KiCad

        with KiCad(timeout_ms=30000) as client:
            schematic = client.get_schematic()
            if schematic is None:
                raise RuntimeError("The active Eeschema document is no longer available.")
            active_sheet, _sheet_uuid = plugin._active_sheet_source(
                schematic, plugin.project_directory(schematic)
            )
            if active_sheet.resolve() != path.resolve():
                raise RuntimeError(
                    "The active schematic changed before the facade library reload started."
                )
            if not plugin._reload_symbol_library(client, plugin.LIBRARY_NICKNAME):
                raise RuntimeError(
                    plugin._LAST_LIBRARY_RELOAD_WARNING
                    or "Eeschema could not reload the project-local KBlocks catalog."
                )
        return {"message": "Reloaded the project-local KBlocks symbol library."}

    if action == "place-imported-layout":
        from kicad_blocks.pcb_action import run_native_placement as place_layout
        # The third positional argument is the stable placement ID returned by
        # the previous worker round-trip after the native wx chooser is shown.
        return place_layout(expected_board=path, placement_id=sheet_path or None)

    selected = sorted(filter(None, selection.casefold().split(",")))
    if action == "instance":
        directory = Path(choice[0])
        if directory.is_absolute() and directory.name.startswith("kicad-blocks-"):
            _properties_request(directory, path, sheet_path, selected)
        return
    with _scoped_client(path, sheet_path, selected) as (client, schematic, items):
        if action in ("create-block", "apply-pcb-layout", "apply-multiple-pcb-layouts", "open-copy"):
            request = None
            if choice:
                file = Path(choice[0])
                if (len(choice) != 1 or not file.is_absolute() or file.name != "request.json"
                        or not file.parent.name.startswith("kicad-blocks-worker-")
                        or file.stat().st_size > 512_000):
                    raise ValueError("Invalid native review request.")
                request = json.loads(file.read_text(encoding="utf-8"))
            if action == "create-block":
                roots = plugin.configured_library_roots()
                if not roots:
                    raise ValueError("Register a destination library first.")
                root = plugin.default_library_root() if request is None else Path(request["root"])
                if root not in roots:
                    raise ValueError("The destination library is no longer registered.")
                result = plugin._create_and_place(
                    root, schematic, client, plugin.project_directory(schematic), None,
                    review_only=request is None, creation=request,
                )
                if request is None:
                    return {"create_review": dict(result, roots=[str(root), *[str(p) for p in roots if p != root]])}
                return result
            if action == "open-copy":
                from kicad_blocks.model import sha256_file
                output = Path(request["board"])
                if output.suffix != ".kicad_pcb" or sha256_file(output) != request["hash"]:
                    raise ValueError("The generated PCB copy changed.")
                plugin._open_generated_pcb_copy(client, output)
                return
            from kicad_blocks.native_workflows import apply_boards
            return apply_boards(action, schematic, items, request)
        elif action == "open-implementation":
            # Use the exact occurrence checked above, even if the user clicks
            # another symbol while this worker resolves the implementation.
            if len(items) != 1 or not hasattr(items[0], "definition"):
                raise ValueError("Select exactly one block symbol instance in the schematic.")
            plugin.open_instance_implementation(
                plugin.configured_library_roots(), schematic, client,
                plugin.project_directory(schematic), items[0],
            )
        elif choice:
            return _catalog_action(client, schematic, action, *choice)
        else:
            raise RuntimeError(
                f"The {action!r} workflow is not yet available in the KUA-native editor. "
                "Use the Blocks menu in the active KiCad editor."
            )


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
    if action in ("catalog-symbol", "prepare-placement"):
        name = json.loads(option)[0] if action == "prepare-placement" else option
        if not name or record.manifest["symbol_name"] != name:
            raise ValueError("The facade name changed. Refresh the browser and try again.")
        catalog = plugin._ensure_project_facade_catalog(project, record, client, replace_existing=False)
        if action == "prepare-placement":
            from kicad_blocks.repository import _symbol_definition_digest_from_file
            return {"catalog": str(catalog), "digest": _symbol_definition_digest_from_file(catalog, name)}
        return {"catalog": str(catalog)}
    if action == "place":
        if plugin.place_library_record(record, client, project, roots) is None:
            raise RuntimeError(plugin._LAST_LIBRARY_RELOAD_WARNING or "Eeschema could not reload the library.")
    elif action in ("implementation", "base-implementation"):
        plugin.open_block_implementation(client, record, roots, None if action == "base-implementation" else option)
    elif action == "layout":
        if option not in {layout["file"] for layout in plugin._layout_choices(record)}:
            raise RuntimeError("The chosen PCB layout changed. Refresh the browser and try again.")
        plugin._launch_block_asset(client, plugin.block_asset(record, option, ".kicad_pcb"), "PCB layout")
    elif action == "publish":
        if option:
            from kicad_blocks.repository import _symbol_definition_digest_from_file
            catalog = project / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
            if _symbol_definition_digest_from_file(catalog, record.manifest["symbol_name"]) != option:
                raise ValueError("The project facade changed after review. Check it before publishing.")
        result = plugin._publish_record(roots, record, client, project, schematic)
        instances = result["instances"]
        message = (
            f"Published {record.name} · version {result['refresh']['version']}\n"
            f"Changed files — {', '.join(result['refresh']['changed']) or 'none'}\n"
            f"Refreshed {len(instances['updated'])} placements. "
            f"Skipped for pin changes — {', '.join(instances['topology_skipped']) or 'none'}"
        )
        if result["sync_error"]:
            message += f"\nLibrary saved. Placement refresh failed. {result['sync_error']}"
        return {"message": message}
    elif action in ("recursive-bom", "recursive-erc"):
        cli = plugin.find_kicad_cli()
        source = plugin.synchronize_block_dependencies(record, roots, cli)["block"]
        if action == "recursive-bom":
            result = plugin.export_block_bom(source, Path(option), cli, source.path.parent)
            return {"message": f"Exported {result['row_count']} BOM rows to {option}"}
        reports = plugin.validate_block_tree(source, Path(option), cli, source.path.parent)
        count = sum(bool(report["violations"]) for report in reports)
        return {"message": f"{count} of {len(reports)} implementations have violations. Reports in {option}"}
    else:
        raise ValueError(f"Unknown catalog action {action!r}")


def _write_worker_result(result_file: Path, result: dict) -> None:
    """Atomically publish a small status payload for the owning native editor."""

    payload = json.dumps(result, ensure_ascii=False)
    if len(payload.encode("utf-8")) > 512_000:
        payload = json.dumps({"ok": False, "error": "The worker result exceeded its size limit."})
    temporary = result_file.with_suffix(result_file.suffix + ".tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        temporary.replace(result_file)
    except FileNotFoundError:
        # The editor may have reset and removed its private result directory.
        pass


def main(argv=None) -> int:
    """Run one worker action and return a bounded result to the native KUA UI."""

    arguments = list(sys.argv[1:] if argv is None else argv)
    result_file = None
    if len(arguments) >= 2 and arguments[-2] == "--result-file":
        result_file = Path(arguments[-1])
        arguments = arguments[:-2]

    try:
        data = run(*arguments)
    except Exception as error:  # noqa: BLE001 - errors cross back as data, never as a worker-owned dialog.
        if result_file is not None:
            _write_worker_result(result_file, {"ok": False, "error": str(error)[:8192]})
        else:
            print(f"KiCad Blocks worker failed: {error}", file=sys.stderr)
        return 1

    if result_file is not None:
        payload = {"ok": True}
        if isinstance(data, dict):
            payload.update(data)
        _write_worker_result(result_file, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
