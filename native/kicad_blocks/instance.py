"""Build the same instance model from a KUA snapshot and a live write target."""

import hashlib
from pathlib import Path

from . import editor_actions as plugin
from .model import (
    LAYOUT_FIELD_NAME,
    PROFILE_FIELD_NAME,
    VARIANT_FIELD_NAME,
    parameter_field_name,
    resolve_profile_configuration,
    resolve_variant_implementation,
)


def _field_map(pairs):
    """Refuse ambiguous facade fields rather than silently selecting the last one."""
    fields = {}
    for key, value in pairs:
        if key == "Block ID" or key.startswith("KB_"):
            if key in fields:
                raise ValueError(f"Duplicate block field: {key}")
            fields[key] = value
    return fields


def read_symbol(symbol, uuid):
    """Resolve a copied KUA symbol without contacting KiCad or opening a dialog."""
    if symbol is None:
        return None
    if symbol.library != plugin.LIBRARY_NICKNAME and not any(k == "Block ID" for k, _ in symbol.fields):
        return None
    if not Path(symbol.root_file).is_absolute():
        raise ValueError("Save the root schematic before inspecting a block.")
    record = plugin.local_copy_for_instance(Path(symbol.root_file).parent, uuid)
    if record is None:
        record = plugin.library_record_for_symbol(plugin.configured_library_roots(), symbol.library, symbol.name)
    return snapshot(record, symbol.reference, symbol.fields)


def _variant(schematic, item):
    return plugin._resolve_variant_text(
        plugin._field_value(item, VARIANT_FIELD_NAME),
        schematic.get_project(), plugin._sheet_variables_for_symbol(schematic, item),
    )


def snapshot(record, reference, pairs):
    """Copy the editable fields and choices, keeping invalid selectors repairable."""
    manifest = record.manifest
    fields = _field_map(pairs)
    if fields.get("Block ID") and fields["Block ID"] != manifest.get("source_block_id", manifest["block_id"]):
        raise ValueError("This facade belongs to a different block. Check the source link.")
    parameters = manifest.get("parameters", [])
    layouts = plugin._layout_choices(record)
    variants = manifest.get("variants", [])
    profiles = manifest.get("profiles", [])
    required = [parameter_field_name(p["name"]) for p in parameters]
    for choices, key in ((profiles, PROFILE_FIELD_NAME), (variants, VARIANT_FIELD_NAME),
                         (layouts, LAYOUT_FIELD_NAME)):
        if choices:
            required.append(key)
    missing = sorted(set(required) - fields.keys())
    warning = ""
    implementation = ""
    try:
        raw = fields.get(VARIANT_FIELD_NAME, "").strip()
        # The worker expands project and sheet variables in the checked occurrence.
        implementation = (f"{raw} (resolved on use)" if "${" in raw
                          else resolve_variant_implementation(manifest, raw))
    except ValueError as exc:
        warning = str(exc)
    return {
        "identity": [str(record.path), manifest["block_id"], manifest["revision"], fields],
        "title": f"{reference} · {record.name}",
        "local": bool(manifest.get("local_copy")),
        "source": manifest.get("source_path") or str(record.path),
        "version": str(manifest.get("version", "")),
        "implementation": implementation,
        "warning": warning,
        "missing": missing,
        "default": manifest.get("default_variant") or "",
        "default_layout": manifest.get("default_layout") or "",
        "parameters": parameters,
        "profiles": [dict(resolve_profile_configuration(manifest, p["id"]), name=p["name"]) for p in profiles],
        "variants": variants,
        "layouts": layouts,
        "pins": manifest.get("pins", []),
        "values": {key: fields.get(key, "") for key in required},
    }


def _validate(record, schematic, item, values):
    return plugin.instance_configuration_fields(
        record, schematic, item,
        profile_id=values.get(PROFILE_FIELD_NAME, ""),
        variant=values.get(VARIANT_FIELD_NAME, ""),
        layout_id=values.get(LAYOUT_FIELD_NAME),
        parameters={p["name"]: values[parameter_field_name(p["name"])]
                    for p in record.manifest.get("parameters", [])},
    )


def _review_update(client, schematic, item):
    """Prepare a compatible replacement without mutating the live IPC wrapper.

    A saved lib_symbols definition can be shared. Include every sheet occurrence
    in the check, even repeated paths to the same physical symbol.
    """
    identifier = plugin._symbol_identifier(item)
    matches = [
        candidate
        for sheet in schematic.iter_sheets()
        for candidate in schematic.for_sheet(sheet).get_symbols()
        if plugin._symbol_identifier(candidate) == identifier
    ]
    if len(matches) != 1 or str(matches[0].id) != str(item.id):
        refs = ", ".join(str(match.reference) for match in matches)
        raise ValueError(f"Cannot isolate this facade in the project catalog ({refs or 'no match'}). "
                         "Review the shared placements before updating.")
    library = client.get_library_symbol(":".join(identifier), document=schematic.document)
    geometry = plugin._facade_pin_geometry_signature(library)
    if not geometry or geometry != plugin._facade_pin_geometry_signature(item.definition):
        raise ValueError("Pin numbers or connection points changed. Check wiring before replacing this facade.")
    replacement = type(item.proto.definition)()
    replacement.CopyFrom(library.proto)
    plugin._preserve_instance_pin_ids(item.proto.definition, replacement)
    if item.proto.definition == replacement:
        raise ValueError("This facade already matches the project catalog.")
    digest = hashlib.sha256(replacement.SerializeToString(deterministic=True)).hexdigest()
    from kipy.schematic_types import ElectricalPinType

    def describe(pin):
        kind = ElectricalPinType.Name(pin.electrical_type).removeprefix("EPT_")
        return f"{pin.name} · {kind.lower().replace('_', ' ')}"

    def address(pin):
        return str(pin.number), pin.position.x, pin.position.y

    existing = {address(pin): describe(pin) for pin in item.definition.pins}
    changes = [[str(pin.number), existing[address(pin)], describe(pin)] for pin in library.pins]
    return replacement, digest, changes


class StaleInstanceError(ValueError):
    """A stale worker request, retaining the direct-call ValueError contract."""

    def __init__(self, message, *, snapshot=None, reason="Library changed"):
        super().__init__(message)
        self.snapshot = snapshot
        self.reason = reason


def execute(client, schematic, item, request):
    """Resolve the live occurrence again before each operation and reject stale edits."""
    action = request["action"]
    try:
        roots = plugin.configured_library_roots()
        project = plugin.project_directory(schematic)
        record = plugin._block_record_for_instance(roots, project, item)
        current = snapshot(record, item.reference, ((f.name, f.text.value) for f in item.user_fields))
    except Exception as exc:
        # Never leave an old editable schema on screen when the live library
        # entry or its fields can no longer be resolved.
        raise StaleInstanceError(
            "The symbol or source changed. Refresh before continuing.",
            reason="Library changed or unavailable",
        ) from exc

    expected_identity = request.get("identity")
    if expected_identity != current["identity"]:
        expected_source = (
            expected_identity[:3]
            if isinstance(expected_identity, (list, tuple)) and len(expected_identity) >= 3
            else None
        )
        live_identity = current["identity"]
        live_source = live_identity[:3] if isinstance(live_identity, (list, tuple)) else None
        reason = "Library changed" if expected_source != live_source else "Instance changed"
        raise StaleInstanceError(
            "The symbol or source changed. Refresh before continuing.",
            snapshot=current,
            reason=reason,
        )
    if action == "apply":
        if current["missing"] or current["values"].keys() != request["values"].keys():
            raise ValueError("The facade fields no longer match the source. Refresh and check its version.")
        fields = _validate(record, schematic, item, request["values"])
        changed = {k: v for k, v in fields.items() if current["values"][k] != v}
        if changed:
            plugin._write_instance_configuration(schematic, item, changed)
        return {"reload": True, "message": "Configuration applied." if changed else "No changes."}
    if action in ("review", "update"):
        if current["missing"]:
            raise ValueError("Missing facade fields: " + ", ".join(current["missing"]))
        _validate(record, schematic, item, current["values"])
        replacement, digest, pins = _review_update(client, schematic, item)
        if action == "review":
            return {"review": digest, "pins": pins}
        if request["review"] != digest:
            raise ValueError("The project catalog changed. Review the update again.")
        with plugin._instance_edit(schematic, item, "Update block facade"):
            item.proto.definition.CopyFrom(replacement)
        return {"reload": True, "message": "Facade updated."}
    if action == "open-implementation":
        plugin.open_block_implementation(client, record, roots, _variant(schematic, item))
    elif action == "open-board":
        layout = plugin.instance_layout(record, item, _variant(schematic, item))
        if not layout:
            raise ValueError("Choose a PCB layout and apply it first.")
        plugin._launch_block_asset(client, plugin.block_asset(record, layout["file"], ".kicad_pcb"), "PCB layout")
    elif action in ("make-local-copy", "synchronize-local-copy", "review-sync"):
        if bool(record.manifest.get("local_copy")) != (action != "make-local-copy"):
            raise ValueError("The link to the local copy changed. Refresh before continuing.")
        if action == "make-local-copy":
            plugin.make_selected_local(schematic, client, project, roots, instance=item)
            return {"reload": True, "message": "Local copy ready."}
        if action == "review-sync":
            plan = plugin.publish_local_copy(record, review_only=True)
            rows = [[direction, path] for key, direction in (
                ("published", "Publish to library"), ("pulled", "Pull into project"),
                ("converged", "Already identical"),
            ) for path in plan[key]]
            if not rows:
                return {"message": "The local copy and library are up to date."}
            return {"sync_review": plan["digest"], "changes": rows}
        if not request.get("review"):
            raise ValueError("Review local and shared changes before synchronization.")
        result = plugin.sync_selected_local(schematic, client, project, instance=item,
                                            expected_review=request["review"])
        return {"reload": True, "message": (
            f"Published {len(result['published'])}, pulled {len(result['pulled'])}, "
            f"identical {len(result['converged'])}."
        )}
    elif action in ("recursive-bom", "recursive-erc"):
        values = plugin._parameter_values_for_instance(item, record)
        cli = plugin.find_kicad_cli()
        source = plugin.synchronize_block_dependencies(record, roots, cli)["block"]
        output = Path(request["output"])
        if action == "recursive-bom":
            result = plugin.export_block_bom(source, output, cli, source.path.parent, parameter_values=values)
            return {"message": f"Exported {result['row_count']} rows to {output}"}
        reports = plugin.validate_block_tree(source, output, cli, source.path.parent, parameter_values=values)
        failures = sum(bool(report["violations"]) for report in reports)
        return {"message": f"{failures} of {len(reports)} implementations have violations. Reports in {output}"}
    else:
        raise ValueError(f"Unknown Block action {action!r}")
    return {"message": ""}
