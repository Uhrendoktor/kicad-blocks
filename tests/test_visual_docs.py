"""Unit tests for the visual-documentation publisher's provenance gate."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.publish_visual_docs import verify_bundle
from scripts.visual_asset_inventory import ASSET_NAMES, EXAMPLE_NAMES, write_manifest


class VerifyVisualBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="kicad-visual-bundle-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source_sha = "a" * 40
        assets = {}
        for name in sorted(ASSET_NAMES):
            content = f"generated-fixture:{name}".encode()
            (self.root / name).write_bytes(content)
            assets[name] = hashlib.sha256(content).hexdigest()
        (self.root / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "source_sha": self.source_sha,
                    "assets": assets,
                }
            ),
            encoding="utf-8",
        )

    def test_accepts_exact_inventory_with_matching_source_and_hashes(self) -> None:
        manifest = verify_bundle(self.root, self.source_sha)
        self.assertEqual(set(manifest["assets"]), ASSET_NAMES)

    def test_gallery_links_every_published_asset(self) -> None:
        gallery = Path(__file__).resolve().parents[1] / "docs" / "visual-evidence.md"
        text = gallery.read_text(encoding="utf-8")
        for name in ASSET_NAMES:
            with self.subTest(asset=name):
                self.assertIn(f"/previews/{name}", text)

    def test_example_links_and_provenance(self) -> None:
        guide = (Path(__file__).resolve().parents[1] / "examples/stusb4500/README.md").read_text(encoding="utf-8")
        for name in EXAMPLE_NAMES:
            self.assertIn(f"/previews/{name}", guide)
            (self.root / name).write_bytes(b"<svg/>" if name.endswith(".svg") else b"(kicad_sch)")
        write_manifest(self.root, self.source_sha, example=True)
        example = verify_bundle(self.root, self.source_sha, example=True)
        self.assertEqual(set(example["assets"]), EXAMPLE_NAMES)
        with self.assertRaisesRegex(ValueError, "not checked-out source"):
            verify_bundle(self.root, "b" * 40, example=True)

    def test_rejects_stale_source_commit(self) -> None:
        with self.assertRaisesRegex(ValueError, "not checked-out source"):
            verify_bundle(self.root, "b" * 40)

    def test_rejects_modified_generated_asset(self) -> None:
        (self.root / "native-browser-light.png").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            verify_bundle(self.root, self.source_sha)

    def test_rejects_incomplete_asset_inventory(self) -> None:
        manifest_path = self.root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["assets"].pop("native-browser-dark.png")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            verify_bundle(self.root, self.source_sha)


if __name__ == "__main__":
    unittest.main()
