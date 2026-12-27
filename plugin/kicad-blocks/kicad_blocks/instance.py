"""One live facade, addressed by the IPC worker after checking the editor selection.

Only ordinary Python values leave this module. The browser's selected record
is deliberately absent from the interface.
"""

import hashlib
from pathlib import Path

from . import plugin
from .model import (
    LAYOUT_FIELD_NAME,
    PROFILE_FIELD_NAME,
    VARIANT_FIELD_NAME,
    parameter_field_name,
    resolve_profile_configuration,
    resolve_variant_implementation,
)


def _identity(record, item):
    """Invalidate drafts on source changes, local relinking or live symbol edits."""
    return [
        str(record.path), record.manifest["block_id"], record.manifest["revision"],
        hashlib.sha256(item.proto.SerializeToString(deterministic=True)).hexdigest(),
    ]


def _variant(schematic, item):
    return plugin._resolve_variant_text(
        plugin._field_value(item, VARIANT_FIELD_NAME),
        schematic.get_project(), plugin._sheet_variables_for_symbol(schematic, item),
    )


def snapshot(record, schematic, item):
    """Copy the editable fields and choices, keeping invalid selectors repairable."""
    manifest = record.manifest
    fields = {str(f.name): str(f.text.value) for f in item.user_fields}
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
        resolved = _variant(schematic, item)
        implementation = resolve_variant_implementation(manifest, resolved)
    except ValueError as exc:
        warning = str(exc)
    return {
        "identity": _identity(record, item),
        "title": f"{item.reference} · {record.name}",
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
    changes = [f"{pin.number} · {pin.name}" for pin in library.pins]
    return replacement, digest, changes


def execute(client, schematic, item, request):
    """Resolve the live occurrence again before each operation and reject stale edits."""
    action = request["action"]
    roots = plugin.configured_library_roots()
    project = plugin.project_directory(schematic)
    try:
        record = plugin._block_record_for_instance(roots, project, item)
    except FileNotFoundError:
        if action == "read" and plugin._symbol_identifier(item)[0] != plugin.LIBRARY_NICKNAME:
            return {}  # An ordinary KiCad symbol needs no additional UI.
        raise
    if action == "read":
        return {"model": snapshot(record, schematic, item)}
    if request["identity"] != _identity(record, item):
        raise ValueError("The symbol or source changed. Refresh before continuing.")
    if action == "apply":
        current = snapshot(record, schematic, item)
        if current["missing"] or current["values"].keys() != request["values"].keys():
            raise ValueError("The facade fields no longer match the source. Refresh and check its version.")
        fields = _validate(record, schematic, item, request["values"])
        changed = {k: v for k, v in fields.items() if current["values"][k] != v}
        if changed:
            plugin._write_instance_configuration(schematic, item, changed)
        return {"reload": True, "message": "Configuration applied." if changed else "No changes."}
    if action in ("review", "update"):
        current = snapshot(record, schematic, item)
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
    elif action in ("make-local-copy", "synchronize-local-copy"):
        if bool(record.manifest.get("local_copy")) != (action == "synchronize-local-copy"):
            raise ValueError("The link to the local copy changed. Refresh before continuing.")
        if action == "make-local-copy":
            plugin.make_selected_local(schematic, client, project, roots, instance=item)
        else:
            plugin.sync_selected_local(schematic, client, project, instance=item)
        return {"reload": True, "message": "Local copy ready."}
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
