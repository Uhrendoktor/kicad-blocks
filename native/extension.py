"""KUA imports this module once per editor. It is the only Python plugin entry.

The native binding owns windows and calls on_command on the editor thread.
Only copied document and block identities cross into the IPC worker.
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
    global _native
    _native = native


def on_editor_created():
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
    if _ui is None:
        return
    editor = kua.current_editor
    items = editor.selection()
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")


def on_editor_reset():
    global _ui, _selected
    if _ui is not None:
        _ui.close()
        _ui = None
    _records.clear()
    _visible.clear()
    _selected = None


shutdown = on_editor_reset


def _select(record):
    global _selected
    _selected = record
    if record is None:
        _ui.details("No matching blocks. Add a library or change the search.", [], [])
        return
    manifest = record.manifest
    summary = "\n\n".join(filter(None, (
        record.name, manifest.get("description"), plugin._block_overview_text(record),
        f"Library · {record.path.parent.name}\nVersion {manifest['version']}  ·  {manifest['revision'][:12]}",
    )))
    default = manifest.get("default_variant")
    variants = [item["value"] for item in manifest.get("variants", []) if item["value"] != default]
    layouts = [item.get("name") or item["file"] for item in plugin._layout_choices(record)]
    _ui.details(summary, [f"Default · {default}" if default else "Default", *variants], layouts)


def _search(query):
    _visible[:] = plugin._filter_library_records(_records, query)
    selected = plugin._preferred_library_selection(_visible, _selected)
    _ui.results([f"{r.name}  ·  {r.path.parent.name}" for r in _visible],
                _visible.index(selected) if selected else -1)
    _select(selected)


def on_command(action, value=""):
    """Handle a native menu, search, list or button event on the owning GUI thread."""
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
