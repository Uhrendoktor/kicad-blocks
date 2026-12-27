"""Per-editor Python entry for the native KiCad Blocks extension.

KUA imports this module into the plugin's editor-scoped subinterpreter. The
C++ binding owns the menu, dockable wxWidgets pane and native event callbacks.
This module owns only Python catalog records and business-layer references.
The native IPC worker runs separately because the active editor must remain
free to answer its own KiCad IPC requests; only copied document, selection,
and block-revision identities cross that process boundary.
"""

import json
import os
import tempfile
import time
from pathlib import Path

import kua
from kicad_blocks import plugin, properties
from kicad_blocks.repository import add_library_root, remove_library_root

_ui = None
_inspector = None
_records = []
_visible = []
_selected = None
_workers = []
_WORKER_RESULT_LIMIT = 64 * 1024
_WORKER_TIMEOUT_SECONDS = 120


def initialize(native):
    """Store the plugin-specific C++ binding for this editor's interpreter.

    KUA calls this once before editor lifecycle notifications. The supplied
    binding is interpreter-local; it is not shared with other editor instances.
    """
    global _native
    _native = native


def on_editor_created():
    """Install the Blocks menu for a supported editor and create its native bridge.

    The native Editor binding attaches menu commands to this frame and creates
    the browser pane only when requested. Symbol Editor notifications do not
    replace the schematic/PCB editor state.
    """
    global _ui, _inspector
    kind = kua.current_editor.kind()
    if kind not in (kua.EditorKind.schematic, kua.EditorKind.pcb):
        return
    # Only expose workflows whose presentation is owned by this KUA extension.
    # Older IPC-only tasks are deliberately not surfaced here while their
    # native replacements are being implemented.
    native_schematic_actions = {
        "manage-library", "create-block", "open-implementation", "configure-instance"
    }
    commands = (
        [("place-imported-layout", "Place imported layout", "Move an imported layout at the cursor")]
        if kind == kua.EditorKind.pcb else [
            (action, label, help_text)
            for _, group in plugin.action_groups()
            for label, help_text, action, _ in group
            if action in native_schematic_actions
        ]
    )
    _ui = _native.Editor(on_command, commands)
    if kind == kua.EditorKind.schematic:
        _inspector = properties.Inspector(_ui, _launch)
    on_selection_changed()


def on_selection_changed():
    """Refresh menu enablement and the copied selection summary.

    Selection items are snapshots supplied by KUA. They are read on the
    owning editor thread and are never retained as native object references.
    """
    if _ui is None:
        return
    editor = kua.current_editor
    try:
        items = editor.selection()
    except Exception:  # noqa: BLE001 - keep a transient host read failure out of the wx callback.
        _ui.selection(0, 0, False)
        if _inspector:
            _inspector.select(None)
        _refresh_details(selection_unavailable=True)
        return
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")
    if _inspector:
        _inspector.select(properties.target(editor, items))
    _refresh_details(items)


def _selection_overview(items):
    """Format copied KUA identities for the browser's read-only details control."""
    if not items:
        return "Current KiCad selection\nNo items selected."
    lines = ["Current KiCad selection"]
    if len(items) == 1:
        item = items[0]
        lines.extend((
            f"Type: {item.item_class}",
            f"Item UUID: {item.uuid}",
            f"Document UUID: {item.document_uuid}",
            f"Sheet path: {item.sheet_path or '(none)'}",
        ))
        return "\n".join(lines)

    type_counts = {}
    for item in items:
        type_counts[item.item_class] = type_counts.get(item.item_class, 0) + 1
    counts_text = ", ".join(f"{name} × {count}" for name, count in sorted(type_counts.items()))
    lines.append(f"{len(items)} items selected")
    lines.append(f"Types: {counts_text}")
    lines.extend(f"{item.item_class}: {item.uuid}" for item in items[:8])
    if len(items) > 8:
        lines.append(f"... and {len(items) - 8} more")
    return "\n".join(lines)


def _refresh_details(items=None, *, selection_unavailable=False):
    """Keep live editor selection context visible beside the selected catalog block."""
    if _ui is None:
        return

    if selection_unavailable:
        selection_text = "Current KiCad selection\nSelection details are temporarily unavailable."
    else:
        if items is None:
            try:
                items = kua.current_editor.selection()
            except Exception:  # noqa: BLE001 - report the transient state in the details panel.
                selection_text = "Current KiCad selection\nSelection details are temporarily unavailable."
                items = None
        if items is not None:
            selection_text = _selection_overview(items)

    variants = []
    layouts = []
    if _selected is None:
        block_text = "No block selected. Choose a block from the library to inspect it."
    else:
        manifest = _selected.manifest
        block_text = "\n\n".join(filter(None, (
            _selected.name,
            manifest.get("description"),
            plugin._block_overview_text(_selected),
            f"Version {manifest['version']}  ·  Revision {manifest['revision'][:12]}",
        )))
        default = manifest.get("default_variant")
        variants = [item["value"] for item in manifest.get("variants", []) if item["value"] != default]
        variants = [f"Default · {default}" if default else "Default", *variants]
        layouts = [item.get("name") or item["file"] for item in plugin._layout_choices(_selected)]

    _ui.details(f"{selection_text}\n\n{block_text}", variants, layouts)

def on_editor_reset():
    """Detach native UI and discard this editor's Python-side record snapshot.

    KUA invokes this before editor-scoped state is reset. Closing the native
    binding detaches and destroys its AUI pane before the host reclaims the
    editor's child-window tree.
    """
    global _ui, _selected, _inspector
    if _inspector:
        _inspector.close()
        _inspector = None
    for directory, _result_file, _started, _args in _workers:
        directory.cleanup()
    _workers.clear()
    if _ui is not None:
        _ui.close()
        _ui = None
    _records.clear()
    _visible.clear()
    _selected = None


shutdown = on_editor_reset


def _select(record):
    """Resolve a catalog record and refresh it alongside the live editor selection.

    The row index is never treated as a durable identity; the selected record
    remains owned by the Python repository and worker actions carry its path,
    block ID and revision instead.
    """
    global _selected
    _selected = record
    _refresh_details()

def _search(query):
    """Filter the current Python record snapshot and keep a valid selection.

    The native list contains labels only. This function resolves the selected
    record using its path and stable block ID, or chooses the first visible
    record when the previous selection is filtered out.
    """
    _visible[:] = plugin._filter_library_records(_records, query)
    selected = plugin._preferred_library_selection(_visible, _selected)
    _ui.results([f"{r.name}  ·  {r.path.parent.name}" for r in _visible],
                _visible.index(selected) if selected else -1)
    _select(selected)


def _refresh_selected_record(path):
    """Reload a selected catalog entry after a manifest-backed domain update."""

    global _selected
    _records[:] = plugin._list_library_records()
    _selected = next((record for record in _records if str(record.path) == str(path)), None)
    if _selected is None:
        raise RuntimeError("The selected block was removed or its library is no longer registered.")
    _refresh_details()
    return _selected


def _save_implementation_variants(record, variants, default_variant):
    """Use the existing transactional manifest writer, then refresh native state."""

    path = record.path
    plugin._save_block_variants(record, variants, default_variant=default_variant)
    return _refresh_selected_record(path)


def _manage_implementations():
    """Manage implementation variants with native wx dialogs and Python domain writes."""

    if _selected is None:
        raise ValueError("Choose a block in the native library browser first.")

    record = _selected
    while _ui is not None:
        variants = [dict(item) for item in record.manifest.get("variants", [])]
        labels = ["Add implementation…", "Set default implementation…"]
        labels.extend(
            f"{item['value']}  ·  {item['file']}" for item in variants
        )
        labels.append("Close")

        selected = _ui.choose(
            f"Implementations — {record.name}",
            "Add an implementation or select an existing variant to manage:",
            labels,
        )
        if selected < 0 or selected == len(labels) - 1:
            return

        default_value = record.manifest.get("default_variant")
        if selected == 0:
            accepted, value = _ui.prompt(
                "Add implementation",
                "Enter a unique implementation selector value:",
                "",
            )
            if not accepted:
                continue
            value = value.strip()
            if not value:
                raise ValueError("An implementation selector value is required.")
            source = _ui.file_dialog(
                "Choose implementation schematic",
                "KiCad schematics (*.kicad_sch)|*.kicad_sch",
                "",
            )
            if not source:
                continue
            variants.append({"value": value, "source": source})
            record = _save_implementation_variants(record, variants, default_value)
            continue

        if selected == 1:
            defaults = ["Base implementation", *[item["value"] for item in variants]]
            default_index = _ui.choose(
                "Default implementation",
                "Choose the implementation used when no KB_VARIANT is specified:",
                defaults,
            )
            if default_index >= 0:
                chosen_default = None if default_index == 0 else variants[default_index - 1]["value"]
                record = _save_implementation_variants(record, variants, chosen_default)
            continue

        variant_index = selected - 2
        if not 0 <= variant_index < len(variants):
            continue
        variant = variants[variant_index]
        action = _ui.choose(
            f"Implementation — {variant['value']}",
            "Choose an action for this implementation:",
            ["Open in Eeschema", "Rename selector", "Replace schematic source", "Remove implementation", "Back"],
        )
        if action < 0 or action == 4:
            continue
        if action == 0:
            _dispatch("implementation", variant["value"])
            continue
        if action == 1:
            old_value = variant["value"]
            accepted, value = _ui.prompt(
                "Rename implementation selector",
                "Enter the new selector value:",
                old_value,
            )
            if not accepted:
                continue
            value = value.strip()
            if not value:
                raise ValueError("An implementation selector value is required.")
            variants[variant_index]["value"] = value
            new_default = value if default_value and default_value.casefold() == old_value.casefold() else default_value
            record = _save_implementation_variants(record, variants, new_default)
            continue
        if action == 2:
            source = _ui.file_dialog(
                "Replace implementation schematic",
                "KiCad schematics (*.kicad_sch)|*.kicad_sch",
                str(record.path / variant["file"]),
            )
            if not source:
                continue
            variants[variant_index]["source"] = source
            record = _save_implementation_variants(record, variants, default_value)
            continue
        if action == 3:
            if not _ui.confirm(
                f"Remove implementation {variant['value']}? The source file is removed only "
                "when no remaining variant uses it. Profiles that still reference this "
                "implementation prevent the change."
            ):
                continue
            variants.pop(variant_index)
            new_default = (
                None
                if default_value and default_value.casefold() == variant["value"].casefold()
                else default_value
            )
            record = _save_implementation_variants(record, variants, new_default)


def _native_layout_state(record):
    """Build the same layout/implementation associations used by the legacy manager."""
    from kicad_blocks.model import slugify

    layouts = [dict(item) for item in plugin._layout_choices(record)]
    for item in layouts:
        name = str(item.get("name") or Path(str(item.get("file", "layout.kicad_pcb"))).stem)
        item["id"] = str(item.get("id") or slugify(name)).casefold()
        item.setdefault("name", name)

    default_layout_id = str(record.manifest.get("default_layout") or "").casefold()
    if not default_layout_id and layouts:
        default_layout_id = layouts[0]["id"]

    variant_layouts = {}
    for variant in record.manifest.get("variants", []):
        value = str(variant.get("value", "")).strip()
        linked = str(variant.get("layout_id") or default_layout_id).casefold()
        if value and linked:
            variant_layouts[value] = linked

    layout_implementations = {}
    for item in layouts:
        layout_id = item["id"]
        links = [str(value).strip() for value in (item.get("implementations") or []) if str(value).strip()]
        if not links:
            if layout_id == default_layout_id:
                links.append("Default")
            links.extend(value for value, linked in variant_layouts.items() if linked == layout_id)
        if not links:
            links.append("Default")
        layout_implementations[layout_id] = list(dict.fromkeys(links))

    # Keep both representations consistent. The manifest writer validates the
    # variant mapping and the per-layout implementation list independently.
    for value, layout_id in variant_layouts.items():
        if layout_id in layout_implementations:
            links = layout_implementations[layout_id]
            if value.casefold() not in {link.casefold() for link in links}:
                links.append(value)
    if default_layout_id in layout_implementations:
        links = layout_implementations[default_layout_id]
        if "default" not in {link.casefold() for link in links}:
            links.append("Default")

    return layouts, default_layout_id, variant_layouts, layout_implementations


def _save_native_pcb_layouts(record, layouts, default_layout_id, variant_layouts, layout_implementations):
    """Persist native PCB-layout edits through the existing checked manifest writer."""
    path = record.path
    plugin._save_block_layouts(
        record,
        layouts,
        default_layout_id=default_layout_id,
        variant_layouts=variant_layouts,
        layout_implementations=layout_implementations,
    )
    return _refresh_selected_record(path)


def _manage_pcb_layouts():
    """Manage a block's stored PCB boards with editor-owned wxWidgets dialogs."""
    from kicad_blocks.model import slugify

    if _selected is None:
        raise ValueError("Choose a block in the native library browser first.")

    record = _selected
    while _ui is not None:
        layouts, default_layout_id, variant_layouts, layout_implementations = _native_layout_state(record)
        actions = [("add", "Add PCB layout…")]
        if layouts:
            actions.extend((
                ("default", "Set default PCB layout…"),
                ("assign", "Assign an implementation…"),
                ("open", "Open a PCB layout…"),
                ("remove", "Remove a PCB layout…"),
            ))
        actions.append(("close", "Close"))
        selected = _ui.choose(
            f"PCB layouts — {record.name}",
            "Manage the stored boards and the implementations that use them:",
            [label for _action, label in actions],
        )
        if selected < 0 or selected >= len(actions):
            return
        action = actions[selected][0]
        if action == "close":
            return

        layout_labels = [f"{item['name']}  ·  {item['id']}" for item in layouts]
        if action == "add":
            accepted, name = _ui.prompt(
                "Add PCB layout",
                "Enter a unique layout name (1 to 80 characters):",
                "New layout",
            )
            if not accepted:
                continue
            name = str(name).strip()
            if not name or len(name) > 80:
                raise ValueError("Enter a PCB layout name of 1 to 80 characters.")
            layout_id = slugify(name).casefold()
            if any(
                item["id"] == layout_id or str(item["name"]).casefold() == name.casefold()
                for item in layouts
            ):
                raise ValueError(f"A PCB layout named {name!r} already exists.")

            starting_point = _ui.choose(
                "Add PCB layout",
                "Choose the starting point for this stored board:",
                ["Create a new empty board", "Choose an existing KiCad PCB file"],
            )
            if starting_point < 0:
                continue

            temporary_source = None
            if starting_point == 0:
                temporary_source = plugin._new_blank_pcb_source()
                source = temporary_source
            else:
                selected_source = _ui.file_dialog(
                    "Choose PCB layout",
                    "KiCad PCB files (*.kicad_pcb)|*.kicad_pcb",
                    "",
                )
                if not selected_source:
                    continue
                source = Path(selected_source).expanduser().resolve()

            implementations = ["Default", *[
                str(item["value"]) for item in record.manifest.get("variants", [])
            ]]
            implementation_index = _ui.choose(
                "Assign PCB layout",
                "Choose the implementation that will use this layout:",
                implementations,
            )
            if implementation_index < 0:
                if temporary_source is not None:
                    temporary_source.unlink(missing_ok=True)
                continue
            implementation = implementations[implementation_index]

            item = {
                "id": layout_id,
                "name": name,
                "source": str(source),
                "project_file": None,
                "implementations": [implementation],
            }
            layouts.append(item)
            layout_implementations[layout_id] = [implementation]
            for other_id, links in layout_implementations.items():
                if other_id != layout_id:
                    links[:] = [
                        value for value in links
                        if value.casefold() != implementation.casefold()
                    ]
            if implementation == "Default":
                default_layout_id = layout_id
            else:
                variant_layouts[implementation] = layout_id
            if not default_layout_id:
                default_layout_id = layout_id
                if "Default" not in layout_implementations[layout_id]:
                    layout_implementations[layout_id].append("Default")

            try:
                record = _save_native_pcb_layouts(
                    record, layouts, default_layout_id, variant_layouts, layout_implementations
                )
            finally:
                if temporary_source is not None:
                    temporary_source.unlink(missing_ok=True)
            continue

        layout_index = _ui.choose(
            "Select PCB layout",
            "Choose a stored board:",
            layout_labels,
        )
        if layout_index < 0 or layout_index >= len(layouts):
            continue
        target = layouts[layout_index]
        target_id = target["id"]

        if action == "default":
            for links in layout_implementations.values():
                links[:] = [value for value in links if value.casefold() != "default"]
            layout_implementations.setdefault(target_id, []).append("Default")
            default_layout_id = target_id
            record = _save_native_pcb_layouts(
                record, layouts, default_layout_id, variant_layouts, layout_implementations
            )
        elif action == "assign":
            implementations = ["Default", *[
                str(item["value"]) for item in record.manifest.get("variants", [])
            ]]
            implementation_index = _ui.choose(
                "Assign PCB layout",
                f"Choose which implementation uses {target['name']}:",
                implementations,
            )
            if implementation_index < 0:
                continue
            implementation = implementations[implementation_index]
            for links in layout_implementations.values():
                links[:] = [
                    value for value in links if value.casefold() != implementation.casefold()
                ]
            layout_implementations.setdefault(target_id, []).append(implementation)
            if implementation == "Default":
                default_layout_id = target_id
            else:
                variant_layouts[implementation] = target_id
            record = _save_native_pcb_layouts(
                record, layouts, default_layout_id, variant_layouts, layout_implementations
            )
        elif action == "open":
            _dispatch("layout", str(layout_index))
            return
        elif action == "remove":
            replacement_id = next(
                (item["id"] for item in layouts if item["id"] != target_id),
                None,
            )
            consequence = (
                f" Implementations assigned to it will move to {next(item['name'] for item in layouts if item['id'] == replacement_id)}."
                if replacement_id
                else " This removes the last stored PCB layout and clears variant layout assignments."
            )
            if not _ui.confirm(f"Remove {target['name']}?{consequence}"):
                continue

            removed_links = list(layout_implementations.get(target_id, []))
            layouts = [item for item in layouts if item["id"] != target_id]
            layout_implementations.pop(target_id, None)
            for value, linked_id in list(variant_layouts.items()):
                if linked_id == target_id:
                    if replacement_id:
                        variant_layouts[value] = replacement_id
                    else:
                        variant_layouts.pop(value)
            if default_layout_id == target_id:
                default_layout_id = replacement_id

            if replacement_id:
                replacement_links = layout_implementations.setdefault(replacement_id, [])
                for implementation in removed_links:
                    if implementation.casefold() == "default":
                        default_layout_id = replacement_id
                    elif implementation.casefold() not in {
                        value.casefold() for value in replacement_links
                    }:
                        replacement_links.append(implementation)
                for value, linked_id in variant_layouts.items():
                    if linked_id == replacement_id and value.casefold() not in {
                        link.casefold() for link in replacement_links
                    }:
                        replacement_links.append(value)
                if default_layout_id == replacement_id and "default" not in {
                    link.casefold() for link in replacement_links
                }:
                    replacement_links.append("Default")

            record = _save_native_pcb_layouts(
                record, layouts, default_layout_id, variant_layouts, layout_implementations
            )


def on_command(action, value=""):
    """Handle a native menu, search, list or button event on the owning GUI thread.

    Native callbacks enter this subinterpreter synchronously. Catalog reads
    and UI updates stay here; operations that talk back to KiCad are handed to
    the one-shot IPC worker to avoid blocking the editor's GUI/IPC server.
    """
    global _selected
    if _ui is None:
        return
    try:
        if action == "tick":
            if _inspector:
                _inspector.tick(kua.current_editor)
            _poll_workers()
        elif action == "configure-instance":
            editor = kua.current_editor
            key = properties.target(editor, editor.selection())
            if _inspector.model and key == _inspector.current:
                _ui.visible(True, True)
            else:
                _inspector.select(key, focus=True)
        elif action == "show-source":
            if _inspector and _inspector.model:
                source = _inspector.model["source"]
                _records[:] = plugin._list_library_records()
                _selected = next((r for r in _records if str(r.path) == source), None)
                if _selected is None:
                    raise ValueError("This instance's source library is no longer registered.")
                _ui.show_browser()
                _ui.clear_search()
                _search("")
        elif action in ("draft", "apply", "revert", "reread", "review", "open-board") or (_inspector and _inspector.model and action in (
            "open-implementation", "make-local-copy", "synchronize-local-copy", "recursive-bom", "recursive-erc"
        )):
            _inspector.command(action, value)
        elif action == "manage-implementations":
            _manage_implementations()
        elif action == "manage-layouts":
            _manage_pcb_layouts()
        elif action == "libraries":
            _ui.libraries([str(path) for path in plugin.configured_library_roots()])
        elif action in ("manage-library", "refresh", "add-library", "remove-library", "default-library"):
            if action == "remove-library":
                remove_library_root(Path(value))
            elif action in ("add-library", "default-library"):
                add_library_root(Path(value), make_default=action == "default-library")
            _records[:] = plugin._list_library_records()
            _search(_ui.show_browser())
        elif action == "search":
            _search(value)
        elif action == "select":
            index = int(value)
            if 0 <= index < len(_visible):
                _select(_visible[index])
        elif action == "publish":
            if _selected and _ui.confirm(
                f"Publish {_selected.name} to the shared library and refresh compatible placements? "
                "Schematic Undo cannot revert shared files."
            ):
                _dispatch(action, value)
        else:
            _dispatch(action, value)
    except Exception as error:  # noqa: BLE001 - catch at the UI boundary.
        _ui.error(str(error))


def _dispatch(action, value):
    """Start an IPC worker with copied editor, sheet, selection and block identity.

    The worker reopens the KiCad client and revalidates the live editor state,
    selected UUIDs, library path, block ID and revision before making changes.
    This prevents an action queued during interpreter/process startup from
    silently acting on a different document or newer block revision.
    """
    editor = kua.current_editor
    path = editor.path()
    if not path or not Path(path).is_absolute():
        raise ValueError("Save the active document before using this command.")
    if action == "place-imported-layout":
        args = [action, path]
    else:
        args = [action, path, editor.sheet_path(), ",".join(item.uuid for item in editor.selection())]
    if action in ("place", "implementation", "layout", "publish"):
        if _selected is None:
            raise ValueError("Choose a block first.")
        if action == "layout":
            value = plugin._layout_choices(_selected)[int(value)]["file"]
        args.extend([str(_selected.path), _selected.manifest["block_id"],
                     _selected.manifest["revision"], value])
    _launch(args)


def _launch(args):
    """Run one checked document operation without creating a worker-owned UI.

    Instance edits have their own bounded request/reply directory managed by
    properties.Inspector. Other operations receive a separate status file so
    the embedded interpreter can report failures through the native wx UI.
    """

    interpreter = os.environ.get("KICAD_BLOCKS_PYTHON")
    if args and args[0] == "instance":
        if interpreter:
            _native.launch_worker(args, python=interpreter)
        else:
            _native.launch_worker(args)
        return

    directory = tempfile.TemporaryDirectory(prefix="kicad-blocks-worker-")
    result_file = Path(directory.name) / "result.json"
    worker_args = [*args, "--result-file", str(result_file)]
    try:
        if interpreter:
            _native.launch_worker(worker_args, python=interpreter)
        else:
            _native.launch_worker(worker_args)
    except Exception:
        directory.cleanup()
        raise

    _workers.append((directory, result_file, time.monotonic(), list(args)))
    if _ui is not None:
        _ui.schedule(80)


def _poll_workers():
    """Deliver completed worker results through native KUA-owned UI surfaces."""

    global _selected
    pending = []
    queued_launches = []
    for directory, result_file, started, args in _workers:
        action = args[0] if args else "unknown"
        if not result_file.is_file():
            if time.monotonic() - started < _WORKER_TIMEOUT_SECONDS:
                pending.append((directory, result_file, started, args))
                continue
            if _ui is not None:
                _ui.error(f"The {action} operation did not return a worker result.")
            directory.cleanup()
            continue

        try:
            if result_file.stat().st_size > _WORKER_RESULT_LIMIT:
                raise ValueError("The operation result exceeds the native UI limit.")
            result = json.loads(result_file.read_text(encoding="utf-8"))
            if not isinstance(result, dict) or result.get("ok") is not True:
                message = (
                    result.get("error", "The operation failed without an error message.")
                    if isinstance(result, dict)
                    else "The worker returned an invalid result."
                )
                if _ui is not None:
                    _ui.error(str(message))
                continue

            choice_request = result.get("choice_request")
            if choice_request is not None:
                if not isinstance(choice_request, dict):
                    raise ValueError("The worker returned a malformed native choice request.")
                raw_choices = choice_request.get("choices")
                if not isinstance(raw_choices, list) or not raw_choices or len(raw_choices) > 100:
                    raise ValueError("The native choice request contains no valid choices.")
                choices = []
                for item in raw_choices:
                    if not isinstance(item, dict):
                        raise TypeError("The native choice request contains a malformed option.")
                    identifier = item.get("id")
                    label = item.get("label")
                    if not isinstance(identifier, str) or not identifier or not isinstance(label, str) or not label:
                        raise ValueError("The native choice request contains an invalid option.")
                    choices.append((identifier, label))

                if _ui is None:
                    raise RuntimeError("The owning native editor is no longer available.")
                selected_index = _ui.choose(
                    str(choice_request.get("title") or "KiCad Blocks"),
                    str(choice_request.get("prompt") or "Choose an item:"),
                    [label for _identifier, label in choices],
                )
                if selected_index is not None and 0 <= int(selected_index) < len(choices):
                    queued_launches.append([args[0], args[1], choices[int(selected_index)][0]])
                # Cancel is a normal outcome, not an error.
                continue

            if action == "create-block" and _ui is not None:
                _records[:] = plugin._list_library_records()
                _selected = None
                _search(_ui.show_browser())
        except Exception as error:  # noqa: BLE001 - malformed worker replies stay in the native UI boundary.
            if _ui is not None:
                _ui.error(str(error))
        finally:
            directory.cleanup()

    _workers[:] = pending
    for arguments in queued_launches:
        _launch(arguments)
    if (pending or queued_launches) and _ui is not None:
        _ui.schedule(80)
