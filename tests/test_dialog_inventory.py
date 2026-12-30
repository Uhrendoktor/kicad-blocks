"""Native forms and file operations must be bound and documented."""

from scripts.dialog_callsite_inventory import ROOT, load_catalog, render_inventory


def test_native_dialog_coverage():
    rows = load_catalog()
    assert {"form", "manage", "file_dialog", "directory_dialog", "save_board",
            "confirm", "output", "prompt"} <= {row[0] for row in rows}
    assert (ROOT / "docs/dialog-inventory.md").read_text(encoding="utf-8") == render_inventory(rows)
