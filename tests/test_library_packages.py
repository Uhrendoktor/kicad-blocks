"""Git package installation, native worker dispatch and offline graph traversal."""

import json
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/kicad-blocks"))

from kicad_blocks import editor_actions
from kicad_blocks.model import parse_pins
from kicad_blocks.package_manager import clone, install
from kicad_blocks.packages import (
    CACHE,
    LOCK,
    MANIFEST,
    describe,
    installed_roots,
    read_lock,
)
from kicad_blocks.repository import (
    add_dependency,
    build_project_symbol_catalog,
    create_block,
    list_blocks,
    make_local_copy,
    resolve_dependency_graph,
)

from native import ipc_worker


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=tests@example.invalid",
         "-c", "commit.gpgSign=false", *args], cwd=root, text=True,
    ).strip()


def commit(root):
    git(root, "add", ".")
    git(root, "commit", "-qm", "Library revision")
    return git(root, "rev-parse", "HEAD")


def package(root, dependencies="", version="1.0.0"):
    root.mkdir(exist_ok=True)
    (root / MANIFEST).write_text(
        f'[package]\nname = "{root.name}"\nversion = "{version}"\n[dependencies]\n{dependencies}\n',
        encoding="utf-8",
    )
    if not (root / ".git").exists():
        git(root, "init", "-q", "-b", "main")
    return commit(root)


def dep(repo, ref=""):
    return f'{repo.name} = {{ git = "{repo.as_uri()}"{ref} }}'


def block(root, name):
    return create_block(root, name, parse_pins("IN:input, GND:passive, OUT:output"))


def test_clone_nested_git_libraries_resolves_without_author_paths(tmp_path):
    author = tmp_path / "source tree"
    author.mkdir()
    root, middle, leaf = (author / n for n in ("drive", "power", "filter"))
    part = block(leaf, "Filter")
    stage = add_dependency(block(middle, "Power Stage"), part)
    parent = add_dependency(block(root, "Drive"), stage)
    add_dependency(parent, stage, reference="B2")
    sha = package(leaf)
    package(middle, dep(leaf, f', rev = "{sha}"'))
    git(middle, "tag", "v1")
    package(root, dep(middle, ', tag = "v1", version = "^1.0"'))
    dest = clone(root.as_uri(), tmp_path / "Installed", allow_local=True)
    shutil.rmtree(author)
    lock = (dest / LOCK).read_bytes()
    assert [row["name"] for row in tomllib.loads(lock.decode())["package"]] == ["filter", "power"]
    assert "power 1.0.0" in describe(dest)
    moved = dest.rename(tmp_path / "Another location")
    install(moved, offline=True, locked=True, allow_local=True)
    assert lock == (moved / LOCK).read_bytes()
    assert sorted(r.name for r in editor_actions._list_library_records([moved])) == ["Drive", "Filter", "Power Stage"]
    drive = list_blocks(moved)[0]
    assert [r.name for r in resolve_dependency_graph(drive)] == ["Filter", "Power Stage"] * 2
    assert len(resolve_dependency_graph(make_local_copy(drive, tmp_path / "Project"))) == 4
    catalog = build_project_symbol_catalog(tmp_path / "Project", [moved]).read_text()
    for folder in installed_roots(moved):
        assert list_blocks(folder)[0].manifest["symbol_name"] in catalog
    new = add_dependency(block(moved, "Device"), list_blocks(installed_roots(moved)[2])[0])
    assert new.manifest["dependencies"][0]["package"] == "power"
    assert "path" not in new.manifest["dependencies"][0]
    assert all(".cache" not in line for line in git(moved, "status", "--porcelain").splitlines())


def test_lock_restore_update_and_remove(tmp_path):
    root, leaf = tmp_path / "root", tmp_path / "leaf"
    first = package(leaf, version="1.2.0")
    package(root, dep(leaf, ', branch = "main", version = "1.2"'))
    with pytest.raises(ValueError, match="missing or out of date"):
        install(root, allow_local=True, locked=True)
    install(root, allow_local=True)
    second = package(leaf, version="1.3.0")
    assert first != second
    shutil.rmtree(root / CACHE)
    with pytest.raises(FileNotFoundError, match="offline"):
        install(root, offline=True, allow_local=True)
    assert install(root, locked=True, allow_local=True)["package"][0]["commit"] == first
    assert install(root, update=True, allow_local=True)["package"][0]["commit"] == second
    package(leaf, version="2.0.0")
    with pytest.raises(ValueError, match="does not satisfy"):
        install(root, update=True, allow_local=True)
    assert read_lock(root)["package"][0]["commit"] == second
    package(root)
    install(root)
    assert installed_roots(root) == [root]
    install(root, locked=True, offline=True)


def test_diamond_and_incompatible_sources(tmp_path):
    app, a, b, common = (tmp_path / part for part in ("app", "a", "b", "common"))
    package(common)
    package(a, dep(common))
    package(b, dep(common))
    package(app, dep(a) + "\n" + dep(b))
    assert len(install(app, allow_local=True)["package"]) == 3
    before = (app / LOCK).read_bytes()
    package(b, dep(common, ', branch = "main"'))
    with pytest.raises(ValueError, match="Conflicting"):
        install(app, update=True, allow_local=True)
    assert (app / LOCK).read_bytes() == before
    package(b, dep(app))
    with pytest.raises(ValueError, match="cycle"):
        install(app, update=True, allow_local=True)
    assert (app / LOCK).read_bytes() == before
    assert len(install(app, allow_local=True, offline=True)["package"]) == 3


def test_reject_tampered_checkout_and_local_sources_by_default(tmp_path):
    app, leaf = tmp_path / "app", tmp_path / "leaf"
    package(leaf)
    package(app, dep(leaf))
    with pytest.raises(ValueError, match="HTTPS"):
        install(app)
    install(app, allow_local=True)
    (installed_roots(app)[1] / "extra").write_text("local edits")
    with pytest.raises(ValueError, match="Modified dependency"):
        install(app, allow_local=True)
    assert (installed_roots(app)[1] / "extra").read_text() == "local edits"


@pytest.mark.parametrize("value", [
    'bad = { git = "ext::command" }',
    'bad = { git = "https://u:pw@example.org/library" }',
    'bad = { git = "https://example.org/library", rev = "HEAD" }',
    'bad = { git = "https://example.org/library", branch = "a", tag = "b" }',
    'bad = { git = "https://example.org/library", branch = "--upload-pack" }',
    '"../escape" = { git = "https://example.org/library" }',
])
def test_bad_sources_never_reach_git(tmp_path, monkeypatch, value):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError))
    (tmp_path / MANIFEST).write_text("[dependencies]\n" + value)
    with pytest.raises(ValueError):
        install(tmp_path)
    assert not (tmp_path / LOCK).exists()


def test_native_add_and_edit_through_worker(tmp_path, monkeypatch):
    folder = tmp_path / "shared"
    package(folder)
    monkeypatch.setattr(editor_actions, "configured_library_roots", lambda: [folder])
    monkeypatch.setattr(editor_actions, "default_library_root", lambda: folder)
    editor = Mock()
    editor.kind.return_value = "sch"
    editor.selection.return_value = []
    kinds = SimpleNamespace(schematic="sch", pcb="pcb")
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace(current_editor=editor, EditorKind=kinds))
    browser = runpy.run_path(str(ROOT / "native/extension.py"))
    native = Mock()
    ui = native.Editor.return_value
    browser["initialize"](native)
    browser["on_editor_created"]()
    command, _menu = native.Editor.call_args.args
    register = Mock()
    monkeypatch.setitem(command.__globals__, "add_library_root", register)
    ui.directory_dialog.return_value = str(folder)
    command("library-add")
    register.assert_not_called()
    args = native.launch_worker.call_args.args[0]
    assert args[:2] == ["install-dependencies", str(folder)]
    assert ipc_worker.main(args) == 0
    browser["_poll_workers"]()
    register.assert_called_once_with(folder)
    before = (folder / MANIFEST).read_text()
    ui.package_dialog.return_value = ("update", before.replace("1.0.0", "1.1.0"))
    command("library-dependencies", str(folder))
    args = native.launch_worker.call_args.args[0]
    assert args[0] == "update-dependencies"
    assert ipc_worker.main(args) == 0
    browser["_poll_workers"]()
    assert "1.1.0" in (folder / MANIFEST).read_text()
    ui.error.assert_not_called()
    ui.prompt.return_value = (True, "https://example.org/chips.git")
    command("library-git")
    args = native.launch_worker.call_args.args[0]
    assert args[:2] == ["clone-library", str(folder / "chips")]
    assert json.loads(Path(args[2]).read_text())["url"] == "https://example.org/chips.git"
    browser["on_editor_reset"]()


def test_failed_manifest_edit_keeps_previous_files(tmp_path):
    package(tmp_path / "app")
    app = tmp_path / "app"
    install(app)
    before = (app / MANIFEST).read_text()
    original_lock = (app / LOCK).read_bytes()
    with pytest.raises(ValueError, match="HTTPS"):
        install(app, original=before, manifest_text=before + 'bad = {git="ext::bad"}')
    assert (app / MANIFEST).read_text() == before
    assert (app / LOCK).read_bytes() == original_lock
    with pytest.raises(ValueError, match="changed"):
        install(app, original="stale", manifest_text=before)

