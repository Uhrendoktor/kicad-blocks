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
)


class SourceDocumentationTests(unittest.TestCase):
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
