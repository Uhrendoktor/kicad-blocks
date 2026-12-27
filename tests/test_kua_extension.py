"""Regressions at the boundary between the native browser and its IPC worker."""

import runpy
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "kicad-blocks"))

from kicad_blocks import plugin
from kicad_blocks.model import parse_pins
from kicad_blocks.repository import create_block

from native import ipc_worker as worker


def test_browser_hands_off_exact_catalog_choice_and_rejects_stale_records(monkeypatch, tmp_path):
    root = tmp_path / "Power stages"
    block = create_block(root, "Buck", parse_pins("VIN:input, VOUT:output"))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.sheet_path.return_value = "/root/child"
    editor.selection.return_value = []
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    ui.show_browser.return_value = ""
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, menu = native.Editor.call_args.args
    assert {row[0] for row in menu} == {item[2] for _, group in plugin.action_groups() for item in group}
    command("manage-library")
    command("place")
    ui.error.assert_not_called()
    (args,) = native.launch_worker.call_args.args
    assert args == [
        "place", editor.path(), "/root/child", "", str(block.path),
        block.manifest["block_id"], block.manifest["revision"], "",
    ]
    place = Mock()
    monkeypatch.setattr(plugin, "place_library_record", place)
    monkeypatch.setattr(plugin, "project_directory", lambda _: tmp_path)
    worker._catalog_action(None, None, "place", *args[4:])
    assert place.call_args.args[0].path == block.path
    for stale in (4, 5, 6):
        altered = args.copy()
        altered[stale] += "-changed"
        with pytest.raises(RuntimeError, match="Refresh"):
            worker._catalog_action(None, None, "place", *altered[4:])
    place.assert_called_once()
    browser["on_editor_reset"]()
    command("place")
    native.launch_worker.assert_called_once()
    ui.close.assert_called_once()


def test_refuse_a_different_sheet_instance_or_selection(monkeypatch, tmp_path):
    kipy = pytest.importorskip("kipy")
    source = tmp_path / "reused.kicad_sch"
    source.touch()
    child = SimpleNamespace(path=["root", "second"], filename=source.name)
    root = SimpleNamespace(path=["root"], children=[child])
    schematic = Mock()
    schematic.for_sheet.return_value = schematic
    schematic.document.sheet_path = child.path
    schematic.get_hierarchy.return_value.root = root
    schematic.get_project.return_value.path = str(tmp_path)
    schematic.get_selection.return_value = [SimpleNamespace(id=SimpleNamespace(value="changed"))]
    monkeypatch.setattr(kipy.KiCad, "__init__", lambda self, **_: None)
    monkeypatch.setattr(kipy.KiCad, "close", lambda self: None)
    monkeypatch.setattr(kipy.KiCad, "get_open_documents", lambda *_: [schematic.document])
    monkeypatch.setattr(kipy.KiCad, "get_schematic", lambda *_: schematic)
    with pytest.raises(RuntimeError, match="sheet changed"):
        worker.run("create-block", source, "/root/first", "changed")
    with pytest.raises(RuntimeError, match="selection changed"):
        worker.run("create-block", source, "/root/second", "old")
    with pytest.raises(RuntimeError, match="file changed"):
        worker.run("create-block", tmp_path / "other.kicad_sch", "/root/second", "changed")


def test_assets_cannot_escape_the_library_block(tmp_path):
    block = create_block(tmp_path, "Filter", parse_pins("IN:input, OUT:output"))
    outside = tmp_path / "other.kicad_pcb"
    outside.touch()
    with pytest.raises(ValueError, match="outside"):
        plugin.block_asset(block, "../other.kicad_pcb", ".kicad_pcb")


def test_open_implementation_uses_the_checked_occurrence_without_tk(monkeypatch, tmp_path):
    root = tmp_path / "library"
    source = tmp_path / "alternate.kicad_sch"
    source.write_text("(kicad_sch)")
    block = create_block(root, "Power", parse_pins("VIN:input"),
                         variant_files=[{"value": "alt", "path": source}])
    local = plugin.make_local_copy(block, tmp_path)
    plugin.link_instance_to_local_copy(tmp_path, "x1", local)
    variant = SimpleNamespace(value="${RAIL}")
    instance = SimpleNamespace(id="x1", definition=block, user_fields=[
        SimpleNamespace(name="KB_VARIANT", text=variant),
    ])
    project = SimpleNamespace(path=tmp_path, expand_text_variables=lambda s: s.replace("${RAIL}", "alt"))
    schematic = SimpleNamespace(get_project=lambda: project)
    items = [instance]
    monkeypatch.setattr(worker, "_scoped_client", lambda *_: nullcontext((None, schematic, items)))
    monkeypatch.setattr(plugin, "configured_library_roots", lambda: [root])
    monkeypatch.setattr(plugin, "_load_tkinter", lambda: pytest.fail("unexpected Tk window"))
    launch = Mock()
    monkeypatch.setattr(plugin, "_launch_block_asset", launch)
    args = ("open-implementation", tmp_path / "project.kicad_sch", "/root", "x1")
    worker.run(*args)
    expected = local.path / local.manifest["variants"][0]["file"]
    launch.assert_called_once_with(None, expected, "implementation schematic")
    variant.value = "missing"
    with pytest.raises(ValueError, match="Unknown KB_VARIANT"):
        worker.run(*args)
    items.append(object())
    with pytest.raises(ValueError, match="exactly one"):
        worker.run(*args)
    launch.assert_called_once()


def _instance_properties_fixture():
    record = SimpleNamespace(
        name="Buck Converter",
        manifest={
            "block_id": "buck-stable-id",
            "symbol_name": "buck_converter",
            "name": "Buck Converter",
            "profiles": [{"id": "low_voltage", "name": "Low voltage"}],
            "variants": [
                {"value": "3V3", "layout_id": "standard"},
                {"value": "1V8", "layout_id": "compact"},
            ],
            "default_variant": "3V3",
            "layouts": [{"id": "standard"}, {"id": "compact"}],
            "default_layout": "standard",
            "parameters": [{"name": "OUTPUT_VOLTAGE", "type": "number"}],
        },
    )
    item = SimpleNamespace(uuid="symbol-uuid", item_class="SCH_SYMBOL")
    values = {
        "Block ID": "buck-stable-id",
        "Value": "Buck Converter",
        "Reference": "U1",
        "KB_PROFILE": "low_voltage",
        "KB_VARIANT": "1V8",
        "KB_LAYOUT": "compact",
        "KB_PARAM_OUTPUT_VOLTAGE": "1.8",
    }
    return record, item, values


def test_native_properties_panel_receives_read_only_selected_instance_values(monkeypatch):
    record, item, values = _instance_properties_fixture()
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.selection.return_value = [item]
    editor.property_text.side_effect = lambda name: values[name]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [record])

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    ui.selection.assert_called_with(1, 1, False)
    ui.instance_properties.assert_called_with(
        "Buck Converter",
        [
            ("Reference", "U1"),
            ("Block ID", "buck-stable-id"),
            ("Configuration profile", "Low voltage"),
            ("Implementation variant", "1V8"),
            ("PCB layout", "compact"),
            ("OUTPUT_VOLTAGE (number)", "1.8"),
        ],
    )

    values["KB_LAYOUT"] = ""
    browser["on_selection_changed"]()
    assert ("PCB layout", "compact") in ui.instance_properties.call_args.args[1]

    # The existing Blocks resolver lets a named variant override the default
    # layout ID, even when the facade stores that default explicitly.
    values["KB_LAYOUT"] = "standard"
    browser["on_selection_changed"]()
    assert ("PCB layout", "compact") in ui.instance_properties.call_args.args[1]

    values["KB_VARIANT"] = "3V3"
    values["KB_LAYOUT"] = "standard"
    values["KB_PARAM_OUTPUT_VOLTAGE"] = "3.3"
    browser["on_selection_changed"]()
    assert ui.instance_properties.call_args.args[1][-3:] == [
        ("Implementation variant", "3V3"),
        ("PCB layout", "standard"),
        ("OUTPUT_VOLTAGE (number)", "3.3"),
    ]


    values["KB_PROFILE"] = "missing-profile"
    browser["on_selection_changed"]()
    assert ("Configuration profile", "Unknown profile: missing-profile") in ui.instance_properties.call_args.args[1]

    values["KB_PROFILE"] = "low_voltage"
    values["KB_LAYOUT"] = "missing-layout"
    browser["on_selection_changed"]()
    assert ("PCB layout", "Unknown layout: missing-layout") in ui.instance_properties.call_args.args[1]

    editor.selection.return_value = [item, SimpleNamespace(uuid="other", item_class="SCH_SYMBOL")]
    browser["on_selection_changed"]()
    ui.instance_properties.assert_called_with("", [])

    editor.selection.return_value = []
    browser["on_selection_changed"]()
    ui.instance_properties.assert_called_with("", [])

    browser["on_editor_reset"]()
    ui.close.assert_called_once()


def test_property_grid_change_callback_refreshes_selected_instance_summary(monkeypatch):
    record, item, values = _instance_properties_fixture()
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.selection.return_value = [item]
    editor.property_text.side_effect = lambda name: values[name]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [record])

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    values["KB_PARAM_OUTPUT_VOLTAGE"] = "2.2"
    browser["on_command"]("properties-changed", "KB_PARAM_OUTPUT_VOLTAGE")
    assert ("OUTPUT_VOLTAGE (number)", "2.2") in ui.instance_properties.call_args.args[1]

    # A Properties page change also refreshes the copied context, covering a
    # switch back to the facade page after project/symbol Properties navigation.
    values["KB_VARIANT"] = "3V3"
    values["KB_LAYOUT"] = "standard"
    browser["on_command"]("properties-changed", "")
    rows = ui.instance_properties.call_args.args[1]
    assert ("Implementation variant", "3V3") in rows
    assert ("PCB layout", "standard") in rows

    browser["on_editor_reset"]()
    ui.close.assert_called_once()


def test_native_properties_panel_resolves_facade_by_value_when_block_id_is_not_exposed(monkeypatch):
    record, item, values = _instance_properties_fixture()
    values.pop("Block ID")
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.selection.return_value = [item]
    def property_text(name):
        if name not in values:
            raise RuntimeError(f"Property {name} is unavailable")
        return values[name]
    editor.property_text.side_effect = property_text
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [record])

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    assert ui.instance_properties.call_args.args[0] == "Buck Converter"
    assert ("Configuration profile", "Low voltage") in ui.instance_properties.call_args.args[1]
    browser["on_editor_reset"]()


def test_native_properties_panel_prefers_the_selected_project_local_block_copy(monkeypatch, tmp_path):
    record, item, values = _instance_properties_fixture()
    local_record = SimpleNamespace(
        name="Buck Converter — local",
        manifest={
            **record.manifest,
            "parameters": [{"name": "OUTPUT_VOLTAGE", "type": "number"}],
        },
    )
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.selection.return_value = [item]
    editor.property_text.side_effect = lambda name: values[name]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    monkeypatch.setattr(plugin, "_list_library_records", lambda: [record])
    local_lookup = Mock(return_value=local_record)
    monkeypatch.setattr(plugin, "local_copy_for_instance", local_lookup)

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    local_lookup.assert_called_once()
    assert local_lookup.call_args.args[0] == tmp_path
    assert local_lookup.call_args.args[1] == item.uuid
    assert ui.instance_properties.call_args.args[0] == "Buck Converter — local"

    browser["on_editor_reset"]()


def test_native_properties_panel_can_resolve_a_local_copy_without_shared_source(monkeypatch, tmp_path):
    record, item, values = _instance_properties_fixture()
    local_record = SimpleNamespace(
        name="Offline Buck Copy",
        manifest={**record.manifest, "name": "Offline Buck Copy"},
    )
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.path.return_value = str(tmp_path / "project.kicad_sch")
    editor.selection.return_value = [item]
    editor.property_text.side_effect = lambda name: values[name]
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    monkeypatch.setattr(plugin, "_list_library_records", list)
    monkeypatch.setattr(plugin, "local_copy_for_instance", lambda _project, _uuid: local_record)

    browser = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()

    assert ui.instance_properties.call_args.args[0] == "Offline Buck Copy"
    assert ("OUTPUT_VOLTAGE (number)", "1.8") in ui.instance_properties.call_args.args[1]
    browser["on_editor_reset"]()
