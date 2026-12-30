"""Unit tests for the searchable block browser and native placement handoff."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "kicad-blocks"
sys.path.insert(0, str(PLUGIN))

from kicad_blocks.editor_actions import (
    _filter_library_records,
    _layout_choices,
    _library_record_for_instance,
    _new_blank_pcb_source,
    _preferred_library_selection,
    _save_block_layouts,
    _save_block_variants,
    _schematic_page_center_mm,
    _start_native_symbol_placement,
    instance_layout,
)
from kicad_blocks.model import (
    parse_parameters,
    parse_pins,
    resolve_variant_implementation,
)
from kicad_blocks.repository import (
    LIBRARY_NICKNAME,
    _named_symbol_node,
    _symbol_definition_digest,
    create_block,
    merge_symbol_catalog,
    read_manifest,
    synchronize_project_symbol_catalog,
)
from kicad_blocks.sexpr import parse_sexpr


class LibraryBrowserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "library"
        self.board = Path(self.temp.name) / "compact.kicad_pcb"
        self.board.write_text("(kicad_pcb)", encoding="utf-8")
        self.v18 = Path(self.temp.name) / "implementation_1v8.kicad_sch"
        self.v33 = Path(self.temp.name) / "implementation_3v3.kicad_sch"
        self.v18.write_text('(kicad_sch (version 20250114) (generator "test"))\n', encoding="utf-8")
        self.v33.write_text('(kicad_sch (version 20250114) (generator "test"))\n', encoding="utf-8")
        self.block = create_block(
            self.root,
            "Buck Converter",
            parse_pins("VIN:input, GND:passive, VOUT:output, EN:input"),
            description="Synchronous buck regulator with enable input",
            parameters=parse_parameters("OUTPUT_VOLTAGE:number=3.3, ENABLE:boolean=true"),
            variant_files=[
                {"value": "1V8", "path": self.v18},
                {"value": "3V3", "path": self.v33},
            ],
            layout_files=[{"name": "Compact", "path": self.board}],
        )
        self.filter_block = create_block(
            self.root,
            "USB Filter",
            parse_pins("VBUS:input, GND:passive, USB_P:bidirectional, USB_N:bidirectional"),
            description="USB input protection and common-mode filtering",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_search_matches_description_pins_and_variant_values(self):
        records = [self.block, self.filter_block]
        self.assertEqual(_filter_library_records(records, "buck")[0].name, "Buck Converter")
        self.assertEqual(_filter_library_records(records, "common-mode")[0].name, "USB Filter")
        self.assertEqual(_filter_library_records(records, "USB_P")[0].name, "USB Filter")
        self.assertEqual(_filter_library_records(records, "1v8")[0].name, "Buck Converter")
        self.assertEqual(_filter_library_records(records, "vout")[0].name, "Buck Converter")
        self.assertEqual(_filter_library_records(records, ""), records)


    def test_project_catalog_sync_updates_only_the_changed_library_facade(self):
        project_catalog = self.root / "project" / "KBlocks.kicad_sym"
        merge_symbol_catalog(
            project_catalog.parent,
            self.block.path / self.block.manifest["symbol_file"],
        )
        merge_symbol_catalog(
            project_catalog.parent,
            self.filter_block.path / self.filter_block.manifest["symbol_file"],
        )
        original_catalog = parse_sexpr(
            project_catalog.read_text(encoding="utf-8")
        )
        filter_name = self.filter_block.manifest["symbol_name"]
        filter_digest_before = _symbol_definition_digest(
            _named_symbol_node(original_catalog, filter_name, project_catalog)
        )

        source_symbol = self.block.path / self.block.manifest["symbol_file"]
        source_content = source_symbol.read_text(encoding="utf-8")
        self.assertIn('"Buck Converter"', source_content)
        source_symbol.write_text(
            source_content.replace(
                '"Buck Converter"', '"Buck Converter Updated"', 1
            ),
            encoding="utf-8",
        )

        self.assertTrue(
            synchronize_project_symbol_catalog(
                project_catalog,
                source_symbol,
                self.block.manifest["symbol_name"],
                shared_catalog_file=self.block.symbol_library,
                baseline_digest=self.block.manifest["catalog_symbol_hash"],
            )
        )
        updated_catalog = parse_sexpr(
            project_catalog.read_text(encoding="utf-8")
        )
        updated_symbol = _named_symbol_node(
            updated_catalog,
            self.block.manifest["symbol_name"],
            project_catalog,
        )
        filter_digest_after = _symbol_definition_digest(
            _named_symbol_node(updated_catalog, filter_name, project_catalog)
        )
        self.assertEqual(
            _symbol_definition_digest(
                _named_symbol_node(
                    parse_sexpr(source_symbol.read_text(encoding="utf-8")),
                    self.block.manifest["symbol_name"],
                    source_symbol,
                )
            ),
            _symbol_definition_digest(updated_symbol),
        )
        self.assertEqual(filter_digest_after, filter_digest_before)
        self.assertFalse(
            synchronize_project_symbol_catalog(
                project_catalog,
                source_symbol,
                self.block.manifest["symbol_name"],
                shared_catalog_file=self.block.symbol_library,
                baseline_digest=self.block.manifest["catalog_symbol_hash"],
            )
        )

        source_symbol.write_text(
            source_symbol.read_text(encoding="utf-8").replace(
                '"Buck Converter Updated"', '"Buck Converter Final"', 1
            ),
            encoding="utf-8",
        )
        self.assertTrue(
            synchronize_project_symbol_catalog(
                project_catalog,
                source_symbol,
                self.block.manifest["symbol_name"],
                shared_catalog_file=self.block.symbol_library,
                baseline_digest=self.block.manifest["catalog_symbol_hash"],
            )
        )

    def test_project_catalog_sync_uses_a_changed_shared_library_symbol(self):
        project_catalog = self.root / "project" / "KBlocks.kicad_sym"
        merge_symbol_catalog(
            project_catalog.parent,
            self.block.path / self.block.manifest["symbol_file"],
        )
        merge_symbol_catalog(
            project_catalog.parent,
            self.filter_block.path / self.filter_block.manifest["symbol_file"],
        )
        shared_catalog = self.block.symbol_library
        shared_text = shared_catalog.read_text(encoding="utf-8")
        self.assertIn('"Buck Converter"', shared_text)
        shared_catalog.write_text(
            shared_text.replace(
                '"Buck Converter"', '"Shared Library Facade"', 1
            ),
            encoding="utf-8",
        )
        block_symbol = self.block.path / self.block.manifest["symbol_file"]

        self.assertTrue(
            synchronize_project_symbol_catalog(
                project_catalog,
                block_symbol,
                self.block.manifest["symbol_name"],
                shared_catalog_file=shared_catalog,
                baseline_digest=self.block.manifest["catalog_symbol_hash"],
            )
        )
        self.assertIn(
            '"Shared Library Facade"',
            project_catalog.read_text(encoding="utf-8"),
        )
        self.assertNotIn(
            '"Shared Library Facade"',
            block_symbol.read_text(encoding="utf-8"),
        )

    def test_project_catalog_sync_preserves_a_project_local_facade_edit(self):
        project_catalog = self.root / "project" / "KBlocks.kicad_sym"
        merge_symbol_catalog(
            project_catalog.parent,
            self.block.path / self.block.manifest["symbol_file"],
        )
        merge_symbol_catalog(
            project_catalog.parent,
            self.filter_block.path / self.filter_block.manifest["symbol_file"],
        )
        project_text = project_catalog.read_text(encoding="utf-8")
        self.assertIn('"Buck Converter"', project_text)
        project_override = project_text.replace(
            '"Buck Converter"', '"Project Specific Facade"', 1
        )
        project_catalog.write_text(project_override, encoding="utf-8")

        source_symbol = self.block.path / self.block.manifest["symbol_file"]
        source_text = source_symbol.read_text(encoding="utf-8")
        source_symbol.write_text(
            source_text.replace('"Buck Converter"', '"Library Facade Update"', 1),
            encoding="utf-8",
        )

        self.assertFalse(
            synchronize_project_symbol_catalog(
                project_catalog,
                source_symbol,
                self.block.manifest["symbol_name"],
                shared_catalog_file=self.block.symbol_library,
                baseline_digest=self.block.manifest["catalog_symbol_hash"],
            )
        )
        self.assertEqual(
            project_catalog.read_text(encoding="utf-8"),
            project_override,
        )


    def test_new_pcb_layout_is_created_as_default_and_saved_in_block(self):
        source = _new_blank_pcb_source()
        try:
            _save_block_layouts(
                self.filter_block,
                [{"name": "Native", "source": str(source)}],
                default_layout_id=None,
            )
        finally:
            source.unlink(missing_ok=True)

        manifest = read_manifest(self.filter_block.path)
        self.assertEqual(manifest["default_layout"], "native")
        self.assertEqual(manifest["layouts"][0]["name"], "Native")
        self.assertEqual(manifest["layouts"][0]["file"], "layout_native.kicad_pcb")
        self.assertTrue(
            (self.filter_block.path / manifest["layouts"][0]["file"]).is_file()
        )
        self.assertEqual(manifest["layouts"][0]["implementations"], ["Default"])

    def test_each_pcb_layout_keeps_multiple_implementation_associations(self):
        layouts = [dict(item) for item in self.block.manifest["layouts"]]
        updated = _save_block_layouts(
            self.block,
            layouts,
            default_layout_id="compact",
            variant_layouts={"1V8": "compact"},
            layout_implementations={"compact": ["Default", "1V8"]},
        )
        manifest = read_manifest(updated.path)
        self.assertEqual(
            manifest["layouts"][0]["implementations"],
            ["Default", "1V8"],
        )
        self.assertEqual(
            next(item for item in manifest["variants"] if item["value"] == "1V8")["layout_id"],
            "compact",
        )

    def test_removing_all_pcb_layouts_clears_obsolete_variant_layout_ids(self):
        _save_block_layouts(
            self.block,
            _layout_choices(self.block),
            default_layout_id="compact",
            variant_layouts={"1V8": "compact"},
        )
        updated = _save_block_layouts(
            self.block,
            [],
            default_layout_id=None,
        )
        manifest = read_manifest(updated.path)
        self.assertEqual(manifest.get("layouts"), [])
        self.assertIsNone(manifest.get("default_layout"))
        self.assertTrue(
            all("layout_id" not in item for item in manifest.get("variants", []))
        )


    def test_layout_linked_to_implementation_is_used_when_instance_has_default(self):
        original_layouts = [dict(item) for item in self.block.manifest["layouts"]]
        updated_block = _save_block_layouts(
            self.block,
            original_layouts,
            default_layout_id="compact",
            variant_layouts={"1V8": "compact"},
        )
        manifest = read_manifest(self.block.path)
        linked_variant = next(
            item for item in manifest["variants"] if item["value"] == "1V8"
        )
        self.assertEqual(linked_variant["layout_id"], "compact")

        instance = SimpleNamespace(
            reference="X1",
            user_fields=[
                SimpleNamespace(
                    name="KB_VARIANT",
                    text=SimpleNamespace(value="1V8"),
                ),
                SimpleNamespace(
                    name="KB_LAYOUT",
                    text=SimpleNamespace(value="compact"),
                ),
            ],
        )
        resolved = instance_layout(updated_block, instance)
        self.assertEqual(resolved["id"], "compact")

    def test_implementation_link_supersedes_implicit_default_layout(self):
        original_layouts = [dict(item) for item in self.block.manifest["layouts"]]
        second_board = Path(self.temp.name) / "standard.kicad_pcb"
        second_board.write_text("(kicad_pcb)", encoding="utf-8")
        original_layouts.append({
            "id": "standard",
            "name": "Standard",
            "source": str(second_board),
        })
        updated_block = _save_block_layouts(
            self.block,
            original_layouts,
            default_layout_id="compact",
            variant_layouts={"1V8": "standard"},
        )
        instance = SimpleNamespace(
            reference="X1",
            user_fields=[
                SimpleNamespace(
                    name="KB_VARIANT",
                    text=SimpleNamespace(value="1V8"),
                ),
                SimpleNamespace(
                    name="KB_LAYOUT",
                    text=SimpleNamespace(value="compact"),
                ),
            ],
        )
        resolved = instance_layout(updated_block, instance)
        self.assertEqual(resolved["id"], "standard")

    def test_manifest_rejects_variant_link_to_unknown_layout(self):
        manifest_path = self.block.path / "manifest.json"
        manifest = read_manifest(self.block.path)
        manifest["variants"][0]["layout_id"] = "missing"
        manifest_path.write_text(
            __import__("json").dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "links to unknown PCB layout"):
            read_manifest(self.block.path)

    def test_editing_implementation_variants_preserves_pcb_layout_links(self):
        layouts = _layout_choices(self.block)
        linked_block = _save_block_layouts(
            self.block,
            layouts,
            default_layout_id="compact",
            variant_layouts={"1V8": "compact"},
        )
        before = read_manifest(self.block.path)
        editor_values = [
            {"value": item["value"], "file": item["file"]}
            for item in before["variants"]
        ]

        # The implementation editor only edits selector/file data; it must not
        # silently discard PCB links configured in the separate layout manager.
        _save_block_variants(linked_block, editor_values)

        after = read_manifest(self.block.path)
        variant_1v8 = next(
            item for item in after["variants"] if item["value"] == "1V8"
        )
        self.assertEqual(variant_1v8["layout_id"], "compact")

        replacement_source = Path(self.temp.name) / "renamed_implementation.kicad_sch"
        replacement_source.write_text(
            '(kicad_sch (version 20250114) (generator "replacement"))\n',
            encoding="utf-8",
        )
        _save_block_variants(
            linked_block,
            [
                {
                    "value": "1V8 low-noise",
                    "source": str(replacement_source),
                    "layout_id": "compact",
                },
                *[
                    {"value": item["value"], "file": item["file"]}
                    for item in before["variants"]
                    if item["value"] != "1V8"
                ],
            ],
        )
        renamed = read_manifest(self.block.path)
        renamed_implementation = next(
            item for item in renamed["variants"]
            if item["value"] == "1V8 low-noise"
        )
        self.assertEqual(renamed_implementation["layout_id"], "compact")

    def test_default_implementation_is_persisted_and_used_for_empty_selector(self):
        _save_block_variants(
            self.block,
            [
                {"value": item["value"], "file": item["file"]}
                for item in self.block.manifest["variants"]
            ],
            default_variant="3V3",
        )
        manifest = read_manifest(self.block.path)
        self.assertEqual(manifest["default_variant"], "3V3")
        self.assertEqual(
            resolve_variant_implementation(manifest, ""),
            "implementation_3v3.kicad_sch",
        )
        self.assertEqual(
            resolve_variant_implementation(manifest, "1V8"),
            "implementation_1v8.kicad_sch",
        )

    def test_variant_metadata_can_be_added_edited_and_removed_from_library(self):
        initial_version = read_manifest(self.filter_block.path)["version"]

        _save_block_variants(
            self.filter_block,
            [{"value": "1V8", "source": str(self.v18)}],
        )
        added = read_manifest(self.filter_block.path)
        self.assertEqual(
            added["variants"],
            [{"value": "1V8", "file": "implementation_1v8.kicad_sch"}],
        )
        variant_file = self.filter_block.path / added["variants"][0]["file"]
        self.assertTrue(variant_file.is_file())
        self.assertGreater(added["version"], initial_version)

        _save_block_variants(
            self.filter_block,
            [{"value": "Low voltage", "file": added["variants"][0]["file"]}],
        )
        edited = read_manifest(self.filter_block.path)
        self.assertEqual(edited["variants"][0]["value"], "Low voltage")
        self.assertEqual(edited["variants"][0]["file"], added["variants"][0]["file"])

        _save_block_variants(self.filter_block, [])
        removed = read_manifest(self.filter_block.path)
        self.assertEqual(removed["variants"], [])
        self.assertFalse(variant_file.exists())

    def test_variant_can_be_edited_without_copying_its_file_onto_itself(self):
        _save_block_variants(
            self.filter_block,
            [{"value": "1V8", "source": str(self.v18)}],
        )
        manifest = read_manifest(self.filter_block.path)
        variant_file = self.filter_block.path / manifest["variants"][0]["file"]
        original_bytes = variant_file.read_bytes()

        _save_block_variants(
            self.filter_block,
            [{"value": "1V8", "source": str(variant_file)}],
        )

        self.assertEqual(variant_file.read_bytes(), original_bytes)
        self.assertEqual(
            read_manifest(self.filter_block.path)["variants"][0]["file"],
            variant_file.name,
        )

    def test_invalid_profile_change_does_not_copy_new_variant_files(self):
        profiled = create_block(
            self.root,
            "Profiled Variant Block",
            parse_pins("VIN:input, VOUT:output"),
            variant_files=[{"value": "1V8", "path": self.v18}],
            profiles=[{"name": "Low voltage", "variant": "1V8"}],
        )
        with self.assertRaisesRegex(ValueError, "still use an implementation"):
            _save_block_variants(
                profiled,
                [{"value": "3V3", "source": str(self.v33)}],
            )
        self.assertFalse(
            (profiled.path / "implementation_3v3.kicad_sch").exists()
        )
        self.assertEqual(
            read_manifest(profiled.path)["variants"][0]["value"],
            "1V8",
        )

    def test_variant_editor_refuses_to_remove_an_implementation_used_by_a_profile(self):
        profiled = create_block(
            self.root,
            "Profiled Variant Block",
            parse_pins("VIN:input, VOUT:output"),
            variant_files=[{"value": "1V8", "path": self.v18}],
            profiles=[{"name": "Low voltage", "variant": "1V8"}],
        )
        with self.assertRaisesRegex(ValueError, "still use an implementation"):
            _save_block_variants(profiled, [])


    def test_record_lookup_finds_a_block_in_another_registered_library(self):
        second_root = Path(self.temp.name) / "second-library"
        other_block = create_block(
            second_root,
            "Second Library Block",
            parse_pins("SDA:bidirectional, SCL:bidirectional"),
        )
        instance = SimpleNamespace(
            definition=SimpleNamespace(
                id=SimpleNamespace(
                    library=other_block.manifest["library_nickname"],
                    name=other_block.manifest["symbol_name"],
                )
            )
        )

        resolved = _library_record_for_instance([self.root, second_root], instance)
        self.assertEqual(resolved.path, other_block.path)


    def test_search_keeps_selected_block_when_it_still_matches(self):
        records = [self.block, self.filter_block]
        preferred = _preferred_library_selection(
            _filter_library_records(records, "converter"), self.block
        )
        self.assertIs(preferred, self.block)

    def test_search_falls_back_to_first_visible_block_when_selection_disappears(self):
        visible = _filter_library_records([self.block, self.filter_block], "USB")
        preferred = _preferred_library_selection(visible, self.block)
        self.assertIs(preferred, self.filter_block)
        self.assertIsNone(_preferred_library_selection([], self.block))


    def test_sheet_center_uses_page_dimensions_orientation_and_grid(self):
        landscape = SimpleNamespace(page_size=2, orientation=1)
        schematic = SimpleNamespace(get_page_settings=lambda: landscape)
        self.assertEqual(_schematic_page_center_mm(schematic), (148.59, 105.41))

        portrait = SimpleNamespace(page_size=2, orientation=2)
        schematic = SimpleNamespace(get_page_settings=lambda: portrait)
        self.assertEqual(_schematic_page_center_mm(schematic), (105.41, 148.59))

    def test_sheet_center_supports_custom_page_dimensions(self):
        custom = SimpleNamespace(
            page_size=16,
            orientation=1,
            user_page_size=SimpleNamespace(x=300_000_000, y=200_000_000),
        )
        schematic = SimpleNamespace(get_page_settings=lambda: custom)
        self.assertEqual(_schematic_page_center_mm(schematic), (149.86, 100.33))

    def test_sheet_center_rejects_unknown_or_invalid_page_settings(self):
        unknown = SimpleNamespace(
            get_page_settings=lambda: SimpleNamespace(page_size=99, orientation=1)
        )
        with self.assertRaisesRegex(RuntimeError, "Unsupported KiCad schematic page-size"):
            _schematic_page_center_mm(unknown)
        invalid_custom = SimpleNamespace(
            get_page_settings=lambda: SimpleNamespace(
                page_size=16,
                user_page_size=SimpleNamespace(x=0, y=200_000_000),
            )
        )
        with self.assertRaisesRegex(RuntimeError, "invalid schematic page dimensions"):
            _schematic_page_center_mm(invalid_custom)

    def test_place_block_creates_at_page_centre_focuses_and_selects_new_symbol(self):
        symbol = SimpleNamespace(id="placed-symbol-id", path=object())

        class Schematic:
            def __init__(self):
                self.selected = []
                self.placement = None
                self.saved = False
                self.commit = object()

            def begin_commit(self):
                return self.commit

            def push_commit(self, _commit, _message):
                self.committed = True

            def drop_commit(self, _commit):
                self.dropped = True

            def get_page_settings(self):
                return SimpleNamespace(page_size=2, orientation=1)

            def place_symbol_from_library(self, symbol_id, position):
                self.placement = (symbol_id, position)
                return symbol

            def clear_selection(self):
                self.selected.clear()

            def add_to_selection(self, items):
                self.selected.extend(items)

            def get_selection(self):
                return self.selected

            def save(self):
                self.saved = True

        schematic = Schematic()
        kicad = SimpleNamespace(get_schematic=lambda: schematic)
        focus = Mock(return_value=schematic)
        vector2_module = SimpleNamespace(
            Vector2=SimpleNamespace(from_xy_mm=lambda x, y: (x, y))
        )
        with (
            patch.dict(
                sys.modules,
                {"kipy": SimpleNamespace(), "kipy.geometry": vector2_module},
            ),
            patch("kicad_blocks.editor_actions._focus_schematic_items_in_editor", focus),
        ):
            result = _start_native_symbol_placement(
                kicad, None, "buck_converter_ab12cd34"
            )

        self.assertIs(result[0], symbol)
        self.assertFalse(result[1])
        self.assertEqual(
            schematic.placement,
            (f"{LIBRARY_NICKNAME}:buck_converter_ab12cd34", (148.59, 105.41)),
        )
        focus.assert_called_once_with(schematic, [symbol])
        self.assertEqual(schematic.selected, [symbol])
        self.assertTrue(schematic.saved)

    def test_place_block_rejects_invalid_symbol_id_before_connecting(self):
        get_schematic = Mock()
        with self.assertRaisesRegex(ValueError, "invalid KiCad symbol name"):
            _start_native_symbol_placement(
                SimpleNamespace(get_schematic=get_schematic), None, "bad symbol id"
            )
        get_schematic.assert_not_called()

    def test_place_block_requires_an_active_schematic(self):
        with self.assertRaisesRegex(RuntimeError, "No active schematic"):
            _start_native_symbol_placement(
                SimpleNamespace(get_schematic=lambda: None), None, "valid_symbol"
            )

if __name__ == "__main__":
    unittest.main()
