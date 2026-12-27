"""Per-editor KUA entry point for the Functional Block Library.

KUA imports this module in the editor's embedded-Python interpreter. The native
binding owns the wxWidgets menu, browser and their callbacks; this module owns
the per-editor library records, filtering and selected-record identity.

All UI callbacks run on the owning KiCad GUI thread. Keep editor operations
short: capture the active file, full sheet-instance path, selected UUIDs and
selected block revision, then launch native.launch_worker(). The worker has a
separate interpreter and official KiCad IPC client; never wait synchronously
for that worker from the GUI thread. Only copied strings and stable identifiers
cross that process boundary. Reset and shutdown must close the native UI and
drop editor-scoped records before the KUA interpreter is torn down.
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
    """Retain the KUA native binding for this editor's interpreter instance.

    The binding object is interpreter-local. It must not be shared with a
    different editor or retained by the separate IPC worker.
    """
    global _native
    _native = native


def on_editor_created():
    """Attach the native menu/browser to a supported schematic or PCB editor.

    The native Editor object is scoped to the current KUA editor. The initial
    selection snapshot immediately sets menu enablement; no selected KiCad
    object pointers are stored by the Python controller.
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
    """Update menu availability from the current copied selection snapshot.

    Selection class names and UUIDs are read only for this callback. The native
    view receives counts and a sheet-selection flag rather than model objects.
    """
    if _ui is None:
        return
    editor = kua.current_editor
    items = editor.selection()
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")


def on_editor_reset():
    """Release editor UI and cached library state before editor/interpreter reset.

    close() is idempotent on the C++ side. Clearing the records prevents stale
    block selections from being reused by a later editor lifecycle.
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
    """Set the selected library record and send only its display data to wx.

    The record remains owned by this interpreter. Implementation and layout
    choices are resolved from the current manifest; the native browser receives
    labels and summary text, not the record or a KiCad object.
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
    """Filter the interpreter-owned library snapshot and preserve selection identity.

    The preferred selection helper keeps the current record when it remains in
    the filtered result; otherwise it selects the model's preferred first match.
    """
    _visible[:] = plugin._filter_library_records(_records, query)
    selected = plugin._preferred_library_selection(_visible, _selected)
    _ui.results([f"{r.name}  ·  {r.path.parent.name}" for r in _visible],
                _visible.index(selected) if selected else -1)
    _select(selected)


def on_command(action, value=""):
    """Handle a native menu, search, list or button event on the owning GUI thread.

    Refresh/add-library actions update the interpreter-local catalog; search and
    row-selection events only update the view. Other actions are serialized for
    the separate IPC worker. Exceptions are converted to a native error dialog
    at this UI boundary so they do not escape the callback into wx/KUA.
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
    """Capture an editor-scoped request and launch the independent IPC worker.

    Schematic requests include the active file, full sheet-instance path and
    selected item UUIDs. Catalog actions additionally carry the selected block
    folder, block ID and manifest revision so the worker can reject stale
    browser state before making changes. No KiCad IPC call runs on this thread.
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
