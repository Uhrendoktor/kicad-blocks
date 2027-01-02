"""Prepare the pinned KiCad IPC bindings for a native worker build.

The upstream build generates Python from protobuf schemas. Its Windows build
leaves broken absolute imports and the build-time protoc wheel lacks ARM64
Windows binaries. Reuse the verified generated Python on every other desktop.
uv resolves all compiled runtime dependencies for the packaging interpreter.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import platform
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

NATIVE = Path(__file__).resolve().parent
PROJECT = "kicad_python-0.9.0.dev0"
INFO = PROJECT + ".dist-info"
SOURCE_SHA256 = "1a42d7e32b6a0cf1ff0a16752a9f843fdf4b2060db6f91f90098f59e9e29d61a"


def build_bindings(source: bytes, dest: Path):
    """Keep generated sources, distribution metadata and licenses. Rebuild RECORD."""
    if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError("The pinned kicad-python generator output failed its SHA-256 check.")
    with ZipFile(io.BytesIO(source)) as archive:
        files = {}
        for name in archive.namelist():
            if name in (f"{INFO}/RECORD", f"{INFO}/WHEEL"):
                continue
            if (name.startswith("kipy/") and name.endswith((".py", ".pyi", ".json", ".typed"))
                    or name in (f"{INFO}/METADATA", f"{INFO}/LICENSE", f"{INFO}/entry_points.txt") or name.startswith(f"{INFO}/licenses/")):
                files[name] = archive.read(name)
            else:
                raise ValueError(f"Unexpected kicad-python wheel member {name}")
    files[f"{INFO}/WHEEL"] = b"Wheel-Version: 1.0\nGenerator: kicad-blocks\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        writer.writerow((name, f"sha256={digest}", len(data)))
    writer.writerow((f"{INFO}/RECORD", "", ""))
    files[f"{INFO}/RECORD"] = record.getvalue().encode()
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        staged = Path(work) / dest.name
        with ZipFile(staged, "w") as archive:
            for name, data in files.items():
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
        staged.replace(dest)


def prepare(output: Path, *, fetch: bool, system=sys.platform, machine=None, version=sys.version_info[:2]):
    machine = machine or platform.machine()
    output.parent.mkdir(exist_ok=True, parents=True)
    requirements = (NATIVE / "requirements.txt").read_text(encoding="utf-8")
    if not (system == "linux" and machine == "x86_64" and (3, 12) <= version <= (3, 14)):
        wheel = output.parent / f"{PROJECT}-py3-none-any.whl"
        requirements += f"\nkicad-python @ {wheel.resolve().as_uri()}\n"
        if fetch:
            revision = (NATIVE / "kicad-python.lock").read_text().strip()
            url = (f"https://github.com/Uhrendoktor/kicad-blocks/releases/download/kicad-python-{revision[:8]}/"
                   f"{PROJECT}-cp312-cp312-linux_x86_64.whl")
            with urlopen(url, timeout=60) as response:
                build_bindings(response.read(), wheel)
    if not output.is_file() or output.read_text(encoding="utf-8") != requirements:
        output.write_text(requirements, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fetch", action="store_true", help="Prepare wheels for the IPC installer")
    args = parser.parse_args()
    prepare(args.output, fetch=args.fetch)
