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


def on_selection_changed():
    """Refresh menu enablement from copied identities in the active selection.

    Selection items are snapshots supplied by KUA. They are read on the
    owning editor thread and are never retained as native object references.
    """
    if _ui is None:
        return
    editor = kua.current_editor
    items = editor.selection()
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")


def on_canvas_input(event):
    """Open the native Blocks context menu on schematic right-click.

    The menu operates on the editor's current selection or current sheet. It
    deliberately does not infer a clicked object from geometric GAL candidates:
    KUA does not yet expose KiCad's authoritative visible/topmost hit-test.
    Other events and PCB input continue through KiCad's normal canvas handling.
    """
    if _ui is None or kua.current_editor.kind() != kua.EditorKind.schematic:
        return False
    if event.event_kind != kua.CanvasEventKind.right_up:
        return False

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
    return bool(_ui.popup_context_menu(commands, event.screen_x, event.screen_y))


def on_editor_reset():
    """Detach native UI and discard this editor's Python-side record snapshot.

    KUA invokes this before editor-scoped state is reset. Closing the native
    binding detaches and destroys its AUI pane before the host reclaims the
    editor's child-window tree.
    """
    global _ui, _selected
    if _ui is not None:
        _ui.close()
        _ui = None
    _records.clear()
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
    if _ui is None:
        return
    try:
        if action in ("manage-library", "refresh", "add-library"):
            if action == "add-library":
                add_library_root(Path(value))
            _records[:] = plugin._list_library_records()
            _search(_ui.show_browser())
        elif action == "search":
            _search(value)
        elif action == "select":
            index = int(value)
            if 0 <= index < len(_visible):
                _select(_visible[index])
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
