"""Regression guard for docstrings on the public Python source surface."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "kicad-blocks" / "kicad_blocks"
MODULES = (
    "model.py",
    "sexpr.py",
    "pcb_placement.py",
    "repository.py",
    "composition.py",
    "auto_dependencies.py",
    "ui_components.py",
    "theme.py",
    "pcb_action.py",
    "pcb_layout.py",
    "operations.py",
    "theme_tokens.py",
)


class SourceDocumentationTests(unittest.TestCase):
    def test_pcb_layout_internal_helpers_keep_their_contracts_documented(self):
        required = {
            "pcb_layout.py": (
                "_num",
                "_fmt",
                "_xy",
                "_get_nets",
                "_get_layers",
                "_reference",
                "_rewrite_footprint",
                "_unique_reference",
                "_atomic_write",
            ),
            "operations.py": ("_ordered_block_tree",),
        }
        for module_name, names in required.items():
            source_path = PLUGIN / module_name
            tree = ast.parse(
                source_path.read_text(encoding="utf-8"),
                filename=str(source_path),
            )
            declarations = {
                node.name: node
                for node in tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
            for name in names:
                with self.subTest(module=module_name, helper=name):
                    self.assertIn(name, declarations)
                    self.assertTrue(
                        ast.get_docstring(declarations[name]),
                        f"{module_name}.{name} has no source contract docstring",
                    )

    def test_public_source_declarations_have_docstrings(self):
        missing: list[str] = []
        for module_name in MODULES:
            path = PLUGIN / module_name
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            if not ast.get_docstring(tree):
                missing.append(f"{module_name}: module")

            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if node.name.startswith("_"):
                        continue
                    if not ast.get_docstring(node):
                        missing.append(f"{module_name}:{node.lineno}: {node.name}")

                    if isinstance(node, ast.ClassDef):
                        for member in node.body:
                            if (
                                isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and not member.name.startswith("_")
                                and not ast.get_docstring(member)
                            ):
                                missing.append(
                                    f"{module_name}:{member.lineno}: {node.name}.{member.name}"
                                )

        self.assertEqual(missing, [], "Missing source documentation:\n" + "\n".join(missing))


if __name__ == "__main__":
    unittest.main()
