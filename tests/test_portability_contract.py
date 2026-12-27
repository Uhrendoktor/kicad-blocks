"""Dependency metadata checks for portable library configuration and rendering."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_dependencies_include_supported_configuration_and_rendering_libraries():
    requirements = (
        ROOT / "plugin" / "kicad-blocks" / "requirements.txt"
    ).read_text(encoding="utf-8")
    assert "platformdirs>=4.3,<5" in requirements
    assert "resvg_py>=0.5,<0.6" in requirements
    assert "cairosvg" not in requirements
