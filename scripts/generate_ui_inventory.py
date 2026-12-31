"""Validate the native screen catalog against source and the captured gallery."""

import argparse
import json
from pathlib import Path

if __package__:
    from .visual_asset_inventory import ASSET_NAMES
else:
    from visual_asset_inventory import ASSET_NAMES

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "tests/ui_contract_catalog.json"


def load_catalog(path=CATALOG):
    rows = json.loads(path.read_text(encoding="utf-8"))
    seen = set()
    for row in rows:
        title = row["title"]
        source = ROOT / "native" / row["source"]
        if title in seen or not row["task"] or row["marker"] not in source.read_text(encoding="utf-8"):
            raise ValueError(f"Duplicate or stale screen entry for {title}")
        seen.add(title)
        if row["image"]:
            for theme in ("light", "dark"):
                if asset(theme, row["image"]) not in ASSET_NAMES:
                    raise ValueError(f"Unknown screenshot for {title}")
    return rows


def asset(theme, view):
    suffix = "" if view == "native-browser" else "-" + view
    return f"native-browser-{theme}{suffix}.png"


def render_inventory(rows):
    lines = ["# Native UI inventory", "",
             ("Generated from the screen catalog. See the [gallery](visual-evidence.md) for "
             "light and dark captures, constrained width and real KiCad drawings."), "",
             "| Surface | Task | Implementation | Standalone capture |", "| --- | --- | --- | --- |"]
    for row in rows:
        image = row["image"]
        source = row["source"]
        lines.append(f"| {row['title']} | {row['task']} | [{source}](../native/{source}) | {image or '—'} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "docs/ui-inventory.md"
    content = render_inventory(load_catalog())
    if args.check:
        if content != output.read_text(encoding="utf-8"):
            raise SystemExit("Regenerate the native screen inventory.")
    else:
        output.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
