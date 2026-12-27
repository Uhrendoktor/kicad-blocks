"""Exercise Create Block from Selection or Sheet against a live KiCad schematic editor."""

from __future__ import annotations

import contextlib
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "kicad-blocks"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(ROOT / "tests"))

from kicad_blocks import plugin as plugin_actions
from kicad_blocks.model import parse_pins, render_implementation_schematic
from kicad_blocks.repository import (
    LIBRARY_CATALOG_NAME,
    LIBRARY_NICKNAME,
    list_blocks,
)
from kipy import KiCad
from kipy.errors import ApiError
from kipy.geometry import Vector2
from pynng.exceptions import NNGException
from test_plugin_registration import _close_editor, _find_executable, _launch

from native.ipc_worker import run as run_extension_action


def _find_cli() -> str:
    configured = os.environ.get("KICAD_CLI")
    candidates = [configured] if configured else []
    candidates.extend(("kicad-cli-nightly", "kicad-cli"))
    for candidate in candidates:
        if candidate and (Path(candidate).is_file() or shutil.which(candidate)):
            return candidate
    raise RuntimeError("KiCad CLI was not found; set KICAD_CLI or add it to PATH.")


def _schematic_sheet(
    *,
    project_name: str,
    root_uuid: str,
    sheet_uuid: str,
    name: str,
    filename: str,
    pins: tuple[tuple[str, str], ...],
    page: str,
    x: int,
) -> str:
    """Return a real KiCad hierarchical sheet symbol with typed interface pins."""
    pin_lines = []
    for index, (pin_name, electrical_type) in enumerate(pins):
        pin_uuid = str(uuid.uuid4())
        pin_y = 90 + index * 10
        pin_lines.append(
            f'    (pin "{pin_name}" {electrical_type} (at {x} {pin_y} 180) '
            f'(effects (font (size 1.27 1.27)) (justify right)) '
            f'(uuid "{pin_uuid}"))'
        )
    return "\n".join(
        [
            "  (sheet",
            f"    (at {x} 80)",
            "    (size 50 40)",
            "    (fields_autoplaced)",
            "    (stroke (width 0.1524) (type solid))",
            "    (fill (color 0 0 0 0))",
            f'    (uuid "{sheet_uuid}")',
            (
                f'    (property "Sheetname" "{name}" (at {x} 77 0) '
                '(effects (font (size 1.27 1.27)) (justify left bottom)))'
            ),
            (
                f'    (property "Sheetfile" "{filename}" (at {x} 80 0) '
                '(effects (font (size 1.27 1.27)) (justify left bottom)))'
            ),
            *pin_lines,
            "    (instances",
            f'      (project "{project_name}"',
            f'        (path "/{root_uuid}" (page "{page}"))',
            "      )",
            "    )",
            "  )",
        ]
    )


def _write_source_sheets(project_dir: Path) -> tuple[Path, dict[str, Path]]:
    project_name = "CreateBlockFromSheetIPC"
    root_uuid = str(uuid.uuid4())
    sheet_specs = (
        (
            "Power Stage",
            "sheets/power_stage.kicad_sch",
            "VIN:input, GND:passive, VOUT:output",
            (("VIN", "input"), ("GND", "passive"), ("VOUT", "output")),
            "2",
            80,
        ),
        (
            "Control Interface",
            "sheets/control_interface.kicad_sch",
            "SCL:input, SDA:bidirectional, ALERT:output",
            (("SCL", "input"), ("SDA", "bidirectional"), ("ALERT", "output")),
            "3",
            160,
        ),
    )
    sheet_entries = [
        (spec, str(uuid.uuid4()))
        for spec in sheet_specs
    ]
    sheets_directory = project_dir / "sheets"
    sheets_directory.mkdir(parents=True)
    parent_path = project_dir / f"{project_name}.kicad_sch"
    parent_content = [
        "(kicad_sch",
        "  (version 20250114)",
        '  (generator "kicad_blocks_create_sheet_test")',
        f'  (uuid "{root_uuid}")',
        '  (paper "A4")',
        f'  (title_block (title "{project_name}"))',
        "  (lib_symbols)",
    ]
    for spec, sheet_uuid in sheet_entries:
        name, relative_path, _pin_spec, pins, page, x = spec
        parent_content.append(
            _schematic_sheet(
                project_name=project_name,
                root_uuid=root_uuid,
                sheet_uuid=sheet_uuid,
                name=name,
                filename=relative_path,
                pins=pins,
                page=page,
                x=x,
            )
        )
    parent_content.extend([
        '  (sheet_instances (path "/" (page "1")))',
        ")",
    ])
    parent_path.write_text("\n".join(parent_content) + "\n", encoding="utf-8")

    child_paths: dict[str, Path] = {}
    for spec, sheet_uuid in sheet_entries:
        name, relative_path, pin_spec, _pins, page, _x = spec
        child_path = project_dir / relative_path
        child_path.parent.mkdir(parents=True, exist_ok=True)
        child_content = render_implementation_schematic(
            name,
            str(uuid.uuid4()),
            parse_pins(pin_spec),
        )
        # KiCad stores the root sheet_instances block only in the root
        # project schematic. Child files have no root sheet-instance block;
        # their hierarchy is represented by the parent sheet symbol and by
        # hierarchical paths on symbol instances inside the child.
        old_instances = '(sheet_instances (path "/" (page "1")))'
        if old_instances not in child_content:
            raise AssertionError("The generated child template has no root sheet-instance placeholder.")
        child_path.write_text(
            child_content.replace(old_instances, ""),
            encoding="utf-8",
        )
        child_paths[name] = child_path

    (project_dir / f"{project_name}.kicad_pro").write_text("{}\n", encoding="utf-8")

    # The isolated Eeschema HOME deliberately has no global symbol table.
    # Register the one pinned symbol file the live selection fixture needs,
    # before the editor starts, so the IPC command can resolve Device:R.
    symbol_root = os.environ.get("KICAD_SYMBOL_DIR")
    if not symbol_root:
        raise RuntimeError("KICAD_SYMBOL_DIR is required for the live selection fixture.")
    resistor_symbol = Path(symbol_root) / "Device.kicad_symdir" / "R.kicad_sym"
    if not resistor_symbol.is_file():
        raise FileNotFoundError(
            f"The pinned Device:R test symbol is missing: {resistor_symbol}"
        )
    symbol_table = project_dir / "sym-lib-table"
    symbol_table.write_text(
        "(sym_lib_table (version 7)\n"
        f'  (lib (name "Device") (type "KiCad") (uri "{resistor_symbol.as_posix()}") '
        '(options "") (descr "KiCad Blocks live selection fixture"))\n'
        ")\n",
        encoding="utf-8",
    )
    return parent_path, child_paths

def _open_live_eeschema(
    schematic_path: Path,
    root: Path,
) -> tuple[KiCad, subprocess.Popen, str, str]:
    """Launch real Eeschema with IPC enabled and return its live schematic client."""
    eeschema = os.environ.get("KICAD_EESCHEMA") or _find_executable(
        "eeschema-nightly", "eeschema"
    )
    xdotool = _find_executable("xdotool")
    if not os.environ.get("DISPLAY"):
        raise RuntimeError("Run the Create Block IPC test under xvfb-run; DISPLAY is not set.")

    home = root / "eeschema-home"
    home.mkdir()
    documents_home = home / ".local" / "share"
    cache_home = home / ".cache"
    version_output = subprocess.run(
        [_find_cli(), "version"], capture_output=True, text=True, check=True
    ).stdout
    version_match = re.search(r"(\d+\.\d+)", version_output)
    if version_match is None:
        raise RuntimeError(f"Could not determine KiCad MAJOR.MINOR version: {version_output!r}")
    version = version_match.group(1)
    python_interpreter = shutil.which("python3")
    if not python_interpreter:
        raise FileNotFoundError("System python3 was not found for KiCad IPC configuration.")

    env = os.environ.copy()
    for key in (
        "PIP_FIND_LINKS",
        "PIP_NO_INDEX",
        "PIP_EXTRA_INDEX_URL",
        "PIP_INDEX_URL",
        "PIP_CONFIG_FILE",
    ):
        env.pop(key, None)
    env.update(
        {
            "HOME": str(home),
            "GDK_BACKEND": "x11",
            "DISPLAY": os.environ["DISPLAY"],
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(documents_home),
            "XDG_CACHE_HOME": str(cache_home),
            "KICAD_DOCUMENTS_HOME": str(documents_home),
            "KICAD_CACHE_HOME": str(cache_home),
        }
    )

    # First launch creates KiCad's version-specific profile and resolves any
    # first-run setup dialog. Enable the IPC API in that isolated profile,
    # then launch the actual test project with Eeschema's GUI server.
    first_log = root / "create-block-first-run.log"
    first_process, first_window = _launch(
        eeschema, schematic_path, env, xdotool, first_log
    )
    _close_editor(first_process, first_window, xdotool)
    config_files = list(home.rglob("kicad_common.json"))
    if not config_files:
        raise FileNotFoundError(
            "Eeschema did not create kicad_common.json during first launch."
        )
    common_path = next(
        (item for item in config_files if item.parent.name == version),
        config_files[0],
    )
    common = json.loads(common_path.read_text(encoding="utf-8"))
    api_settings = common.setdefault("api", {})
    api_settings["enable_server"] = True
    api_settings["interpreter_path"] = python_interpreter
    common_path.write_text(
        json.dumps(common, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    editor_log = root / "create-block-editor.log"
    process, window_id = _launch(
        eeschema, schematic_path, env, xdotool, editor_log
    )
    deadline = time.monotonic() + 30.0
    last_error = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Eeschema exited before exposing the IPC API (exit {process.returncode}). "
                f"{editor_log.read_text(errors='replace')[-8000:]}"
            )
        client = None
        try:
            client = KiCad(timeout_ms=30000)
            schematic = client.get_schematic()
            if schematic is not None:
                return client, process, window_id, xdotool
        except (ApiError, NNGException, OSError, TimeoutError) as exc:
            last_error = exc
            if client is not None:
                close_client = getattr(client, "close", None)
                if callable(close_client):
                    with contextlib.suppress(ApiError, NNGException, OSError):
                        close_client()
        time.sleep(0.25)
    raise TimeoutError(
        "Eeschema opened but its schematic IPC endpoint did not become ready. "
        f"Last error: {last_error!r}; "
        f"log: {editor_log.read_text(errors='replace')[-8000:]}"
    )


def _assert_cli_exports(cli: str, record, parent_path: Path, output_root: Path) -> None:
    symbol_output = output_root / (record.path.name + "-symbol")
    schematic_output = output_root / (record.path.name + "-schematic")
    symbol_output.mkdir()
    schematic_output.mkdir()
    subprocess.run(
        [cli, "sym", "export", "svg", "--output", str(symbol_output), str(record.symbol_library)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [cli, "sch", "export", "svg", "--output", str(schematic_output), str(record.implementation)],
        check=True,
        capture_output=True,
        text=True,
    )
    if not list(symbol_output.glob("*.svg")):
        raise AssertionError(f"KiCad CLI did not export facade symbol for {record.name}.")
    if not list(schematic_output.glob("*.svg")):
        raise AssertionError(f"KiCad CLI did not export implementation for {record.name}.")

    parent_output = output_root / (record.path.name + "-source-project")
    parent_output.mkdir()
    subprocess.run(
        [cli, "sch", "export", "svg", "--output", str(parent_output), str(parent_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    if not list(parent_output.glob("*.svg")):
        raise AssertionError("KiCad CLI did not export the original multi-sheet project.")


def _validate_hierarchy_fixture(cli: str, parent_path: Path, child_paths: dict[str, Path], output_root: Path) -> None:
    """Fail with KiCad's parser diagnostics before starting the IPC server."""
    for label, source in [("parent", parent_path), *child_paths.items()]:
        destination = output_root / f"fixture-{label}-svg"
        destination.mkdir()
        result = subprocess.run(
            [
                cli,
                "sch",
                "export",
                "svg",
                "--output",
                str(destination),
                str(source),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0 or not list(destination.glob("*.svg")):
            raise RuntimeError(
                f"KiCad CLI rejected the {label} source-sheet fixture {source}. "
                f"exit={result.returncode}; stdout={result.stdout}; stderr={result.stderr}"
            )


def main() -> None:
    cli = _find_cli()
    with tempfile.TemporaryDirectory(prefix="kicad-blocks-create-sheet-ipc-") as temp:
        root = Path(temp)
        project_dir = root / "project"
        library_root = root / "shared-library"
        project_dir.mkdir()
        library_root.mkdir()
        parent_path, child_paths = _write_source_sheets(project_dir)
        project_path = project_dir / "CreateBlockFromSheetIPC.kicad_pro"
        _validate_hierarchy_fixture(cli, parent_path, child_paths, root)

        original_files = {
            path: path.read_bytes()
            for path in (parent_path, project_path, *child_paths.values())
        }
        kicad = None
        process = None
        window_id = None
        xdotool = None
        try:
            kicad, process, window_id, xdotool = _open_live_eeschema(
                parent_path, root
            )
            schematic = kicad.get_schematic()
            if schematic is None:
                raise RuntimeError("Live Eeschema IPC returned no schematic document.")

            hierarchy = schematic.get_hierarchy()
            root_sheet = getattr(hierarchy, "root", None)
            if root_sheet is None:
                raise RuntimeError("KiCad IPC returned no root sheet hierarchy.")
            sheet_instances = list(getattr(root_sheet, "children", ()) or ())
            if len(sheet_instances) != 2:
                raise AssertionError(
                    f"Expected two child sheet instances, found {len(sheet_instances)}."
                )

            typed_sheets = list(schematic.get_sheet_symbols())
            if len(typed_sheets) != 2:
                raise AssertionError(
                    f"Expected two real SheetSymbol objects from IPC, found {len(typed_sheets)}."
                )
            selected = next(
                item for item in typed_sheets
                if str(item.name_field.text.value) == "Power Stage"
            )
            filename_value = str(selected.filename_field.text.value)
            if filename_value.replace("\\", "/") != "sheets/power_stage.kicad_sch":
                raise AssertionError(
                    f"Unexpected relative Sheetfile value from KiCad IPC: {filename_value!r}"
                )
            # AddToSelection is intentionally exercised against the live
            # Eeschema editor, not a headless API server or a fake selection.
            schematic.add_to_selection(selected)
            live_selection = list(schematic.get_selection())
            if len(live_selection) != 1 or not hasattr(live_selection[0], "filename_field"):
                raise AssertionError(
                    "KiCad did not preserve the selected hierarchical sheet as a typed SheetSymbol."
                )

            def run_creation(parent_schematic):
                with (
                    patch.object(
                        plugin_actions,
                        "configured_library_roots",
                        return_value=[library_root],
                    ),
                    patch.object(
                        plugin_actions, "_reload_symbol_library", return_value=True
                    ),
                ):
                    plugin_actions._create_and_place(
                        library_root, parent_schematic, kicad, project_dir, object()
                    )

            # Eeschema may normalize the project and sheet files as it opens the
            # GUI. Snapshot the loaded project after that startup work, then
            # assert that each Create Block operation leaves the originals alone.
            original_files = {path: path.read_bytes() for path in original_files}

            def assert_source_files_unchanged(stage: str) -> None:
                """Report the first live IPC operation that edits a source fixture."""
                changed = []
                for source_path, original in original_files.items():
                    current = source_path.read_bytes()
                    if current == original:
                        continue
                    original_lines = original.decode("utf-8", errors="replace").splitlines()
                    current_lines = current.decode("utf-8", errors="replace").splitlines()
                    diff = list(
                        difflib.unified_diff(
                            original_lines,
                            current_lines,
                            fromfile=f"baseline/{source_path.relative_to(project_dir)}",
                            tofile=f"current/{source_path.relative_to(project_dir)}",
                            lineterm="",
                        )
                    )
                    changed.append(
                        f"{source_path.relative_to(project_dir)} "
                        f"(baseline={len(original)} bytes, current={len(current)} bytes):\\n"
                        + "\\n".join(diff[:100])
                    )
                if changed:
                    raise AssertionError(
                        f"Create Block changed original project source files after {stage}:\\n"
                        + "\\n\\n".join(changed)
                    )

            # Exercise the native menu's worker, including a second IPC connection
            # and the same selection and sheet identity checks used after a click.
            root_path = str(root_sheet.path)
            plugin_actions._load_tkinter()
            with (
                patch.dict(os.environ, KICAD_BLOCKS_LIBRARY=str(library_root)),
                patch.object(plugin_actions.messagebox, "showwarning", side_effect=AssertionError),
                patch.object(plugin_actions.messagebox, "showerror", side_effect=AssertionError),
            ):
                run_extension_action("create-block", str(parent_path), root_path, selected.id.value)
            assert_source_files_unchanged("selected hierarchical-sheet creation")

            records = list_blocks(library_root)
            if len(records) != 1:
                raise AssertionError(
                    f"Expected exactly one new block from the selected sheet, found {len(records)}."
                )
            selected_record = next(item for item in records if item.name == "Power Stage")
            selected_manifest = selected_record.manifest
            if selected_manifest["interface_source"] != "hierarchical_labels":
                raise AssertionError("The selected-sheet block did not retain its extraction provenance.")
            if [item["name"] for item in selected_manifest["pins"]] != ["VIN", "GND", "VOUT"]:
                raise AssertionError(
                    f"Selected-sheet facade pins were not derived from its labels: {selected_manifest['pins']!r}"
                )
            project_catalog = project_dir / ".kicad_blocks" / LIBRARY_CATALOG_NAME
            if (
                not project_catalog.is_file()
                or selected_manifest["symbol_name"] not in project_catalog.read_text(encoding="utf-8")
            ):
                raise AssertionError("Create Block did not rebuild the project's unified facade catalog.")
            symbol_table = project_dir / "sym-lib-table"
            if (
                not symbol_table.is_file()
                or LIBRARY_NICKNAME not in symbol_table.read_text(encoding="utf-8")
            ):
                raise AssertionError("Create Block did not register the facade catalog in sym-lib-table.")

            # Scope a real IPC schematic object to the other child sheet. This
            # is the same path-bound view the action receives when a user has
            # opened that subsheet with no canvas selection.
            other_instance = next(
                item for item in sheet_instances
                if str(getattr(item, "name", "")) == "Control Interface"
            )
            open_sheet = schematic.for_sheet(other_instance)
            active_source, active_sheet_uuid = plugin_actions._active_sheet_source(
                open_sheet, project_dir
            )
            if active_source != child_paths["Control Interface"].resolve():
                raise AssertionError(
                    f"The subsheet IPC view resolved to the wrong source: {active_source}."
                )
            if not active_sheet_uuid:
                raise AssertionError("The active subsheet IPC view did not expose its instance UUID.")
            schematic.clear_selection()
            open_selection = list(open_sheet.get_selection())
            if open_selection:
                raise AssertionError("Subsheet IPC view unexpectedly retained the previous sheet selection.")

            run_creation(open_sheet)
            assert_source_files_unchanged("active-sheet creation")

            records = list_blocks(library_root)
            if len(records) != 2:
                raise AssertionError(
                    f"Expected one additional block from the active subsheet, found {len(records)} total."
                )
            active_record = next(item for item in records if item.name == "Control Interface")
            if [item["name"] for item in active_record.manifest["pins"]] != ["SCL", "SDA", "ALERT"]:
                raise AssertionError(
                    f"Active-sheet facade pins came from the wrong sheet: {active_record.manifest['pins']!r}"
                )

            # The first two Create Block workflows must leave their source sheets
            # untouched before the test fixture itself is extended with a component.
            if not all(path.read_bytes() == original for path, original in original_files.items()):
                raise AssertionError("Sheet-based Create Block modified one or more original project files.")

            open_sheet.place_symbol_from_library(
                "Device:R",
                Vector2.from_xy_mm(100, 100),
                reference="R1",
            )
            open_sheet.save()
            # Use a fully re-fetched document item rather than the IPC
            # creation-response wrapper, whose identity can be transient.
            component = next(
                (item for item in open_sheet.get_symbols()
                 if str(getattr(item, "reference", "")).strip() == "R1"),
                None,
            )
            if component is None:
                raise AssertionError("KiCad did not persist the Device:R fixture symbol.")
            labels = list(open_sheet.get_labels())
            if not labels:
                raise AssertionError("The live selection fixture has no named labels.")
            selected_label = labels[0]
            selected_label_name = str(
                getattr(getattr(selected_label, "text", None), "value", "")
            ).strip()
            if not selected_label_name:
                raise AssertionError("The selected IPC label has no text value.")

            # This saved component is part of the fixture baseline. The creation
            # action itself must not mutate it or any other original source file.
            original_files[child_paths["Control Interface"]] = child_paths[
                "Control Interface"
            ].read_bytes()

            open_sheet.clear_selection()
            # A path-scoped IPC view does not navigate the actual Eeschema canvas.
            # Use the same version-compatible FocusOnItems IPC helper as the
            # production placement path. A path-scoped Schematic wrapper alone
            # does not change the page displayed by the Eeschema canvas.
            plugin_actions._focus_schematic_items_in_editor(open_sheet, [component])
            component_selection = list(open_sheet.add_to_selection([component]))
            if len(component_selection) != 1:
                raise AssertionError(
                    "KiCad did not preserve the component-only selection; "
                    f"selected={len(component_selection)}, "
                    f"fixture_reference={getattr(component, 'reference', None)!r}, "
                    f"fixture_id={getattr(component, 'id', None)!r}, "
                    f"sheet_symbols={len(list(open_sheet.get_symbols()))}."
                )
            component_fragment = open_sheet.get_selection_as_string()
            if "Device:R" not in component_fragment:
                raise AssertionError(
                    f"KiCad serialized the component without its library ID: {component_fragment!r}"
                )

            open_sheet.clear_selection()
            plugin_actions._focus_schematic_items_in_editor(open_sheet, [component, selected_label])
            circuit_selection = list(open_sheet.add_to_selection([component, selected_label]))
            if len(circuit_selection) != 2:
                raise AssertionError(
                    "KiCad IPC did not preserve the component and label as a two-item selection; "
                    f"found {len(circuit_selection)} item(s)."
                )
            selection_text = open_sheet.get_selection_as_string()
            if selected_label_name not in selection_text or "Device:R" not in selection_text:
                raise AssertionError(
                    f"KiCad's combined selection serialization omitted an item: {selection_text!r}"
                )

            # FocusOnItems navigates the live editor to the child sheet. KiCad
            # may persist the active sheet's view state during that navigation;
            # establish the source-file preservation baseline after navigation
            # and before invoking the extraction action.
            original_files[child_paths["Control Interface"]] = child_paths[
                "Control Interface"
            ].read_bytes()
            run_creation(open_sheet)
            assert_source_files_unchanged("selected-circuit extraction")

            records = list_blocks(library_root)
            if len(records) != 3:
                raise AssertionError(
                    f"Expected a third block from selected circuit items, found {len(records)} total."
                )
            selection_record = next(
                item for item in records if item.name == "Control Interface Selection"
            )
            selection_pins = selection_record.manifest["pins"]
            if [item["name"] for item in selection_pins] != [selected_label_name]:
                raise AssertionError(
                    "Selected-item facade pins did not match the selected named label: "
                    f"{selection_pins!r}"
                )
            if selection_record.manifest["interface_source"] != "hierarchical_labels":
                raise AssertionError(
                    "Selection-based extraction did not retain hierarchical-label provenance."
                )

            symbol_table = project_dir / "sym-lib-table"
            symbol_table_text = symbol_table.read_text(encoding="utf-8")
            if '(name "Device")' not in symbol_table_text or f'(name "{LIBRARY_NICKNAME}")' not in symbol_table_text:
                raise AssertionError(
                    "Registering the Blocks catalog removed the pre-existing Device test library."
                )

            assert_source_files_unchanged("all three creation modes")

            _assert_cli_exports(cli, selected_record, parent_path, root)
            _assert_cli_exports(cli, active_record, parent_path, root)
            _assert_cli_exports(cli, selection_record, parent_path, root)
            # Only after checking that creation left the originals intact, place
            # a facade on the disposable project and verify the live selection.
            with patch.dict(os.environ, KICAD_BLOCKS_LIBRARY=str(library_root)):
                run_extension_action(
                    "place", str(parent_path), root_path, "", str(selected_record.path),
                    selected_manifest["block_id"], selected_manifest["revision"], "",
                )
            placed = list(schematic.get_selection())
            if len(placed) != 1 or plugin_actions._symbol_identifier(placed[0]) != (
                LIBRARY_NICKNAME, selected_manifest["symbol_name"]
            ):
                raise AssertionError("The selected live facade differs from the browser choice.")
            print(
                "Create Block from Selection or Sheet passed against live KiCad IPC: selected typed "
                "SheetSymbol, active subsheet, selected component and label, facade/catalog registration, "
                "extraction metadata, unchanged source files, and KiCad CLI exports."
            )
        finally:
            if kicad is not None:
                with contextlib.suppress(ApiError, NNGException, OSError):
                    kicad.close()
            if process is not None and process.poll() is None and window_id and xdotool:
                _close_editor(process, window_id, xdotool)


if __name__ == "__main__":
    main()
