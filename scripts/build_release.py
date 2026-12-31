"""Build a deterministic KiCad Blocks native source ZIP and SHA-256 file."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_RELATIVE = Path("plugin") / "kicad-blocks"
TOP_LEVEL_FILES = ("README.md", "CHANGELOG.md", "VERSION", "LICENSE")
NATIVE_FILES = (
    "docs/getting-started.md",
    "docs/explanation/compatibility.md",
    "scripts/install_native.py",
    "native/CMakeLists.txt",
    "native/domain-files.txt",
    "docs/visual-evidence.md",
    "docs/live-kicad/schematic-editor.png",
    "docs/live-kicad/symbol-properties.png",
    "docs/live-kicad/symbol-editor-window.png",
    "docs/live-kicad/context-editor.png",
    *(f"docs/live-kicad/{page}{suffix}.png"
      for page in ("pin-functions", "pin-map") for suffix in ("", "-editing")),
    *(f"docs/live-kicad/{view}-{area}.png"
      for view in ("facade", "schematic", "pcb") for area in ("canvas", "dock")),
    "native/kua-plugin.toml",
    "native/pyproject.toml",
    "native/uv.lock",
    "native/extension.py",
    "native/ipc_worker.py",
    "native/browser.cpp",
    "native/tests/CMakeLists.txt",
    "native/tests/smoke.cpp",
    "native/tests/smoke.py",
    "native/tests/live_capture.cpp",
    "native/tests/live_capture.py",
    "native/tests/live_capture.sh",
    "plugin/kicad-blocks/kicad-python.lock",
    "plugin/kicad-blocks/requirements.txt",
    "plugin/kicad-blocks/kicad_blocks/__init__.py",
)


def _source_commit(root: Path, explicit: str | None) -> str:
    value = explicit or os.environ.get("GITHUB_SHA")
    if value:
        return value
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _iter_package_files(root: Path) -> list[Path]:
    candidates = [root / item for item in TOP_LEVEL_FILES + NATIVE_FILES]
    candidates.extend((root / "docs").rglob("*.md"))
    candidates.extend((root / "examples/stusb4500").glob("*.md"))
    candidates.extend((root / "native").glob("*.hpp"))
    modules = (root / "native/domain-files.txt").read_text(encoding="utf-8").splitlines()
    for module in modules:
        if not re.fullmatch(r"[a-z_]+[.]py", module):
            raise ValueError(f"Invalid Blocks module name: {module!r}")
        candidates.append(root / PACKAGE_RELATIVE / "kicad_blocks" / module)
    selected: list[Path] = []
    for path in candidates:
        if path.is_symlink():
            raise ValueError(f"Release package does not allow symlinks: {path}")
        if not path.is_file():
            raise FileNotFoundError(f"Required release file is missing: {path}")
        relative = path.relative_to(root)
        if "__pycache__" in relative.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        if path.name == ".DS_Store":
            continue
        selected.append(path)
    return sorted(set(selected), key=lambda p: p.relative_to(root).as_posix())


def build_release_package(
    source_root: Path,
    output_dir: Path,
    *,
    source_commit: str | None = None,
) -> tuple[Path, Path]:
    root = Path(source_root).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    version_text = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version_text):
        raise ValueError(f"VERSION must be plain MAJOR.MINOR.PATCH, got {version_text!r}.")
    lock = (root / PACKAGE_RELATIVE / "kicad-python.lock").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", lock):
        raise ValueError("kicad-python.lock must contain one 40-character lowercase commit SHA.")

    native = root / "native"
    manifest = tomllib.loads((native / "kua-plugin.toml").read_text(encoding="utf-8"))
    extension = manifest["tool"]["kicad-unstable-api"]
    if (manifest["project"]["version"] != version_text
            or extension["extension-id"] != "org.uhrendoktor.kicadblocks"
            or extension["python-entry"] != "extension"
            or extension["extension-modules"] != ["native/extensions/kicad_blocks_native"]):
        raise ValueError("The native Blocks manifest does not match the release.")
    cmake = (native / "CMakeLists.txt").read_text(encoding="utf-8")
    pin = re.search(r"\bGIT_TAG\s+([0-9a-f]{40})\b", cmake)
    if not pin:
        raise ValueError("The native build must pin the KUA SDK by commit.")
    plugin_root = root / PACKAGE_RELATIVE
    expected_tag = f"kicad-python-{lock[:8]}"
    requirements = (plugin_root / "requirements.txt").read_text(encoding="utf-8")
    expected_wheels = [
        (
            f"https://github.com/Uhrendoktor/kicad-blocks/releases/download/{expected_tag}/"
            f"kicad_python-0.9.0.dev0-cp{minor}-cp{minor}-linux_x86_64.whl"
        )
        for minor in (312, 313, 314)
    ]
    if not all(wheel in requirements for wheel in expected_wheels):
        raise ValueError(
            "Plugin requirements do not point at the wheel locked by kicad-python.lock "
            "for all CPython 3.12, 3.13 and 3.14 ABIs."
        )

    commit = _source_commit(root, source_commit)
    archive_root = f"kicad-blocks-{version_text}-linux-x86_64"
    metadata = {
        "version": version_text,
        "source_commit": commit,
        "package": "KUA native extension source",
        "kua_commit": pin.group(1),
        "kua_version": extension["kua-version"],
        "kicad_python_commit": lock,
        "dependency_release_tag": expected_tag,
        "supported_runtime": {
            "kicad": "10.99.0 development nightly",
            "os": "Linux x86_64",
            "python": "CPython 3.12, 3.13 and 3.14",
        },
    }

    output.mkdir(parents=True, exist_ok=True)
    archive_path = output / f"{archive_root}.zip"
    checksum_path = output / f"{archive_root}.zip.sha256"
    files = _iter_package_files(root)
    release_info = json.dumps(metadata, indent=2, sort_keys=True) + "\n"

    with tempfile.NamedTemporaryFile(
        prefix=".kicad-blocks-release-", suffix=".zip", dir=output, delete=False
    ) as temp:
        temp_path = Path(temp.name)
    try:
        with ZipFile(
            temp_path, "w", compression=ZIP_DEFLATED, compresslevel=9, strict_timestamps=True
        ) as archive:
            for path in files:
                relative = path.relative_to(root).as_posix()
                info = ZipInfo(
                    f"{archive_root}/{relative}",
                    date_time=(1980, 1, 1, 0, 0, 0),
                )
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                info.flag_bits |= 0x800
                archive.writestr(
                    info, path.read_bytes(),
                    compress_type=ZIP_DEFLATED, compresslevel=9
                )
            info = ZipInfo(
                f"{archive_root}/RELEASE_INFO.json",
                date_time=(1980, 1, 1, 0, 0, 0),
            )
            info.compress_type = ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.flag_bits |= 0x800
            archive.writestr(
                info, release_info.encode("utf-8"),
                compress_type=ZIP_DEFLATED, compresslevel=9
            )
        temp_path.replace(archive_path)
    finally:
        temp_path.unlink(missing_ok=True)

    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    checksum_path.write_text(
        f"{digest}  {archive_path.name}\n", encoding="ascii"
    )
    print(f"Built {archive_path} ({archive_path.stat().st_size} bytes)")
    print(f"SHA-256 {digest}")
    return archive_path, checksum_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--commit")
    args = parser.parse_args()
    build_release_package(args.source, args.output_dir, source_commit=args.commit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
