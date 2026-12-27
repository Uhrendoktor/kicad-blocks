"""Per-editor Python entry for the native KiCad Blocks extension.

KUA imports this module into the plugin's editor-scoped subinterpreter. The
C++ binding owns the menu, dockable wxWidgets pane and native event callbacks.
This module owns only Python catalog records and business-layer references.
The native IPC worker runs separately because the active editor must remain
free to answer its own KiCad IPC requests; only copied document, selection,
and block-revision identities cross that process boundary.
"""

import os
from pathlib import Path

import kua
from kicad_blocks import plugin
from kicad_blocks.repository import add_library_root

_ui = None
_records = []
_records_loaded = False
_visible = []
_selected = None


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
    global _ui
    kind = kua.current_editor.kind()
    if kind not in (kua.EditorKind.schematic, kua.EditorKind.pcb):
        return
    commands = (
        [("place-imported-layout", "Place imported layout", "Move an imported layout at the cursor")]
        if kind == kua.EditorKind.pcb else [
            (action, label, help_text)
            for _, group in plugin.action_groups()
            for label, help_text, action, _ in group
        ]
    )
    _ui = _native.Editor(on_command, commands)
    on_selection_changed()


def _ensure_library_records():
    """Load shared block manifests once for selection-to-facade resolution."""
    global _records_loaded
    if _records_loaded:
        return
    _records[:] = plugin._list_library_records()
    _records_loaded = True


def _property_text(editor, field_name):
    """Copy one existing selected-symbol PropertyGrid value, or report it absent."""
    try:
        return str(editor.property_text(field_name) or "").strip()
    except Exception:  # noqa: BLE001 - custom fields can be absent on older facades.
        return None


def _instance_property_details(editor, item):
    """Resolve one selected KBlocks facade and copy its instance-local configuration.

    The native Properties panel exposes SCH_FIELD rows through KUA's copied
    PropertyGrid client. Only the stable Block ID or display Value is used to
    resolve a manifest; the UUID and values are copied again on every
    selection notification.
    """
    if item.item_class != "SCH_SYMBOL":
        return None

    _ensure_library_records()

    block_id = _property_text(editor, "Block ID")
    display_name = _property_text(editor, "Value")
    local_record = None
    document_path = editor.path()
    if isinstance(document_path, str) and document_path and item.uuid:
        try:
            project_dir = Path(document_path).expanduser().resolve().parent
            local_record = plugin.local_copy_for_instance(project_dir, item.uuid)
        except (OSError, RuntimeError, ValueError):
            local_record = None

    local_block_id = (
        str(local_record.manifest.get("block_id", ""))
        if local_record is not None else ""
    )
    if block_id and local_record is not None and local_block_id == block_id:
        record = local_record
    else:
        matches = (
            [record for record in _records if str(record.manifest.get("block_id", "")) == block_id]
            if block_id else []
        )
        if len(matches) != 1 and display_name:
            matches = [
                record for record in _records
                if str(record.name).casefold() == display_name.casefold()
                or str(record.manifest.get("symbol_name", "")).casefold() == display_name.casefold()
            ]
        if len(matches) == 1:
            record = matches[0]
            if local_record is not None and local_block_id == str(record.manifest.get("block_id", "")):
                record = local_record
        elif local_record is not None and (
            (block_id and local_block_id == block_id)
            or (not block_id and display_name and local_record.name.casefold() == display_name.casefold())
        ):
            record = local_record
        else:
            return None

    manifest = record.manifest
    rows = []
    reference = _property_text(editor, "Reference")
    if reference is not None:
        rows.append(("Reference", reference or "(not assigned)"))
    rows.append(("Block ID", str(manifest["block_id"])))

    profiles = manifest.get("profiles") or []
    if profiles:
        profile_value = _property_text(editor, plugin.PROFILE_FIELD_NAME)
        if profile_value is None:
            profile_display = "(not available)"
        elif not profile_value:
            profile_display = "Custom (manual settings)"
        else:
            profile = next(
                (
                    entry for entry in profiles
                    if str(entry.get("id", "")).casefold() == profile_value.casefold()
                ),
                None,
            )
            profile_display = (
                str(profile.get("name") or profile["id"])
                if profile else f"Unknown profile: {profile_value}"
            )
        rows.append(("Configuration profile", profile_display))

    variants = manifest.get("variants") or []
    if variants:
        value = _property_text(editor, plugin.VARIANT_FIELD_NAME)
        default = str(manifest.get("default_variant") or "Default")
        rows.append(("Implementation variant", (value or default) if value is not None else "(not available)"))

    layouts = plugin._layout_choices(record)
    if layouts:
        selected_layout = _property_text(editor, plugin.LAYOUT_FIELD_NAME)
        selected_variant_value = _property_text(editor, plugin.VARIANT_FIELD_NAME)
        if selected_layout is None:
            layout_label = "(not available)"
        else:
            if not selected_variant_value:
                selected_variant_value = str(manifest.get("default_variant") or "")
            selected_variant = next(
                (
                    entry for entry in variants
                    if str(entry.get("value", "")).casefold() == selected_variant_value.casefold()
                ),
                None,
            )
            linked_layout = str((selected_variant or {}).get("layout_id") or "")
            default_layout = str(manifest.get("default_layout") or "")
            if linked_layout and (
                not selected_layout or selected_layout.casefold() == default_layout.casefold()
            ):
                selected_layout = linked_layout

            resolved_layout = next(
                (
                    layout for layout in layouts
                    if selected_layout and selected_layout.casefold() in {
                        str(layout.get("id", "")).casefold(),
                        str(layout.get("name", "")).casefold(),
                    }
                ),
                None,
            )
            if selected_layout and resolved_layout is None:
                layout_label = f"Unknown layout: {selected_layout}"
            elif resolved_layout is not None:
                layout_label = str(
                    resolved_layout.get("name")
                    or resolved_layout.get("id")
                    or resolved_layout.get("file")
                    or selected_layout
                )
            elif len(layouts) == 1:
                only_layout = layouts[0]
                layout_label = str(
                    only_layout.get("name")
                    or only_layout.get("id")
                    or only_layout.get("file")
                    or "(not selected)"
                )
            else:
                layout_label = "Choose when applying"
        rows.append(("PCB layout", layout_label))

    for parameter in manifest.get("parameters", []):
        name = str(parameter["name"])
        value = _property_text(editor, plugin.parameter_field_name(name))
        rows.append((
            f"{name} ({parameter['type']})",
            value if value is not None else "(not available)",
        ))

    return record.name, rows


def on_selection_changed():
    """Refresh menu enablement and the read-only instance category from copied selection context.

    The selected item and PropertyGrid values are copied on the owning editor
    thread. No native item, field or grid pointer is retained by Python.
    """
    if _ui is None:
        return
    editor = kua.current_editor
    try:
        items = editor.selection()
    except Exception:  # noqa: BLE001 - fail closed when the host cannot copy selection.
        _ui.selection(0, 0, False)
        _ui.instance_properties("", [])
        return

    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")

    if len(items) != 1 or items[0].item_class != "SCH_SYMBOL":
        _ui.instance_properties("", [])
        return

    try:
        details = _instance_property_details(editor, items[0])
    except Exception:  # noqa: BLE001 - never break native selection dispatch for an optional summary.
        details = None

    if details is None:
        _ui.instance_properties("", [])
    else:
        _ui.instance_properties(details[0], details[1])


def on_editor_reset():
    """Detach native UI and discard this editor's Python-side record snapshot.

    KUA invokes this before editor-scoped state is reset. Closing the native
    binding removes its Properties category and detaches its AUI pane before
    the host reclaims the editor's child-window tree.
    """
    global _ui, _selected, _records_loaded
    if _ui is not None:
        _ui.close()
        _ui = None
    _records.clear()
    _records_loaded = False
    _visible.clear()
    _selected = None


shutdown = on_editor_reset


def _select(record):
    """Resolve the selected Python record and send copied display values to wx.

    The row index is never treated as a durable identity; the selected record
    remains owned by the Python repository and worker actions carry its path,
    block ID and revision instead.
    """
    global _selected
    _selected = record
    if record is None:
        _ui.details("No matching blocks. Add a library or change the search.", [], [])
        return
    manifest = record.manifest
    summary = "\n\n".join(filter(None, (
        record.name, manifest.get("description"), plugin._block_overview_text(record),
        f"Version {manifest['version']}  ·  Revision {manifest['revision'][:12]}",
    )))
    default = manifest.get("default_variant")
    variants = [item["value"] for item in manifest.get("variants", []) if item["value"] != default]
    layouts = [item.get("name") or item["file"] for item in plugin._layout_choices(record)]
    _ui.details(summary, [f"Default · {default}" if default else "Default", *variants], layouts)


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


def on_command(action, value=""):
    """Handle a native menu, search, list or button event on the owning GUI thread.

    Native callbacks enter this subinterpreter synchronously. Catalog reads
    and UI updates stay here; operations that talk back to KiCad are handed to
    the one-shot IPC worker to avoid blocking the editor's GUI/IPC server.
    """
    global _records_loaded
    if _ui is None:
        return
    try:
        if action in ("manage-library", "refresh", "add-library"):
            if action == "add-library":
                add_library_root(Path(value))
            _records[:] = plugin._list_library_records()
            _records_loaded = True
            _search(_ui.show_browser())
        elif action == "search":
            _search(value)
        elif action == "select":
            index = int(value)
            if 0 <= index < len(_visible):
                _select(_visible[index])
        elif action == "properties-changed":
            # The native PropertyGrid observer fires after KiCad commits an
            # ordinary symbol-field edit. Re-read all copied values so the
            # KBlocks summary follows profile/variant/layout/parameter changes.
            on_selection_changed()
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
    if action in ("place", "implementation", "layout", "publish", "manage-block"):
        if _selected is None:
            raise ValueError("Choose a block first.")
        if action == "layout":
            value = plugin._layout_choices(_selected)[int(value)]["file"]
        args.extend([str(_selected.path), _selected.manifest["block_id"],
                     _selected.manifest["revision"], value])
    # Never block the KiCad GUI thread on a request to its own IPC server.
    interpreter = os.environ.get("KICAD_BLOCKS_PYTHON")
    if interpreter:
        _native.launch_worker(args, python=interpreter)
    else:
        _native.launch_worker(args)
