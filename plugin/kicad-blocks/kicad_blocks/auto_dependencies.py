"""Discover child blocks from ordinary facade symbols and schematic connectivity.

The implementation schematic is authoritative: a child dependency exists while
its KiCad Blocks facade symbol exists in the parent implementation. Pin mappings
come from KiCad's exported electrical netlist, never from matching pin names.
"""

from __future__ import annotations

import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def parse_kicad_xml_netlist(path: Path) -> dict[str, Any]:
    """Read component references and pin-to-net assignments from KiCad XML."""
    root = ET.parse(Path(path)).getroot()
    components = root.find("./components")
    if components is None:
        raise ValueError("KiCad's XML netlist has no components section.")

    component_refs = {
        str(component.get("ref", "")).strip()
        for component in components.findall("./comp")
        if str(component.get("ref", "")).strip()
    }
    pin_nets: dict[str, dict[str, str]] = {}
    nets = root.find("./nets")
    if nets is not None:
        for net in nets.findall("./net"):
            net_name = str(net.get("name", "")).strip()
            if not net_name:
                continue
            for node in net.findall("./node"):
                reference = str(node.get("ref", "")).strip()
                pin_number = str(node.get("pin", "")).strip()
                if not reference or not pin_number:
                    continue
                by_pin = pin_nets.setdefault(reference, {})
                previous = by_pin.get(pin_number)
                if previous is not None and previous != net_name:
                    raise ValueError(
                        f"KiCad netlist assigns {reference}.{pin_number} to both "
                        f"{previous!r} and {net_name!r}."
                    )
                by_pin[pin_number] = net_name

    return {"component_refs": component_refs, "pin_nets": pin_nets}


def _field_text(instance: Any, field_name: str) -> str:
    field = getattr(instance, field_name, None)
    return str(getattr(getattr(field, "text", None), "value", "") or "").strip()


def _millimetres(value: Any) -> float:
    """Convert KiCad IPC coordinates, which are always nanometres, to millimetres."""
    return float(value) / 1_000_000.0


def discover_block_dependencies(
    parent,
    records: list,
    symbols: list,
    netlist: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build dependency occurrences from placed facade symbols and netlist pins."""
    from .repository import LIBRARY_NICKNAME

    by_symbol: dict[tuple[str, str], Any] = {}
    for record in records:
        key = (
            str(record.manifest.get("library_nickname", "")),
            str(record.manifest.get("symbol_name", "")),
        )
        existing = by_symbol.get(key)
        if existing is not None:
            identity = (
                existing.manifest.get("block_id"),
                existing.manifest.get("revision"),
            )
            candidate = (
                record.manifest.get("block_id"),
                record.manifest.get("revision"),
            )
            if identity != candidate:
                raise RuntimeError(
                    f"Registered libraries contain conflicting definitions for "
                    f"{key[0]}:{key[1]}; resolve the duplicate before publishing."
                )
            continue
        by_symbol[key] = record

    component_refs = set(netlist["component_refs"])
    pin_nets = netlist["pin_nets"]
    occurrences: list[dict[str, Any]] = []
    seen_references: set[str] = set()

    for symbol in symbols:
        identifier = getattr(getattr(symbol, "definition", None), "id", None)
        library_nickname = str(getattr(identifier, "library", "") or "")
        if library_nickname != LIBRARY_NICKNAME:
            continue

        symbol_name = str(getattr(identifier, "name", "") or "")
        child = by_symbol.get((library_nickname, symbol_name))
        if child is None:
            raise FileNotFoundError(
                f"Placed block facade {library_nickname}:{symbol_name} is not present "
                "in the registered block libraries. Register its library before publishing."
            )
        if child.manifest.get("block_id") == parent.manifest.get("block_id"):
            raise ValueError(f"Block {parent.name!r} cannot contain itself.")

        reference = (
            str(getattr(symbol, "reference", "") or "").strip()
            or _field_text(symbol, "reference_field")
        )
        if not reference or "?" in reference:
            raise ValueError(
                f"Block facade {symbol_name!r} has no annotated reference. "
                "Annotate the parent implementation before publishing."
            )
        reference_key = reference.casefold()
        if reference_key in seen_references:
            raise ValueError(f"Block reference {reference!r} occurs more than once.")
        seen_references.add(reference_key)
        if reference not in component_refs:
            raise ValueError(
                f"KiCad's netlist does not contain placed block {reference!r}. "
                "Save and annotate the implementation, then publish again."
            )

        manifest_pins = child.manifest.get("pins", [])
        pin_names = [str(pin["name"]) for pin in manifest_pins]
        if len(pin_names) != len(set(pin_names)):
            raise ValueError(f"Block {child.name!r} has duplicate facade pin names.")

        symbol_pin_numbers = {
            str(getattr(pin, "number", "")).strip()
            for pin in getattr(symbol.definition, "pins", ())
        }
        missing_numbers = sorted(
            {
                str(pin.get("number", "")).strip()
                for pin in manifest_pins
                if str(pin.get("number", "")).strip()
            }
            - symbol_pin_numbers
        )
        if missing_numbers:
            raise ValueError(
                f"Placed facade {reference!r} no longer matches {child.name!r}: "
                f"manifest pin number(s) {', '.join(missing_numbers)} are absent. "
                "Refresh the facade from its library before publishing."
            )

        component_pin_nets = pin_nets.get(reference, {})
        pin_map = {
            str(pin["name"]): component_pin_nets.get(str(pin.get("number", "")).strip())
            for pin in manifest_pins
        }

        transform = getattr(symbol, "transform", None)
        orientation_value = int(getattr(transform, "orientation", 1))
        orientations = {1: 0, 2: 90, 3: 180, 4: 270}
        if orientation_value not in orientations:
            raise ValueError(
                f"Block facade {reference!r} has unsupported orientation "
                f"{orientation_value}."
            )
        position = getattr(symbol, "position", None)
        if position is None:
            raise ValueError(f"Could not read the placement of block facade {reference!r}.")

        occurrences.append(
            {
                "child": child,
                "reference": reference,
                "position_mm": (
                    _millimetres(position.x),
                    _millimetres(position.y),
                ),
                "orientation": orientations[orientation_value],
                "pin_map": pin_map,
            }
        )

    return sorted(occurrences, key=lambda item: item["reference"].casefold())


def _all_sheet_symbols(schematic) -> list:
    """Collect facade symbols from every sheet in the implementation hierarchy."""
    try:
        sheets = list(schematic.iter_sheets())
        symbols = [
            symbol
            for sheet in sheets
            for symbol in schematic.for_sheet(sheet).get_symbols()
        ]
    except AttributeError:
        symbols = list(schematic.get_symbols())
    return symbols or list(schematic.get_symbols())


def synchronize_block_dependencies(parent, library_roots: list[Path], kicad_cli: str):
    """Rebuild a block's dependency manifest from its saved default implementation."""
    from kipy import KiCad

    from .packages import (
        MANIFEST,
        expand_roots,
        implementation_input,
        installed_roots,
    )
    from .repository import dependency_family, list_blocks, synchronize_dependencies

    source = parent.manifest.get("source_path") if parent.manifest.get("local_copy") else None
    root = dependency_family((Path(source) if source else parent.path).parent, library_roots)
    folders = installed_roots(root) if (root / MANIFEST).is_file() else expand_roots(library_roots)
    records = [
        record
        for library_root in folders
        for record in list_blocks(library_root)
    ]
    with tempfile.TemporaryDirectory(prefix="kicad-block-netlist-") as temporary:
        implementation = implementation_input(parent, Path(temporary) / "implementation")
        netlist_path = Path(temporary) / "implementation.net.xml"
        command = [
            str(kicad_cli),
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadxml",
            "--output",
            str(netlist_path),
            str(implementation),
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"KiCad netlist export timed out for {parent.name!r}."
            ) from exc
        if result.returncode != 0 or not netlist_path.is_file():
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(
                f"Could not read connectivity for {parent.name!r} from KiCad's netlist"
                + (f": {detail}" if detail else ".")
            )
        netlist = parse_kicad_xml_netlist(netlist_path)

        kicad = KiCad(
            headless=True,
            kicad_cli_path=str(kicad_cli),
            file_path=str(implementation),
            timeout_ms=30000,
        )
        try:
            schematic = kicad.get_schematic()
            if schematic is None:
                raise RuntimeError(
                    f"KiCad could not open {parent.name!r} for dependency discovery."
                )
            occurrences = discover_block_dependencies(
                parent,
                records,
                _all_sheet_symbols(schematic),
                netlist,
            )
        finally:
            kicad.close()

    previous = parent.manifest.get("dependencies", [])
    updated = synchronize_dependencies(parent, occurrences, root)
    current = updated.manifest.get("dependencies", [])
    return {
        "block": updated,
        "changed": previous != current,
        "count": len(current),
    }
