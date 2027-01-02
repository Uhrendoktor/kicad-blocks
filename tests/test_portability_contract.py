"""Dependency metadata checks for portable library configuration and rendering."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_dependencies_include_supported_configuration_and_rendering_libraries():
    requirements = (
        ROOT / "native" / "requirements.txt"
    ).read_text(encoding="utf-8")
    assert "platformdirs>=4.3,<5" in requirements
    assert "resvg_py" not in requirements
    assert "cairosvg" not in requirements


def test_every_desktop_selects_one_pinned_ipc_binding(tmp_path):
    from packaging.requirements import Requirement

    from native.worker_requirements import prepare

    native = ROOT / "native"
    revision = (native / "kicad-python.lock").read_text().strip()
    output = tmp_path / "build with spaces" / "requirements.txt"
    for system, machines in {"win32": ("AMD64", "ARM64"), "darwin": ("x86_64", "arm64"),
                             "linux": ("x86_64", "aarch64")}.items():
        for machine in machines:
            for minor in (12, 13, 14, 15):
                env = {"implementation_name": "cpython", "sys_platform": system,
                       "platform_machine": machine, "python_version": f"3.{minor}"}
                prepare(output, fetch=False, system=system, machine=machine, version=(3, minor))
                bindings = [Requirement(line) for line in output.read_text().splitlines()
                            if line.startswith("kicad-python ")]
                url, = [binding.url for binding in bindings if not binding.marker or binding.marker.evaluate(env)]
                if system == "linux" and machine == "x86_64" and minor < 15:
                    assert f"/kicad-python-{revision[:8]}/" in url
                    assert url.endswith(f"-cp3{minor}-cp3{minor}-linux_x86_64.whl")
                else:
                    assert url == (output.parent / "kicad_python-0.9.0.dev0-py3-none-any.whl").as_uri()


def test_portable_bindings_reject_damage_and_binaries(tmp_path, monkeypatch):
    import hashlib
    from zipfile import ZipFile

    import pytest

    from native import worker_requirements as worker

    source = tmp_path / "binding.whl"
    output = tmp_path / "portable.whl"
    with pytest.raises(ValueError, match="SHA-256"):
        worker.build_bindings(b"damaged", output)
    with ZipFile(source, "w") as archive:
        archive.writestr("kipy/__init__.py", "")
        archive.writestr(f"{worker.INFO}/licenses/LICENSE", "license")
    data = source.read_bytes()
    monkeypatch.setattr(worker, "SOURCE_SHA256", hashlib.sha256(data).hexdigest())
    worker.build_bindings(data, output)
    with ZipFile(output) as archive:
        assert b"py3-none-any" in archive.read(f"{worker.INFO}/WHEEL")
        assert b"kipy/__init__.py,sha256=" in archive.read(f"{worker.INFO}/RECORD")
        assert archive.read(f"{worker.INFO}/licenses/LICENSE") == b"license"
    with ZipFile(source, "a") as archive:
        archive.writestr("kipy/native.so", b"native module")
    data = source.read_bytes()
    monkeypatch.setattr(worker, "SOURCE_SHA256", hashlib.sha256(data).hexdigest())
    with pytest.raises(ValueError, match="Unexpected"):
        worker.build_bindings(data, output)
