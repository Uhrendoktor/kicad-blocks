"""In-process Python entry point for KiCad Blocks' KUA native extension.

KUA imports this module in the editor process. The C++ binding owns the
wxWidgets menu and browser, while KUA invokes editor and UI callbacks on the
owning GUI thread. Catalog records and selected Python objects stay in this
process. Commands that need KiCad's IPC server are launched in a separate
worker process and receive serialized document, sheet, selection, and block
identities rather than Python objects or native window handles.

This boundary is deliberate: the GUI thread must not synchronously call the
IPC server that it also needs to keep responsive.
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
    """Store the C++ UI and worker-launch facade supplied by KUA.

    The native object is valid for this editor instance. It provides the
    wxWidgets-backed Editor surface and starts one-shot IPC worker processes;
    it is not the KiCad IPC client.
    """
    global _native
    _native = native


def on_editor_created():
    """Install the Blocks menu for a supported editor and sync its selection.

    Schematic Editor receives the block-library and maintenance commands.
    PCB Editor receives only the imported-layout placement command. The
    returned native Editor owns the menu/browser lifecycle for this editor.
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
    """Update native command availability from the current editor selection.

    Only the counts and the single-sheet predicate are sent to C++; no
    schematic objects or UUIDs are retained by the native UI.
    """
    if _ui is None:
        return
    editor = kua.current_editor
    items = editor.selection()
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")


def on_editor_reset():
    """Close editor-owned UI and discard per-editor catalog/selection state.

    KUA may call this when an editor is reset or shut down. Closing the
    native facade also detaches its menu from the frame when that frame is
    still alive.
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
    """Update the browser's detail pane for one library record.

    The selected record remains a Python-side object. Only plain strings and
    variant/layout labels are copied to the native browser controls.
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
    """Filter the loaded library snapshot and preserve the preferred choice.

    Filtering is local and does not access KiCad's IPC server. The preferred
    selection is refreshed in the details panel after the native result list
    has been updated.
    """
    _visible[:] = plugin._filter_library_records(_records, query)
    selected = plugin._preferred_library_selection(_visible, _selected)
    _ui.results([f"{r.name}  ·  {r.path.parent.name}" for r in _visible],
                _visible.index(selected) if selected else -1)
    _select(selected)


def on_command(action, value=""):
    """Handle a native UI event on the owning editor's GUI thread.

    Library discovery and search are local filesystem operations. Editor
    commands are serialized by _dispatch() and delegated to another process
    so that this callback never waits on the editor's own IPC server. Errors
    are reported at the UI boundary instead of escaping through wx events.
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
    """Serialize an editor action and launch its one-shot IPC worker.

    The hand-off contains the absolute document path, active sheet path and
    selected item UUIDs. Catalog actions additionally carry the selected
    block path, stable block ID, revision and chosen asset. The worker
    revalidates these values after startup; no live editor or model object is
    shared across the process boundary.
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
