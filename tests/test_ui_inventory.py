"""The screen catalog must match the shipped extension and gallery."""

import json

import pytest

from scripts.generate_ui_inventory import ROOT, load_catalog, render_inventory


def test_native_screens_and_captures():
    rows = load_catalog()
    assert {"Symbol Properties", "Instance settings", "Symbol Editor", "Preview tabs",
            "Registered libraries", "PCB Editor"} <= {row["title"] for row in rows}
    assert (ROOT / "docs/ui-inventory.md").read_text(encoding="utf-8") == render_inventory(rows)


@pytest.mark.parametrize(("key", "invalid"), [
    ("title", "Instance settings"), ("marker", "missing class"), ("image", "missing")])
def test_reject_stale_native_entry(tmp_path, key, invalid):
    rows = load_catalog()
    rows[0][key] = invalid
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)
