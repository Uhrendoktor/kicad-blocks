"""Regression tests for KUA Properties selection identity on the root sheet."""

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin" / "kicad-blocks"))

from kicad_blocks import properties


def _editor(sheet_path):
    return SimpleNamespace(
        path=lambda: "/tmp/project.kicad_sch",
        sheet_path=lambda: sheet_path,
        document_uuid=lambda: "document-uuid",
    )


def _symbol(sheet_path):
    return SimpleNamespace(
        item_class="SCH_SYMBOL",
        uuid="selected-symbol",
        document_uuid="document-uuid",
        sheet_path=sheet_path,
    )


def test_properties_target_accepts_empty_item_path_on_root_sheet():
    editor = _editor("/root")
    item = _symbol("")

    assert properties.target(editor, [item]) == (
        "/tmp/project.kicad_sch",
        "/root",
        "selected-symbol",
        "document-uuid",
    )


def test_properties_target_rejects_missing_nested_sheet_identity():
    editor = _editor("/root/child")
    item = _symbol("")

    assert properties.target(editor, [item]) is None


def test_properties_target_still_accepts_matching_nested_sheet_identity():
    editor = _editor("/root/child")
    item = _symbol("/root/child")

    assert properties.target(editor, [item]) == (
        "/tmp/project.kicad_sch",
        "/root/child",
        "selected-symbol",
        "document-uuid",
    )
