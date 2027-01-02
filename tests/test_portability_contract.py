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


def test_every_desktop_selects_one_pinned_ipc_binding():
    from packaging.requirements import Requirement

    native = ROOT / "native"
    revision = (native / "kicad-python.lock").read_text().strip()
    bindings = [Requirement(line) for line in (native / "requirements.txt").read_text().splitlines()
                if line.startswith("kicad-python ")]
    for system, machines in {"win32": ("AMD64", "ARM64"), "darwin": ("x86_64", "arm64"),
                             "linux": ("x86_64", "aarch64")}.items():
        for machine in machines:
            for minor in (12, 13, 14, 15):
                env = {"implementation_name": "cpython", "sys_platform": system,
                       "platform_machine": machine, "python_version": f"3.{minor}"}
                url, = [binding.url for binding in bindings if binding.marker.evaluate(env)]
                if system == "linux" and machine == "x86_64" and minor < 15:
                    assert f"/kicad-python-{revision[:8]}/" in url
                    assert url.endswith(f"-cp3{minor}-cp3{minor}-linux_x86_64.whl")
                else:
                    assert url == f"git+https://gitlab.com/kicad/code/kicad-python.git@{revision}"
