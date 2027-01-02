"""Deterministic packaging and staged native installation."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import posixpath
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / "scripts" / "build_release.py"
SPEC = importlib.util.spec_from_file_location("kicad_blocks_build_release", BUILD_SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Could not load the release builder.")
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class ReleasePackageTests(unittest.TestCase):
    def test_archive_is_deterministic_and_contains_only_installable_release_inputs(self):
        with tempfile.TemporaryDirectory(prefix="kicad-blocks-release-") as temp:
            first_dir = Path(temp) / "one"
            second_dir = Path(temp) / "two"
            first_zip, first_sum = builder.build_release_package(
                ROOT, first_dir, source_commit="1" * 40
            )
            second_zip, second_sum = builder.build_release_package(
                ROOT, second_dir, source_commit="1" * 40
            )
            self.assertEqual(first_zip.read_bytes(), second_zip.read_bytes())
            self.assertEqual(first_sum.read_bytes(), second_sum.read_bytes())

            digest = hashlib.sha256(first_zip.read_bytes()).hexdigest()
            self.assertEqual(
                first_sum.read_text(encoding="ascii"),
                f"{digest}  {first_zip.name}\n",
            )
            with ZipFile(first_zip) as archive:
                names = archive.namelist()
                prefix = "kicad-blocks-1.1.0-source/"
                self.assertIn(prefix + "README.md", names)
                self.assertNotIn(prefix + "scripts/install_linux.sh", names)
                for guide in ("README.md", "docs/getting-started.md"):
                    text = archive.read(prefix + guide).decode()
                    self.assertIn("KiCad Blocks Setup", text)
                    self.assertIn("Plugin and Content Manager", text)
                    self.assertNotIn("curl -fsSL", text)
                for page in (name for name in names if name.endswith(".md")):
                    for target in re.findall(r"\]\(([^)]+)\)", archive.read(page).decode()):
                        if "://" in target or target.startswith("#"):
                            continue
                        path = posixpath.join(posixpath.dirname(page), target.partition("#")[0])
                        self.assertIn(posixpath.normpath(path), names, f"{page} links to {target}")
                self.assertIn(prefix + "LICENSE", names)
                self.assertIn(prefix + "docs/live-kicad/schematic-editor.png", names)
                self.assertIn(prefix + "docs/live-kicad/symbol-properties.png", names)
                self.assertIn(prefix + "docs/visual-evidence.md", names)
                gallery = archive.read(prefix + "docs/visual-evidence.md").decode()
                for image in re.findall(r"\]\((live-kicad/[^)]+[.]png)\)", gallery):
                    self.assertIn(prefix + "docs/" + image, names)
                for view in ("facade", "schematic", "pcb"):
                    for area in ("canvas", "dock"):
                        self.assertIn(prefix + f"docs/live-kicad/{view}-{area}.png", names)
                domain = prefix + "native/kicad_blocks/"
                modules = {path.removeprefix(domain) for path in names if path.startswith(domain)}
                manifest = archive.read(prefix + "native/domain-files.txt").decode().splitlines()
                self.assertEqual(modules, set(manifest))
                self.assertIn("editor_actions.py", modules)
                self.assertTrue(modules.isdisjoint({"plugin.py", "theme.py", "theme_tokens.py", "ui_components.py"}))
                for filename in modules:
                    self.assertNotIn(b"tkinter", archive.read(domain + filename).lower(), filename)
                self.assertIn(prefix + "VERSION", names)
                self.assertIn(prefix + "CHANGELOG.md", names)
                self.assertNotIn(prefix + "scripts/install_plugin.py", names)
                self.assertFalse(any(name.startswith((prefix + "plugin/", prefix + "installer/")) or name.endswith("/plugin.json")
                                     for name in names))
                for path in ("scripts/install_native.py", "docs/getting-started.md",
                             "native/kua-plugin.toml", "native/pyproject.toml", "native/uv.lock",
                             "native/README.md", "native/CMakeLists.txt", "native/ui/editor.cpp",
                             "native/ui/common/dialogs.hpp", "native/ui/editor/symbol_page.hpp",
                             "native/ui/library/browser.hpp", "native/ui/library/preview.hpp",
                             "native/bridge/extension.py", "native/bridge/ipc_worker.py",
                             "native/kicad_blocks/native_workflows.py"):
                    self.assertIn(prefix + path, names)
                self.assertIn(prefix + "native/requirements.txt", names)
                self.assertIn(prefix + "native/worker_requirements.py", names)
                self.assertIn(prefix + "RELEASE_INFO.json", names)
                self.assertFalse(any(name.startswith(prefix + "tests/") for name in names))
                self.assertFalse(any("__pycache__" in name or name.endswith(".pyc") for name in names))
                info = json.loads(archive.read(prefix + "RELEASE_INFO.json"))
                self.assertEqual(info["version"], "1.1.0")
                self.assertIn(
                    "GIT_TAG " + info["kua_commit"],
                    archive.read(prefix + "native/CMakeLists.txt").decode(),
                )
                self.assertEqual(info["source_commit"], "1" * 40)
                self.assertEqual(
                    info["kicad_python_commit"],
                    "76b47d25a826a56a301660f5f572dda968c84d59",
                )
                for entry in archive.infolist():
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))

    def test_extracted_release_requires_a_built_extension(self):
        with tempfile.TemporaryDirectory(prefix="kicad-blocks-release-install-") as temp:
            temp_root = Path(temp)
            archive_path, checksum_path = builder.build_release_package(
                ROOT, temp_root / "dist", source_commit="2" * 40
            )
            extract_root = temp_root / "extracted"
            extract_root.mkdir()
            with ZipFile(archive_path) as archive:
                archive.extractall(extract_root)

            bundled_root = extract_root / "kicad-blocks-1.1.0-source"
            result = subprocess.run(
                [sys.executable, "scripts/install_native.py", "--install-dir", "install",
                 "--proxy-dir", "proxies"],
                check=False, cwd=bundled_root, capture_output=True, text=True, timeout=30,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Build the native extension first", result.stderr)
            self.assertFalse((bundled_root / "install").exists())
            self.assertTrue(checksum_path.is_file())

    def test_release_builder_rejects_mismatched_binding_dependency_url(self):
        import shutil

        with tempfile.TemporaryDirectory(prefix="kicad-blocks-release-invalid-") as temp:
            copied = Path(temp) / "source"
            shutil.copytree(
                ROOT,
                copied,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "dist"),
            )
            requirements = copied / "native" / "requirements.txt"
            requirements.write_text(
                "kicad-python @ https://example.invalid/wheel.whl\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "do not point at the wheel locked"):
                builder.build_release_package(copied, Path(temp) / "dist", source_commit="3" * 40)


if __name__ == "__main__":
    unittest.main()
