"""Trace Python requests for native dialogs to their C++ bindings."""

import argparse
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "tests/dialog_callsite_catalog.json"


def load_catalog():
    kinds = json.loads(CATALOG.read_text(encoding="utf-8"))
    bindings = (ROOT / "native/ui/editor.cpp").read_text(encoding="utf-8")
    rows = []
    for path in [ROOT / "native/bridge/extension.py", ROOT / "native/kicad_blocks/properties.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                method = node.func.attr
                if ast.unparse(node.func.value) not in {"_ui", "owner", "self.ui"} or method not in kinds:
                    continue
                if f'.def("{method}",' not in bindings:
                    raise ValueError(f"Missing native binding for {method}")
                rows.append((method, kinds[method], path.relative_to(ROOT / "native").as_posix(), function.name, node.lineno))
    missing = kinds.keys() - {row[0] for row in rows}
    if missing:
        raise ValueError(f"Unused dialog bindings {sorted(missing)}")
    return sorted(rows)


def render_inventory(rows):
    lines = ["# Native dialog inventory", "",
             ("Generated from Python call sites and the C++ binding catalog. These locations "
             "identify requests. Desktop testing covers actual OS dialogs separately."), "",
             "| Native method | Task | Caller | Line |", "| --- | --- | --- | --- |"]
    for method, task, path, callback, line in rows:
        lines.append(f"| {method} | {task} | [{path}](../native/{path}) · {callback} | {line} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = ROOT / "docs/dialog-inventory.md"
    content = render_inventory(load_catalog())
    if args.check:
        if content != output.read_text(encoding="utf-8"):
            raise SystemExit("Regenerate the native dialog inventory.")
    else:
        output.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
