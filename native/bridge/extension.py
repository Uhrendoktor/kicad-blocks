"""Per-editor Python entry for the native KiCad Blocks extension.

KUA imports this module into the plugin's editor-scoped subinterpreter. The
C++ binding owns the menu, dockable wxWidgets pane and native event callbacks.
This module owns only Python catalog records and business-layer references.
The native IPC worker runs separately because the active editor must remain
free to answer its own KiCad IPC requests; only copied document, selection,
and block-revision identities cross that process boundary.
"""

import json
import logging
import os
import tempfile
import time
from pathlib import Path

import kua
from kicad_blocks import editor_actions as plugin
from kicad_blocks import packages, properties
from kicad_blocks.repository import (
    _project_symbol_state,
    _symbol_definition_digest_from_file,
    add_library_root,
    remove_library_root,
    set_library_root,
)

_ui = None
_inspector = None
_records = []
_visible = []
_selected = None
_search_query = ""
_library_filter = ""
_library_scope = None
_displayed_roots = []
_workers = []
_package_drafts = {}
_symbol_edits = {}
_saved_facades = {}
_layout_manager_target = None
_WORKER_RESULT_LIMIT = 512_000
_WORKER_TIMEOUT_SECONDS = 120
_LOG = logging.getLogger(__name__)


def _live_trace(message):
    """Emit lifecycle diagnostics only in the disposable live-preview CI capture."""
    if not os.environ.get("BLOCKS_LIVE_CAPTURE_DIR"):
        return
    try:
        kua.host.core().log(1, f"[blocks-live-python] {message}")
    except Exception:  # noqa: BLE001 - diagnostics must never change plugin behavior.
        _LOG.debug("Could not write live-capture lifecycle diagnostic", exc_info=True)


def initialize(native):
    """Store the plugin-specific C++ binding for this editor's interpreter.

    KUA calls this once before editor lifecycle notifications. The supplied
    binding is interpreter-local; it is not shared with other editor instances.
    """
    global _native
    _native = native
    _live_trace("initialize completed")


def on_editor_created():
    """Install the Blocks menu for a supported editor and create its native bridge.

    The native Editor binding attaches menu commands to this frame and creates
    the browser pane only when requested. Symbol Editor notifications do not
    replace the schematic/PCB editor state.
    """
    global _ui, _inspector
    kind = kua.current_editor.kind()
    _live_trace(
        f"on_editor_created kind={kind!r} schematic={kind == kua.EditorKind.schematic} "
        f"pcb={kind == kua.EditorKind.pcb}"
    )
    if kind not in (kua.EditorKind.schematic, kua.EditorKind.pcb):
        _live_trace("on_editor_created ignored unsupported editor kind")
        return
    commands = (
        [("place-imported-layout", "Place imported layout", "Move an imported layout at the cursor")]
        if kind == kua.EditorKind.pcb else [
            (action, label, help_text)
            for _, group in plugin.action_groups()
            for label, help_text, action, _ in group
        ]
    )
    if kind == kua.EditorKind.schematic:
        commands.extend([
            ("libraries", "Library folders…", "Register, create or change libraries"),
            ("library-symbol", "Edit facade in Symbol Editor…", "Choose a library block to draw its facade or move pins"),
            ("library-implementations", "Implementations…", "Manage schematics and the default implementation"),
            ("library-layouts", "PCB layouts…", "Manage and open stored boards"),
            ("library-parameters", "Parameters…", "Edit typed parameter declarations"),
            ("library-profiles", "Profiles…", "Edit named configuration presets"),
        ])
    _ui = _native.Editor(on_command, commands)
    _live_trace(f"native Editor constructed; menu command count={len(commands)}")
    if kind == kua.EditorKind.schematic:
        _inspector = properties.Inspector(_ui, _launch)
    on_selection_changed()
    _live_trace("initial selection refresh completed")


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
    lines.extend(f"{item.item_class}: {item.uuid}" for item in items)
    return "\n".join(lines)


def _circuits(record):
    """Use one ordering for preview, Open and the manager. None means the base file."""
    manifest = record.manifest
    default = (manifest.get("default_variant") or "").casefold()
    rows = [(None, manifest["implementation_file"], not default)]
    rows.extend((v["value"], v["file"], v["value"].casefold() == default)
                for v in manifest.get("variants", []))
    return sorted(rows, key=lambda row: not row[2])


def _preview_sources(record):
    """Match the exact order used by the native Open buttons, including the default."""
    empty = ("", "", "")
    if record is None:
        return "", empty, [], []
    manifest = record.manifest
    key = json.dumps([str(record.path), manifest["block_id"], manifest["revision"], manifest["version"]])
    try:
        library = record.symbol_library.resolve(strict=True)
        if library.suffix != ".kicad_sym" or not library.is_file() or library.parent != record.path.parent.resolve():
            raise ValueError("The facade catalog is outside the block library.")
        name = manifest["symbol_name"]
        saved = _saved_facades.get((str(record.path), manifest["block_id"], manifest["revision"]))
        if saved and saved[0] == kua.current_editor.path() and saved[1].is_file():
            library = saved[1]
        symbol = (str(library), name, "")
    except (OSError, ValueError, KeyError) as error:
        symbol = ("", "", str(error))

    def asset(filename, suffix):
        try:
            path = plugin.block_asset(record, filename, suffix)
            return str(path.with_suffix(".kicad_pro")), str(path), ""
        except (OSError, ValueError) as error:
            return "", "", str(error)

    circuits = [asset(filename, ".kicad_sch") for _, filename, _ in _circuits(record)]
    boards = [asset(layout["file"], ".kicad_pcb") for layout in plugin._layout_choices(record)]
    return key, symbol, circuits, boards


def _catalog_info(record, variants, layouts):
    """Send display rows to the native dock, independent of the canvas selection."""
    if record is None:
        if _search_query or _library_filter:
            return "No matching blocks", "", []
        return ("Select a block" if _visible else "No blocks available"), "", []

    manifest = record.manifest
    pins = [(pin["name"], pin.get("electrical_type", "passive").replace("_", " ").title())
            for pin in manifest.get("pins", [])]
    defaults = [(properties.parameter_label(item["name"]), str(item.get("default", "")))
                for item in manifest.get("parameters", [])]
    profiles = [(item["name"], " · ".join(filter(None, [
        item.get("description"), item.get("variant"), item.get("layout"),
        *(f"{key} = {value}" for key, value in item.get("parameters", {}).items()),
    ]))) for item in manifest.get("profiles", [])]
    declarations = [(item["name"], " · ".join(filter(None, [item["type"], item.get("description")])))
                    for item in manifest.get("parameters", [])]
    layout_rows, default_id, _, availability, _ = _layout_manager_state(record)
    groups = [
        (f"Connections · {len(pins)}", pins),
        ("Parameter defaults", defaults),
        ("Schematics", [(label, filename) for label, (_, filename, _) in
                        zip(variants, _circuits(record), strict=True)]),
        ("PCB layouts", [(label, layout["file"]) for label, layout in
                         zip(layouts, plugin._layout_choices(record), strict=True)]),
        (f"Profiles · {len(profiles)}", profiles),
        ("Parameter types", declarations),
        ("Pin numbers", [(str(p["number"]), p["name"]) for p in manifest.get("pins", [])]),
        ("Layout availability", [
            (item["id"] + (" (default)" if item["id"] == default_id else ""),
             ", ".join(availability[item["id"]])) for item in layout_rows
        ]),
        ("Source", [("Library", record.path.parent.name), ("Version", str(manifest["version"])),
                    ("Folder", str(record.path)), ("Symbol", manifest["symbol_name"]),
                    ("Catalog", str(record.symbol_library)), ("Block ID", manifest["block_id"]),
                    ("Revision", manifest["revision"])]),
    ]
    return record.name, manifest.get("description") or "", [(title, rows) for title, rows in groups if rows]


def _refresh_details(items=None, *, selection_unavailable=False, reload=False):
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
    has_block = _selected is not None
    profile_capable = False
    if _selected is not None:
        manifest = _selected.manifest
        variants = [("Default · " if default else "") + (value or "Base")
                    for value, _, default in _circuits(_selected)]
        layouts = [item.get("name") or item["file"] for item in plugin._layout_choices(_selected)]
        profile_capable = bool(
            manifest.get("parameters") or manifest.get("variants") or manifest.get("layouts")
            or manifest.get("layout_file")
        )

    _ui.details(
        selection_text,
        variants,
        layouts,
        has_block,
        profile_capable,
    )
    _ui.previews(*_preview_sources(_selected), _catalog_info(_selected, variants, layouts), reload)


def on_canvas_input(event):
    """Open the native Blocks context menu on schematic Shift+right-click.

    Ask the native host to select the clicked symbol, including KiCad's ambiguity
    menu. Older hosts retain the explicit selection workflow.
    Other events and PCB input continue through KiCad's normal canvas handling.
    """
    if _ui is None or kua.current_editor.kind() != kua.EditorKind.schematic:
        return False
    # Shift is KUA_UI_CANVAS_MOD_SHIFT. Leave ordinary KiCad right-click alone.
    if event.event_kind != kua.CanvasEventKind.right_up or event.modifiers != 1:
        return False

    picked = None
    if _ui.has_schematic_tools() is True:
        picked = _ui.select_symbol_at(event.world_x, event.world_y)
        if picked < 0:
            return True
        if picked:
            on_selection_changed()
            if _inspector:
                _inspector.tick(kua.current_editor)

    commands = [
        (
            "create-block",
            "Create block from selection or sheet",
            "Create a library block from the current circuit selection or open sheet.",
        ),
        (
            "manage-library",
            "Browse and place blocks",
            "Open the Functional Block Library browser.",
        ),
    ]
    if picked == 0 and kua.current_editor.selection():
        # A miss must never offer actions on a previously selected occurrence.
        commands = commands[1:]
    if (picked != 0 and _inspector and _inspector.model and not _inspector.model.get("unavailable")
            and (picked is None or _inspector.current == properties.target(
                kua.current_editor, kua.current_editor.selection()))):
        commands += [
            ("configure-instance", "Configure selected block", "Show Block in Properties"),
            ("open-implementation", "Open implementation", "Open this instance's applied implementation"),
            ("review", "Update from project library…", "Review the facade and pin changes before updating"),
            ("show-source", "Show in library", "Locate this block in the browser"),
            ("edit-symbol", "Edit facade in Symbol Editor", "Open the project library symbol for this instance"),
        ]
        if _inspector.model.get("layouts"):
            commands.append(("open-board", "Open PCB", "Open the applied board for this instance"))
            commands.append(("apply-pcb-layout", "Apply PCB layout…", "Review and import the stored board"))
    return bool(_ui.popup_context_menu(commands, event.screen_x, event.screen_y))


def on_editor_reset():
    """Detach native UI and discard this editor's Python-side record snapshot.

    KUA invokes this before editor-scoped state is reset. Closing the native
    binding detaches and destroys its AUI pane before the host reclaims the
    editor's child-window tree.
    """
    global _ui, _selected, _inspector, _layout_manager_target
    _layout_manager_target = None
    if _inspector:
        _inspector.close()
        _inspector = None
    for directory, _result_file, _started, _args in _workers:
        directory.cleanup()
    _workers.clear()
    _package_drafts.clear()
    _symbol_edits.clear()
    _saved_facades.clear()
    if _ui is not None:
        _ui.close()
        _ui = None
    global _library_filter, _library_scope
    _library_filter, _library_scope = "", None
    _displayed_roots.clear()
    _records.clear()
    _visible.clear()
    _selected = None


shutdown = on_editor_reset


def _restore_project_facade(record):
    """Use a project drawing only when its sync baseline belongs to this revision."""
    manifest = record.manifest
    baseline = manifest.get("catalog_symbol_hash")
    if not baseline or kua.current_editor.kind() != kua.EditorKind.schematic:
        return
    path = kua.current_editor.path()
    if not isinstance(path, str) or not Path(path).is_absolute():
        return
    identity = (str(record.path), manifest["block_id"], manifest["revision"])
    catalog = Path(path).parent / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    try:
        if not catalog.is_file():
            return
        _, state = _project_symbol_state(catalog)
        if state["symbols"].get(manifest["symbol_name"]) == baseline:
            _saved_facades[identity] = (path, catalog)
    except (OSError, ValueError):
        # A broken local registration must not prevent browsing shared symbols.
        _LOG.warning("Could not read the project facade state for %s", catalog, exc_info=True)


def _select(record, *, reload=False):
    """Resolve a catalog record and refresh it alongside the live editor selection.

    The row index is never treated as a durable identity; the selected record
    remains owned by the Python repository and worker actions carry its path,
    block ID and revision instead.
    """
    global _selected
    if record and (reload or record is not _selected):
        _restore_project_facade(record)
    _selected = record
    _refresh_details(reload=reload)

def _search(query, *, reload=False, reset=False):
    """Filter the current Python record snapshot and keep a valid selection.

    The native list contains labels only. This function resolves the selected
    record using its path and stable block ID, or chooses the first visible
    record when the previous selection is filtered out.
    """
    global _search_query, _library_filter, _library_scope
    if reset:
        _library_filter, _library_scope = "", None
    _search_query = str(query)
    roots = list(dict.fromkeys([*(Path(p).resolve() for p in plugin.configured_library_roots()),
                                *(r.path.parent.resolve() for r in _records)]))
    if _library_filter:
        roots = [root for root in roots if _library_filter in root.name.casefold()]
    if _library_scope not in roots:
        _library_scope = None
    eligible = {_library_scope} if _library_scope else set(roots)
    _visible[:] = [r for r in plugin._filter_library_records(_records, _search_query)
                   if r.path.parent.resolve() in eligible]
    selected = plugin._preferred_library_selection(_visible, _selected)
    _displayed_roots[:] = roots
    names = [root.name for root in roots]
    titles = [name if name and names.count(name) == 1 else str(path)
              for path, name in zip(roots, names, strict=True)]
    for index, folder in enumerate(roots):
        owner = packages.package_owner(folder)
        if owner != folder:
            suffix = f" · {owner.name}" if names.count(folder.name) > 1 else ""
            titles[index] = f"{folder.name} (Git){suffix}"
    _ui.results([r.name for r in _visible], _visible.index(selected) if selected else -1,
                titles, [roots.index(r.path.parent.resolve()) for r in _visible],
                [r.manifest.get('description') or '' for r in _visible],
                roots.index(_library_scope) if _library_scope else -1)
    _select(selected, reload=reload)


def _refresh_record(record):
    """Refresh every cached row without moving a modeless manager's target into focus."""
    global _selected
    for records in (_records, _visible):
        for index, previous in enumerate(records):
            if previous.path == record.path:
                records[index] = record
    if _selected and _selected.path == record.path:
        _selected = record
        _refresh_details(reload=True)
    return record


def _save_implementation_variants(record, variants, default_variant):
    """Use the existing transactional manifest writer, then refresh native state."""

    path = record.path
    plugin._save_block_variants(record, variants, default_variant=default_variant, check_identity=True)
    updated = next((r for r in plugin._list_library_records() if r.path == path), None)
    if updated is None or updated.manifest["block_id"] != record.manifest["block_id"]:
        raise RuntimeError("The selected block was removed or its library is no longer registered.")
    return _refresh_record(updated)


def _profile_details(record, existing=None):
    """Edit a preset in one form, with one control per typed override."""
    from kicad_blocks.model import slugify

    existing = existing or {}
    manifest = record.manifest
    fields = [
        ("name", "Profile name", "A unique name for this configuration", []),
        ("description", "Description", "Optional summary", []),
    ]
    values = {"name": existing.get("name", "New profile"), "description": existing.get("description", "")}
    variants = [item["value"] for item in manifest.get("variants", [])]
    if variants:
        fields.append(("variant", "Implementation", "Schematic variant", [(v, v) for v in variants]))
        values["variant"] = existing.get("variant") or manifest.get("default_variant") or variants[0]

    layouts = []
    for layout in plugin._layout_choices(record):
        label = layout.get("name") or Path(layout["file"]).stem
        identifier = (layout.get("id") or slugify(label)).casefold()
        layouts.append((identifier, label))
    if layouts:
        fields.append(("layout", "PCB layout", "Stored board for this profile", layouts))
        linked = next((v.get("layout_id") for v in manifest.get("variants", [])
                       if v["value"] == values.get("variant")), None)
        values["layout"] = existing.get("layout") or linked or manifest.get("default_layout") or layouts[0][0]

    parameters = manifest.get("parameters", [])
    for item in parameters:
        name, kind = item["name"], item["type"]
        key = f"param-{name}"
        choices = []
        if kind == "boolean":
            choices = [("", f"Inherit ({item['default']})"), ("true", "Yes"), ("false", "No")]
        fields.append((key, f"{name} ({kind})", f"Default: {item['default']}", choices))
        values[key] = str(existing.get("parameters", {}).get(name, ""))

    result = _ui.form("Configuration profile", "",
                      fields, values, "Use profile")
    if result is None:
        return None
    overrides = {}
    for item in parameters:
        name = item["name"]
        raw = result[f"param-{name}"]
        if raw:
            overrides[name] = raw
    return {
        "id": existing.get("id", ""), "name": result["name"].strip(),
        "description": result["description"].strip(), "variant": result.get("variant"),
        "parameters": overrides, "layout": result.get("layout"),
    }


def _manage_profiles():
    """Add, edit and remove typed configuration profiles for the selected block."""
    if _selected is None:
        raise ValueError("Choose a block in the native library browser first.")
    record = _selected
    index = 0
    while True:
        profiles = [dict(item) for item in record.manifest.get("profiles", [])]
        action, index = _ui.manage(
            f"Profiles — {record.name}", ["Profile", "Implementation", "PCB layout", "Overrides", "Description"],
            [[p["name"], p.get("variant") or "Default", p.get("layout") or "Default",
              ", ".join(f"{k} = {v}" for k, v in p.get("parameters", {}).items()) or "None",
              p.get("description") or ""] for p in profiles],
            [("add", "Add profile…", [-1]), ("edit", "Edit…", list(range(len(profiles)))),
             ("remove", "Remove…", list(range(len(profiles))))], index,
        )
        if action == "add":
            profile = _profile_details(record)
            if profile is None:
                continue
            index = len(profiles)
            profiles.append(profile)
        elif not 0 <= index < len(profiles):
            return
        elif action == "edit":
            edited = _profile_details(record, profiles[index])
            if edited is None:
                continue
            profiles[index] = edited
        elif action == "remove":
            if not _ui.confirm(
                f"Remove profile {profiles[index]['name']}? Existing placements keep their current values."
            ):
                continue
            profiles.pop(index)
        else:
            return

        record = plugin._save_block_profiles(
            record,
            profiles,
            expected_revision=record.manifest["revision"],
            expected_block_id=record.manifest["block_id"],
            expected_version=int(record.manifest["version"]),
        )
        _refresh_record(record)


def _layout_manager_state(record):
    """Resolve implementation availability for each saved layout."""

    from kicad_blocks.model import slugify

    layouts = [dict(item) for item in plugin._layout_choices(record)]
    for item in layouts:
        item["id"] = str(
            item.get("id")
            or slugify(str(item.get("name") or Path(item["file"]).stem))
        ).casefold()

    default_layout_id = str(record.manifest.get("default_layout") or "").casefold()
    if not default_layout_id and layouts:
        default_layout_id = layouts[0]["id"]

    variant_layouts = {
        str(item["value"]): str(item.get("layout_id") or default_layout_id).casefold()
        for item in record.manifest.get("variants", [])
        if layouts
    }
    layout_implementations = {}
    for item in layouts:
        links = [str(value).strip() for value in (item.get("implementations") or []) if str(value).strip()]
        if not links and item["id"] == default_layout_id:
            links = ["Default"]
        if not links:
            links = [
                str(value)
                for value, linked in variant_layouts.items()
                if linked == item["id"]
            ]
        if not links:
            links = ["Default"]
        if item["id"] == default_layout_id and "default" not in {
            link.casefold() for link in links
        }:
            links.append("Default")
        for value, linked in variant_layouts.items():
            if linked == item["id"] and value.casefold() not in {
                link.casefold() for link in links
            }:
                links.append(value)
        layout_implementations[item["id"]] = list(dict.fromkeys(links))

    implementation_values = ["Default", *[
        str(item["value"]) for item in record.manifest.get("variants", [])
    ]]
    return (
        layouts,
        default_layout_id,
        variant_layouts,
        layout_implementations,
        implementation_values,
    )


def _layout_manager_record():
    """Re-resolve the dialog's captured block path and reject stale revisions."""

    target = _layout_manager_target
    if target is None:
        raise RuntimeError("The PCB layout manager is no longer attached to a block.")

    record = next(
        (
            item for item in plugin._list_library_records()
            if str(item.path) == target["path"]
        ),
        None,
    )
    if record is None:
        raise RuntimeError("The managed block is no longer present in a registered library.")
    if record.manifest.get("block_id") != target["block_id"]:
        raise RuntimeError("The managed block identity changed. Close and reopen the layout manager.")
    if record.manifest.get("revision") != target["revision"]:
        raise RuntimeError(
            "The block changed outside this layout manager. Close and reopen it before making more changes."
        )
    return record


def _refresh_layout_manager(selected_id=None):
    """Refresh the modeless native list from the captured block, not browser selection."""

    record = _layout_manager_record()
    layouts, default_id, variant_layouts, layout_implementations, implementations = (
        _layout_manager_state(record)
    )
    rows = [
        (
            str(item.get("name") or item["id"]),
            ", ".join(layout_implementations.get(item["id"], ["Default"])),
            str(item.get("file") or Path(str(item.get("source") or "")).name or "Pending save"),
            item["id"] == default_id,
        )
        for item in layouts
    ]
    selected = next(
        (index for index, item in enumerate(layouts) if item["id"] == selected_id),
        0 if layouts else -1,
    )
    _ui.layout_manager_rows(rows, implementations, selected)
    return record, layouts, default_id, variant_layouts, layout_implementations, implementations


def _save_layout_manager_state(
    record, layouts, default_id, variant_layouts, layout_implementations, selected_id=None
):
    """Persist through the established manifest transaction and advance only this dialog's revision."""

    target = _layout_manager_target
    if target is None:
        raise RuntimeError("The PCB layout manager was closed before the save completed.")
    if (
        str(record.path) != target["path"]
        or record.manifest.get("block_id") != target["block_id"]
        or record.manifest.get("revision") != target["revision"]
    ):
        raise RuntimeError(
            "The block changed while the PCB layout manager was open. "
            "Close and reopen it before making more changes."
        )

    updated = plugin._save_block_layouts(
        record,
        layouts,
        default_layout_id=default_id,
        variant_layouts=variant_layouts,
        layout_implementations=layout_implementations,
        expected_revision=target["revision"],
        expected_block_id=target["block_id"],
    )
    if (
        str(updated.path) != _layout_manager_target["path"]
        or updated.manifest.get("block_id") != _layout_manager_target["block_id"]
    ):
        raise RuntimeError("The layout transaction returned an unexpected block identity.")
    _layout_manager_target["revision"] = updated.manifest["revision"]
    _refresh_record(updated)
    _refresh_layout_manager(selected_id)
    return updated


def _open_layout_manager():
    """Open a modeless native manager bound to the exact selected block revision."""

    global _layout_manager_target

    if _selected is None:
        raise ValueError("Choose a block in the native library browser first.")
    _layout_manager_target = {
        "path": str(_selected.path),
        "block_id": _selected.manifest["block_id"],
        "revision": _selected.manifest["revision"],
    }
    _ui.show_layout_manager(_selected.name)
    _refresh_layout_manager()


def _manage_layout_add():
    """Add and optionally open a new stored board using parented native dialogs."""

    record, layouts, default_id, variant_layouts, layout_implementations, implementations = (
        _refresh_layout_manager()
    )
    values = _ui.form(
        f"Add PCB layout — {record.name}", "Save a board in this block and open it in PCB Editor.",
        [
            ("name", "Layout name", "A unique name for this board", []),
            ("source", "Start from", "Choose a blank board or import a file",
             [("blank", "Blank board"), ("file", "Existing KiCad PCB file…")]),
            ("implementation", "Implementation", "Use this board for the selected implementation",
             [(item, item) for item in implementations]),
        ],
        {"source": "blank", "implementation": "Default"}, "Add and open",
    )
    if values is None:
        return
    name = values["name"].strip()
    linked_implementation = values["implementation"]
    if linked_implementation not in implementations:
        raise ValueError("The selected implementation is no longer available.")
    if not name or len(name) > 80:
        raise ValueError("Enter a PCB layout name of 1 to 80 characters.")
    from kicad_blocks.model import slugify

    layout_id = slugify(name).casefold()
    if any(
        item["id"] == layout_id or str(item["name"]).casefold() == name.casefold()
        for item in layouts
    ):
        raise ValueError(f"A layout named {name!r} already exists.")

    mode = values["source"]
    temporary_source = None
    try:
        if mode == "blank":
            temporary_source = plugin._new_blank_pcb_source()
            source = str(temporary_source)
        elif mode == "file":
            source = _ui.file_dialog(
                "Choose PCB layout",
                "KiCad PCB files (*.kicad_pcb)|*.kicad_pcb",
                "",
            )
            if not source:
                return
        else:
            raise ValueError("Choose a supported PCB starting point.")

        item = {
            "id": layout_id,
            "name": name,
            "source": source,
            "project_file": None,
            "implementations": [linked_implementation],
        }
        layouts.append(item)
        layout_implementations[layout_id] = [linked_implementation]
        if linked_implementation == "Default":
            default_id = layout_id
        else:
            variant_layouts[linked_implementation] = layout_id
        if not default_id:
            # The domain transaction promotes the first stored board to the
            # default. Keep its explicit Default availability label in sync.
            default_id = layout_id
            if "Default" not in layout_implementations[layout_id]:
                layout_implementations[layout_id].append("Default")

        updated = _save_layout_manager_state(
            record, layouts, default_id, variant_layouts,
            layout_implementations, layout_id,
        )
    finally:
        if temporary_source is not None:
            temporary_source.unlink(missing_ok=True)

    # Open the new board only after saving the manifest.
    choices = plugin._layout_choices(updated)
    selected_index = next(
        (
            index for index, layout in enumerate(choices)
            if str(layout.get("id") or "").casefold() == layout_id
            or str(layout.get("name") or "").casefold() == name.casefold()
        ),
        -1,
    )
    if selected_index >= 0:
        _dispatch("layout", str(selected_index), record=updated)


def _manage_layout_remove(value):
    """Remove one row and reassign its implementation links to the first remaining board."""

    index = int(value)
    record, layouts, default_id, variant_layouts, layout_implementations, _implementations = (
        _refresh_layout_manager()
    )
    if not 0 <= index < len(layouts):
        raise ValueError("Select a current PCB layout before removing it.")

    item = layouts[index]
    replacement_id = next(
        (candidate["id"] for candidate in layouts if candidate["id"] != item["id"]),
        None,
    )
    replacement_name = next(
        (candidate["name"] for candidate in layouts if candidate["id"] == replacement_id),
        "the remaining layout",
    )
    consequence = (
        f" Variants linked to it will use {replacement_name} instead."
        if replacement_id
        else " No PCB layouts will remain; variant layout assignments will be cleared."
    )
    if not _ui.confirm(f"Remove {item['name']}?{consequence}"):
        return

    removed_id = item["id"]
    layouts.remove(item)
    layout_implementations.pop(removed_id, None)
    if default_id == removed_id:
        default_id = replacement_id
        if replacement_id:
            links = layout_implementations.setdefault(replacement_id, [])
            if "Default" not in links:
                links.append("Default")
    for implementation_value, linked in list(variant_layouts.items()):
        if linked == removed_id:
            if replacement_id:
                variant_layouts[implementation_value] = replacement_id
                links = layout_implementations.setdefault(replacement_id, [])
                if implementation_value.casefold() not in {
                    link.casefold() for link in links
                }:
                    links.append(implementation_value)
            else:
                variant_layouts.pop(implementation_value)
    _save_layout_manager_state(
        record, layouts, default_id, variant_layouts,
        layout_implementations, replacement_id,
    )


def _manage_layout_default(value):
    """Set one stored board as the default without changing unrelated assignments."""

    index = int(value)
    record, layouts, _default_id, variant_layouts, layout_implementations, _implementations = (
        _refresh_layout_manager()
    )
    if not 0 <= index < len(layouts):
        raise ValueError("Select a current PCB layout before setting the default.")
    item = layouts[index]
    links = layout_implementations.setdefault(item["id"], [])
    if "default" not in {link.casefold() for link in links}:
        links.append("Default")
    _save_layout_manager_state(
        record, layouts, item["id"], variant_layouts,
        layout_implementations, item["id"],
    )


def _manage_layout_assign(value):
    """Make one stored board available to the implementation selected in the native dialog."""

    # Refresh rebuilds the assignment menu. Capture the user's choice first.
    implementation = _ui.layout_manager_implementation()
    index = int(value)
    record, layouts, default_id, variant_layouts, layout_implementations, implementations = (
        _refresh_layout_manager()
    )
    if not 0 <= index < len(layouts):
        raise ValueError("Select a current PCB layout before assigning it.")
    if implementation not in implementations:
        raise ValueError("Choose a current implementation in the PCB layout manager.")
    item = layouts[index]
    links = layout_implementations.setdefault(item["id"], [])
    if implementation.casefold() not in {link.casefold() for link in links}:
        links.append(implementation)
    if implementation == "Default":
        default_id = item["id"]
    else:
        variant_layouts[implementation] = item["id"]
    _save_layout_manager_state(
        record, layouts, default_id, variant_layouts,
        layout_implementations, item["id"],
    )


def _edit_selected_symbol():
    """Target the selected occurrence's project catalog, independent of the browser."""
    editor = kua.current_editor
    selection = editor.selection()
    current = properties.target(editor, selection)
    if (not current or not _inspector or current != _inspector.current or not _inspector.model
            or _inspector.model.get("unavailable")):
        raise ValueError("Select a block and wait for its Properties to load first.")
    if _inspector.pending or current in _inspector.drafts:
        raise ValueError("Finish the current operation or apply or revert the draft first.")
    symbol = editor.symbol(selection[0])
    if not symbol or symbol.library != plugin.LIBRARY_NICKNAME or not symbol.name:
        raise ValueError("This instance has no project-local KBlocks library symbol.")
    live = properties.read_symbol(symbol, selection[0].uuid)
    if not live or live["identity"] != _inspector.model["identity"]:
        raise ValueError("This block changed. Refresh Properties before editing its facade.")
    catalog = Path(symbol.root_file).parent / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    if not catalog.is_file():
        raise ValueError("The project's generated KBlocks catalog is missing. Refresh the placement first.")
    _open_project_symbol(symbol.name, catalog, live["identity"][:3])


def _edit_library_facade(record):
    """Open an already registered facade directly. Only registration needs a worker."""
    name = record.manifest["symbol_name"]
    identity = (str(record.path), record.manifest["block_id"], record.manifest["revision"])
    path = kua.current_editor.path()
    if not path or not Path(path).is_absolute():
        raise ValueError("Save the active schematic before editing a facade.")
    catalog = Path(path).parent / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    if catalog.is_file() and (Path(path).parent / "sym-lib-table").is_file():
        try:
            digest = _symbol_definition_digest_from_file(catalog, name)
        except ValueError:
            digest = None  # The worker handles a missing entry or malformed library.
        if digest and (digest == record.manifest.get("catalog_symbol_hash")
                       or _saved_facades.get(identity) == (path, catalog)):
            if not any((str(r.path), r.manifest["block_id"], r.manifest["revision"]) == identity
                       for r in plugin._list_library_records()):
                raise ValueError("This block changed. Refresh the library before opening the facade.")
            _open_project_symbol(name, catalog, identity)
            return
    if _ui.confirm(
        f"Register or refresh {record.name} in this project's KBlocks library and open it "
        "in Symbol Editor? Save any outstanding Symbol Editor edits first. "
        "No instance will be placed. Publishing is a separate step."
    ):
        _dispatch("catalog-symbol", name, record=record)


def _open_project_symbol(name, catalog, identity):
    path = kua.current_editor.path()
    digest = _symbol_definition_digest_from_file(catalog, name)
    if not _ui.edit_symbol(plugin.LIBRARY_NICKNAME, name, str(catalog)):
        raise ValueError(
            "KiCad could not activate the exact project symbol. Check the KUA Eeschema proxy, "
            "the project library table and any unsaved Symbol Editor changes."
        )
    _live_trace(f"Activated project facade {name} from {catalog}")
    # Keep the original baseline when the user reactivates a symbol.
    _symbol_edits.setdefault((catalog, name), (path, tuple(identity), digest))
    _ui.schedule(900)


def _symbol_command(command):
    """Only save or revert the exact library item opened through this schematic."""
    owner = _ui
    for (catalog, name), (path, identity, before) in list(_symbol_edits.items()):
        if path != kua.current_editor.path():
            continue
        args = plugin.LIBRARY_NICKNAME, name, str(catalog)
        state = owner.symbol_action(*args, "query")
        if state not in (1, 2):
            continue
        if command == "save" and state == 2:
            if _symbol_definition_digest_from_file(catalog, name) != before:
                raise ValueError("This facade changed on disk. Reload the library before saving.")
            if not owner.confirm(
                f"Save all pending edits in the project KBlocks library, including {name}? "
                "Publishing to the shared library requires a separate confirmation."
            ):
                return
            if (_ui is not owner or kua.current_editor.path() != path
                    or _symbol_definition_digest_from_file(catalog, name) != before):
                raise ValueError("The active project or saved facade changed. Review it again.")
        if state == 2:
            result = owner.symbol_action(*args, command)
            if result == 0 or (command == "save" and result != 1):
                raise ValueError("KiCad could not complete the operation. Check the active symbol and library.")
        if command == "save":
            _poll_symbol_editor()
        return
    raise ValueError("Activate a project facade opened through Blocks in this schematic first.")


def _poll_symbol_editor():
    """Review saved changes on a clean active tab or after closing the editor."""
    if not _symbol_edits:
        return
    owner = _ui
    opened = owner.symbol_editor_open()
    if opened:
        owner.schedule(900)
        if owner.has_schematic_tools() is not True:
            return
    for (catalog, name), (path, identity, before) in list(_symbol_edits.items()):
        key = catalog, name
        if not opened:
            _symbol_edits.pop(key, None)
        if _ui is not owner or kua.current_editor.path() != path:
            continue
        if opened and owner.symbol_action(plugin.LIBRARY_NICKNAME, name, str(catalog), "query") != 1:
            continue
        after = _symbol_definition_digest_from_file(catalog, name)
        if after == before:
            continue
        # A modal prompt can pump another timer. Consume this disk version first.
        if opened:
            _symbol_edits[key] = (path, identity, after)
        # Resolve against the originally opened record, never the current
        # dock row. A local copy or newer revision needs explicit review.
        record = next((r for r in plugin._list_library_records()
                       if (str(r.path), r.manifest["block_id"], r.manifest["revision"]) == identity
                       and r.manifest["symbol_name"] == name), None)
        if record is None:
            owner.report(f"Saved project facade {name}. Review its source and revision before publishing.", False)
        else:
            _saved_facades[identity] = (path, catalog)
            if _selected and _selected.path == record.path:
                _refresh_details(reload=True)
            if (owner.confirm(f"Project facade {name} changed. Publish {record.name} to the shared library "
                              "and refresh compatible placements? Schematic Undo cannot revert shared files.")
                    and _ui is owner and kua.current_editor.path() == path):
                _dispatch("publish", after, record=record)


def _manage_facade_geometry():
    """Edit project-local facade pin geometry using native dialogs only."""

    record = _catalog_target()
    if record is None:
        return
    editor = kua.current_editor
    project_file = editor.path()
    if not project_file:
        raise RuntimeError("The active Eeschema project has no saved schematic path.")
    project_file = str(Path(project_file).expanduser().resolve())
    project_dir = Path(project_file).parent
    catalog_path = (
        project_dir / ".kicad_blocks" / plugin.LIBRARY_CATALOG_NAME
    )
    if not catalog_path.is_file():
        raise FileNotFoundError(
            "This project has no registered KiCad Blocks facade catalog. "
            "Open Edit facade in Symbol Editor first to register the project symbol."
        )

    symbol_name = str(record.manifest.get("symbol_name") or "")
    rows, expected_hash = plugin._facade_pin_geometry_rows(
        catalog_path, symbol_name
    )
    index = 0
    while True:
        action, index = _ui.manage(
            f"Project facade pins — {record.name}",
            ["Pin", "Name", "Type", "X (mm)", "Y (mm)", "Angle (°)", "Length (mm)"],
            [[str(row[key]) for key in ("number", "name", "electrical_type", "x", "y", "angle", "length")]
             for row in rows],
            [("edit", "Edit pin…", list(range(len(rows))))], index,
        )
        if action != "edit" or not 0 <= index < len(rows):
            return

        row = rows[index]
        numbers = {"x": "X (mm)", "y": "Y (mm)", "angle": "Angle (°)", "length": "Length (mm)"}
        values = _ui.form(
            f"Pin geometry — {row['name']} ({row['number']})",
            "",
            [(key, label, label, []) for key, label in numbers.items()],
            {key: row[key] for key in numbers}, "Save pin",
            [(p["number"], p["name"], *(float(p[k]) for k in numbers), p is row)
             for p in rows if p["unit"] == row["unit"]],
        )
        if values is None:
            continue
        x_mm, y_mm, angle_degrees, length_mm = (float(values[key]) for key in numbers)

        updated = plugin._apply_facade_pin_geometry(
            catalog_path,
            symbol_name,
            row["unit"],
            row["name"],
            row["number"],
            x_mm=x_mm,
            y_mm=y_mm,
            angle_degrees=angle_degrees,
            length_mm=length_mm,
            expected_sha256=expected_hash,
        )
        row["x"] = updated["x"]
        row["y"] = updated["y"]
        row["angle"] = updated["angle"]
        row["length"] = updated["length"]
        expected_hash = updated["sha256"]

        # KiCad owns the loaded project library cache. Reload it in the bounded
        # worker rather than making an IPC round-trip from the editor GUI thread.
        _launch(["reload-facade-library", project_file])
        identity = (str(record.path), record.manifest["block_id"], record.manifest["revision"])
        _saved_facades[identity] = (editor.path(), catalog_path)
        if _selected and _selected.path == record.path:
            _refresh_details(reload=True)


def _parameter_details(existing=None):
    """Collect a declaration as a single unit before changing the schema."""
    from kicad_blocks.model import PARAMETER_TYPES

    fields = [
        ("name", "Name", "Parameter identifier, for example GAIN", []),
        ("type", "Type", "Expected value type", [(kind, kind.capitalize()) for kind in PARAMETER_TYPES]),
        ("default", "Default", "Used when there is no override", []),
        ("description", "Description", "Optional summary", []),
    ]
    return _ui.form("Block parameter", "",
                    fields, existing or {"type": "string"}, "Use parameter")


def _manage_parameters(record):
    """Add, edit and remove typed parameter declarations without invalidating profiles."""
    index = 0
    while True:
        parameters = [dict(item) for item in record.manifest.get("parameters", [])]
        targets = list(range(len(parameters)))
        action, index = _ui.manage(
            f"Parameters — {record.name}", ["Parameter", "Type", "Default", "Description"],
            [[p["name"], p["type"], str(p["default"]), p.get("description") or ""] for p in parameters],
            [("add", "Add parameter…", [-1]), ("edit", "Edit…", targets), ("remove", "Remove…", targets)], index,
        )
        if action == "add":
            parameter = _parameter_details()
            if parameter is None:
                continue
            index = len(parameters)
            parameters.append(parameter)
        elif not 0 <= index < len(parameters):
            return record
        elif action == "edit":
            edited = _parameter_details(parameters[index])
            if edited is None:
                continue
            parameters[index] = edited
        elif action == "remove":
            if not _ui.confirm(
                f"Remove parameter {parameters[index]['name']}? Profiles that override it prevent removal."
            ):
                continue
            parameters.pop(index)
        else:
            return record

        record = plugin._save_block_parameters(
            record,
            parameters,
            expected_revision=record.manifest["revision"],
            expected_block_id=record.manifest["block_id"],
            expected_version=int(record.manifest["version"]),
        )
        _refresh_record(record)


def _selector(raw):
    value = raw.strip()
    if not value or value.casefold() in {"default", "base"}:
        raise ValueError("Enter a non-empty selector other than Base or Default.")
    return value


def _open_circuit(record, index):
    if record is None or not 0 <= index < len(_circuits(record)):
        raise ValueError("Select an implementation to open.")
    value, _, _ = _circuits(record)[index]
    _dispatch("implementation" if value else "base-implementation", value or "", record=record)


def _manage_implementations():
    """Manage exact source files independently of the default used by KB_VARIANT."""
    if _selected is None:
        raise ValueError("Choose a block in the native library browser first.")

    record = _selected
    selected = 0
    while True:
        variants = [dict(item) for item in record.manifest.get("variants", [])]
        default = record.manifest.get("default_variant")
        circuits = _circuits(record)
        named = [i for i, (value, _, _) in enumerate(circuits) if value]
        action, selected = _ui.manage(
            f"Implementations — {record.name}", ["Selector", "Use", "Schematic file"],
            [[name or "Base", "Default" if active else "", filename] for name, filename, active in circuits],
            [("add", "Add…", [-1]), ("open", "Open schematic", list(range(len(circuits)))),
             ("default", "Set default", [i for i, row in enumerate(circuits) if not row[2]]),
             ("rename", "Rename…", named), ("replace", "Replace…", named), ("remove", "Remove…", named),
             ("parameters", "Parameters…", [-1])], selected,
        )
        if not action:
            return
        if action == "parameters":
            record = _manage_parameters(record)
            continue
        if action == "add":
            choices = [("file", "Import a schematic…"), ("blank", "Blank schematic")]
            choices.extend((str(i), f"Copy of {name or 'Base'}") for i, (name, _, _) in enumerate(circuits))
            fields = [
                ("value", "Selector", "Unique KB_VARIANT value", []),
                ("source", "Start from", "Choose a file, an empty schematic or a copy", choices),
            ]
            result = _ui.form("Add implementation", "Choose a unique selector for KB_VARIANT.",
                              fields, {"source": "file"}, "Add")
            if result is None:
                continue
            value = _selector(result["value"])
            kind = result["source"]
            temporary = None
            if kind == "file":
                source = _ui.file_dialog("Choose implementation schematic",
                                         "KiCad schematics (*.kicad_sch)|*.kicad_sch", "")
                if not source:
                    continue
            elif kind == "blank":
                temporary = plugin._new_blank_schematic_source()
                source = str(temporary)
            else:
                source = str(plugin.block_asset(record, circuits[int(kind)][1], ".kicad_sch"))
            try:
                variants.append({"value": value, "source": source})
                record = _save_implementation_variants(record, variants, default)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            selected = next(i for i, row in enumerate(_circuits(record)) if row[0] == value)
            if kind != "file":
                _open_circuit(record, selected)
                return
            continue

        if not 0 <= selected < len(circuits):
            raise ValueError("Select an implementation.")
        old, filename, active = circuits[selected]
        if action == "open":
            _open_circuit(record, selected)
            return
        if action == "default":
            record = _save_implementation_variants(record, variants, old)
            selected = 0
            continue
        if old is None:
            raise ValueError("The base implementation can be edited in Schematic Editor.")
        index = next(i for i, item in enumerate(variants) if item["value"] == old)
        if action == "rename":
            accepted, value = _ui.prompt("Rename implementation selector", "New KB_VARIANT value", old)
            if not accepted:
                continue
            variants[index]["value"] = _selector(value)
            if active:
                default = variants[index]["value"]
        elif action == "replace":
            source = _ui.file_dialog("Replace implementation schematic",
                                     "KiCad schematics (*.kicad_sch)|*.kicad_sch", str(record.path / filename))
            if not source or not _ui.confirm(f"Replace the contents of {filename} with {source}?"):
                continue
            variants[index]["source"] = source
        elif action == "remove":
            warning = " Base will become the default." if active else ""
            if not _ui.confirm(f"Remove {old} and its schematic {filename}?{warning} "
                               "Profiles that use this selector prevent removal."):
                continue
            variants.pop(index)
            if active:
                default = None
        else:
            return
        record = _save_implementation_variants(record, variants, default)


def _library_manager_state():
    """Build copied rows and permissions for the native registered-library table."""

    roots = [Path(path).expanduser().resolve() for path in plugin.configured_library_roots()]
    default_root = Path(plugin.default_library_root()).expanduser().resolve()
    environment_value = os.environ.get("KICAD_BLOCKS_LIBRARY")
    environment_root = (
        Path(environment_value).expanduser().resolve()
        if environment_value else None
    )
    rows = []
    for path in roots:
        role = (
            "Environment override"
            if path == environment_root
            else "Default"
            if path == default_root
            else "Registered"
        )
        try:
            block_count = str(len(plugin.list_blocks(path)))
        except (OSError, ValueError):
            block_count = "Unavailable"
        fixed = path == environment_root
        try:
            version = packages.read_package(path)[0].get("version", "—")
        except (OSError, ValueError):
            version = "Check TOML"
        rows.append((
            path.name or str(path),
            version,
            block_count,
            role,
            str(path),
            not fixed,
            not fixed and len(roots) > 1,
            not fixed and environment_root is None and path != default_root,
        ))
    return rows, roots, environment_root


def _refresh_library_manager(selected_path=None):
    """Refresh copied library rows without changing the modeless dialog's target."""

    if _ui is None:
        return
    if selected_path is None:
        selected_path = _ui.library_manager_selection()
    rows, roots, _environment_root = _library_manager_state()
    valid_paths = {str(path) for path in roots}
    selected = str(Path(selected_path).expanduser().resolve()) if selected_path else ""
    if selected not in valid_paths:
        selected = ""
    _ui.library_manager_rows(rows, selected)


def _refresh_library_catalog(selected_path=None):
    """Reload the browser after a repository-root change and keep the query stable."""

    _records[:] = plugin._list_library_records()
    _search(_search_query, reload=True)
    _refresh_library_manager(selected_path)


def _open_library_manager():
    """Show the modeless native library-root manager owned by the active editor."""

    if _ui is None:
        return
    _ui.show_library_manager()
    _refresh_library_manager(plugin.default_library_root())


_PACKAGE_ACTIONS = ("clone-library", "install-dependencies", "update-dependencies")


def _restore_packages():
    """Fetch missing or changed requirements on browser open or refresh, never on a search event."""
    busy = {entry[3][1] for entry in _workers if entry[3][0] in _PACKAGE_ACTIONS}
    for path in plugin.configured_library_roots():
        if str(path) not in busy and packages.needs_install(Path(path)):
            _launch(["install-dependencies", str(path), {}])


def _start_package(action, path, **request):
    if any(entry[3][0] in _PACKAGE_ACTIONS for entry in _workers):
        raise ValueError("Wait for the current package operation to finish.")
    _launch([action, str(path), request])


def _add_git_library():
    accepted, value = _ui.prompt("Add block library from Git", "HTTPS URL of a trusted Git repository", "")
    if not accepted:
        return
    url = packages.check_source(value.strip())
    name = url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git")
    if not name or name in (".", "..") or ":" in name:
        raise ValueError("Use a repository URL ending in a folder name.")
    parent = _ui.directory_dialog(f"Create {name} and install its dependencies in…", "")
    if parent:
        _start_package("clone-library", Path(parent).expanduser().resolve() / name, url=url, register=True)


def _library_dependencies(value):
    from kicad_blocks.dependency_editor import ManifestEditor

    path = Path(value).resolve()
    if path not in plugin.configured_library_roots() or not path.is_dir():
        raise ValueError("Choose an existing registered library.")
    manifest = path / packages.MANIFEST
    if manifest.is_symlink() or (manifest.exists() and manifest.stat().st_size > 200_000):
        raise ValueError("Choose a local manifest smaller than 200 KB.")
    previous = manifest.read_text(encoding="utf-8") if manifest.exists() else None
    status = ""
    initial = previous if previous is not None else packages.manifest_template(path)
    draft = _package_drafts.pop(path, None)
    if draft and draft[0] == previous:
        initial = draft[1]
        status = "Unsaved requirements from the previous attempt."
    while True:
        action, content = _ui.package_dialog(path.name, initial, status, ManifestEditor(path))
        if action != "link":
            break
        initial = content
        selected = _ui.directory_dialog("Link a local block library", str(path.parent))
        if selected:
            try:
                initial = packages.link_folder(path, content, selected)
            except (OSError, ValueError) as error:
                _ui.error(str(error))
    if action in ("install", "update"):
        _package_drafts[path] = (previous, content)
        _start_package(action + "-dependencies", path, manifest=content, original=previous)


def _finish_package(path, request):
    if "manifest" in request:
        _package_drafts.pop(path, None)
    if request.get("replace"):
        _replace_library(Path(request["replace"]), path)
        return
    if request.get("register"):
        add_library_root(path)
    _refresh_library_catalog(path)


def _manage_library_add():
    """Register an existing folder selected using an editor-owned native dialog."""

    selected = _ui.directory_dialog("Add existing block library folder", "")
    if not selected:
        return
    path = Path(selected).expanduser().resolve()
    if (path / packages.MANIFEST).is_file():
        _start_package("install-dependencies", path, register=True)
        return
    add_library_root(path)
    _refresh_library_catalog(path)


def _manage_library_create():
    """Create and register a new library folder, rolling it back on registration failure."""

    parent_folder = _ui.directory_dialog("Choose where to create the new library", "")
    if not parent_folder:
        return
    accepted, raw_name = _ui.prompt(
        "Create block library",
        "Name for the new library folder:",
        "",
    )
    if not accepted:
        return
    name = str(raw_name).strip()
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or Path(name).is_absolute()
    ):
        raise ValueError("Enter a single folder name without a path.")

    target = Path(parent_folder).expanduser().resolve() / name
    target.mkdir(parents=False, exist_ok=False)
    try:
        packages.init(target)
        add_library_root(target)
    except Exception:
        # Only remove files generated while creating this new folder.
        try:
            for filename in (packages.MANIFEST, ".gitignore"):
                (target / filename).unlink(missing_ok=True)
            target.rmdir()
        except OSError:
            pass
        raise
    _refresh_library_catalog(target)


def _manage_library_change(old_value):
    """Replace one registered folder while preserving its default role and rollback behavior."""

    old_path = Path(old_value).expanduser().resolve()
    roots = [Path(path).expanduser().resolve() for path in plugin.configured_library_roots()]
    if old_path not in roots:
        raise ValueError("The selected library is no longer registered. Refresh the manager.")
    environment_value = os.environ.get("KICAD_BLOCKS_LIBRARY")
    environment_root = (
        Path(environment_value).expanduser().resolve()
        if environment_value else None
    )
    if old_path == environment_root:
        raise ValueError("This library is fixed by KICAD_BLOCKS_LIBRARY and cannot be changed here.")

    selected = _ui.directory_dialog(
        "Choose the replacement registered folder",
        str(old_path.parent),
    )
    if not selected:
        return
    new_path = Path(selected).expanduser().resolve()
    if new_path == old_path:
        return

    if (new_path / packages.MANIFEST).is_file():
        _start_package("install-dependencies", new_path, replace=str(old_path))
        return
    _replace_library(old_path, new_path)


def _replace_library(old_path, new_path):
    roots = [Path(path).expanduser().resolve() for path in plugin.configured_library_roots()]
    environment_value = os.environ.get("KICAD_BLOCKS_LIBRARY")
    environment_root = Path(environment_value).expanduser().resolve() if environment_value else None
    if old_path not in roots or old_path == environment_root:
        raise ValueError("The library registration changed while resolving dependencies.")
    registered_before = set(roots)
    was_default = environment_root is None and old_path == Path(
        plugin.default_library_root()
    ).expanduser().resolve()
    default_changed = False
    try:
        add_library_root(new_path)
        if was_default:
            set_library_root(new_path)
            default_changed = True
        remove_library_root(old_path)
    except (OSError, ValueError):
        if default_changed:
            try:
                set_library_root(old_path)
            except (OSError, ValueError):
                pass
        if new_path not in registered_before:
            try:
                remove_library_root(new_path)
            except (OSError, ValueError):
                pass
        raise
    _refresh_library_catalog(new_path)


def _manage_library_remove(value):
    """Unregister a library without deleting its files or removing the last root."""

    path = Path(value).expanduser().resolve()
    roots = [Path(item).expanduser().resolve() for item in plugin.configured_library_roots()]
    if path not in roots:
        raise ValueError("The selected library is no longer registered. Refresh the manager.")
    environment_value = os.environ.get("KICAD_BLOCKS_LIBRARY")
    environment_root = (
        Path(environment_value).expanduser().resolve()
        if environment_value else None
    )
    if path == environment_root:
        raise ValueError("This library is fixed by KICAD_BLOCKS_LIBRARY and cannot be removed here.")
    if len(roots) <= 1:
        raise ValueError("At least one functional-block library must remain registered.")
    if not _ui.confirm(
        f"Unregister {path.name}? Its files remain on disk, but its blocks will no longer "
        "appear in the browser."
    ):
        return
    remove_library_root(path)
    _refresh_library_catalog("")


def _manage_library_default(value):
    """Make one registered library the default unless an environment override is active."""

    path = Path(value).expanduser().resolve()
    roots = [Path(item).expanduser().resolve() for item in plugin.configured_library_roots()]
    if path not in roots:
        raise ValueError("The selected library is no longer registered. Refresh the manager.")
    if os.environ.get("KICAD_BLOCKS_LIBRARY"):
        raise ValueError(
            "The default library is fixed by KICAD_BLOCKS_LIBRARY and cannot be changed here."
        )
    set_library_root(path)
    _refresh_library_catalog(path)


def _creation_form(review):
    """The first worker extracted a candidate without registering or copying it."""
    from types import SimpleNamespace

    from kicad_blocks.model import normalize_parameters, normalize_profiles

    source = review["source"]
    roots = review["roots"]
    pins = ", ".join(f"{p['name']} ({p['electrical_type']})" for p in source["pins"])
    fields = [
        ("name", "Block name", "Use a unique name in this library.", []),
        ("root", "Destination", "Registered library folder", [(p, p) for p in roots]),
        ("description", "Description", "Optional summary", []),
    ]
    values = _ui.form(
        "Create block", f"{source['kind'].capitalize()} · {source['file']}\n\nFacade pins\n{pins}",
        fields, {"root": roots[0], "name": review["name"]}, "Continue",
    )
    if values is None:
        return None
    parameters, profiles = [], []
    while True:
        actions = ["Create and edit facade in Symbol Editor", "Create with generated facade", "Add typed parameter…"]
        if parameters:
            actions.append("Add configuration profile…")
        index = _ui.choose(
            "Create block",
            f"{values['name']} · {len(parameters)} parameters · {len(profiles)} profiles",
            actions,
        )
        if index < 0:
            return None
        if index in (0, 1):
            return dict(values, source=source, parameters=parameters, profiles=profiles, edit_facade=index == 0)
        if index == 2:
            parameter = _parameter_details()
            if parameter:
                parameters = normalize_parameters([*parameters, parameter])
        elif index == 3:
            profile = _profile_details(SimpleNamespace(manifest={"parameters": parameters}))
            if profile:
                profiles = normalize_profiles([*profiles, profile], parameters, [], [])


def _board_form(rows):
    """Map ports separately so net names containing punctuation survive intact."""
    chosen = _ui.file_dialog("Choose project board", "KiCad PCB (*.kicad_pcb)|*.kicad_pcb", "")
    if not chosen:
        return None
    board = Path(chosen)
    from kicad_blocks.sexpr import _all, parse_sexpr

    try:
        # KiCad boards can have numbered or name-only net declarations.
        nets = {str(node[-1]) for node in _all(parse_sexpr(board.read_text(encoding="utf-8")), "net")
                if len(node) >= 2 and str(node[-1])}
    except (OSError, ValueError):
        # The checked import still validates the file before writing anything.
        nets = set()
    net_options = [(name, name) for name in sorted(nets, key=str.casefold)]
    entries = []
    summary = []
    for row in rows:
        options = [(str(i), layout["label"]) for i, layout in enumerate(row["layouts"])]
        fields = [
            ("layout", "Layout", "Stored board to import", options),
            ("x", "Anchor X (mm)", "Origin in the stored layout", []),
            ("y", "Anchor Y (mm)", "Origin in the stored layout", []),
            ("angle", "Rotation (°)", "Counterclockwise", []),
        ]
        initial = {"layout": str(row["preferred"]) if row["preferred"] is not None else "",
                   "x": "0", "y": "0", "angle": "0"}
        for i, pin in enumerate(row["pins"]):
            fields.append((f"net-{i}", pin, "Choose a board net or type a new name", net_options))
            initial[f"net-{i}"] = pin
        entry = _ui.form(
            f"PCB layout · {row['reference']} · {board.name}", "",
            fields, initial, "Review" if len(entries) + 1 == len(rows) else "Next",
        )
        if entry is None:
            return None
        if entry["layout"] not in dict(options):
            raise ValueError(f"Choose a layout for {row['reference']}.")
        entries.append(entry)
        for i, pin in enumerate(row["pins"]):
            summary.append([row["reference"], dict(options)[entry["layout"]],
                            f"{entry['x']}, {entry['y']}", entry["angle"], pin, entry[f"net-{i}"]])
    output = _ui.save_board(str(board.with_name(board.stem + "_blocks.kicad_pcb")))
    if not output or not _ui.review(
        "Review PCB layouts", f"Create a separate board copy of {board.name} at {output}",
        ["Ref", "Layout", "Anchor (mm)", "Angle (°)", "Pin", "Board net"], summary, "Create copy",
    ):
        return None
    return {"board": str(board), "output": output, "entries": entries, "review": rows}


def _choose_record(records):
    """Select by original row identity, including when names collide or results are filtered."""
    if not records:
        raise ValueError("Register a library with at least one block first.")
    initial = next((i for i, record in enumerate(records)
                    if _selected and record.path == _selected.path), 0)
    action, index = _ui.manage(
        "Choose a library block", ["Block", "Library", "Description", "Folder"],
        [[r.name, r.path.parent.name, r.manifest.get("description") or "", str(r.path)] for r in records],
        [("select", "Select block", list(range(len(records))))], initial,
    )
    return records[index] if action == "select" and 0 <= index < len(records) else None


def _catalog_target():
    return _selected if _selected is not None else _choose_record(plugin._list_library_records())


def _catalog_report(action):
    record = _catalog_target()
    if record:
        output = _ui.output(action == "recursive-bom")
        if output:
            _dispatch(action, output, record=record)


def on_command(action, value=""):
    """Handle a native menu, search, list or button event on the owning GUI thread.

    Native callbacks enter this subinterpreter synchronously. Catalog reads
    and UI updates stay here; operations that talk back to KiCad are handed to
    the one-shot IPC worker to avoid blocking the editor's GUI/IPC server.
    """
    global _selected, _layout_manager_target, _library_scope, _library_filter
    if _ui is None:
        return
    try:
        if action in ("manage-profiles", "manage-parameters", "manage-implementations",
                      "manage-layouts", "edit-facade-pins") and _selected is not None:
            packages.require_editable(_selected.path.parent)
        if action == "tick":
            _poll_symbol_editor()
            if _inspector:
                _inspector.tick(kua.current_editor)
            _poll_workers()
        elif action in ("symbol-properties", "selected-block"):
            if not _inspector or _inspector.pending:
                raise ValueError("Wait for the current block operation to finish.")
            editor = kua.current_editor
            _inspector.tick(editor)
            if (not _inspector.current or not _inspector.model or _inspector.model.get("unavailable")
                    or properties.target(editor, editor.selection()) != _inspector.current):
                raise ValueError("This block cannot be resolved. Check the source in Properties.")
            if value == "local-copy":
                value = "synchronize-local-copy" if _inspector.model["local"] else "make-local-copy"
            on_command(value)
        elif action in ("save-project-symbol", "revert-project-symbol"):
            _symbol_command("save" if action == "save-project-symbol" else "revert")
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
                _search("", reset=True)
        elif action in ("draft", "defaults", "apply", "revert", "reread", "review", "open-board") or (_inspector and _inspector.model and action in (
            "open-implementation", "make-local-copy", "synchronize-local-copy", "recursive-bom", "recursive-erc"
        )):
            _inspector.command(action, value)
        elif action in ("make-local-copy", "synchronize-local-copy"):
            raise ValueError("Select a block and wait for its Properties to load first.")
        elif action in ("recursive-bom", "recursive-erc"):
            if kua.current_editor.selection():
                raise ValueError("Select a single block or clear the selection to run a library report.")
            _catalog_report(action)
        elif action == "validate-libraries":
            directory = _ui.output(False)
            if directory:
                _launch([action, directory])
        elif action in ("library-symbol", "library-implementations", "library-layouts",
                        "library-parameters", "library-profiles"):
            records = plugin._list_library_records()
            record = _choose_record(records)
            if record:
                _records[:] = records
                _selected = record
                _ui.show_browser()
                _ui.clear_search()
                _search("", reset=True)
                on_command("catalog-symbol" if action == "library-symbol" else action.replace("library-", "manage-"))
        elif action == "preview-implementation":
            _open_circuit(_selected, int(value))
        elif action == "edit-symbol":
            _edit_selected_symbol()
        elif action in ("edit-facade", "catalog-symbol"):
            if _selected is None:
                raise ValueError("Choose a block first.")
            _edit_library_facade(_selected)
        elif action == "manage-parameters":
            if _selected is None:
                raise ValueError("Choose a block first.")
            _manage_parameters(_selected)
        elif action == "manage-implementations":
            _manage_implementations()
        elif action == "edit-facade-pins":
            if _symbol_edits and _ui.symbol_editor_open():
                raise ValueError("Finish your Symbol Editor edits and close it before using the pin table.")
            _manage_facade_geometry()
        elif action == "manage-profiles":
            _manage_profiles()
        elif action == "manage-layouts":
            _open_layout_manager()
        elif action == "manage-layout-add":
            _manage_layout_add()
        elif action == "manage-layout-open":
            _dispatch("layout", value, record=_layout_manager_record())
        elif action == "manage-layout-remove":
            _manage_layout_remove(value)
        elif action == "manage-layout-default":
            _manage_layout_default(value)
        elif action == "manage-layout-assign":
            _manage_layout_assign(value)
        elif action == "manage-layout-close":
            _layout_manager_target = None
            _ui.close_layout_manager()
        elif action == "manage-library":
            _restore_packages()
            _records[:] = plugin._list_library_records()
            _search(_ui.show_browser(), reload=True)
        elif action == "libraries":
            _open_library_manager()
        elif action == "library-git":
            _add_git_library()
        elif action == "library-dependencies":
            _library_dependencies(value)
        elif action == "library-add":
            _manage_library_add()
        elif action == "library-create":
            _manage_library_create()
        elif action == "library-change":
            _manage_library_change(value)
        elif action == "library-remove":
            _manage_library_remove(value)
        elif action == "library-default":
            _manage_library_default(value)
        elif action == "library-close":
            _ui.close_library_manager()
        elif action == "refresh":
            _restore_packages()
            _refresh_library_catalog()
        elif action == "filter-libraries":
            _library_filter = value.strip().casefold()
            _search(_search_query)
        elif action == "scope-library":
            index = int(value)
            _library_scope = _displayed_roots[index] if 0 <= index < len(_displayed_roots) else None
            _search(_search_query)
        elif action == "tree-view":
            _search(_search_query, reset=True)
        elif action == "search":
            _search(value)
        elif action == "select":
            index = int(value)
            _select(_visible[index] if 0 <= index < len(_visible) else None)
        elif action in ("publish", "publish-block"):
            target = _catalog_target()
            if target and _ui.confirm(
                f"Publish {target.name} to the shared library and refresh compatible placements? "
                "Schematic Undo cannot revert shared files."
            ):
                _dispatch("publish", value, record=target)
        else:
            _dispatch(action, value)
    except Exception as error:  # noqa: BLE001 - catch at the UI boundary.
        _live_trace(f"Command {action} failed: {error}")
        _ui.error(str(error))


def _dispatch(action, value, *, record=None):
    """Start an IPC worker with copied editor, sheet, selection and block identity.

    The worker reopens the KiCad client and revalidates the live editor state,
    selected UUIDs, library path, block ID and revision before making changes.
    This prevents an action queued during interpreter/process startup from
    silently acting on a different document or newer block revision.

    record is reserved for operations launched by a modeless manager whose
    stable target may differ from the browser's current selection.
    """
    editor = kua.current_editor
    path = editor.path()
    if not path or not Path(path).is_absolute():
        raise ValueError("Save the active document before using this command.")
    if action == "place-imported-layout":
        args = [action, path]
    else:
        args = [action, path, editor.sheet_path(), ",".join(item.uuid for item in editor.selection())]
    if action in ("place", "implementation", "base-implementation", "layout", "publish",
                  "catalog-symbol", "recursive-bom", "recursive-erc"):
        block_record = record if record is not None else _selected
        if block_record is None:
            raise ValueError("Choose a block first.")
        if action == "place" and _ui.has_schematic_tools() is True:
            if any(request[3][0] == "prepare-placement" for request in _workers):
                raise ValueError("A block is already being prepared for placement.")
            root = _ui.document_uuid()
            if not root or not args[2]:
                raise ValueError("Open a saved schematic sheet before placing a block.")
            args[0] = "prepare-placement"
            value = json.dumps([block_record.manifest["symbol_name"], root])
        if action == "layout":
            choices = plugin._layout_choices(block_record)
            if not 0 <= int(value) < len(choices):
                raise ValueError("Select a PCB layout to open.")
            value = choices[int(value)]["file"]
        args.extend([str(block_record.path), block_record.manifest["block_id"],
                     block_record.manifest["revision"], value])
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
    worker_args = list(args)
    try:
        if isinstance(worker_args[-1], dict):
            request = Path(directory.name) / "request.json"
            payload = json.dumps(worker_args[-1], ensure_ascii=False).encode("utf-8")
            if len(payload) > _WORKER_RESULT_LIMIT:
                raise ValueError("The reviewed selection is too large for one operation.")
            request.write_bytes(payload)
            worker_args[-1] = str(request)
        worker_args.extend(["--result-file", str(result_file)])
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
        if args[0] in ("validate-libraries", "recursive-erc", "recursive-bom", "publish") or isinstance(args[-1], dict):
            _ui.report(f"Working… {args[0].replace('-', ' ')}", True)


def _poll_workers():
    """Deliver completed worker results through native KUA-owned UI surfaces."""

    global _selected
    if not _workers:
        return
    pending = []
    queued_launches = []
    # A modal form can pump timer events. A consumed reply must never be
    # delivered a second time, even while the user is still in the form.
    active = _workers.copy()
    _workers.clear()
    owner = _ui
    for directory, result_file, started, args in active:
        if _ui is not owner or owner is None:
            directory.cleanup()
            continue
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

            if action in _PACKAGE_ACTIONS:
                _finish_package(Path(args[1]), args[2])
                _ui.report(result.get("message", "Library installed."), False)
                continue
            if action in ("catalog-symbol", "prepare-placement"):
                editor = kua.current_editor
                if editor.path() != args[1] or editor.sheet_path() != args[2]:
                    raise ValueError("The active project or sheet changed. Reopen the facade from its project.")
                catalog = Path(result["catalog"])
                if (not catalog.is_absolute() or not catalog.is_file()
                        or catalog.name != plugin.LIBRARY_CATALOG_NAME):
                    raise ValueError("The generated project library is missing.")
                if action == "prepare-placement":
                    name, root = json.loads(args[7])
                    if (owner.document_uuid() != root
                            or _symbol_definition_digest_from_file(catalog, name) != result["digest"]
                            or not any((str(r.path), r.manifest["block_id"], r.manifest["revision"],
                                        r.manifest["symbol_name"]) == (*args[4:7], name)
                                       for r in plugin._list_library_records())):
                        raise ValueError("The schematic or block changed while preparing placement. Try again.")
                    if not owner.place_symbol(root, args[2], plugin.LIBRARY_NICKNAME, name, str(catalog)):
                        raise ValueError("KiCad could not start placement. Finish the active tool and check the library.")
                else:
                    _open_project_symbol(args[7], catalog, args[4:7])
                continue
            if "create_review" in result or "board_review" in result:
                request = (_creation_form(result["create_review"]) if "create_review" in result
                           else _board_form(result["board_review"]))
                if request is not None:
                    queued_launches.append([*args[:4], request])
                continue
            if result.get("message"):
                _ui.report(result["message"], False)
            if result.get("board") and _ui.confirm("Open the generated copy in PCB Editor?"):
                queued_launches.append(["open-copy", *args[1:4], {"board": result["board"], "hash": result["hash"]}])
            if action == "publish":
                _refresh_library_catalog()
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
                identity = (result["created"], result["block_id"], result["revision"])
                created = next((r for r in _records if (
                    str(r.path), r.manifest["block_id"], r.manifest["revision"]) == identity), None)
                if created is None:
                    raise ValueError("The new block changed or its library was removed. Refresh the library.")
                if kua.current_editor.path() != args[1] or kua.current_editor.sheet_path() != args[2]:
                    raise ValueError("Block created. Return to the original project to edit its facade.")
                _selected = created
                _ui.show_browser()
                _ui.clear_search()
                _search("", reload=True, reset=True)
                if isinstance(args[-1], dict) and args[-1].get("edit_facade"):
                    catalog = Path(result["catalog"])
                    name = created.manifest["symbol_name"]
                    if (not catalog.is_absolute() or catalog.name != plugin.LIBRARY_CATALOG_NAME
                            or not catalog.is_file()
                            or _symbol_definition_digest_from_file(catalog, name) != created.manifest["catalog_symbol_hash"]):
                        raise ValueError("Block created. Its project facade changed. Review it in the library.")
                    try:
                        _open_project_symbol(name, catalog, identity)
                    except ValueError as exc:
                        raise ValueError(f"Block created. {exc} Retry with Edit facade in the library.") from exc
        except Exception as error:  # noqa: BLE001 - malformed worker replies stay in the native UI boundary.
            if _ui is not None:
                _ui.error(str(error))
        finally:
            directory.cleanup()

    if owner is not _ui or _ui is None:
        for directory, *_ in pending:
            directory.cleanup()
        return
    _workers.extend(pending)
    for arguments in queued_launches:
        _launch(arguments)
    _ui.report("", bool(_workers))
    if _workers:
        _ui.schedule(80)
