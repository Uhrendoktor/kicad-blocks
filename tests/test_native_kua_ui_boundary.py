"""Guard the KUA-native Python boundary against accidental Tk UI regressions."""

from __future__ import annotations

import ast
import runpy
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE = ROOT / "plugin" / "kicad-blocks"
sys.path.insert(0, str(PLUGIN_SOURCE))

from kicad_blocks import plugin, properties  # noqa: I001

from native import ipc_worker


FORBIDDEN_IMPORTS = {"tkinter", "tkinter.ttk", "tkinter.messagebox",
                     "tkinter.simpledialog", "tkinter.filedialog"}
FORBIDDEN_CALLS = {
    "Tk",
    "Toplevel",
    "messagebox.showerror",
    "messagebox.showinfo",
    "messagebox.showwarning",
    "simpledialog.askstring",
    "filedialog.askopenfilename",
    "filedialog.asksaveasfilename",
    "filedialog.askdirectory",
    "plugin._load_tkinter",
    "plugin._configure_tk_theme",
    "plugin._attach_tk_window_to_editor",
}


def _qualified_name(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _python_source(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_kua_entrypoint_does_not_import_or_construct_tk_ui():
    tree = _python_source(ROOT / "native" / "extension.py")
    imports = set()
    calls = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
        elif isinstance(node, ast.Call):
            name = _qualified_name(node.func)
            if name:
                calls.add(name)

    forbidden_imports = {
        name for name in imports
        if name == "tkinter" or name.startswith("tkinter.")
    }
    assert not (imports & FORBIDDEN_IMPORTS)
    assert not forbidden_imports, f"KUA entrypoint imports Tk: {sorted(forbidden_imports)}"
    forbidden_calls = calls & FORBIDDEN_CALLS
    assert not forbidden_calls, f"KUA entrypoint constructs Tk UI: {sorted(forbidden_calls)}"


def test_native_worker_error_boundary_does_not_open_a_tk_dialog():
    tree = _python_source(ROOT / "native" / "ipc_worker.py")
    imports = set()
    calls = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
        elif isinstance(node, ast.Call):
            name = _qualified_name(node.func)
            if name:
                calls.add(name)

    assert not any(name == "tkinter" or name.startswith("tkinter.")
                   for name in imports)
    assert "pcb_action._show_error" not in calls
    assert "messagebox.showerror" not in calls


def test_native_package_declares_only_kua_entry_and_no_tk_runtime_dependency():
    with (ROOT / "native" / "kua-plugin.toml").open("rb") as stream:
        manifest = tomllib.load(stream)
    with (ROOT / "native" / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)

    kua = manifest["tool"]["kicad-unstable-api"]
    assert kua["python-entry"] == "extension"
    assert kua["extension-modules"] == ["native/extensions/kicad_blocks_native"]
    dependencies = project["project"].get("dependencies", [])
    assert not any(
        "tkinter" in dependency.casefold() or "wxpython" in dependency.casefold()
        for dependency in dependencies
    )


class _NoopInspector:
    model = None
    current = None

    def __init__(self, _ui, _launch):
        self.closed = False

    def select(self, _key, **_kwargs):
        return None

    def close(self):
        self.closed = True

    def tick(self, _editor):
        return None


@pytest.mark.parametrize("editor_kind", ["sch", "pcb"])
def test_editor_lifecycle_entrypoint_runs_without_loading_tk(
    monkeypatch, editor_kind
):
    monkeypatch.setattr(
        plugin,
        "_load_tkinter",
        lambda: pytest.fail("KUA native editor lifecycle attempted to load Tk"),
    )
    monkeypatch.setattr(properties, "Inspector", _NoopInspector)
    editor = Mock()
    editor.kind.return_value = editor_kind
    editor.selection.return_value = []
    editor.path.return_value = "/tmp/kicad-blocks-test.kicad_sch"
    editor.sheet_path.return_value = "/root"
    monkeypatch.setitem(
        sys.modules,
        "kua",
        SimpleNamespace(
            current_editor=editor,
            EditorKind=SimpleNamespace(schematic="sch", pcb="pcb"),
        ),
    )

    entry = runpy.run_path(str(ROOT / "native" / "extension.py"))
    native = Mock()
    entry["initialize"](native)
    entry["on_editor_created"]()
    entry["on_selection_changed"]()
    entry["on_editor_reset"]()

    native.Editor.assert_called_once()
    native.Editor.return_value.close.assert_called_once()
    native.launch_worker.assert_not_called()


def test_worker_failure_reports_to_stderr_without_opening_tk(monkeypatch, capsys):
    def fail(*_args):
        raise RuntimeError("stale editor identity")

    monkeypatch.setattr(ipc_worker, "run", fail)
    monkeypatch.setattr(
        plugin,
        "_load_tkinter",
        lambda: pytest.fail("IPC worker failure attempted to load Tk"),
    )

    assert ipc_worker.main(["create-block"]) == 1
    captured = capsys.readouterr()
    assert "KiCad Blocks worker failed: stale editor identity" in captured.err
