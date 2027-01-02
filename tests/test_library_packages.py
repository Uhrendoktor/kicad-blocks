"""Git and local package installation, native worker dispatch and offline graph traversal."""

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
sys.path.insert(0, str(ROOT / "native"))

from kicad_blocks import editor_actions
from kicad_blocks.model import parse_pins
from kicad_blocks.package_manager import clone, install, main
from kicad_blocks.packages import (
    CACHE,
    LOCK,
    MANIFEST,
    describe,
    installed_roots,
    link_folder,
    needs_install,
    package_owner,
    read_lock,
    read_package,
)
from kicad_blocks.repository import (
    add_dependency,
    build_project_symbol_catalog,
    create_block,
    list_blocks,
    make_local_copy,
    resolve_dependency_graph,
)

from native.bridge import ipc_worker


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
    assert len(installed_roots(app)) == 4  # Shared dependencies are not cycles.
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


@pytest.mark.parametrize("field", ["git", "ref", "commit"])
def test_browser_rejects_git_lock_conflicting_with_manifest(tmp_path, field):
    root, leaf = tmp_path / "app", tmp_path / "leaf"
    block(leaf, "Original")
    revision = package(leaf)
    package(root, dep(leaf, f', rev = "{revision}"'))
    install(root, allow_local=True)
    lock_path = root / LOCK
    original_lock = lock_path.read_text(encoding="utf-8")
    entry = read_lock(root)["package"][0]
    assert not needs_install(root)

    if field == "git":
        replacement = "https://example.org/another-library.git"
    elif field == "ref":
        replacement = "refs/heads/another-branch"
    else:
        # A previous installation can leave a second valid snapshot cached.
        original_manifest = (root / MANIFEST).read_text(encoding="utf-8")
        block(leaf, "Another")
        replacement = commit(leaf)
        (root / MANIFEST).write_text(original_manifest.replace(revision, replacement), encoding="utf-8")
        install(root, allow_local=True)
        (root / MANIFEST).write_text(original_manifest, encoding="utf-8")
        assert (root / CACHE / replacement / leaf.name).is_dir()
    stale = original_lock.replace(f'{field} = {json.dumps(entry[field])}',
                                  f'{field} = {json.dumps(replacement)}')
    assert stale != original_lock
    lock_path.write_text(stale, encoding="utf-8")

    # The browser must schedule repair and not admit a different source/ref
    # merely because a matching cache directory happens to exist.
    assert needs_install(root)
    assert installed_roots(root, strict=False) == [root]
    with pytest.raises(ValueError, match="Git lock.*manifest"):
        installed_roots(root)
    lock_path.write_text(original_lock, encoding="utf-8")
    assert not needs_install(root)
    assert installed_roots(root)[1] == root / CACHE / revision / leaf.name


@pytest.mark.parametrize("value", [
    'bad = { path = "../vendor", git = "https://example.org/lib" }',
    'bad = { path = "" }',
    'bad = { path = 3 }',
    'bad = { path = "../vendor", tag = "v1" }',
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
    browser = runpy.run_path(str(ROOT / "native/bridge/extension.py"))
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
    block(tmp_path / "local", "Sensor")
    (tmp_path / "local" / MANIFEST).write_text('[package]\nname = "local"\nversion = "2.3.4"\n')
    draft = before.replace("1.0.0", "1.1.0")
    edited = draft.replace("[dependencies]", '[dependencies]\nlocal = { path = "../local", version = "2.3.4" }')
    ui.directory_dialog.side_effect = ["", str(tmp_path / "local")]
    ui.package_dialog.side_effect = [("link", draft), ("link", draft), ("update", edited)]
    command("library-dependencies", str(folder))
    assert [call.args[1] for call in ui.package_dialog.call_args_list] == [before, draft, edited]
    assert (folder / MANIFEST).read_text() == before
    args = native.launch_worker.call_args.args[0]
    assert args[0] == "update-dependencies"
    assert ipc_worker.main(args) == 0
    browser["_poll_workers"]()
    assert (folder / MANIFEST).read_text() == edited
    assert installed_roots(folder) == [folder, tmp_path / "local"]
    assert "Direct requirements — local 2.3.4" in describe(folder)
    ui.error.assert_not_called()
    ui.directory_dialog.side_effect = None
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



def test_local_libraries_follow_each_manifest_without_git(tmp_path, monkeypatch):
    base = tmp_path / "work space"
    root, middle, leaf = (base / n for n in ("drive", "parts/power v1", "parts/filter"))
    part = block(leaf, "Filter")
    stage = add_dependency(block(middle, "Power Stage"), part)
    add_dependency(block(root, "Drive"), stage)
    (root / MANIFEST).write_text('[dependencies]\npower = { path = "../parts/power v1", version = "1" }\n')
    (middle / MANIFEST).write_text('[package]\nname="power"\nversion="1.0.0"\n'
                                   '[dependencies]\nfilter = { path = "../filter" }\n')
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError))
    monkeypatch.chdir(tmp_path)
    assert needs_install(root)
    install(root, offline=True)
    assert not needs_install(root)
    assert not (root / CACHE).exists() and not (middle / LOCK).exists()
    lock = (root / LOCK).read_bytes()
    assert str(base).encode() not in lock
    assert [row["path"] for row in read_lock(root)["package"]] == ["../parts/filter", "../parts/power v1"]
    assert installed_roots(root) == [root, leaf, middle]
    assert "Local folder · ../parts/power v1" in describe(root)
    moved = base.rename(tmp_path / "elsewhere")
    root, middle, leaf = (moved / n for n in ("drive", "parts/power v1", "parts/filter"))
    install(root, locked=True, offline=True)
    stage, drive = list_blocks(middle)[0], list_blocks(root)[0]
    assert [r.name for r in resolve_dependency_graph(drive)] == ["Filter", "Power Stage"]
    assert [r.name for r in resolve_dependency_graph(stage, root)] == ["Filter"]
    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", str(root))
    assert [r.name for r in resolve_dependency_graph(stage)] == ["Filter"]
    added = block(leaf, "Extra")
    assert added.path in {item.path for item in editor_actions._list_library_records([root])}
    assert added.manifest["symbol_name"] in build_project_symbol_catalog(tmp_path / "Project", [root]).read_text()
    parent = add_dependency(block(root, "Device"), stage)
    assert parent.manifest["dependencies"][0]["package"] == "power"
    install(root, locked=True, offline=True)
    assert lock == (root / LOCK).read_bytes()
    (middle / MANIFEST).write_text((middle / MANIFEST).read_text().replace("../filter", "../missing"))
    assert needs_install(root)
    with pytest.raises(FileNotFoundError, match="missing"):
        install(root)
    assert lock == (root / LOCK).read_bytes()


@pytest.mark.parametrize("problem", ["wrong-name", "duplicate-folder", "cycle"])
def test_browser_rejects_invalid_installed_path_graph(tmp_path, problem):
    from kicad_blocks.package_manager import _lock_text
    from kicad_blocks.packages import manifest_id

    root, child = tmp_path / "app", tmp_path / "child"
    root.mkdir()
    child.mkdir()
    (root / MANIFEST).write_text('[dependencies]\nchild = {path="../child"}\n')
    (child / MANIFEST).write_text('[package]\nname="child"\n')
    data = install(root)
    assert installed_roots(root) == [root, child]
    if problem == "wrong-name":
        (child / MANIFEST).write_text('[package]\nname="wrong"\n')
    elif problem == "duplicate-folder":
        (child / MANIFEST).write_text('[dependencies]\n')
        (root / MANIFEST).write_text('[dependencies]\nchild = {path="../child"}\nalias = {path="../child"}\n')
        data["package"].append({**data["package"][0], "name": "alias"})
    else:
        (child / MANIFEST).write_text('[package]\nname="child"\n[dependencies]\nloop = {path="../app"}\n')
        data["package"][0]["dependencies"] = ["loop"]
        data["package"].append({"name": "loop", "version": "", "path": ".",
                                "manifest": manifest_id(root), "dependencies": ["child"]})
    data["manifest"] = manifest_id(root)
    for row in data["package"]:
        if row["name"] in {"child", "alias"}:
            row["manifest"] = manifest_id(child)
    (root / LOCK).write_text(_lock_text(data))

    with pytest.raises(ValueError, match="Expected package|multiple names|cycle"):
        installed_roots(root)
    assert needs_install(root)
    assert installed_roots(root, strict=False) == [root]


def test_path_constraints_and_cycles(tmp_path):
    root, other = tmp_path / "top", tmp_path / "other"
    root.mkdir()
    other.mkdir()
    manifest = root / MANIFEST
    manifest.write_text('[dependencies]\nother = {path="../other"}')
    with pytest.raises(ValueError, match="contains no block library"):
        install(root)
    (other / MANIFEST).write_text('[dependencies]\nloop = {path="../top"}')
    with pytest.raises(ValueError, match="cycle"):
        install(root)
    (other / MANIFEST).write_text('[package]\nname="other"\nversion="2.0.0"')
    manifest.write_text('[dependencies]\nother = {path="../other", version="1"}')
    with pytest.raises(ValueError, match="does not satisfy"):
        install(root)
    manifest.write_text(f'[dependencies]\nother = {{path="{other.as_posix()}", version="2"}}')
    install(root)
    assert installed_roots(root) == [root, other]


def test_mixed_git_local_graph_and_vendored_paths(tmp_path):
    top, local, remote = (tmp_path / n for n in ("top", "local", "remote"))
    block(remote / "vendor/adc", "ADC")
    package(remote, 'adc = {path="vendor/adc"}')
    local.mkdir()
    (local / MANIFEST).write_text("[dependencies]\n" + dep(remote))
    top.mkdir()
    (top / MANIFEST).write_text('[dependencies]\nlocal = {path="../local"}\n' + dep(remote))
    install(top, allow_local=True)
    roots = installed_roots(top)
    assert len(roots) == 4 and roots[2] == local
    assert package_owner(roots[1]) == top
    assert list_blocks(roots[1])[0].name == "ADC"
    install(top, allow_local=True, locked=True, offline=True)
    cloned = clone(remote.as_uri(), tmp_path / "clone", allow_local=True)
    assert installed_roots(cloned) == [cloned, cloned / "vendor/adc"]
    package(remote, 'escape = {path="../local"}')
    with pytest.raises(ValueError, match="escapes"):
        install(top, allow_local=True, update=True)
    with pytest.raises(ValueError, match="escapes"):
        clone(remote.as_uri(), tmp_path / "escaped", allow_local=True)
    assert not (tmp_path / "escaped").exists()



def test_link_folder_preserves_draft_and_uses_declared_name(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    folder = tmp_path / "Power stages"
    folder.mkdir()
    (folder / MANIFEST).write_text('[package]\nname = "dc-dc"')
    before = '[dependencies] # blocks\n# retain this\n[package]\nname = "app"\n'
    result = link_folder(app, before, folder)
    assert result == before.replace("# retain", 'dc-dc = { path = "../Power stages" }\n# retain')
    with pytest.raises(ValueError, match="already"):
        link_folder(app, result, folder)
    with pytest.raises(ValueError, match="different"):
        link_folder(app, before, app)
    assert not (app / MANIFEST).exists()
    (folder / MANIFEST).unlink()
    result = link_folder(app, '[package]\nname="app"', folder)
    assert tomllib.loads(result)["dependencies"] == {"Power-stages": {"path": "../Power stages"}}



def test_versioned_init_and_local_compatibility(tmp_path):
    app, source = tmp_path / "Motor Drive", tmp_path / "Power Modules"
    app.mkdir()
    source.mkdir()
    main(["init", str(app)])
    main(["init", str(source), "--version", "1.3.2"])
    assert read_package(app) == ({"name": "Motor-Drive", "version": "0.1.0"}, {})
    before = (app / MANIFEST).read_text()
    draft = link_folder(app, before, source)
    assert 'Power-Modules = { path = "../Power Modules", version = "1.3.2" }' in draft
    install(app, manifest_text=draft, original=before, offline=True)
    assert read_lock(app)["package"][0]["version"] == "1.3.2"
    child = source / MANIFEST
    child.write_text(child.read_text().replace("1.3.2", "1.5.0"))
    assert needs_install(app)
    with pytest.raises(ValueError, match="would change"):
        install(app, locked=True, offline=True)
    install(app, offline=True)
    assert "Direct requirements — Power-Modules 1.3.2" in describe(app)
    assert "Power-Modules 1.5.0" in describe(app)
    child.write_text(child.read_text().replace("1.5.0", "2.0.0"))
    with pytest.raises(ValueError, match="2.0.0 does not satisfy 1.3.2"):
        install(app, offline=True)
    assert read_lock(app)["package"][0]["version"] == "1.5.0"


def test_stricter_nested_requirement_unlocks_only_affected_git_package(tmp_path):
    app, first, second, git_dep, other = (tmp_path / n for n in ("app", "first", "second", "shared", "other"))
    for folder in (app, first, second):
        folder.mkdir()
    package(git_dep, version="1.0.0")
    original_other = package(other)
    (app / MANIFEST).write_text('[package]\nname="app"\nversion="1.0.0"\n[dependencies]\n'
                                'first={path="../first"}\nsecond={path="../second"}\n' + dep(other))
    for folder in (first, second):
        (folder / MANIFEST).write_text("[dependencies]\n" + dep(git_dep, ', version = "1"'))
    install(app, allow_local=True)
    latest = package(git_dep, version="1.5.0")
    package(other, version="1.1.0")
    (second / MANIFEST).write_text("[dependencies]\n" + dep(git_dep, ', version = ">=1.4, <2"'))
    with pytest.raises(ValueError, match="does not satisfy"):
        install(app, allow_local=True, offline=True)
    with pytest.raises(ValueError, match="does not satisfy"):
        install(app, allow_local=True, locked=True)
    resolved = install(app, allow_local=True)["package"]
    assert {row["name"]: row["commit"] for row in resolved if "git" in row} == {
        "other": original_other, "shared": latest,
    }
    install(app, allow_local=True, locked=True, offline=True)
    previous = (app / LOCK).read_bytes()
    package(git_dep, version="2.0.0")
    (second / MANIFEST).write_text("[dependencies]\n" + dep(git_dep, ', version = "2"'))
    with pytest.raises(ValueError, match="does not satisfy"):
        install(app, allow_local=True)
    assert previous == (app / LOCK).read_bytes()


@pytest.mark.parametrize("version, requirement, accepted", [
    ("1.5.2", "1.2", True), ("2.0.0", "^1.2.3", False),
    ("0.3.9", "0.3", True), ("0.4.0", "0.3", False),
    ("0.0.2", "^0.0.1", False), ("0.0.2", "0.0", True),
    ("1.2.0", "~1.2.1", False), ("1.3.0", "~1.2", False),
    ("1.3.0", "=1.2", False), ("1.2.9", "=1.2", True),
    ("1.2.3+board.3", "=1.2.3+board.7", True), ("1.2.4", "=1.2.3", False),
    ("1.2.3", "1.2.*", True), ("1.3.0", "1.2.*", False), ("1.7.0", "1.x", True),
    ("1.2.9", ">1.2", False), ("1.2.9", "<=1.2", True), ("1.3.0", ">1.2", True),
    ("1.2.9", ">= 1.2, < 1.3", True), ("1.3.0", ">=1.2,<1.3", False),
    ("1.2.3-rc.2", "1.2", False), ("1.2.3-rc.2", "*", False),
    ("1.2.3-rc.10", "^1.2.3-rc.2", True), ("1.2.4-rc.1", "1.2.3-rc.1", False),
    ("1.2.3", "1.2.3-rc.2", True), ("1.2.3-rc.1", "=1.2.3-rc.1", True),
])
def test_version_requirements(version, requirement, accepted):
    from kicad_blocks.versions import check_version

    if accepted:
        check_version("test", version, requirement)
    else:
        with pytest.raises(ValueError, match="does not satisfy"):
            check_version("test", version, requirement)


@pytest.mark.parametrize("version", ['"01.2.3"', '"1.0.0-01"', '"1.2"', '"v1.0.0"', '1.2', 'false'])
def test_invalid_library_version(tmp_path, version):
    with pytest.raises(ValueError, match="package.*version"):
        read_package(tmp_path, f'[package]\nname="app"\nversion={version}')


@pytest.mark.parametrize("requirement", ['"1.0 || 2"', '4', '""', '"1.2,"', '"^01.2"', '" >= 1.2.3-01"'])
def test_invalid_version_requirements_rejected_before_fetch(tmp_path, monkeypatch, requirement):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError))
    (tmp_path / MANIFEST).write_text('[dependencies]\nlib = {git="https://example.org/lib",version=' + requirement + '}')
    with pytest.raises(ValueError, match="Invalid version requirement"):
        install(tmp_path)
    assert not (tmp_path / LOCK).exists()


def test_cargo_shorthand_links_a_sibling_and_checks_its_version(tmp_path):
    root, child = tmp_path / "top", tmp_path / "power"
    for folder in (root, child):
        folder.mkdir()
    (child / MANIFEST).write_text('[package]\nname = "power"\nversion = "1.5.0"\n')
    manifest = root / MANIFEST
    manifest.write_text('[dependencies]\npower = ">=1.2, <2"\n')
    install(root, offline=True)
    assert installed_roots(root) == [root, child]
    assert read_lock(root)["package"][0]["path"] == "../power"
    manifest.write_text('[dependencies.power]\nversion = ">=1.2, <2"\n')
    install(root, offline=True, locked=True)
    manifest.write_text('[dependencies]\npower = "2.*"\n')
    with pytest.raises(ValueError, match="does not satisfy"):
        install(root, offline=True)


def test_dependency_editor_checks_only_local_data_and_suggests_remaining_keys(tmp_path, monkeypatch):
    from kicad_blocks.dependency_editor import ManifestEditor

    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError))
    editor = ManifestEditor(tmp_path)
    text = ('[package]\nname = "drive"\nversion = "1.2.3"\n[dependencies]\n'
            'filter = "1.2"\nusb = {git="https://example.org/usb.git", version="~1.0"}\n')
    name, version, rows, error = editor.inspect(text)
    assert (name, version, error) == ("drive", "1.2.3", "")
    assert rows[0]["kind"] == "Sibling" and "Missing path" in rows[0]["error"]
    assert rows[1]["state"] == "Check on install"
    assert "line 2" in editor.inspect('[dependencies]\nfoo = }')[3]
    assert editor.complete("[dep") == (3, ["dependencies]"])
    assert editor.complete('foo = { path = "../foo", ver') == (3, ['version = ""'])
    assert 'path = ""' not in editor.complete('foo = { path = "../foo", ')[1]
    assert list(tmp_path.iterdir()) == []
    assert editor.complete('foo = { path = "../foo", ') == (0, ['version = ""'])
    assert editor.complete('[dependencies.usb]\ngit = "https://example.org/usb"\ntag = "v1"\n') == (0, ['version = ""'])
    assert editor.complete('[dependencies]\nfilter')[1][0] == 'filter = "1.2"'
    assert editor.problem_line(text, "", "filter") == 5
    assert editor.problem_line(text, "Invalid version requirement for usb: 'bad'.", "") == 6
    assert editor.problem_line(text, "Invalid value (at line 4, column 2)", "") == 4
