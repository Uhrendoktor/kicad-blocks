"""Check the same manifest requirements against Cargo on an offline path project."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin/kicad-blocks"))
from kicad_blocks.versions import parse_requirement, satisfies

CASES = [
    ("1.*.*", "1.5.0", True), ("1.x.X", "2.0.0", False), ("1.x.2", "1.1.2", None),
    ("^1.2.*", "1.9.0", True), ("~1.*", "1.4.0", True), ("=1.X", "1.1.2", True),
    (">1.2.*", "1.2.5", False), (">=1.x", "2.0.0", True), ("<2.*", "1.5.3", True),
    ("  >=  1.0, <  2  ", "1.4.0", True), ("1.2, *", "1.2.3", None),
    ("1.2\t", "1.2.3", None), ("\n1.2", "1.2.3", None), ("=*", "1.2.0", None),
    ("1.0 || 2.0", "1.0.0", None), ("1 - 2", "1.0.0", None), ("1.2.3.4", "1.2.3", None),
    ("0", "0.5.0", True), ("0.0", "0.1.0", False), ("^0.0.1", "0.0.2", False),
    ("1, >=1.0.0-beta.1", "1.0.0-rc.2", True), ("~1, >=1.0.0-beta.1", "1.0.0-rc.2", False),
    ("<1.0, >=1.0.0-beta.1", "1.0.0-rc.2", False), ("^1.0.0-beta.2", "1.0.0-beta.10", True),
    ("^1.0.0-beta.2", "1.0.1-beta.3", False), ("=1.0.0+build", "1.0.0+local", True),
    ("1.0.0-beta.01", "1.0.0", None), ("*", "1.0.0-pre", False), ("X", "5.0.0", True),
    ("18446744073709551616", "1.0.0", None), (",".join(["1"] * 32), "1.0.0", True),
    (",".join(["1"] * 33), "1.0.0", None),
]


@pytest.mark.parametrize("requirement,version,expected", CASES)
def test_requirement(requirement, version, expected):
    try:
        actual = satisfies(version, parse_requirement("power", requirement))
    except ValueError:
        actual = None
    assert actual is expected


@pytest.mark.skipif(not shutil.which("cargo"), reason="Cargo is only used for conformance checks")
def test_offline_cargo_metadata(tmp_path):
    for folder in (tmp_path, tmp_path / "power"):
        (folder / "src").mkdir(parents=True)
        (folder / "src/lib.rs").touch()

    def metadata(*args):
        return subprocess.run(["cargo", "metadata", "--offline", "--format-version=1", *args],
                              check=False, cwd=tmp_path, capture_output=True, text=True, timeout=30)

    header = '[package]\nname="drive"\nversion="1.0.0"\nedition="2021"\n[dependencies]\n'
    for req, version, expected in CASES:
        (tmp_path / "power/Cargo.toml").write_text(f'[package]\nname="power"\nversion="{version}"\n')
        (tmp_path / "Cargo.toml").write_text(header + 'power={path="power",version=' + json.dumps(req) + '}\n')
        (tmp_path / "Cargo.lock").unlink(missing_ok=True)
        result = metadata()
        actual = True if result.returncode == 0 else (False if metadata("--no-deps").returncode == 0 else None)
        assert actual is expected, (req, version, result.stderr)
