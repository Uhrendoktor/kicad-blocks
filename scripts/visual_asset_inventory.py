"""Record the native gallery and the generated KiCad example for publication."""

import argparse
import hashlib
import json
from pathlib import Path

VIEWS = (
    "", "-tree", "-source", "-details", "-picker", "-implementations", "-parameters", "-profiles", "-layouts",
    "-libraries", "-dependencies", "-toml", "-toml-error", "-diagnostic", "-dependency-form",
    "-create", "-pins", "-pin-form", "-parameter-form", "-profile-form", "-board-form", "-board-review", "-activity",
)
ASSET_NAMES = frozenset(f"native-browser-{theme}{width}{view}.png"
                        for theme in ("light", "dark") for width in ("", "-narrow") for view in VIEWS)


EXAMPLE_NAMES = frozenset({
    "functional-block-implementation.kicad_sch",
    "functional-block-implementation.svg",
    "functional-block-facade.svg",
})


def write_manifest(folder: Path, sha: str, *, example: bool = False):
    names = EXAMPLE_NAMES if example else ASSET_NAMES
    filename = "example.json" if example else "manifest.json"
    assets = {}
    for name in sorted(names):
        data = (folder / name).read_bytes()
        if name.endswith(".png") and not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"{name} is not a PNG")
        if name.endswith(".svg") and b"<svg" not in data[:4096]:
            raise ValueError(f"{name} is not an SVG")
        if name.endswith(".kicad_sch") and not data.lstrip().startswith(b"(kicad_sch"):
            raise ValueError(f"{name} is not a schematic")
        assets[name] = hashlib.sha256(data).hexdigest()
    (folder / filename).write_text(json.dumps({
        "schema_version": 1, "source_sha": sha, "assets": assets,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("sha")
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    write_manifest(args.folder, args.sha, example=args.example)
