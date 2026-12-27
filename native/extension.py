"""Per-editor Python entry for the native KiCad Blocks extension.

KUA imports this module into the plugin's editor-scoped subinterpreter. The
C++ binding owns the menu, dockable wxWidgets pane and native event callbacks.
This module owns only Python catalog records and business-layer references.
The native IPC worker runs separately because the active editor must remain
free to answer its own KiCad IPC requests; only copied document, selection,
and block-revision identities cross that process boundary.
"""

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path

import kua
from kicad_blocks import plugin
from kicad_blocks.model import normalize_parameters
from kicad_blocks.repository import add_library_root

_ui = None
_records = []
_visible = []
_selected = None
_properties_request = None
_properties_context = None
_properties_schema = {}
_properties_last_rows = []
_configuration_write_pending = False

_KICAD_TEXT_VARIABLE = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")


def _cleanup_abandoned_configuration_results():
    """Remove only stale request files left after a KiCad editor was closed."""
    temporary = Path(tempfile.gettempdir()).resolve()
    expiry = time.time() - 24 * 60 * 60
    try:
        for path in temporary.glob("kicad-blocks-instance-config-*.json*"):
            try:
                if path.parent.resolve() == temporary and path.is_file() and path.stat().st_mtime < expiry:
                    path.unlink()
            except OSError:
                continue
    except OSError:
        return


def initialize(native):
    """Store the plugin-specific C++ binding for this editor's interpreter.

    KUA calls this once before editor lifecycle notifications. The supplied
    binding is interpreter-local; it is not shared with other editor instances.
    """
    global _native
    _native = native
    _cleanup_abandoned_configuration_results()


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
    _ui = _native.Editor(on_command, on_property_changing, commands)
    on_selection_changed()


def _validate_property_change(property_name, proposed_value):
    """Validate a proposed PropertyGrid value using only the cached block schema."""
    if _configuration_write_pending or _properties_context is None:
        return False
    schema = _properties_schema.get(property_name)
    if not schema or not isinstance(proposed_value, str):
        return False
    value = proposed_value.strip()
    if len(value.encode("utf-8")) > 512 or "\n" in value or "\r" in value:
        return False

    kind = schema.get("kind")
    choices = schema.get("choices", [])
    if kind == "variant":
        if value == "":
            return True
        declared = isinstance(choices, list) and value.casefold() in {
            item.casefold() for item in choices if isinstance(item, str)
        }
        # Valid KiCad text-variable references are resolved by the revision-
        # checked worker, which has project/sheet context. Never perform IPC
        # or text-variable expansion in this synchronous GUI-thread callback.
        return declared or bool(_KICAD_TEXT_VARIABLE.search(value))
    if kind in {"profile", "layout"}:
        if value == "":
            return kind == "profile"
        return isinstance(choices, list) and value.casefold() in {
            item.casefold() for item in choices if isinstance(item, str)
        }
    if kind == "parameter":
        parameter = schema.get("parameter")
        if not isinstance(parameter, dict) or parameter.get("name") != schema.get("parameter_name"):
            return False
        try:
            plugin.resolve_parameter_values([parameter], {parameter["name"]: value})
        except (TypeError, ValueError):
            return False
        return True
    return False


def on_property_changing(property_name, proposed_value):
    """Synchronously veto values that do not match the cached manifest schema."""
    try:
        return _validate_property_change(property_name, proposed_value)
    except Exception:  # noqa: BLE001 - malformed PropertyGrid input must fail closed.
        return False


def _start_instance_configuration_read(editor, item):
    """Read declared Blocks custom fields in the IPC worker, never on the GUI thread."""
    global _properties_request
    path = editor.path()
    sheet_path = editor.sheet_path()
    document_uuid = editor.document_uuid()
    item_uuid = str(item.uuid)
    if not path or not Path(path).is_absolute():
        _ui.configuration_fields([
            ("kicad_blocks_cfg_status", "Configuration", "Save the schematic to view instance configuration.", True)
        ])
        return
    item_sheet_path = str(getattr(item, "sheet_path", "") or "")
    # KUA reports a root-sheet item path as empty, while the active editor
    # identifies that same instance as "/root". Bridge only this exact root
    # case; never infer a missing nested-sheet identity.
    if not item_sheet_path and str(sheet_path or "").casefold() == "/root":
        item_sheet_path = "/root"
    if not item_sheet_path:
        _ui.configuration_fields([
            ("kicad_blocks_cfg_status", "Configuration", "The selected item is on the root-sheet instance, whose path is unavailable to the IPC worker.", True)
        ])
        return
    if not sheet_path or item_sheet_path != sheet_path:
        _ui.configuration_fields([
            ("kicad_blocks_cfg_status", "Configuration", "The selected item is not on the active sheet instance.", True)
        ])
        return
    if not document_uuid or not item_uuid:
        _ui.configuration_fields([
            ("kicad_blocks_cfg_status", "Configuration", "The selected symbol identity is unavailable.", True)
        ])
        return

    request_id = uuid.uuid4().hex
    output_path = Path(tempfile.gettempdir()) / f"kicad-blocks-instance-config-{request_id}.json"
    args = [
        "read-instance-configuration",
        path,
        sheet_path,
        item_uuid,
        request_id,
        str(output_path),
    ]
    _properties_request = {
        "kind": "read",
        "request_id": request_id,
        "document_path": str(Path(path).resolve()),
        "document_uuid": str(document_uuid),
        "sheet_path": sheet_path,
        "item_uuid": item_uuid.casefold(),
    }
    interpreter = os.environ.get("KICAD_BLOCKS_PYTHON")
    try:
        if interpreter:
            pid = _native.launch_worker(args, python=interpreter)
        else:
            pid = _native.launch_worker(args)
        _ui.watch_worker(pid, str(output_path), request_id)
    except Exception:
        _properties_request = None
        raise


def _worker_result_rows(payload):
    """Validate copied field metadata and build bounded PropertyGrid rows."""
    global _properties_schema, _properties_last_rows
    rows = []
    schema_rows = {}
    fields = payload.get("fields")
    if not isinstance(fields, list) or len(fields) > 61:
        raise ValueError("The configuration worker returned an invalid field list.")

    allowed = {
        plugin.VARIANT_FIELD_NAME,
        plugin.PROFILE_FIELD_NAME,
        plugin.LAYOUT_FIELD_NAME,
    }
    for field in fields:
        if not isinstance(field, dict):
            raise TypeError("The configuration worker returned an invalid field record.")
        field_name = field.get("field_name")
        label = field.get("label")
        value = field.get("value")
        if not isinstance(field_name, str) or not isinstance(label, str) or not isinstance(value, str):
            raise TypeError("The configuration worker returned a non-text field value.")
        if not (field_name in allowed or field_name.startswith(plugin.PARAMETER_FIELD_PREFIX)):
            raise ValueError("The configuration worker returned an undeclared Blocks field.")
        if len(field_name) > 96 or not label or len(label) > 256 or len(value.encode("utf-8")) > 8192:
            raise ValueError("The configuration worker returned a field outside the supported bounds.")

        kind = field.get("kind")
        expected_kinds = {
            plugin.VARIANT_FIELD_NAME: "variant",
            plugin.PROFILE_FIELD_NAME: "profile",
            plugin.LAYOUT_FIELD_NAME: "layout",
        }
        if (
            field_name in expected_kinds and kind != expected_kinds[field_name]
        ) or (
            field_name.startswith(plugin.PARAMETER_FIELD_PREFIX) and kind != "parameter"
        ):
            raise ValueError("The configuration worker returned a mismatched field type.")
        editable = field.get("editable") is True
        choices = field.get("choices", [])
        parameter = field.get("parameter")
        parameter_name = ""
        if kind in {"variant", "profile", "layout"}:
            if not isinstance(choices, list) or len(choices) > 128 or any(
                not isinstance(item, str) or not item or len(item) > 256 for item in choices
            ):
                raise ValueError("The configuration worker returned invalid enum choices.")
            editable = editable and bool(choices)
        elif kind == "parameter":
            if not isinstance(parameter, dict):
                raise ValueError("The configuration worker returned an invalid parameter schema.")
            try:
                parameter = normalize_parameters([parameter])[0]
            except (TypeError, ValueError) as error:
                raise ValueError("The configuration worker returned an invalid typed parameter schema.") from error
            parameter_name = parameter["name"]
            if field_name != plugin.parameter_field_name(parameter_name):
                raise ValueError("The configuration worker returned a mismatched parameter field name.")
        else:
            editable = False

        digest = hashlib.sha256(field_name.encode("utf-8")).hexdigest()[:20]
        property_name = f"kicad_blocks_cfg_field_{digest}"
        rows.append((property_name, label, value, not editable))
        if editable:
            schema_rows[property_name] = {
                "field_name": field_name,
                "kind": kind,
                "choices": list(choices) if isinstance(choices, list) else [],
                "parameter": dict(parameter) if isinstance(parameter, dict) else None,
                "parameter_name": parameter_name,
            }

    block_name = payload.get("block_name")
    block_id = payload.get("block_id")
    revision = payload.get("revision")
    if all(isinstance(item, str) and item for item in (block_name, block_id, revision)):
        if len(block_name.encode("utf-8")) > 8192 or len(block_id) > 256 or len(revision) > 256:
            raise ValueError("The configuration worker returned invalid block identity metadata.")
        rows.append(("kicad_blocks_cfg_block", "Block", block_name, True))
        rows.append(("kicad_blocks_cfg_revision", "Library revision", revision[:12], True))
    if not rows:
        rows.append((
            "kicad_blocks_cfg_status",
            "Configuration",
            "This block has no declared variant, profile, layout or parameter fields.",
            True,
        ))

    _properties_schema = schema_rows
    _properties_last_rows = list(rows)
    return rows


def _handle_worker_result(raw_payload):
    """Apply a worker result only while its original editor/document/sheet/item remains active."""
    global _properties_request, _properties_context, _properties_schema
    global _properties_last_rows, _configuration_write_pending
    try:
        payload = json.loads(raw_payload)
    except (TypeError, ValueError):
        return
    if not isinstance(payload, dict) or _properties_request is None:
        return
    expected = _properties_request
    if payload.get("request_id") != expected["request_id"]:
        return

    editor = kua.current_editor
    current_items = editor.selection()
    current_identity = (
        str(editor.path() or "") == expected["document_path"]
        and str(editor.document_uuid() or "") == expected["document_uuid"]
        and str(editor.sheet_path() or "") == expected["sheet_path"]
        and len(current_items) == 1
        and current_items[0].item_class == "SCH_SYMBOL"
        and str(current_items[0].uuid).casefold() == expected["item_uuid"]
    )
    if not current_identity:
        kind = expected.get("kind")
        _properties_request = None
        if kind == "write":
            _configuration_write_pending = False
            _properties_context = None
            _properties_schema = {}
            _properties_last_rows = []
            on_selection_changed()
        return

    _properties_request = None
    payload_identity = (
        payload.get("document_path") == expected["document_path"]
        and payload.get("sheet_path") == expected["sheet_path"]
        and str(payload.get("item_uuid", "")).casefold() == expected["item_uuid"]
    )
    if not payload_identity:
        _configuration_write_pending = False
        _properties_context = None
        _properties_schema = {}
        _properties_last_rows = []
        if expected.get("kind") == "write":
            on_selection_changed()
        else:
            _ui.configuration_fields([
                ("kicad_blocks_cfg_status", "Configuration",
                 "The worker result did not match the active selection.", True)
            ])
        return

    kind = expected.get("kind", "read")
    revision_changed = False
    if kind == "write":
        _configuration_write_pending = False
        revision_changed = (
            payload.get("block_id") is not None
            and payload.get("block_id") != expected.get("block_id")
        ) or (
            payload.get("revision") is not None
            and payload.get("revision") != expected.get("revision")
        )
        if revision_changed:
            payload["ok"] = False
            payload["error"] = (
                "The block library revision changed while the edit was pending. "
                "The current configuration was reloaded; review it before editing again."
            )
        if not isinstance(payload.get("fields"), list):
            error = str(payload.get("error") or "The worker did not return a restorable configuration snapshot.")[:2048]
            status = "Library changed" if revision_changed else "Save failed"
            _properties_context = None
            _properties_schema = {}
            _properties_last_rows = [
                ("kicad_blocks_cfg_status", status, error, True)
            ]
            _ui.configuration_fields(_properties_last_rows)
            return

    if payload.get("ok") is not True:
        error = str(payload.get("error") or "Could not read the selected block configuration.")[:2048]
        if kind == "write":
            try:
                rows = _worker_result_rows(payload)
            except Exception:  # noqa: BLE001 - malformed worker row metadata must fail closed.
                rows = list(_properties_last_rows)
            status = "Library changed" if revision_changed else "Save failed"
            rows.append(("kicad_blocks_cfg_status", status, error, True))
            _properties_last_rows = list(rows)
            _ui.configuration_fields(rows)
            _properties_context = {
                "document_path": expected["document_path"],
                "document_uuid": expected["document_uuid"],
                "sheet_path": expected["sheet_path"],
                "item_uuid": expected["item_uuid"],
                "block_id": str(payload.get("block_id") or expected["block_id"]),
                "revision": str(payload.get("revision") or expected["revision"]),
            }
        else:
            _properties_context = None
            _properties_schema = {}
            _properties_last_rows = [
                ("kicad_blocks_cfg_status", "Configuration", error, True)
            ]
            _ui.configuration_fields(_properties_last_rows)
        return

    try:
        rows = _worker_result_rows(payload)
        warning = payload.get("warning")
        saved = payload.get("saved", True)
        if not isinstance(saved, bool):
            raise TypeError("The configuration worker returned an invalid save status.")
        if warning is not None:
            if not isinstance(warning, str):
                raise ValueError("The worker returned a non-text configuration refresh warning.")
            warning = warning.strip()[:2048]
            if warning:
                status_label = "Saved; refresh warning" if saved else "Applied; save not confirmed"
                rows.append((
                    "kicad_blocks_cfg_status",
                    status_label,
                    warning,
                    True,
                ))
                _properties_last_rows = list(rows)
        elif not saved:
            rows.append((
                "kicad_blocks_cfg_status",
                "Applied; save not confirmed",
                "The edit is active in KiCad but disk persistence could not be confirmed. Save the schematic in KiCad.",
                True,
            ))
            _properties_last_rows = list(rows)
        _properties_context = {
            "document_path": expected["document_path"],
            "document_uuid": expected["document_uuid"],
            "sheet_path": expected["sheet_path"],
            "item_uuid": expected["item_uuid"],
            "block_id": str(payload.get("block_id") or ""),
            "revision": str(payload.get("revision") or ""),
        }
        _ui.configuration_fields(rows)
    except Exception as error:  # noqa: BLE001 - contain untrusted worker data at the UI boundary.
        _properties_schema = {}
        _properties_context = None
        _properties_last_rows = [
            ("kicad_blocks_cfg_status", "Configuration", str(error)[:2048], True)
        ]
        _ui.configuration_fields(_properties_last_rows)


def _start_instance_configuration_write(property_name, proposed_value):
    """Dispatch an accepted field edit to the independent undoable IPC worker."""
    global _properties_request, _configuration_write_pending
    if _properties_context is None or _configuration_write_pending:
        raise RuntimeError("Another instance configuration update is already pending.")
    if not _validate_property_change(property_name, proposed_value):
        raise ValueError("The proposed value is not valid for this block configuration field.")

    schema = _properties_schema[property_name]
    context = _properties_context.copy()
    field_name = schema["field_name"]
    request_id = uuid.uuid4().hex
    output_path = Path(tempfile.gettempdir()) / f"kicad-blocks-instance-config-{request_id}.json"
    args = [
        "write-instance-configuration",
        context["document_path"],
        context["sheet_path"],
        context["item_uuid"],
        request_id,
        str(output_path),
        context["block_id"],
        context["revision"],
        field_name,
        proposed_value,
    ]
    _properties_request = {
        **context,
        "kind": "write",
        "request_id": request_id,
    }
    _configuration_write_pending = True
    interpreter = os.environ.get("KICAD_BLOCKS_PYTHON")
    try:
        if interpreter:
            pid = _native.launch_worker(args, python=interpreter)
        else:
            pid = _native.launch_worker(args)
        _ui.watch_worker(pid, str(output_path), request_id, False)
    except Exception:
        _properties_request = None
        _configuration_write_pending = False
        raise


def _handle_property_changed(event_value):
    """Route one native PropertyGrid edit into the validated IPC worker."""
    global _properties_last_rows
    if not isinstance(event_value, str) or "\t" not in event_value:
        return
    property_name, proposed_value = event_value.split("\t", 1)
    if not _validate_property_change(property_name, proposed_value):
        _ui.configuration_fields(list(_properties_last_rows))
        return
    try:
        _start_instance_configuration_write(property_name, proposed_value)
    except Exception as error:  # noqa: BLE001 - restore the previous snapshot and report the failure.
        rows = list(_properties_last_rows)
        rows.append(("kicad_blocks_cfg_status", "Save failed", str(error)[:2048], True))
        _properties_last_rows = rows
        _ui.configuration_fields(rows)




def on_selection_changed():
    """Refresh selection summaries without canceling an accepted configuration write."""
    global _properties_request, _properties_context, _properties_schema, _properties_last_rows
    if _ui is None:
        return
    editor = kua.current_editor
    items = editor.selection()
    symbols = sum(item.item_class == "SCH_SYMBOL" for item in items)

    if _configuration_write_pending:
        # Keep the write request alive. Its response is discarded if the worker's
        # document/sheet/selection identity no longer matches, then we re-read.
        _properties_context = None
        _properties_schema = {}
        _properties_last_rows = []
        _ui.configuration_fields([])
        _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")
        return

    _ui.cancel_workers()
    _properties_request = None
    _properties_context = None
    _properties_schema = {}
    _properties_last_rows = []
    _ui.configuration_fields([])
    _ui.selection(len(items), symbols, len(items) == 1 and items[0].item_class == "SCH_SHEET")

    if len(items) == 1 and items[0].item_class == "SCH_SYMBOL":
        try:
            _start_instance_configuration_read(editor, items[0])
        except Exception as error:  # noqa: BLE001 - report failure in the Properties panel.
            _properties_request = None
            _ui.configuration_fields([
                ("kicad_blocks_cfg_status", "Configuration", str(error)[:2048], True)
            ])



def on_editor_reset():
    """Detach native UI and discard this editor's Python-side record snapshot.

    KUA invokes this before editor-scoped state is reset. Closing the native
    binding detaches and destroys its AUI pane before the host reclaims the
    editor's child-window tree.
    """
    global _ui, _selected, _properties_request, _properties_context
    global _properties_schema, _properties_last_rows, _configuration_write_pending
    _properties_request = None
    _properties_context = None
    _properties_schema = {}
    _properties_last_rows = []
    _configuration_write_pending = False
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
        if action == "worker-result":
            _handle_worker_result(value)
            return
        if action == "property-changed":
            _handle_property_changed(value)
            return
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
