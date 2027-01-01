"""Record the production wxWidgets screens captured by the packaged test host."""

import hashlib
import json
import sys
from pathlib import Path

VIEWS = (
    "", "-source", "-details", "-picker", "-implementations", "-parameters", "-profiles", "-layouts",
    "-libraries", "-dependencies", "-toml", "-toml-error", "-diagnostic", "-dependency-form",
    "-create", "-pins", "-pin-form", "-parameter-form", "-profile-form", "-board-form", "-board-review", "-activity",
)
ASSET_NAMES = frozenset(f"native-browser-{theme}{width}{view}.png"
                        for theme in ("light", "dark") for width in ("", "-narrow") for view in VIEWS)


def write_manifest(folder: Path, sha: str):
    assets = {}
    for name in sorted(ASSET_NAMES):
        data = (folder / name).read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError(f"{name} is not a PNG")
        assets[name] = hashlib.sha256(data).hexdigest()
    (folder / "manifest.json").write_text(json.dumps({
        "schema_version": 1, "source_sha": sha, "assets": assets,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_manifest(Path(sys.argv[1]), sys.argv[2])
