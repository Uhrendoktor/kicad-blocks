from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE = ROOT / "plugin" / "kicad-blocks"
NATIVE_SOURCE = ROOT / "native" / "extension.py"
sys.path.insert(0, str(PLUGIN_SOURCE))

from kicad_blocks import repository


def _native_extension(monkeypatch):
    """Load the KUA entry module with a harmless host-module shim."""
    monkeypatch.setitem(sys.modules, "kua", SimpleNamespace())
    name = f"_kicad_blocks_native_test_{id(monkeypatch)}"
    spec = importlib.util.spec_from_file_location(name, NATIVE_SOURCE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _library_fixture(monkeypatch, tmp_path: Path):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(repository, "settings_file", lambda: settings)
    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", "")

    first = tmp_path / "library-one"
    second = tmp_path / "library-two"
    first.mkdir()
    second.mkdir()
    (first / "keep-me.txt").write_text("preserve library data", encoding="utf-8")
    repository.add_library_root(first, make_default=True)
    repository.add_library_root(second)
    return first, second, settings


def test_native_library_rows_distinguish_default_and_environment_override(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, second, _settings = _library_fixture(monkeypatch, tmp_path)

    rows = native._library_manager_rows()
    by_path = {Path(row[0]): row for row in rows}
    assert by_path[first][3] == "Default"
    assert by_path[first][4:] == (False, True)
    assert by_path[second][3] == "Registered"
    assert by_path[second][4:] == (False, True)

    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", str(second))
    rows = native._library_manager_rows()
    by_path = {Path(row[0]): row for row in rows}
    assert by_path[second][3] == "Environment override"
    assert by_path[second][4:] == (True, False)
    assert by_path[first][4:] == (False, False)


def test_native_library_create_registers_without_making_default(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, _second, _settings = _library_fixture(monkeypatch, tmp_path)
    destination = tmp_path / "new-roots"
    destination.mkdir()
    target = destination / "created-library"

    native._create_library_root(str(target))

    assert target.is_dir()
    assert target.resolve() in repository.library_roots()
    assert repository.default_library_root() == first.resolve()


def test_native_library_create_rolls_back_folder_when_registration_fails(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, _second, _settings = _library_fixture(monkeypatch, tmp_path)
    parent = tmp_path / "failed-roots"
    parent.mkdir()
    target = parent / "not-registered"

    def fail_add(_path):
        raise OSError("settings are read-only")

    monkeypatch.setattr(native, "add_library_root", fail_add)
    with pytest.raises(OSError, match="read-only"):
        native._create_library_root(str(target))

    assert not target.exists()
    assert first.resolve() in repository.library_roots()


def test_native_library_change_preserves_data_and_default_semantics(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, second, _settings = _library_fixture(monkeypatch, tmp_path)
    replacement = tmp_path / "replacement-library"
    replacement.mkdir()
    (replacement / "new-data.txt").write_text("new folder", encoding="utf-8")

    native._change_library_root(__import__("json").dumps([str(first), str(replacement)]))

    roots = repository.library_roots()
    assert first.resolve() not in roots
    assert second.resolve() in roots
    assert replacement.resolve() in roots
    assert repository.default_library_root() == replacement.resolve()
    assert (first / "keep-me.txt").read_text(encoding="utf-8") == "preserve library data"
    assert (replacement / "new-data.txt").read_text(encoding="utf-8") == "new folder"


def test_native_library_change_rolls_back_registration_and_default(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, second, _settings = _library_fixture(monkeypatch, tmp_path)
    replacement = tmp_path / "replacement-library"
    replacement.mkdir()
    original_remove = native.remove_library_root

    def fail_old_root(path):
        resolved = Path(path).expanduser().resolve()
        if resolved == first.resolve():
            raise OSError("simulated old-root removal failure")
        return original_remove(resolved)

    monkeypatch.setattr(native, "remove_library_root", fail_old_root)
    with pytest.raises(OSError, match="old-root removal"):
        native._change_library_root(__import__("json").dumps([str(first), str(replacement)]))

    roots = repository.library_roots()
    assert first.resolve() in roots
    assert second.resolve() in roots
    assert replacement.resolve() not in roots
    assert repository.default_library_root() == first.resolve()


def test_native_library_change_rejects_environment_override(monkeypatch, tmp_path):
    native = _native_extension(monkeypatch)
    first, second, _settings = _library_fixture(monkeypatch, tmp_path)
    replacement = tmp_path / "replacement-library"
    replacement.mkdir()
    monkeypatch.setenv("KICAD_BLOCKS_LIBRARY", str(first))

    with pytest.raises(ValueError, match="environment override"):
        native._change_library_root(__import__("json").dumps([str(first), str(replacement)]))

    assert first.resolve() in repository.library_roots()
    assert second.resolve() in repository.library_roots()
    assert replacement.resolve() not in repository.library_roots()
