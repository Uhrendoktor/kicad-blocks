"""Headless operations shared by native document workers. No GUI event loop."""

import math
from pathlib import Path

from . import editor_actions as plugin
from . import instance
from .model import sha256_file
from .packages import installed_roots, package_owner


def validate_libraries(output):
    """Keep reports from identically named libraries in distinct directories."""
    roots = plugin.configured_library_roots()
    cli = plugin.find_kicad_cli()
    lines = []
    folders = []
    for root in roots:
        try:
            folders.extend(installed_roots(root))
        except (ValueError, OSError) as exc:
            lines.append(f"{root} — {exc}")
    for index, root in enumerate(dict.fromkeys(folders), 1):
        try:
            for record in plugin.list_blocks(root) if root == package_owner(root) else ():
                plugin.synchronize_block_dependencies(record, roots, cli)
        except (ValueError, RuntimeError, OSError) as exc:
            lines.append(f"{root} — dependency sync failed. {exc}")
        report = plugin.validate_block_library(root, output / f"{index}-{root.name}", cli, run_erc=True)
        lines.append(
            f"{root}\n{report['passed_count']} passed, {report['warning_count']} warnings, "
            f"{report['failed_count']} failed\n{report['report']}"
        )
    return {"message": "\n\n".join(lines) or "No registered libraries."}


def _pcb_rows(schematic, items):
    """Match the checked occurrences by UUID, independent of IPC list order."""
    roots = plugin.configured_library_roots()
    project = plugin.project_directory(schematic)
    rows, records = [], []
    for item in sorted(items, key=lambda x: str(x.id.value)):
        if not hasattr(item, "definition"):
            raise ValueError("Select only block symbols to apply a PCB layout.")
        record = plugin._block_record_for_instance(roots, project, item)
        variant = instance._variant(schematic, item)
        plugin.resolve_variant_implementation(record.manifest, variant)
        preferred = plugin.instance_layout(record, item, variant)
        choices = plugin._layout_choices(record)
        layouts = []
        for layout in choices:
            path = plugin.block_asset(record, layout["file"], ".kicad_pcb")
            settings = path.with_suffix(".kicad_pro")
            if layout.get("project_file"):
                settings = plugin.block_asset(record, layout["project_file"], ".kicad_pro") if (
                    record.path / layout["project_file"]
                ).is_file() else settings
            layouts.append({
                "id": layout.get("id"), "label": layout.get("name") or path.name,
                "file": layout["file"], "hash": sha256_file(path),
                "settings": sha256_file(settings) if settings.is_file() else None,
            })
        rows.append({
            "uuid": str(item.id.value), "reference": str(item.reference),
            "path": str(record.path), "id": record.manifest["block_id"],
            "revision": record.manifest["revision"], "version": record.manifest["version"],
            "variant": variant, "pins": [pin["name"] for pin in record.manifest["pins"]],
            "layouts": layouts, "preferred": choices.index(preferred) if preferred else None,
        })
        records.append(record)
    return rows, records


def apply_boards(action, schematic, items, request):
    """Produce a review, or re-resolve it and merge only into a new board copy."""
    single = action == "apply-pcb-layout"
    if (single and len(items) != 1) or (not single and len(items) < 2):
        raise ValueError("Select one block for a single layout or at least two for batch placement.")
    rows, records = _pcb_rows(schematic, items)
    if request is None:
        return {"board_review": rows}
    if request["review"] != rows or len(request["entries"]) != len(rows):
        raise ValueError("A selected instance or stored layout changed. Review the placements again.")
    board, output = (Path(request[key]).resolve() for key in ("board", "output"))
    if board.suffix != ".kicad_pcb" or output.suffix != ".kicad_pcb" or not board.is_file():
        raise ValueError("Choose a project PCB and a new .kicad_pcb output.")
    if plugin.placement_manifest_path(output).exists():
        raise FileExistsError("A placement manifest already exists for that output.")
    placements = []
    for index, (row, record, entry) in enumerate(zip(rows, records, request["entries"], strict=True)):
        selected = int(entry["layout"])
        if not 0 <= selected < len(row["layouts"]):
            raise ValueError("Select a current layout for each instance.")
        layout = row["layouts"][selected]
        mapping = {pin: entry[f"net-{i}"].strip() for i, pin in enumerate(row["pins"])}
        if not all(mapping.values()):
            raise ValueError(f"Map every port of {row['reference']} to a board net.")
        x, y, angle = (float(entry[key]) for key in ("x", "y", "angle"))
        if not all(map(math.isfinite, (x, y, angle))):
            raise ValueError("The anchor and rotation must be finite numbers.")
        placements.append(plugin.BlockLayoutPlacement(
            block=record, instance_reference=row["reference"],
            position_mm=(100.0 + index * 80.0, 100.0), pin_to_board_net=mapping,
            layout_anchor_mm=(x, y), rotation_deg=angle, layout_id=layout["id"],
        ))
    result = plugin.merge_block_layouts(board, placements, output)
    manifest = plugin.write_pcb_placement_manifest(output, result)
    message = (
        f"Created {output}\n{result['block_count']} blocks, {result['footprint_count']} footprints, "
        f"{result['object_count']} objects.\nPlacement data in {manifest}\n"
        "In PCB Editor choose Place imported layout for each group."
    )
    for key in ("skipped_top_level_items", "unmatched_project_patterns", "unmatched_project_chains"):
        if result.get(key):
            message += f"\n{key.replace('_', ' ').capitalize()} — {', '.join(result[key])}"
    return {"message": message, "board": str(output), "hash": sha256_file(output)}
