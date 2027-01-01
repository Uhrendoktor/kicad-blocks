"""Headless editor operations for the KiCad Blocks native extension."""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .auto_dependencies import synchronize_block_dependencies
from .extraction import (
    selected_sheet_file,
    selected_sheet_instance_uuid,
    selection_node_types,
    write_selection_schematic,
)
from .model import (
    LAYOUT_FIELD_NAME,
    PARAMETER_FIELD_PREFIX,
    PROFILE_FIELD_NAME,
    VARIANT_FIELD_NAME,
    parameter_field_name,
    resolve_parameter_values,
    resolve_profile_configuration,
    resolve_variant_implementation,
)
from .operations import (
    export_block_bom,
    find_kicad_cli,
    validate_block_library,
    validate_block_tree,
)
from .packages import expand_roots, package_owner, require_editable
from .pcb_layout import BlockLayoutPlacement, merge_block_layouts
from .pcb_placement import placement_manifest_path, write_pcb_placement_manifest
from .repository import (
    LIBRARY_CATALOG_NAME,
    LIBRARY_NICKNAME,
    atomic_write,
    build_project_symbol_catalog,
    create_block,
    default_library_root,
    ensure_stable_block_identity,
    import_project_catalog_facade_edit,
    link_instance_to_local_copy,
    list_blocks,
    local_copy_for_instance,
    make_local_copy,
    publish_local_copy,
    refresh_library_block,
    register_project_symbol_library,
    synchronize_project_symbol_catalog,
)
from .repository import library_roots as configured_library_roots

__all__ = [
    "BlockLayoutPlacement",
    "default_library_root",
    "export_block_bom",
    "merge_block_layouts",
    "placement_manifest_path",
    "validate_block_library",
    "validate_block_tree",
    "write_pcb_placement_manifest",
]

LOG = logging.getLogger("kicad_blocks")

_KEEP_DEFAULT_VARIANT = object()


def project_directory(schematic) -> Path:
    project = schematic.get_project()
    raw = Path(project.path).expanduser()
    if raw.is_file() or raw.suffix.lower() == ".kicad_pro":
        raw = raw.parent
    resolved = raw.resolve()
    if not resolved.is_dir():
        raise ValueError(
            f"The current project directory does not exist: {resolved}. "
            "Save the KiCad project before using this action."
        )
    return resolved


_LAST_LIBRARY_RELOAD_WARNING: str | None = None
_LAST_LIBRARY_RELOAD_OK = True


def _load_new_catalog(schematic):
    """Refresh a first-use KBlocks row in the running project's library manager."""
    from kipy.errors import LibraryCommandError
    from kipy.kicad import LibraryCommandStatus, LibraryTableScope, LibraryType
    from kipy.proto.common.commands import library_commands_pb2 as commands

    folder = project_directory(schematic)
    relative = Path(".kicad_blocks") / LIBRARY_CATALOG_NAME
    uri = "${KIPRJMOD}/" + relative.as_posix()
    scope = LibraryTableScope.LTS_PROJECT
    request = commands.GetLibraryTable(scope=scope, type=LibraryType.LT_SYMBOL)
    table = schematic.client.send(request, commands.LibraryTableResponse)
    if not (folder / relative).is_file() or Path(table.table.path).resolve() != folder / "sym-lib-table":
        raise RuntimeError("The live project does not match the generated library table.")
    row = next((r for r in table.rows if r.nickname == LIBRARY_NICKNAME), None)
    if row is None:
        command = commands.AddLibraryTableEntry(scope=scope)
        command.entry.type = request.type
        command.entry.nickname = LIBRARY_NICKNAME
        command.entry.uri = uri
        command.entry.description = "KiCad Blocks — all registered functional-block libraries"
    else:
        # KiCad can discover the on-disk row lazily, after ReloadLibrary
        # missed it. Preserve its options and never enable or redirect a row.
        if row.disabled or row.uri != uri:
            raise RuntimeError("The existing KBlocks row is disabled or points to a different catalog.")
        command = commands.UpdateLibraryTableEntry(scope=scope, entry=row)
    result = schematic.client.send(command, LibraryCommandStatus)
    if result.code != LibraryCommandStatus.LCS_OK:
        raise LibraryCommandError(result.error_message, code=result.code)


def _reload_symbol_library(kicad, nickname: str) -> bool:
    """Reload a project library using GUI-supported commands only."""
    global _LAST_LIBRARY_RELOAD_WARNING, _LAST_LIBRARY_RELOAD_OK
    from kipy.errors import ApiError, LibraryCommandError
    from kipy.kicad import LibraryCommandStatus, LibraryTableScope, LibraryType

    _LAST_LIBRARY_RELOAD_WARNING = None
    _LAST_LIBRARY_RELOAD_OK = True
    try:
        symbols = LibraryType.LT_SYMBOL
        project = LibraryTableScope.LTS_PROJECT
        try:
            kicad.reload_library(type=symbols, scope=project, nicknames=[nickname])
        except LibraryCommandError as exc:
            if exc.code != LibraryCommandStatus.LCS_NOT_FOUND or nickname != LIBRARY_NICKNAME:
                raise
            _load_new_catalog(kicad.get_schematic())
            # ReloadLibrary refreshes an existing cache only. An explicit
            # GetLibraryItems request loads the new row into the adapter.
            kicad.get_library_symbols([nickname])
        statuses = kicad.wait_for_libraries(types=[symbols], scope=project, timeout_s=60.0)
        status_items = statuses if isinstance(statuses, (list, tuple)) else ()
        errors = [
            item.error_message for item in status_items
            if getattr(item, "nickname", None) == nickname
            and getattr(item, "error_message", None)
        ]
        if errors:
            raise RuntimeError("; ".join(str(error) for error in errors))
        return True
    except (ApiError, RuntimeError, TimeoutError) as exc:
        _LAST_LIBRARY_RELOAD_OK = False
        _LAST_LIBRARY_RELOAD_WARNING = (
            f"The block and project library table were saved, but Eeschema could not "
            f"reload {nickname!r}: {exc}"
        )
        LOG.warning(_LAST_LIBRARY_RELOAD_WARNING)
        return False




def _register_block(
    project_dir: Path, record, kicad, library_paths: list[Path] | None = None
):
    """Refresh the project's unified catalog from every registered block library."""
    record = ensure_stable_block_identity(record)
    roots = [Path(item).expanduser().resolve() for item in (
        library_paths if library_paths is not None else configured_library_roots()
    )]
    catalog = build_project_symbol_catalog(project_dir, roots)
    register_project_symbol_library(
        project_dir,
        LIBRARY_NICKNAME,
        catalog,
        description="KiCad Blocks — all registered functional-block libraries",
        replace_existing=True,
    )
    _reload_symbol_library(kicad, LIBRARY_NICKNAME)
    return record

def place_block(schematic, record, x_mm: float, y_mm: float):
    from kipy.geometry import Vector2

    symbol_id = f"{record.manifest['library_nickname']}:{record.manifest['symbol_name']}"
    instance = schematic.place_symbol_from_library(
        symbol_id, Vector2.from_xy_mm(x_mm, y_mm)
    )
    schematic.save()
    return instance


def _is_empty_selection_error(error: BaseException) -> bool:
    """Recognize KiCad IPC's empty-selection responses across supported builds."""
    message = str(error).casefold()
    return (
        "selection" in message
        and any(token in message for token in ("empty", "no item", "nothing", "none"))
    ) or any(
        token in message
        for token in (
            "no items selected",
            "no items are selected",
            "no item is selected",
            "nothing selected",
            "nothing is selected",
            "selection is not set",
        )
    )


def _safe_schematic_selection(schematic) -> list:
    """Return the current typed IPC selection, normalizing empty-selection errors."""
    if schematic is None or not hasattr(schematic, "get_selection"):
        return []
    try:
        return list(schematic.get_selection())
    except Exception as exc:
        if _is_empty_selection_error(exc):
            return []
        raise


def _selection_fragment(schematic) -> str:
    """Read the legacy serialized selection only when typed IPC cannot resolve it."""
    getter = getattr(schematic, "get_selection_as_string", None)
    if not callable(getter):
        return ""
    try:
        return str(getter() or "").strip()
    except Exception as exc:
        if _is_empty_selection_error(exc):
            return ""
        raise RuntimeError(
            "KiCad could not serialize the current schematic selection. "
            "Save the document and retry, or clear the selection to use the open sheet."
        ) from exc


def _selected_symbols(schematic) -> list:
    selection = _safe_schematic_selection(schematic)
    symbols = [
        item for item in selection
        if hasattr(item, "definition") and hasattr(item.definition, "id")
    ]
    if not symbols:
        raise ValueError("Select one or more block symbol instances in the schematic.")
    return symbols


def _selected_symbol(schematic):
    symbols = _selected_symbols(schematic)
    if len(symbols) != 1:
        raise ValueError("Select exactly one block symbol instance in the schematic.")
    return symbols[0]


def _symbol_identifier(instance) -> tuple[str, str]:
    identifier = instance.definition.id
    return identifier.library, identifier.name


def _library_roots_for(value=None) -> list[Path]:
    if value is None:
        values = configured_library_roots()
    elif isinstance(value, (str, Path)):
        values = [Path(value)]
    else:
        values = [Path(item) for item in value]
    roots = []
    seen = set()
    for item in values:
        path = Path(item).expanduser().resolve()
        key = str(path)
        if key not in seen:
            roots.append(path)
            seen.add(key)
    return roots


def _list_library_records(library_paths=None) -> list:
    records = []
    for library_path in expand_roots(_library_roots_for(library_paths), strict=False):
        records.extend(list_blocks(library_path))
    return sorted(
        records,
        key=lambda item: (item.name.casefold(), item.path.parent.name.casefold(), str(item.path)),
    )


def _library_record_for_instance(library_root: Path | list[Path], instance):
    return library_record_for_symbol(library_root, *_symbol_identifier(instance))


def library_record_for_symbol(library_root, library_nickname: str, symbol_name: str):
    """Match the exact library ID from either KUA or the live IPC client."""
    matches = [
        record
        for record in _list_library_records(library_root)
        if record.manifest.get("library_nickname") == library_nickname
        and record.manifest.get("symbol_name") == symbol_name
    ]
    if not matches:
        raise FileNotFoundError(
            f"The selected symbol {library_nickname}:{symbol_name} was not found "
            "in any registered functional-block library."
        )
    identities = {
        (record.manifest.get("block_id"), record.manifest.get("revision"))
        for record in matches
    }
    if len(identities) > 1:
        locations = "\n".join(str(record.path) for record in matches)
        raise RuntimeError(
            f"The selected facade {library_nickname}:{symbol_name} is ambiguous because "
            "registered libraries contain different revisions of the same block ID:\n"
            f"{locations}\nRemove the stale or conflicting library registration."
        )
    return matches[0]


def make_selected_local(schematic, kicad, project_dir: Path, library_root: Path, *, instance=None) -> Path:
    """Create an independent implementation copy bound to this symbol KIID."""
    if instance is None:
        instance = _selected_symbol(schematic)
    library_roots = _library_roots_for(library_root)
    source = _library_record_for_instance(library_roots, instance)
    source = synchronize_block_dependencies(
        source, library_roots, find_kicad_cli()
    )["block"]
    local = make_local_copy(source, project_dir)
    link_instance_to_local_copy(project_dir, str(instance.id), local)
    return local.path

def _parameter_values_for_instance(instance, block) -> dict[str, str]:
    """Read editable KB_PARAM_* user fields from one placed facade symbol."""
    parameters = block.manifest.get("parameters", [])
    overrides = {}
    for field in getattr(instance, "user_fields", ()):
        field_name = str(getattr(field, "name", ""))
        if not field_name.startswith(PARAMETER_FIELD_PREFIX):
            continue
        parameter_name = field_name[len(PARAMETER_FIELD_PREFIX):]
        field_text = getattr(field, "text", None)
        overrides[parameter_name] = getattr(field_text, "value", "")
    return resolve_parameter_values(parameters, overrides)


def _update_schematic_item_checked(schematic, instance) -> None:
    """Update one schematic item and inspect KiCad's per-item IPC status.

    The current kipy update_items() wrapper unconditionally unwraps the
    optional response Any. KiCad can return an ItemUpdateResult without that
    Any, so inspect the documented status fields directly instead.
    """
    from kipy.proto.common.commands import editor_commands_pb2
    from kipy.util import pack_any

    command = editor_commands_pb2.UpdateItems()
    command.header.document.CopyFrom(schematic.document)
    command.items.append(pack_any(instance.proto))
    response = schematic.client.send(
        command, editor_commands_pb2.UpdateItemsResponse
    )

    if int(response.status) != 1:
        raise RuntimeError(
            "KiCad rejected the block instance update request "
            f"(request status {int(response.status)})."
        )
    if len(response.updated_items) != 1:
        raise RuntimeError(
            "KiCad returned an unexpected number of item update results: "
            f"{len(response.updated_items)}."
        )

    item_result = response.updated_items[0]
    status = item_result.status
    if int(status.code) != 1:
        detail = str(getattr(status, "error_message", "") or "").strip()
        message = (
            f"KiCad rejected the block instance update (item status {int(status.code)})."
        )
        if detail:
            message += f" {detail}"
        raise RuntimeError(message)


class InstanceSaveError(RuntimeError):
    """The instance edit is committed in the editor but has not reached disk."""


def _write_instance_configuration(schematic, instance, values: dict[str, str]) -> None:
    """Write validated facade fields through KiCad IPC as one undoable edit."""
    fields = {
        str(getattr(field, "name", "")): field
        for field in getattr(instance, "user_fields", ())
    }
    missing = sorted(set(values) - set(fields))
    if missing:
        raise RuntimeError(
            f"Block instance {getattr(instance, 'reference', '<unknown>')} is missing "
            f"configuration field(s): {', '.join(missing)}. Reload the facade from "
            "the block library and replace the instance."
        )

    original_values = {
        name: str(getattr(getattr(fields[name], "text", None), "value", "") or "")
        for name in values
    }
    try:
        with _instance_edit(schematic, instance, "Configure KiCad block instance"):
            for name, value in values.items():
                fields[name].text.value = str(value)
    except InstanceSaveError:
        raise
    except Exception:
        for name, value in original_values.items():
            with contextlib.suppress(Exception):
                fields[name].text.value = value
        raise


@contextlib.contextmanager
def _instance_edit(schematic, instance, title):
    """Submit one checked edit, distinguishing IPC rejection from a disk failure."""
    commit = schematic.begin_commit()
    try:
        yield
        _update_schematic_item_checked(schematic, instance)
        schematic.push_commit(commit, title)
    except Exception:
        with contextlib.suppress(Exception):
            schematic.drop_commit(commit)
        raise

    # KiCad already owns the committed edit. A disk failure cannot drop it.
    try:
        schematic.save()
    except Exception as exc:
        raise InstanceSaveError(
            f"Configuration applied in KiCad, but saving failed. Save or undo in the editor. {exc}"
        ) from exc


def instance_configuration_fields(
    block, schematic, instance, *, variant: str, parameters: dict[str, str],
    layout_id: str | None, profile_id: str,
) -> dict[str, str]:
    """Validate a complete instance draft without accessing widgets or writing to KiCad.

    Selectors are stable IDs. Keep raw KiCad expressions on the facade and
    compare their resolved values when checking a named profile.
    """
    manifest = block.manifest
    values = resolve_parameter_values(manifest.get("parameters"), parameters)
    if missing := values.keys() - parameters.keys():
        raise ValueError(f"Missing instance parameters: {', '.join(sorted(missing))}")
    fields = {parameter_field_name(name): value for name, value in values.items()}
    resolved = ""
    if variant or manifest.get("variants"):
        resolved = _resolve_variant_text(
            variant, schematic.get_project(), _sheet_variables_for_symbol(schematic, instance)
        )
        resolve_variant_implementation(manifest, resolved)
        fields[VARIANT_FIELD_NAME] = variant.strip()

    layouts = _layout_choices(block)
    if layouts or layout_id is not None:
        if layout_id is None or layout_id not in {str(item.get("id") or "") for item in layouts}:
            raise ValueError("Select one of the declared PCB layout alternatives.")
        fields[LAYOUT_FIELD_NAME] = layout_id

    if profile_id or manifest.get("profiles"):
        fields[PROFILE_FIELD_NAME] = ""
        if profile_id:
            profile = resolve_profile_configuration(manifest, profile_id)
            if (
                (not manifest.get("variants") or resolved.casefold() == profile["variant"].casefold())
                and values == profile["parameters"]
                and (not layouts or fields[LAYOUT_FIELD_NAME].casefold() == profile["layout"].casefold())
            ):
                fields[PROFILE_FIELD_NAME] = profile["id"]
    return fields


def sync_selected_local(schematic, kicad, project_dir: Path, *, instance=None, expected_review=None) -> dict:
    """Synchronize the local implementation linked to the selected symbol KIID."""
    if instance is None:
        instance = _selected_symbol(schematic)
    local_record = local_copy_for_instance(project_dir, str(instance.id))
    if local_record is None:
        raise ValueError(
            "The selected block instance does not have a project-local copy. "
            "Use the Local action first."
        )
    if expected_review is not None:
        current = publish_local_copy(local_record, review_only=True)
        if current["digest"] != expected_review:
            raise RuntimeError("Local or shared files changed. Review synchronization again.")
    library_roots = _library_roots_for()
    local_record = synchronize_block_dependencies(
        local_record, library_roots, find_kicad_cli()
    )["block"]
    result = publish_local_copy(local_record, expected_review=expected_review)
    _reload_symbol_library(kicad, LIBRARY_NICKNAME)
    return result


def _layout_choices(block) -> list[dict]:
    """Return all stored PCB layouts while adapting legacy one-layout blocks."""
    layouts = list(block.manifest.get("layouts") or [])
    if layouts:
        return layouts
    legacy_file = block.manifest.get("layout_file")
    if legacy_file:
        return [{
            "id": None,
            "name": Path(str(legacy_file)).stem,
            "file": str(legacy_file),
            "project_file": block.manifest.get("layout_project_file", "layout.kicad_pro"),
        }]
    return []


def instance_layout(block, instance, resolved_variant=None):
    """Resolve the instance layout without opening a chooser or guessing an ambiguous board."""
    layouts = _layout_choices(block)
    if not layouts:
        raise ValueError(f"Block {block.name!r} has no stored PCB layout.")
    selected_id = _field_value(instance, LAYOUT_FIELD_NAME)
    if resolved_variant is None:
        resolved_variant = _field_value(instance, VARIANT_FIELD_NAME)
    selected_variant = resolved_variant or str(block.manifest.get("default_variant") or "")
    variant = next(
        (
            item for item in block.manifest.get("variants", [])
            if str(item.get("value", "")).casefold() == selected_variant.casefold()
        ),
        None,
    )
    linked_layout = str(variant.get("layout_id", "") if variant else "").casefold()
    default_layout = str(block.manifest.get("default_layout") or "").casefold()
    if linked_layout and (
        not selected_id or selected_id.casefold() == default_layout
    ):
        selected_id = linked_layout

    if selected_id:
        for item in layouts:
            if selected_id.casefold() in {
                str(item.get("id", "")).casefold(),
                str(item.get("name", "")).casefold(),
            }:
                return item
        raise ValueError(
            f"Block {block.name!r} instance {getattr(instance, 'reference', '')} "
            f"selects unknown layout {selected_id!r}. Choose a valid layout in Configure PCB layout."
        )
    if len(layouts) == 1:
        return layouts[0]
    return None


def _sheet_path_ids(value) -> tuple[str, ...]:
    """Normalize a KiCad SheetPath or a sequence of KIID values."""
    if value is None:
        return ()
    path = getattr(value, "path", value)
    try:
        items = list(path)
    except TypeError:
        return ()
    result = []
    for item in items:
        raw = getattr(item, "value", None) or getattr(item, "uuid", None) or item
        text_value = str(raw).strip().strip("{}")
        if text_value:
            result.append(text_value.casefold())
    return tuple(result)


def _walk_sheet_instances(instance):
    yield instance
    for child in getattr(instance, "children", ()) or ():
        yield from _walk_sheet_instances(child)


def _active_sheet_instance(schematic):
    """Resolve the currently displayed Eeschema sheet from its IPC sheet path."""
    hierarchy = schematic.get_hierarchy()
    root = getattr(hierarchy, "root", None)
    if root is None:
        raise ValueError("KiCad did not return a sheet hierarchy for the active schematic.")
    instances = list(_walk_sheet_instances(root))
    document = getattr(schematic, "document", None)
    document_path = _sheet_path_ids(getattr(document, "sheet_path", None))
    if document_path:
        for instance in instances:
            if _sheet_path_ids(getattr(instance, "path", None)) == document_path:
                return instance
        suffix_matches = [
            item for item in instances
            if _sheet_path_ids(getattr(item, "path", None))
            and _sheet_path_ids(getattr(item, "path", None))[-len(document_path):] == document_path
        ]
        if len(suffix_matches) == 1:
            return suffix_matches[0]

    active_names = []
    for owner, attributes in (
        (schematic, ("name",)),
        (document, ("schematic_filename", "filename", "path")),
    ):
        for attribute in attributes:
            value = getattr(owner, attribute, None) if owner is not None else None
            if value:
                active_names.append(str(value).replace("\\", "/").casefold())
    for active_name in active_names:
        for instance in instances:
            filename = str(getattr(instance, "filename", "") or "").replace("\\", "/").casefold()
            name = str(getattr(instance, "name", "") or "").casefold()
            if filename and (
                active_name == filename
                or active_name.endswith("/" + filename)
                or Path(active_name).name == Path(filename).name
            ):
                return instance
            if name and Path(active_name).stem == name:
                return instance

    if len(instances) == 1:
        return root
    raise ValueError(
        "Could not identify the sheet currently displayed in Eeschema from the IPC sheet path. "
        "Select that sheet's symbol in its parent sheet and run Create Block from Selection or Sheet again."
    )


def _active_sheet_source(schematic, project_dir: Path) -> tuple[Path, str | None]:
    instance = _active_sheet_instance(schematic)
    filename = str(getattr(instance, "filename", "") or "").strip()
    if not filename:
        raise ValueError("KiCad did not provide a filename for the active hierarchical sheet.")
    source = Path(filename).expanduser()
    if not source.is_absolute():
        source = Path(project_dir) / source
    source = source.resolve()
    if not source.is_file() or source.suffix.casefold() != ".kicad_sch":
        raise FileNotFoundError(
            f"The currently displayed sheet does not resolve to a .kicad_sch file: {source}"
        )
    path_ids = _sheet_path_ids(getattr(instance, "path", None))
    sheet_uuid = path_ids[-1] if len(path_ids) > 1 else None
    return source, sheet_uuid


def _selected_sheet_symbol_source(
    schematic, project_dir: Path, *, selection: list | None = None
) -> tuple[Path, str] | None:
    """Resolve one typed KiCad SheetSymbol using the active parent's directory."""
    if selection is None:
        selection = _safe_schematic_selection(schematic)
    if len(selection) != 1:
        return None
    item = selection[0]
    filename_field = getattr(item, "filename_field", None)
    if filename_field is None:
        return None
    filename_text = getattr(getattr(filename_field, "text", None), "value", "")
    filename = str(filename_text or "").strip()
    if not filename:
        raise ValueError("The selected hierarchical sheet has no Sheetfile property.")
    try:
        active_sheet, _active_uuid = _active_sheet_source(schematic, project_dir)
        base_directory = active_sheet.parent
    except (FileNotFoundError, ValueError, AttributeError):
        base_directory = Path(project_dir)
    source = Path(filename).expanduser()
    if not source.is_absolute():
        source = base_directory / source
    source = source.resolve()
    if source.suffix.casefold() != ".kicad_sch" or not source.is_file():
        raise FileNotFoundError(
            "The selected hierarchical sheet does not resolve to an existing "
            f".kicad_sch file relative to the active parent sheet: {source}"
        )
    raw_id = getattr(item, "id", None)
    source_uuid = (
        getattr(raw_id, "value", None)
        or getattr(raw_id, "uuid", None)
        or raw_id
    )
    if source_uuid is None:
        raise ValueError("The selected hierarchical sheet has no UUID.")
    source_uuid = str(source_uuid).strip().strip("{}")
    if not source_uuid:
        raise ValueError("The selected hierarchical sheet has no UUID.")
    return source, source_uuid


def _create_and_place(
    root, schematic, kicad, project_dir, parent,
    editor_window_id: str | None = None,
    *, review_only=False, creation=None,
) -> dict | None:
    """Create a reusable block from the current Eeschema source selection.

    Source mode is determined from the active editor selection:

    * One selected hierarchical sheet symbol copies that sheet and its child
      hierarchy. A serialized-only fallback supports adapters without a typed
      ``SheetSymbol`` object.
    * A circuit selection is serialized by KiCad and reduced to a standalone
      schematic containing only the selected items. It must include at least
      one component symbol and one named net label; selected labels define the
      generated facade interface.
    * An empty selection uses the currently open sheet and its descendants.

    The source project is not edited by extraction. Circuit selections use a
    temporary schematic that is removed after ``create_block`` returns or
    raises. The final library name is derived from the source sheet and made
    unique by adding a numeric suffix when necessary.

    Raises:
        ValueError: The selection cannot define a supported block source, its
            interface is invalid, or the selected sheet cannot be resolved.
        FileNotFoundError: A selected/open sheet or one of its child sheets is
            missing.
        RuntimeError: Library creation or project registration fails. Failed
            registration restores the project catalog and symbol table.
    """
    selection = _safe_schematic_selection(schematic)
    selection_source_directory = None
    source_kind = "active sheet"
    source_display_name = ""

    selected_sheet = (
        _selected_sheet_symbol_source(
            schematic, project_dir, selection=selection
        )
        if len(selection) == 1 else None
    )
    if selected_sheet is not None:
        # Prefer the typed SheetSymbol returned by KiCad's IPC API. It avoids
        # depending on clipboard serialization and provides the instance UUID.
        source_sheet, source_sheet_uuid = selected_sheet
        base_name_stem = source_sheet.stem
        source_kind = "hierarchical sheet"
        source_display_name = source_sheet.name
    else:
        fragment = _selection_fragment(schematic)
        if fragment:
            item_types = selection_node_types(fragment)
            if "sheet" in item_types:
                if len(item_types) != 1:
                    raise ValueError(
                        "Select one hierarchical sheet symbol by itself, or select "
                        "ordinary circuit items. A sheet symbol cannot be mixed with "
                        "other items in the same selection."
                    )
                # Compatibility fallback for IPC versions/adapters which expose
                # the serialized selection but not a typed SheetSymbol object.
                try:
                    active_sheet, _active_sheet_uuid = _active_sheet_source(
                        schematic, project_dir
                    )
                    sheet_base_directory = active_sheet.parent
                except (FileNotFoundError, ValueError, AttributeError):
                    sheet_base_directory = Path(project_dir)
                try:
                    source_sheet = selected_sheet_file(
                        fragment, sheet_base_directory
                    )
                    source_sheet_uuid = selected_sheet_instance_uuid(fragment)
                except ValueError as exc:
                    raise ValueError(
                        "Select exactly one hierarchical sheet symbol in the parent "
                        "schematic, or select ordinary circuit items, or clear the "
                        "selection to create from the currently open sheet. "
                        f"KiCad selection details: {exc}"
                    ) from exc
                base_name_stem = source_sheet.stem
                source_kind = "hierarchical sheet"
                source_display_name = source_sheet.name
            else:
                active_sheet, source_sheet_uuid = _active_sheet_source(
                    schematic, project_dir
                )
                selection_source_directory = tempfile.TemporaryDirectory(
                    prefix="kicad-blocks-selection-"
                )
                source_sheet = Path(selection_source_directory.name) / "selection.kicad_sch"
                try:
                    write_selection_schematic(
                        active_sheet, fragment, source_sheet
                    )
                except Exception:
                    selection_source_directory.cleanup()
                    selection_source_directory = None
                    raise
                base_name_stem = active_sheet.stem + " Selection"
                source_kind = "selected schematic items"
                source_display_name = active_sheet.name
        elif selection:
            if len(selection) == 1:
                raise ValueError(
                    "The current selection is not a hierarchical sheet symbol, and KiCad "
                    "could not serialize the selected schematic item for block extraction. "
                    "Clear the selection to use the open sheet, or retry after saving the schematic."
                )
            raise ValueError(
                "Select exactly one hierarchical sheet symbol, or make sure KiCad can "
                "serialize the selected schematic items before creating a block."
            )
        else:
            source_sheet, source_sheet_uuid = _active_sheet_source(
                schematic, project_dir
            )
            base_name_stem = source_sheet.stem
            source_display_name = source_sheet.name

    # The selected source is already a complete specification. Generate a
    # readable name from the source sheet (adding "Selection" for extracted
    # circuit items) and suffix collisions rather than overwriting a block.
    base_name = " ".join(
        base_name_stem.replace("_", " ").replace("-", " ").split()
    ).title() or "Functional Block"
    try:
        existing_names = {
            str(item.name).casefold()
            for item in _list_library_records([Path(root)])
        }
        name = base_name
        suffix = 2
        while name.casefold() in existing_names:
            name = f"{base_name} ({suffix})"
            suffix += 1
        description = ""
        options = {}
        if review_only or creation is not None:
            from .extraction import extract_hierarchical_pins
            from .model import sha256_file
            from .sexpr import parse_sexpr

            pins = extract_hierarchical_pins(parse_sexpr(source_sheet.read_text(encoding="utf-8")))
            source = {
                "kind": source_kind, "file": source_display_name, "sheet": str(source_sheet_uuid),
                "hash": sha256_file(source_sheet),
                "pins": [pin.as_manifest(i) for i, pin in enumerate(pins, 1)],
            }
            if review_only:
                return {"source": source, "name": name}
            if source != creation["source"]:
                raise ValueError("The reviewed schematic source changed. Start Create Block again.")
            name = creation["name"].strip()
            if not name or name.casefold() in existing_names:
                raise ValueError("Choose a nonempty, unused block name in the destination library.")
            description = creation["description"].strip()
            options = {"parameters": creation["parameters"], "profiles": creation["profiles"]}

        # Registration can fail after the block has been written (for example, if
        # the existing project's sym-lib-table is malformed). Snapshot the
        # project-side registration files before creation so the operation can be
        # rolled back without leaving a block folder or dangling catalog entry.
        project_registration_files = (
            Path(project_dir) / ".kicad_blocks" / LIBRARY_CATALOG_NAME,
            (Path(project_dir) / ".kicad_blocks" / LIBRARY_CATALOG_NAME).with_suffix(".sync.json"),
            Path(project_dir) / "sym-lib-table",
        )
        previous_registration_files = {
            path: path.read_bytes() if path.is_file() else None
            for path in project_registration_files
        }
        record = create_block(
            root,
            name,
            source_schematic=source_sheet,
            source_project_name=Path(project_dir).name,
            source_sheet_uuid=source_sheet_uuid,
            description=description,
            **options,
        )
    finally:
        if selection_source_directory is not None:
            selection_source_directory.cleanup()

    try:
        library_roots = _library_roots_for(root)
        record = synchronize_block_dependencies(
            record, library_roots, find_kicad_cli()
        )["block"]
        record = _register_block(project_dir, record, kicad, library_roots)
    except Exception as registration_error:
        cleanup_errors = []
        block_path = Path(record.path).expanduser().resolve()
        library_path = Path(root).expanduser().resolve()
        if block_path.parent != library_path:
            cleanup_errors.append(
                RuntimeError(
                    f"Refusing to remove unexpected block path outside the selected library: {block_path}"
                )
            )
        else:
            try:
                shutil.rmtree(block_path)
            except OSError as cleanup_error:
                cleanup_errors.append(cleanup_error)
        for path, previous_content in previous_registration_files.items():
            try:
                if previous_content is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, previous_content.decode("utf-8"))
            except (OSError, UnicodeError) as restore_error:
                cleanup_errors.append(restore_error)
        if cleanup_errors:
            details = "; ".join(str(error) for error in cleanup_errors)
            raise RuntimeError(
                "Project-library registration failed and rollback was incomplete: "
                f"{details}. Check the new block path and project library files manually."
            ) from registration_error
        raise
    pins_summary = "\\n".join(
        f"  • {pin['name']} — {pin['electrical_type']}"
        for pin in record.manifest.get("pins", [])
    )
    LOG.info("%s: %s", "Block Created", f"Created {name} from {source_kind} ({source_display_name}).\\n\\n"
        f"Facade pins were generated from hierarchical labels and their shapes:\\n"
        f"{pins_summary}\\n\\n"
        f"Implementation: {record.implementation}\\n"
        f"Facade symbol: {record.symbol_library}\\n\\n"
        "The original project sheet is unchanged. Edit the facade in KiCad's "
        "normal Symbol Editor, then use Publish Library Block. When the "
        "implementation's hierarchical labels change, Publish synchronizes "
        "facade pin names and electrical types automatically."
        + (f"\\n\\nLibrary reload note: {_LAST_LIBRARY_RELOAD_WARNING}" if _LAST_LIBRARY_RELOAD_WARNING else ""))


    if creation is not None:
        return {
            "created": str(record.path), "message": f"Created {name} in {record.path.parent}.",
            "block_id": record.manifest["block_id"], "revision": record.manifest["revision"],
            "catalog": str(project_registration_files[0].resolve()),
        }


def _ensure_project_facade_catalog(
    project_dir: Path,
    record,
    kicad,
    *,
    replace_existing: bool = True,
) -> Path:
    """Keep this block's project facade current without replacing local edits.

    Only symbols that still match their last synchronized source digest are
    refreshed. Other entries in the combined project catalog remain untouched.
    """
    project_dir = Path(project_dir).expanduser().resolve()
    catalog = project_dir / ".kicad_blocks" / LIBRARY_CATALOG_NAME
    catalog.parent.mkdir(parents=True, exist_ok=True)
    symbol_name = str(record.manifest.get("symbol_name") or "")
    catalog_changed = synchronize_project_symbol_catalog(
        catalog,
        record.path / record.manifest["symbol_file"],
        symbol_name,
        shared_catalog_file=record.symbol_library,
        baseline_digest=record.manifest.get("catalog_symbol_hash"),
    )

    table_path = project_dir / "sym-lib-table"
    previous_table = table_path.read_bytes() if table_path.is_file() else None
    register_project_symbol_library(
        project_dir,
        LIBRARY_NICKNAME,
        catalog,
        description="KiCad Blocks — all registered functional-block libraries",
        replace_existing=replace_existing,
    )
    table_changed = (
        not table_path.is_file()
        or table_path.read_bytes() != previous_table
    )
    if (catalog_changed or table_changed) and not _reload_symbol_library(
        kicad, LIBRARY_NICKNAME
    ):
        raise RuntimeError(
            _LAST_LIBRARY_RELOAD_WARNING
            or "Eeschema could not reload the project KBlocks symbol catalog."
        )

    return catalog


def _apply_facade_pin_geometry(
    catalog_path: Path,
    symbol_name: str,
    unit_name: str,
    pin_name: str,
    pin_number: str,
    *,
    x_mm: float,
    y_mm: float,
    angle_degrees: float,
    length_mm: float,
    expected_sha256: str,
) -> dict[str, str]:
    """Atomically update only one pin's geometry in a project symbol catalog."""
    from .repository import _named_symbol_node, atomic_write, sha256_file
    from .sexpr import _all, _direct, _dump, _head, parse_sexpr

    target = Path(catalog_path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"Project facade catalog is missing: {target}")
    current_hash = sha256_file(target)
    if current_hash != expected_sha256:
        raise RuntimeError(
            "The project symbol catalog changed outside the facade editor. "
            "Reopen the editor to preserve the concurrent change."
        )
    values = (x_mm, y_mm, angle_degrees, length_mm)
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError("Pin geometry must use finite numeric values.")
    if abs(x_mm) > 1000 or abs(y_mm) > 1000:
        raise ValueError("Pin coordinates must be within ±1000 mm.")
    normalized_angle = angle_degrees % 360
    if min(abs(normalized_angle - value) for value in (0, 90, 180, 270, 360)) > 1e-6:
        raise ValueError("Pin angles must be 0, 90, 180, or 270 degrees.")
    if not 0.1 <= length_mm <= 100:
        raise ValueError("Pin length must be between 0.1 mm and 100 mm.")

    def format_number(value: float) -> str:
        rounded = round(value, 6)
        if abs(rounded) < 0.0000005:
            rounded = 0.0
        return f"{rounded:.6f}".rstrip("0").rstrip(".") or "0"

    document = parse_sexpr(target.read_text(encoding="utf-8"))
    symbol = _named_symbol_node(document, symbol_name, target)
    units = [
        child for child in symbol[1:]
        if _head(child) == "symbol" and len(child) >= 2 and str(child[1]) == unit_name
    ]
    if len(units) != 1:
        raise ValueError(
            f"Expected exactly one pin unit {unit_name!r} in {symbol_name!r}; found {len(units)}."
        )
    matches = []
    for pin in _all(units[0], "pin"):
        name_node = _direct(pin, "name")
        number_node = _direct(pin, "number")
        if (
            name_node is not None and len(name_node) >= 2
            and number_node is not None and len(number_node) >= 2
            and str(name_node[1]) == pin_name
            and str(number_node[1]) == pin_number
        ):
            matches.append(pin)
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one {pin_name!r} (pin {pin_number}) in {unit_name!r}; "
            f"found {len(matches)}."
        )
    pin = matches[0]
    at_node = _direct(pin, "at")
    length_node = _direct(pin, "length")
    if at_node is None or len(at_node) < 4 or length_node is None or len(length_node) < 2:
        raise ValueError(f"Pin {pin_name!r} has incomplete geometry in {target}.")
    at_node[1] = format_number(x_mm)
    at_node[2] = format_number(y_mm)
    at_node[3] = str(round(normalized_angle) % 360)
    length_node[1] = format_number(length_mm)
    atomic_write(target, _dump(document) + "\n")
    return {
        "x": str(at_node[1]),
        "y": str(at_node[2]),
        "angle": str(at_node[3]),
        "length": str(length_node[1]),
        "sha256": sha256_file(target),
    }


def _facade_pin_geometry_rows(catalog_path: str | Path, symbol_name: str):
    """Read editable geometry rows and the catalog digest for one facade symbol."""

    from .repository import _named_symbol_node, sha256_file
    from .sexpr import _all, _direct, _head, parse_sexpr

    target = Path(catalog_path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"The project facade catalog is missing: {target}")
    symbol_name = str(symbol_name or "").strip()
    if not symbol_name or any(char.isspace() for char in symbol_name):
        raise ValueError("The selected block has an invalid library symbol identifier.")

    document = parse_sexpr(target.read_text(encoding="utf-8"))
    symbol = _named_symbol_node(document, symbol_name, target)
    pin_units = [
        child for child in symbol[1:]
        if _head(child) == "symbol" and len(child) >= 2
        and str(child[1]).startswith(symbol_name + "_")
    ]
    rows = []
    for unit in pin_units:
        unit_name = str(unit[1])
        for pin_index, pin in enumerate(_all(unit, "pin")):
            name_node = _direct(pin, "name")
            number_node = _direct(pin, "number")
            at_node = _direct(pin, "at")
            length_node = _direct(pin, "length")
            if (
                name_node is None or len(name_node) < 2
                or number_node is None or len(number_node) < 2
                or at_node is None or len(at_node) < 4
                or length_node is None or len(length_node) < 2
            ):
                raise ValueError(
                    f"Facade pin {unit_name}[{pin_index}] has an incomplete geometry definition."
                )
            rows.append({
                "unit": unit_name,
                "index": pin_index,
                "name": str(name_node[1]),
                "number": str(number_node[1]),
                "electrical_type": str(pin[1]),
                "x": str(at_node[1]),
                "y": str(at_node[2]),
                "angle": str(at_node[3]),
                "length": str(length_node[1]),
            })
    if not rows:
        raise ValueError(f"The facade {symbol_name!r} contains no editable pins.")
    return rows, sha256_file(target)


_SCHEMATIC_PAGE_SIZES_MM: dict[int, tuple[float, float]] = {
    # KiCad PageSize enum values; dimensions are default landscape sizes.
    1: (210.0, 148.0),       # A5
    2: (297.0, 210.0),       # A4
    3: (420.0, 297.0),       # A3
    4: (594.0, 420.0),       # A2
    5: (841.0, 594.0),       # A1
    6: (1189.0, 841.0),      # A0
    7: (279.4, 215.9),       # ANSI A
    8: (431.8, 279.4),       # ANSI B
    9: (558.8, 431.8),       # ANSI C
    10: (863.6, 558.8),      # ANSI D
    11: (1117.6, 863.6),     # ANSI E
    12: (812.8, 812.8),      # Gerber
    13: (279.4, 215.9),      # US Letter
    14: (355.6, 215.9),      # US Legal
    15: (431.8, 279.4),      # US Ledger
}
_SCHEMATIC_GRID_MM = 1.27


def _schematic_page_center_mm(schematic) -> tuple[float, float]:
    """Return the active sheet's page center, snapped to KiCad's 50 mil grid."""
    settings_getter = getattr(schematic, "get_page_settings", None)
    if not callable(settings_getter):
        raise TypeError("The active schematic does not expose page settings.")
    settings = settings_getter()
    page_size = int(getattr(settings, "page_size", 0) or 0)

    if page_size == 16:  # PS_USER
        custom = getattr(settings, "user_page_size", None)
        if custom is None:
            raise RuntimeError("The custom schematic page size is unavailable.")
        # KiCad IPC Vector2 coordinates are expressed in nanometres.
        width_mm = float(custom.x) / 1_000_000
        height_mm = float(custom.y) / 1_000_000
    else:
        try:
            width_mm, height_mm = _SCHEMATIC_PAGE_SIZES_MM[page_size]
        except KeyError as exc:
            raise RuntimeError(
                f"Unsupported KiCad schematic page-size enum: {page_size}."
            ) from exc
        if int(getattr(settings, "orientation", 0) or 0) == 2:  # PO_PORTRAIT
            width_mm, height_mm = height_mm, width_mm

    if (
        not math.isfinite(width_mm)
        or not math.isfinite(height_mm)
        or width_mm <= 0
        or height_mm <= 0
    ):
        raise RuntimeError("KiCad returned invalid schematic page dimensions.")

    def snap(value: float) -> float:
        return round(round(value / _SCHEMATIC_GRID_MM) * _SCHEMATIC_GRID_MM, 2)

    return snap(width_mm / 2), snap(height_mm / 2)


def _focus_schematic_items_in_editor(schematic, items):
    """Navigate to the owning sheet and center the supplied items in Eeschema."""
    if not items:
        return schematic
    sheet_path = getattr(items[0], "path", None)
    if sheet_path is None or not callable(getattr(schematic, "for_sheet", None)):
        raise RuntimeError("KiCad did not expose the new symbol's owning sheet path.")
    target_schematic = schematic.for_sheet(sheet_path)
    path_proto = getattr(sheet_path, "proto", None)
    if path_proto is None:
        raise RuntimeError(
            "The KiCad Python binding did not expose the sheet-path protobuf "
            "required by FocusOnItems."
        )

    from google.protobuf.empty_pb2 import Empty
    from kipy.proto.common.commands import editor_commands_pb2

    command = editor_commands_pb2.FocusOnItems()
    command.document.CopyFrom(target_schematic.document)
    command.document.sheet_path.CopyFrom(path_proto)
    for item in items:
        identifier = getattr(getattr(item, "id", None), "value", None)
        if not identifier:
            identifier = str(getattr(item, "id", "") or "")
        if not identifier:
            raise RuntimeError("KiCad did not return an instance ID for the placed symbol.")
        command.items.add().value = str(identifier)
    target_schematic.client.send(command, Empty)
    return target_schematic


def _is_unsupported_schematic_move_error(exc: Exception) -> bool:
    """Recognize only a missing Eeschema IPC handler, not arbitrary failures."""
    detail = str(exc).casefold()
    return any(
        marker in detail
        for marker in (
            "no handler available for request",
            "unhandled request",
            "unhandled interactivemoveitems",
            "interactive move is not supported",
            "unknown request type",
        )
    )


def place_library_record(record, kicad, project_dir, roots, editor_window_id=None):
    """Register and place the facade using the stock schematic IPC interface."""
    _register_block(project_dir, record, kicad, roots)
    if not _LAST_LIBRARY_RELOAD_OK:
        return None
    return _start_native_symbol_placement(kicad, editor_window_id, str(record.manifest["symbol_name"]))


def _start_native_symbol_placement(
    kicad,
    _editor_window_id: str | None,
    symbol_name: str,
):
    """Create a facade and use Eeschema's native move tool when its IPC API exists.

    Newer KiCad builds can expose Schematic.interactive_move(), the schematic
    counterpart of Board.interactive_move(). When present, the same API commit
    that creates the symbol is transferred to that native tool, so confirm and
    cancel remain one undoable operation.

    Current KiCad builds do not yet register that schematic IPC handler. In
    that case, the still-functional fallback commits the new facade at the
    active page center, focuses it in the viewport, selects it, and saves.
    No keyboard or platform-specific window automation is used.
    """
    if not symbol_name or any(char.isspace() for char in symbol_name):
        raise ValueError("The selected block has an invalid KiCad symbol name.")
    schematic = kicad.get_schematic()
    if schematic is None:
        raise RuntimeError("No active schematic was found in Eeschema.")

    from kipy.geometry import Vector2

    x_mm, y_mm = _schematic_page_center_mm(schematic)
    symbol_id = f"{LIBRARY_NICKNAME}:{symbol_name}"
    position = Vector2.from_xy_mm(x_mm, y_mm)

    interactive_move = getattr(schematic, "interactive_move", None)
    begin_commit = getattr(schematic, "begin_commit", None)
    push_commit = getattr(schematic, "push_commit", None)
    drop_commit = getattr(schematic, "drop_commit", None)

    # Interactive move owns the insertion commit until the user confirms or
    # cancels it. Use this path only when the binding exposes the complete
    # transaction contract. Current Eeschema builds do not; their documented
    # PlaceSymbolFromLibrary call commits its own placement at the given point.
    can_transfer_commit = all(
        callable(method)
        for method in (interactive_move, begin_commit, push_commit, drop_commit)
    )
    if can_transfer_commit:
        commit = begin_commit()
        try:
            instance = schematic.place_symbol_from_library(symbol_id, position)
        except Exception:
            with contextlib.suppress(Exception):
                drop_commit(commit)
            raise

        try:
            interactive_move(instance.id)
            LOG.info("Started native Eeschema cursor placement for %s.", symbol_id)
            return instance, True
        except Exception as exc:
            if not _is_unsupported_schematic_move_error(exc):
                # Busy, stale-ID, validation, transport, and editor failures are
                # real failures, not evidence that the capability is missing.
                with contextlib.suppress(Exception):
                    drop_commit(commit)
                raise
            # A newer Python wrapper may be installed before the connected
            # Eeschema server implements the command. Commit at page centre,
            # then use the same verified focus/selection path as older builds.
            LOG.info(
                "Schematic interactive move IPC is unavailable; using page-center placement: %s",
                exc,
            )
            try:
                push_commit(commit, f"Place functional block {symbol_name}")
            except Exception:
                with contextlib.suppress(Exception):
                    drop_commit(commit)
                raise
    else:
        # Keep the supported fixed-coordinate route usable with the public
        # Schematic API, which does not currently expose begin_commit().
        instance = schematic.place_symbol_from_library(symbol_id, position)

    target_schematic = _focus_schematic_items_in_editor(schematic, [instance])
    target_schematic.clear_selection()
    target_schematic.add_to_selection([instance])
    selected = _safe_schematic_selection(target_schematic)
    instance_id = str(
        getattr(getattr(instance, "id", None), "value", None) or instance.id
    )
    if not any(
        str(getattr(getattr(item, "id", None), "value", None) or item.id)
        == instance_id
        for item in selected
    ):
        raise RuntimeError("KiCad did not confirm selection of the newly placed block.")
    target_schematic.save()
    return instance, False


def _library_record_search_text(record) -> str:
    manifest = record.manifest
    parts = [
        str(manifest.get("name", "")),
        str(manifest.get("description", "")),
        str(manifest.get("slug", "")),
    ]
    parts.extend(
        f"{pin.get('name', '')} {pin.get('electrical_type', '')}"
        for pin in manifest.get("pins", [])
    )
    parts.extend(
        f"{parameter.get('name', '')} {parameter.get('type', '')}"
        for parameter in manifest.get("parameters", [])
    )
    parts.extend(
        str(variant.get("value", ""))
        for variant in manifest.get("variants", [])
    )
    parts.extend(str(layout.get("name", "")) for layout in _layout_choices(record))
    return " ".join(parts).casefold()


def _filter_library_records(records: list, query: str) -> list:
    """Filter blocks by name, description, pins, parameters, variants or layouts."""
    needle = str(query or "").strip().casefold()
    if not needle:
        return list(records)
    return [
        record for record in records
        if needle in _library_record_search_text(record)
    ]


def _preferred_library_selection(visible_records: list, selected_record):
    """Keep the current block selected while it remains visible after filtering."""
    if not visible_records:
        return None
    if selected_record is not None:
        selected_id = str(selected_record.manifest.get("block_id", ""))
        for record in visible_records:
            if record.path == selected_record.path and str(record.manifest.get("block_id", "")) == selected_id:
                return record
    return visible_records[0]


def _register_implementation_catalog(record, library_roots: list[Path]) -> Path:
    """Register every shared facade so implementation editors can use Add Symbol."""
    catalog = build_project_symbol_catalog(record.path, library_roots)
    return register_project_symbol_library(
        record.path,
        LIBRARY_NICKNAME,
        catalog,
        description="KiCad Blocks — registered child facades",
        replace_existing=True,
    )


def block_asset(record, filename: str, suffix: str) -> Path:
    """Resolve a block asset while rejecting traversal, wrong types and missing files."""
    path = (record.path / filename).resolve()
    if not path.is_relative_to(record.path.resolve()) or path.suffix != suffix or not path.is_file():
        raise ValueError("The requested block asset is missing or outside its block.")
    return path


def _launch_block_asset(
    kicad,
    path: Path,
    description: str,
    *,
    editor_window_id: str | None = None,
):
    """Open a stored KiCad asset with the executable resolved by KiCad."""
    del editor_window_id  # No portable cross-process transient-owner API is exposed by KiCad IPC.
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"The selected {description} is missing: {path}")
    executable_name = "pcbnew" if description == "PCB layout" else "eeschema"
    executable = kicad.get_kicad_binary_path(executable_name)
    if not executable:
        raise RuntimeError(f"KiCad did not provide an executable path for {description}.")
    return subprocess.Popen([executable, str(path)], close_fds=True)


def _save_block_variants(
    record, variants: list[dict], *, default_variant=_KEEP_DEFAULT_VARIANT, check_identity=False
) -> None:
    """Publish implementation variants and the explicitly selected default."""
    import shutil

    from .model import slugify
    from .repository import (
        MANIFEST_NAME,
        _record,
        atomic_write,
        read_manifest,
        refresh_library_block,
    )

    block_path = Path(record.path).resolve()
    manifest = read_manifest(block_path)
    if check_identity and any(manifest.get(key) != record.manifest.get(key)
                              for key in ("block_id", "revision", "version")):
        raise RuntimeError("The block changed while editing implementations. Refresh the library and try again.")
    previous = list(manifest.get("variants", []))
    previous_files = {str(item["file"]) for item in previous}
    previous_layout_by_value = {
        str(item.get("value", "")).casefold(): str(item.get("layout_id", "")).casefold()
        for item in previous if item.get("layout_id")
    }
    previous_layout_by_file = {
        str(item.get("file", "")).casefold(): str(item.get("layout_id", "")).casefold()
        for item in previous if item.get("layout_id")
    }
    normalized = []
    retained_files = set()
    files_to_copy = []
    added_files = set()
    seen_values = set()
    seen_files = set()

    for item in variants:
        value = str(item.get("value", "")).strip()
        if not value or value.casefold() in seen_values:
            raise ValueError(f"Implementation values must be unique and non-empty: {value!r}")
        seen_values.add(value.casefold())

        if item.get("file"):
            filename = str(item["file"])
            source = (
                Path(item["source"]).expanduser().resolve()
                if item.get("source")
                else None
            )
        else:
            source = Path(item.get("source", "")).expanduser().resolve()
            if not source.is_file() or source.suffix.casefold() != ".kicad_sch":
                raise ValueError("Implementation variant must be an existing .kicad_sch file: " + str(source))
            stem = slugify(value)
            filename = f"implementation_{stem}.kicad_sch"
            suffix = 2
            while (
                ((block_path / filename).exists() and filename not in previous_files)
                or filename.casefold() in seen_files
            ):
                filename = f"implementation_{stem}_{suffix}.kicad_sch"
                suffix += 1

        if Path(filename).name != filename or Path(filename).suffix.casefold() != ".kicad_sch":
            raise ValueError(f"Unsafe implementation filename: {filename!r}")
        if filename.casefold() in seen_files:
            raise ValueError(f"Two implementation variants use the same file: {filename!r}")
        seen_files.add(filename.casefold())
        destination = block_path / filename
        if source is not None and source != destination.resolve():
            files_to_copy.append((source, destination))
            added_files.add(filename)
        retained_files.add(filename)
        descriptor = {"value": value, "file": filename}
        linked_layout = (
            item.get("layout_id")
            or previous_layout_by_file.get(filename.casefold())
            or previous_layout_by_value.get(value.casefold())
        )
        if linked_layout:
            descriptor["layout_id"] = str(linked_layout).casefold()
        normalized.append(descriptor)

    available_values = {item["value"].casefold() for item in normalized}
    dangling_profiles = [
        str(item.get("name", item.get("id", "Unnamed profile")))
        for item in manifest.get("profiles", [])
        if item.get("variant") and str(item["variant"]).casefold() not in available_values
    ]
    if dangling_profiles:
        raise ValueError(
            "These configuration profiles still use an implementation being removed or renamed: "
            + ", ".join(dangling_profiles)
            + ". Update those profiles before changing the implementation list."
        )

    new_value_by_file = {str(item["file"]).casefold(): str(item["value"]) for item in normalized}
    old_value_to_new = {}
    for old in previous:
        replacement_value = new_value_by_file.get(str(old.get("file", "")).casefold())
        old_value_to_new[str(old.get("value", "")).casefold()] = replacement_value

    if default_variant is _KEEP_DEFAULT_VARIANT:
        previous_default = str(manifest.get("default_variant") or "").casefold()
        selected_default = old_value_to_new.get(previous_default) if previous_default else None
    elif default_variant is None or str(default_variant).strip().casefold() in {"", "default", "base"}:
        selected_default = None
    else:
        selected_default = next(
            (item["value"] for item in normalized
             if item["value"].casefold() == str(default_variant).strip().casefold()),
            None,
        )
        if selected_default is None:
            raise ValueError(f"Default implementation {default_variant!r} is not in the saved variant list.")

    copied_paths = []
    try:
        for source, destination in files_to_copy:
            shutil.copy2(source, destination)
            copied_paths.append(destination)
    except OSError:
        for path in copied_paths:
            path.unlink(missing_ok=True)
        raise

    removed_files = previous_files - retained_files
    manifest["variants"] = normalized
    if selected_default:
        manifest["default_variant"] = selected_default
    else:
        manifest.pop("default_variant", None)

    # Keep per-layout implementation tags valid when selectors are renamed or removed.
    for layout in manifest.get("layouts", []):
        links = []
        for raw_link in layout.get("implementations", []):
            key = str(raw_link).casefold()
            if key == "default":
                link = "Default"
            elif key in old_value_to_new:
                link = old_value_to_new[key]
            else:
                link = next(
                    (item["value"] for item in normalized if item["value"].casefold() == key),
                    None,
                )
            if link and link not in links:
                links.append(link)
        if not links:
            links = ["Default"]
        layout["implementations"] = links

    manifest["files"] = [
        filename for filename in manifest.get("files", []) if filename not in removed_files
    ]
    for filename in sorted(added_files):
        if filename not in manifest["files"]:
            manifest["files"].append(filename)
    atomic_write(
        block_path / MANIFEST_NAME,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )
    updated = _record(block_path)
    result = refresh_library_block(updated)
    if not result.get("changed"):
        manifest = read_manifest(block_path)
        manifest["version"] = int(manifest.get("version", 1)) + 1
        atomic_write(
            block_path / MANIFEST_NAME,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )
    for filename in removed_files:
        (block_path / filename).unlink(missing_ok=True)


def _save_block_parameters(
    record,
    parameters: list[dict],
    *,
    expected_revision: str | None = None,
    expected_block_id: str | None = None,
    expected_version: int | None = None,
):
    """Validate and atomically save typed parameter declarations.

    Existing profiles are normalized against the proposed schema before the
    write. Removing or changing a parameter therefore cannot leave a profile
    with an unknown key or an invalid typed override.
    """
    from .model import normalize_parameters, normalize_profiles
    from .repository import (
        MANIFEST_NAME,
        _record,
        atomic_write,
        read_manifest,
        refresh_library_block,
    )

    block_path = Path(record.path).resolve()
    manifest = read_manifest(block_path)

    def verify_expected_identity(current):
        if expected_block_id is not None and current.get("block_id") != expected_block_id:
            raise RuntimeError(
                "The managed block identity changed. Close and reopen the Parameters manager."
            )
        if expected_revision is not None and current.get("revision") != expected_revision:
            raise RuntimeError(
                "The block assets changed while the Parameters manager was open. "
                "Close and reopen it before making more changes."
            )
        if expected_version is not None and current.get("version") != expected_version:
            raise RuntimeError(
                "The block metadata changed while the Parameters manager was open. "
                "Close and reopen it before making more changes."
            )

    verify_expected_identity(manifest)
    normalized = normalize_parameters(parameters)
    from .model import slugify
    layouts = [dict(item) for item in _layout_choices(record)]
    for item in layouts:
        item["id"] = str(
            item.get("id")
            or slugify(str(item.get("name") or Path(str(item.get("file") or "")).stem))
        ).casefold()
    profiles = normalize_profiles(
        manifest.get("profiles", []),
        normalized,
        manifest.get("variants", []),
        layouts,
        default_layout=manifest.get("default_layout"),
    )
    verify_expected_identity(read_manifest(block_path))
    manifest["parameters"] = normalized
    manifest["profiles"] = profiles
    atomic_write(
        block_path / MANIFEST_NAME,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )
    updated = _record(block_path)
    result = refresh_library_block(updated)
    if not result.get("changed"):
        manifest = read_manifest(block_path)
        manifest["version"] = int(manifest.get("version", 1)) + 1
        atomic_write(
            block_path / MANIFEST_NAME,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )
    return _record(block_path)


def _save_block_profiles(
    record,
    profiles: list[dict],
    *,
    expected_revision: str | None = None,
    expected_block_id: str | None = None,
    expected_version: int | None = None,
):
    """Validate and atomically save profile definitions without changing block assets.

    The expected identity is checked both before validation and immediately
    before manifest replacement so a native modal editor cannot overwrite a
    concurrent library update.
    """
    from .model import normalize_profiles
    from .repository import (
        MANIFEST_NAME,
        _record,
        atomic_write,
        read_manifest,
        refresh_library_block,
    )

    block_path = Path(record.path).resolve()
    manifest = read_manifest(block_path)

    def verify_expected_identity(current):
        if expected_block_id is not None and current.get("block_id") != expected_block_id:
            raise RuntimeError(
                "The managed block identity changed. Close and reopen the Profiles manager."
            )
        if expected_revision is not None and current.get("revision") != expected_revision:
            raise RuntimeError(
                "The block assets changed while the Profiles manager was open. "
                "Close and reopen it before making more changes."
            )
        if expected_version is not None and current.get("version") != expected_version:
            raise RuntimeError(
                "The block metadata changed while the Profiles manager was open. "
                "Close and reopen it before making more changes."
            )

    verify_expected_identity(manifest)
    from .model import slugify
    layouts = [dict(item) for item in _layout_choices(record)]
    for item in layouts:
        item["id"] = str(
            item.get("id")
            or slugify(str(item.get("name") or Path(str(item.get("file") or "")).stem))
        ).casefold()
    normalized = normalize_profiles(
        profiles,
        manifest.get("parameters", []),
        manifest.get("variants", []),
        layouts,
        default_layout=manifest.get("default_layout"),
    )
    verify_expected_identity(read_manifest(block_path))
    manifest["profiles"] = normalized
    atomic_write(
        block_path / MANIFEST_NAME,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )
    updated = _record(block_path)
    result = refresh_library_block(updated)
    if not result.get("changed"):
        manifest = read_manifest(block_path)
        manifest["version"] = int(manifest.get("version", 1)) + 1
        atomic_write(
            block_path / MANIFEST_NAME,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )
    return _record(block_path)


def _save_block_layouts(
    record,
    layouts: list[dict],
    *,
    default_layout_id: str | None,
    variant_layouts: dict[str, str] | None = None,
    layout_implementations: dict[str, list[str]] | None = None,
    expected_revision: str | None = None,
    expected_block_id: str | None = None,
):
    """Copy PCB assets and atomically save non-empty implementation associations."""
    import shutil

    from .model import slugify
    from .repository import (
        MANIFEST_NAME,
        _record,
        atomic_write,
        read_manifest,
        refresh_library_block,
    )

    block_path = Path(record.path).resolve()
    manifest = read_manifest(block_path)

    def verify_expected_identity(current):
        if expected_block_id is not None and current.get("block_id") != expected_block_id:
            raise RuntimeError(
                "The managed block identity changed. Close and reopen the PCB layout manager."
            )
        if expected_revision is not None and current.get("revision") != expected_revision:
            raise RuntimeError(
                "The block changed while the PCB layout manager was open. "
                "Close and reopen it before making more changes."
            )

    verify_expected_identity(manifest)
    previous = list(manifest.get("layouts", []))
    previous_files = {
        str(name)
        for item in previous
        for name in (item.get("file"), item.get("project_file"))
        if name
    }
    previous_files.update(
        str(name)
        for name in (manifest.get("layout_file"), manifest.get("layout_project_file"))
        if name
    )
    raw_default = str(default_layout_id or "").casefold()
    if not raw_default and layouts:
        first = layouts[0]
        raw_default = str(first.get("id") or slugify(str(first.get("name", "")))).casefold()
    variant_links = variant_layouts or {}
    implementation_names = {
        "default": "Default",
        **{
            str(item["value"]).casefold(): str(item["value"])
            for item in manifest.get("variants", [])
        },
    }
    requested_implementation_links = {
        str(key).casefold(): list(values)
        for key, values in (layout_implementations or {}).items()
    }

    normalized = []
    files_to_copy = []
    added_files = set()
    seen_ids = set()
    seen_names = set()
    seen_files = set()

    for item in layouts:
        name = str(item.get("name", "")).strip()
        layout_id = str(item.get("id") or slugify(name)).casefold()
        source_value = item.get("source")
        if not name or len(name) > 80 or not re.fullmatch(r"[a-z0-9_]+", layout_id):
            raise ValueError(
                "PCB layouts need a name and a lowercase ID using letters, numbers or underscores."
            )
        if layout_id in seen_ids or name.casefold() in seen_names:
            raise ValueError(f"Duplicate PCB layout name or ID: {name!r}.")
        seen_ids.add(layout_id)
        seen_names.add(name.casefold())

        if source_value:
            source = Path(source_value).expanduser().resolve()
            if not source.is_file() or source.suffix.casefold() != ".kicad_pcb":
                raise ValueError(f"PCB layout must be an existing .kicad_pcb file: {source}")
            filename = f"layout_{layout_id}.kicad_pcb"
            counter = 2
            while (
                ((block_path / filename).exists() and filename not in previous_files)
                or filename.casefold() in seen_files
            ):
                filename = f"layout_{layout_id}_{counter}.kicad_pcb"
                counter += 1
            destination = block_path / filename
            if source != destination.resolve():
                files_to_copy.append((source, destination))
                added_files.add(filename)
        else:
            filename = str(item.get("file", ""))
            if (
                Path(filename).name != filename
                or Path(filename).suffix.casefold() != ".kicad_pcb"
                or not (block_path / filename).is_file()
            ):
                raise ValueError(f"Stored PCB layout file is missing or unsafe: {filename!r}")

        if filename.casefold() in seen_files:
            raise ValueError(f"Two PCB layouts use the same file: {filename!r}")
        seen_files.add(filename.casefold())

        project_source_value = item.get("project_source")
        if project_source_value:
            project_source = Path(project_source_value).expanduser().resolve()
            if not project_source.is_file() or project_source.suffix.casefold() != ".kicad_pro":
                raise ValueError(
                    f"PCB project settings must be an existing .kicad_pro file: {project_source}"
                )
            project_filename = f"layout_{layout_id}.kicad_pro"
            project_destination = block_path / project_filename
            if project_source != project_destination.resolve():
                files_to_copy.append((project_source, project_destination))
                added_files.add(project_filename)
        else:
            project_filename = item.get("project_file")
            if project_filename and (
                Path(str(project_filename)).name != str(project_filename)
                or Path(str(project_filename)).suffix.casefold() != ".kicad_pro"
                or not (block_path / str(project_filename)).is_file()
            ):
                raise ValueError(
                    f"Stored project-settings file is missing or unsafe: {project_filename!r}"
                )

        raw_links = requested_implementation_links.get(
            layout_id, item.get("implementations")
        )
        if raw_links is None:
            raw_links = []
            if layout_id == raw_default:
                raw_links.append("Default")
            raw_links.extend(
                str(value)
                for value, linked in variant_links.items()
                if str(linked).casefold() == layout_id
            )
        normalized_links = []
        for raw_link in raw_links:
            key = str(raw_link).strip().casefold()
            label = implementation_names.get(key)
            if label is None:
                raise ValueError(
                    f"PCB layout {name!r} links to unknown implementation {raw_link!r}."
                )
            if label not in normalized_links:
                normalized_links.append(label)
        if not normalized_links:
            normalized_links = ["Default"]

        descriptor = {
            "id": layout_id,
            "name": name,
            "file": filename,
            "project_file": project_filename,
            "implementations": normalized_links,
        }
        if item.get("ports") is not None:
            descriptor["ports"] = dict(item["ports"])
        normalized.append(descriptor)

    available_ids = {item["id"] for item in normalized}
    if raw_default and raw_default not in available_ids:
        raise ValueError(f"Default PCB layout {raw_default!r} is not defined.")
    if normalized and not raw_default:
        raw_default = normalized[0]["id"]

    updated_variants = []
    for variant in manifest.get("variants", []):
        updated = dict(variant)
        if not normalized:
            updated.pop("layout_id", None)
            updated_variants.append(updated)
            continue
        linked_id = variant_links.get(str(variant["value"]))
        if linked_id is None:
            linked_id = variant_links.get(
                str(variant["value"]).casefold(), variant.get("layout_id")
            )
        if normalized and not linked_id:
            linked_id = raw_default
        if linked_id:
            linked_id = str(linked_id).casefold()
            if linked_id not in available_ids:
                raise ValueError(
                    f"Implementation {variant['value']!r} links to unknown PCB layout {linked_id!r}."
                )
            updated["layout_id"] = linked_id
        else:
            updated.pop("layout_id", None)
        updated_variants.append(updated)

    copied_paths = []
    try:
        for source, destination in files_to_copy:
            shutil.copy2(source, destination)
            copied_paths.append(destination)
    except OSError:
        for copied in copied_paths:
            copied.unlink(missing_ok=True)
        raise

    removed_files = previous_files - {
        str(name)
        for item in normalized
        for name in (item.get("file"), item.get("project_file"))
        if name
    }
    manifest["layouts"] = normalized
    manifest["default_layout"] = raw_default or None
    manifest["variants"] = updated_variants
    default_layout = next(
        (item for item in normalized if item["id"] == raw_default),
        {},
    )
    manifest["layout_file"] = default_layout.get("file")
    manifest["layout_project_file"] = default_layout.get("project_file")
    manifest["files"] = [
        name for name in manifest.get("files", []) if name not in removed_files
    ]
    for name in sorted(added_files):
        if name not in manifest["files"]:
            manifest["files"].append(name)
    if expected_revision is not None or expected_block_id is not None:
        try:
            # Modal native prompts may remain open while another editor or
            # process changes the same block. Recheck after asset copies and
            # immediately before the atomic manifest replacement.
            verify_expected_identity(read_manifest(block_path))
        except Exception:
            for copied in copied_paths:
                copied.unlink(missing_ok=True)
            raise
    atomic_write(
        block_path / MANIFEST_NAME,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )
    updated_record = _record(block_path)
    result = refresh_library_block(updated_record)
    if not result.get("changed"):
        manifest = read_manifest(block_path)
        manifest["version"] = int(manifest.get("version", 1)) + 1
        atomic_write(
            block_path / MANIFEST_NAME,
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        )
    for filename in removed_files:
        (block_path / filename).unlink(missing_ok=True)
    return _record(block_path)


def _new_blank_pcb_source() -> Path:
    """Create a minimal empty KiCad PCB document for a new stored layout."""
    descriptor, filename = tempfile.mkstemp(prefix="kicad-blocks-layout-", suffix=".kicad_pcb")
    os.close(descriptor)
    path = Path(filename)
    path.write_text(
        '(kicad_pcb\n'
        '  (version 20250114)\n'
        '  (generator "pcbnew")\n'
        '  (general (thickness 1.6))\n'
        '  (paper "A4")\n'
        '  (layers\n'
        '    (0 "F.Cu" signal)\n'
        '    (31 "B.Cu" signal)\n'
        '    (32 "B.Adhes" user "B.Adhesive")\n'
        '    (33 "F.Adhes" user "F.Adhesive")\n'
        '    (34 "B.Paste" user)\n'
        '    (35 "F.Paste" user)\n'
        '    (36 "B.SilkS" user)\n'
        '    (37 "F.SilkS" user)\n'
        '    (38 "B.Mask" user)\n'
        '    (39 "F.Mask" user)\n'
        '    (40 "Dwgs.User" user)\n'
        '    (41 "Cmts.User" user)\n'
        '    (42 "Eco1.User" user)\n'
        '    (43 "Eco2.User" user)\n'
        '    (44 "Edge.Cuts" user)\n'
        '    (45 "Margin" user)\n'
        '    (46 "B.CrtYd" user)\n'
        '    (47 "F.CrtYd" user)\n'
        '    (48 "B.Fab" user)\n'
        '    (49 "F.Fab" user)\n'
        '  )\n'
        '  (setup)\n'
        '  (net 0 "")\n'
        ')\n',
        encoding="utf-8",
    )
    return path


def _new_blank_schematic_source() -> Path:
    """Create a valid empty KiCad schematic as a temporary source for a new variant."""
    import uuid as uuid_module

    descriptor, filename = tempfile.mkstemp(prefix="kicad-blocks-implementation-", suffix=".kicad_sch")
    os.close(descriptor)
    path = Path(filename)
    path.write_text(
        "(kicad_sch (version 20250114) (generator \"eeschema\")\n"
        f"  (uuid \"{uuid_module.uuid4()}\")\n"
        '  (paper "A4")\n'
        "  (lib_symbols)\n"
        '  (sheet_instances (path "/" (page "1")))\n'
        "  (embedded_fonts no)\n"
        ")\n",
        encoding="utf-8",
    )
    return path


def _field_value(instance, field_name: str) -> str:
    for field in getattr(instance, "user_fields", ()):
        if str(getattr(field, "name", "")) == field_name:
            return str(getattr(getattr(field, "text", None), "value", "") or "").strip()
    return ""


def _sheet_variables_for_symbol(schematic, instance) -> dict[str, str]:
    """Collect custom fields on hierarchical sheet symbols containing this occurrence."""
    sheet_path = list(getattr(getattr(instance, "path", None), "path", ()))
    if not sheet_path:
        return {}
    # A hierarchical sheet's custom fields are scoped to that child sheet,
    # not to every descendant sheet in the hierarchy.
    containing_sheet_id = str(sheet_path[-1])
    variables: dict[str, str] = {}
    try:
        sheet_symbols = schematic.get_sheet_symbols()
    except Exception:
        LOG.exception("Could not read hierarchical sheet-symbol properties")
        return variables
    for sheet_symbol in sheet_symbols:
        identifiers = {
            str(getattr(sheet_symbol, "id", "")),
            str(getattr(sheet_symbol, "uuid", "")),
        }
        if containing_sheet_id not in identifiers:
            continue
        for field in getattr(sheet_symbol, "user_fields", ()):
            name = str(getattr(field, "name", "") or "").strip()
            if name and name not in {"Sheet name", "Sheet file"}:
                variables[name] = str(getattr(getattr(field, "text", None), "value", "") or "")
    return variables


def _resolve_variant_text(raw_value: str, project, sheet_variables: dict[str, str]) -> str:
    """Expand sheet custom fields and normal KiCad project text variables."""
    import re

    token = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
    value = str(raw_value or "").strip()
    if not value:
        return ""
    for _ in range(12):
        previous = value

        def replace_sheet(match):
            return sheet_variables.get(match.group(1), match.group(0))

        value = token.sub(replace_sheet, value)
        if hasattr(project, "expand_text_variables"):
            value = project.expand_text_variables(value)
        if value == previous:
            break
    unresolved = token.search(value)
    if unresolved:
        raise ValueError(
            f"Could not resolve KiCad text variable ${unresolved.group(1)} "
            "for this block instance. Define it as a project text variable or "
            "a custom field on the containing sheet symbol."
        )
    return value.strip()


def open_block_implementation(kicad, record, library_roots, variant: str | None):
    """Open the exact implementation after checking the asset and registering its catalog."""
    name = (record.manifest["implementation_file"] if variant is None
            else resolve_variant_implementation(record.manifest, variant))
    path = block_asset(record, name, ".kicad_sch")
    if package_owner(record.path.parent) == record.path.parent:
        _register_implementation_catalog(record, library_roots)
    return _launch_block_asset(kicad, path, "implementation schematic")


def open_instance_implementation(library_roots, schematic, kicad, project_dir, instance):
    """Resolve the placed occurrence independently of the library browser selection."""
    record = _block_record_for_instance(library_roots, project_dir, instance)
    variant = _resolve_variant_text(
        _field_value(instance, VARIANT_FIELD_NAME),
        schematic.get_project(),
        _sheet_variables_for_symbol(schematic, instance),
    )
    return open_block_implementation(kicad, record, library_roots, variant)


def _facade_pin_geometry_signature(definition):
    """Return stable pin numbers/units/connection points for migration-safe refresh."""
    signature = []
    for pin in getattr(definition, "pins", ()):
        position = getattr(pin, "position", None)
        if position is None or not hasattr(position, "x") or not hasattr(position, "y"):
            return None
        unit = getattr(pin, "unit", 1)
        unit = getattr(unit, "unit", unit)
        body = getattr(pin, "body_style", "")
        body = getattr(body, "style", body)
        signature.append((
            str(getattr(pin, "number", "")),
            str(unit),
            str(body),
            int(position.x),
            int(position.y),
        ))
    return tuple(sorted(signature))


def _preserve_instance_pin_ids(existing_definition, updated_definition) -> int:
    """Carry existing schematic pin KIIDs into a replacement library definition.

    Library pin KIIDs are not a safe replacement for per-instance pin KIIDs.
    KiCad's UpdateItems handler rebuilds the embedded definition from the
    incoming protobuf, so the existing pin identifiers must be transferred
    explicitly before the update request is sent. Matching is by stable
    electrical identity (number, unit, body style and connection point), not
    by pin name, because a hierarchical-label rename must retain its wire.
    """
    from collections import defaultdict, deque

    from kipy.proto.schematic import schematic_types_pb2

    def pin_key(child, pin):
        unit = child.unit.unit if child.HasField("unit") else None
        body_style = child.body_style.style if child.HasField("body_style") else None
        return (
            str(pin.number),
            unit,
            body_style,
            int(pin.position.x_nm),
            int(pin.position.y_nm),
        )

    existing_ids = defaultdict(deque)
    for child in existing_definition.items:
        pin = schematic_types_pb2.SchematicPin()
        if not child.item.Unpack(pin):
            continue
        if not pin.id.value:
            raise RuntimeError(
                f"Placed pin {pin.number!r} has no instance KIID; refusing to replace it."
            )
        saved_id = pin.id.__class__()
        saved_id.CopyFrom(pin.id)
        existing_ids[pin_key(child, pin)].append(saved_id)

    preserved = 0
    for child in updated_definition.items:
        pin = schematic_types_pb2.SchematicPin()
        if not child.item.Unpack(pin):
            continue
        key = pin_key(child, pin)
        candidates = existing_ids.get(key)
        if not candidates:
            raise RuntimeError(
                "Could not match an incoming facade pin to its existing instance KIID "
                f"(number={pin.number!r}, unit={key[1]!r}, body_style={key[2]!r}, "
                f"position=({key[3]}, {key[4]})); refusing to risk disconnecting a wire."
            )
        pin.id.CopyFrom(candidates.popleft())
        child.item.Pack(pin)
        preserved += 1

    remaining = sum(len(values) for values in existing_ids.values())
    if remaining:
        raise RuntimeError(
            f"Could not preserve {remaining} existing schematic pin KIID(s); "
            "refusing to replace the placed facade."
        )
    if preserved == 0:
        raise RuntimeError("The updated facade definition contains no schematic pins.")
    return preserved


def _refresh_placed_facade_instances(kicad, schematic, record) -> dict[str, list[str]]:
    """Refresh embedded symbol definitions when pin topology has not changed."""
    nickname = str(record.manifest.get("library_nickname") or LIBRARY_NICKNAME)
    symbol_name = str(record.manifest.get("symbol_name") or "")
    target_id = f"{nickname}:{symbol_name}"
    result = {"updated": [], "topology_skipped": []}
    if schematic is None:
        return result

    library_definition = kicad.get_library_symbol(
        target_id, document=schematic.document
    )
    new_signature = _facade_pin_geometry_signature(library_definition)
    definition_proto = getattr(library_definition, "proto", None)
    if new_signature is None or definition_proto is None:
        raise RuntimeError(
            f"KiCad did not return a complete IPC pin definition for {target_id}; "
            "placed instances were left unchanged."
        )

    try:
        sheets = list(schematic.iter_sheets())
    except (AttributeError, NotImplementedError):
        sheets = [None]
    if not sheets:
        sheets = [None]

    seen_ids: set[str] = set()
    for sheet in sheets:
        sheet_schematic = schematic.for_sheet(sheet) if sheet is not None else schematic
        pending = []
        for instance in sheet_schematic.get_symbols():
            identifier = getattr(getattr(instance, "definition", None), "id", None)
            instance_library = str(getattr(identifier, "library", "") or "")
            instance_name = str(getattr(identifier, "name", "") or "")
            if (instance_library, instance_name) != (nickname, symbol_name):
                continue
            instance_id = str(getattr(instance, "id", "") or "")
            if not instance_id or instance_id in seen_ids:
                continue
            seen_ids.add(instance_id)
            if _facade_pin_geometry_signature(instance.definition) != new_signature:
                result["topology_skipped"].append(
                    str(getattr(instance, "reference", "") or instance_id)
                )
                continue

            original = instance.proto.__class__()
            original.CopyFrom(instance.proto)
            instance.proto.definition.CopyFrom(definition_proto)
            try:
                _preserve_instance_pin_ids(
                    original.definition,
                    instance.proto.definition,
                )
            except Exception:
                instance.proto.CopyFrom(original)
                raise
            pending.append((instance, original))

        if not pending:
            continue

        commit = sheet_schematic.begin_commit()
        try:
            for instance, _original in pending:
                _update_schematic_item_checked(sheet_schematic, instance)
            sheet_schematic.push_commit(
                commit, f"Refresh {record.name} facade from library"
            )
            sheet_schematic.save()
            result["updated"].extend(
                str(getattr(instance, "reference", "") or getattr(instance, "id", ""))
                for instance, _original in pending
            )
        except Exception:
            with contextlib.suppress(Exception):
                sheet_schematic.drop_commit(commit)
            for instance, original in pending:
                with contextlib.suppress(Exception):
                    instance.proto.CopyFrom(original)
            raise

    return result


def publish_shared_files(library_paths, record, project_dir):
    """Import the saved project facade and publish the revision before editor refresh."""
    require_editable(record.path.parent)
    project_catalog = Path(project_dir).expanduser().resolve() / ".kicad_blocks" / LIBRARY_CATALOG_NAME
    import_project_catalog_facade_edit(record, project_catalog)
    dependency_result = synchronize_block_dependencies(
        record, library_paths, find_kicad_cli()
    )
    record = dependency_result["block"]
    refresh_result = refresh_library_block(record)
    return record, dependency_result, refresh_result


def _publish_record(root, record, kicad, project_dir, schematic=None) -> dict:
    """Publish one selected block and refresh compatible placed facade instances."""
    library_paths = _library_roots_for(root)
    record, dependency_result, refresh_result = publish_shared_files(library_paths, record, project_dir)
    if refresh_result["changed"]:
        record = _register_block(project_dir, record, kicad, library_paths)

    instance_result = {"updated": [], "topology_skipped": []}
    sync_error = None
    if refresh_result["changed"] and schematic is not None:
        try:
            instance_result = _refresh_placed_facade_instances(kicad, schematic, record)
        except Exception as exc:
            sync_error = str(exc)
            LOG.exception("Block published, but placed-instance refresh failed for %s", record.name)

    LOG.info(
        "%s: %s",
        "Library Block Published",
        f"Version: {refresh_result['version']}\n"
        f"Changed files: {', '.join(refresh_result['changed']) or 'none'}\n"
        f"Child blocks: {dependency_result['count']}\n"
        f"Placed instances refreshed: {len(instance_result['updated'])}\n"
        f"Pin topology migration required: {', '.join(instance_result['topology_skipped']) or 'none'}\n"
        + (f"Placed-instance refresh error: {sync_error}\n" if sync_error else "")
        + "Local copies can now synchronize from this revision.",
    )
    return {
        "record": record,
        "refresh": refresh_result,
        "instances": instance_result,
        "sync_error": sync_error,
    }


def _block_record_for_instance(library_root: Path | list[Path], project_dir: Path, instance):
    """Resolve the selected instance to its local copy or any registered shared library."""
    local_record = local_copy_for_instance(project_dir, str(instance.id))
    if local_record is not None:
        return local_record
    return _library_record_for_instance(library_root, instance)


def _open_generated_pcb_copy(kicad, board_path: Path):
    """Open only the newly generated board copy in a separate PCB Editor process."""
    board_path = Path(board_path).expanduser().resolve()
    if not board_path.is_file():
        raise FileNotFoundError(f"Generated PCB board does not exist: {board_path}")
    executable = kicad.get_kicad_binary_path("pcbnew")
    if not executable:
        raise RuntimeError("KiCad did not provide a PCB Editor executable path.")
    return subprocess.Popen([executable, str(board_path)], close_fds=True)


def action_groups():
    """Command labels, help, action IDs and icons for the Blocks menu."""
    return [
        (
            "Use & build",
            [
                (
                    "Browse and place blocks",
                    "Browse registered libraries, preview a block, and place it in the active sheet.",
                    "manage-library",
                    "libraries",
                ),
                (
                    "Create block from selection or sheet",
                    "Select circuit items, including a component and named net labels; select one sheet symbol, or clear the selection to use the open sheet.",
                    "create-block",
                    "create",
                ),
                (
                    "Open block implementation",
                    "Open the implementation for one selected block instance.",
                    "open-implementation",
                    "implementation",
                ),
            ],
        ),
        (
            "Edit & maintain",
            [
                (
                    "Configure selected instance",
                    "Edit the profile, variant, parameters, or PCB layout for one instance.",
                    "configure-instance",
                    "configure",
                ),
                (
                    "Facade pin table…",
                    "Edit only the generated facade pin positions, angles and lengths in this project's symbol catalog.",
                    "edit-facade-pins",
                    "facade",
                ),
                (
                    "Publish implementation",
                    "Publish a library block and refresh compatible placed instances.",
                    "publish-block",
                    "publish",
                ),
                (
                    "Make selected instance local",
                    "Create an independent project-local copy of the selected shared block.",
                    "make-local-copy",
                    "local",
                ),
                (
                    "Synchronize local copy",
                    "Reconcile the selected local implementation with its shared-library source.",
                    "synchronize-local-copy",
                    "sync",
                ),
            ],
        ),
        (
            "Checks & PCB",
            [
                (
                    "Validate registered libraries",
                    "Validate manifests, assets, dependencies, revisions, and recursive ERC.",
                    "validate-libraries",
                    "validate",
                ),
                (
                    "Export recursive BOM",
                    "Export the bill of materials for one block and its dependencies.",
                    "recursive-bom",
                    "bom",
                ),
                (
                    "Run recursive ERC",
                    "Run electrical-rule checks for one implementation and its dependencies.",
                    "recursive-erc",
                    "erc",
                ),
                (
                    "Apply selected PCB layout",
                    "Create a merged board copy from one selected block instance with a stored layout.",
                    "apply-pcb-layout",
                    "pcb",
                ),
                (
                    "Apply multiple PCB layouts",
                    "Create one combined board copy from two or more selected block instances with stored layouts.",
                    "apply-multiple-pcb-layouts",
                    "layouts",
                ),
            ],
        ),
    ]
