"""Keep the embedded Blocks boundary and lifecycle contracts documented in source."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def top_level_function_docstrings(path: Path) -> dict[str, str | None]:
    """Collect module-level function docstrings without importing KiCad runtime modules."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name: ast.get_docstring(node)
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def doxygen_comment_before(source: str, declaration: str) -> str:
    """Return the nearest immediately preceding Doxygen comment for a C++ declaration."""
    index = source.index(declaration)
    prefix = source[:index]
    comment_start = prefix.rfind("/**")
    comment_end = prefix.rfind("*/")
    if comment_start < 0 or comment_end < comment_start or prefix[comment_end + 2:].strip():
        raise AssertionError(f"Missing Doxygen comment immediately before {declaration!r}")
    return prefix[comment_start:comment_end + 2]


class NativeBlocksSourceDocumentationTests(unittest.TestCase):
    """Check that the mixed-language entry points explain their ownership and thread boundaries."""

    def test_python_extension_lifecycle_functions_are_documented(self) -> None:
        """The editor entry documents which interpreter and thread own each callback."""
        path = ROOT / "native/extension.py"
        docs = top_level_function_docstrings(path)
        required = (
            "initialize",
            "on_editor_created",
            "on_selection_changed",
            "on_editor_reset",
            "_select",
            "_search",
            "on_command",
            "_dispatch",
        )
        for name in required:
            with self.subTest(function=name):
                docstring = docs.get(name)
                self.assertIsNotNone(docstring, f"{path}: {name} has no source docstring")
                assert docstring is not None
                self.assertGreaterEqual(len(docstring.split()), 8, f"{path}: {name} docstring is too short")

    def test_worker_validation_and_dispatch_functions_are_documented(self) -> None:
        """The worker documents the identity revalidation performed before editor mutations."""
        path = ROOT / "native/ipc_worker.py"
        docs = top_level_function_docstrings(path)
        required = ("_scoped_client", "_asset", "run", "_catalog_action")
        for name in required:
            with self.subTest(function=name):
                docstring = docs.get(name)
                self.assertIsNotNone(docstring, f"{path}: {name} has no source docstring")
                assert docstring is not None
                self.assertGreaterEqual(len(docstring.split()), 8, f"{path}: {name} docstring is too short")

    def test_native_editor_and_dockable_pane_have_doxygen_contracts(self) -> None:
        """C++ comments state the window ownership and cleanup sequence beside the declarations."""
        source = (ROOT / "native/browser.cpp").read_text(encoding="utf-8")
        declarations = (
            "struct Browser final",
            "bool aui_contains_window",
            "void detach_and_destroy_panel",
            "class Editor final",
            "void create_browser()",
            "void close()",
            "std::string show_browser()",
            "void kua_bind_plugin(py::module_& module)",
        )
        for declaration in declarations:
            with self.subTest(declaration=declaration):
                comment = doxygen_comment_before(source, declaration)
                self.assertIn("@brief", comment)
                self.assertIn("@details", comment)

    def test_native_preview_boundary_is_documented_without_a_raster_fallback(self) -> None:
        """The native pane must wait for KiCad's real GAL preview factory."""
        source = (ROOT / "native/browser.cpp").read_text(encoding="utf-8")
        comment = doxygen_comment_before(source, "struct Browser final")
        for phrase in ("catalog/action shell", "GAL preview widgets", "KiCad-owned preview",
                       "opaque preview handle", "pan, zoom and fit interaction"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, comment)
        self.assertIn('button(actions, "Manage block"', source)
        self.assertNotIn('button(actions, "Preview and manage"', source)
        self.assertNotIn("create_footprint_preview(", source)
        self.assertNotIn("ui_footprint_preview_create", source)

    def test_docs_distinguish_footprint_preview_from_a_complete_block_preview(self) -> None:
        """A single PCB footprint must not be presented as a composite Blocks preview."""
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        architecture = (ROOT / "docs/explanation/architecture.md").read_text(encoding="utf-8")
        visuals = (ROOT / "docs/visual-evidence.md").read_text(encoding="utf-8")

        for source in (readme, architecture, visuals):
            with self.subTest(source=source[:60]):
                self.assertIn("single-footprint", source)
                self.assertIn("hierarchical schematic", source)

        self.assertIn("must not be used as a substitute", readme)
        self.assertIn("Blocks must not connect the footprint-only operation", architecture)
        self.assertIn("not shown or used as a Blocks preview", visuals)


if __name__ == "__main__":
    unittest.main()
