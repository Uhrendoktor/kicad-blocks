import os
import pathlib
import subprocess


ROOT = pathlib.Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "install_linux.sh"


def test_linux_installer_has_valid_bash_syntax() -> None:
    subprocess.run(["bash", "-n", str(INSTALLER)], check=True)


def test_linux_installer_help_is_safe_on_any_platform() -> None:
    result = subprocess.run(
        ["bash", str(INSTALLER), "--help"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Ubuntu 26.04" in result.stdout
    assert "KiCad must already be installed" in result.stdout
    assert "--check" in result.stdout
    assert "--uninstall" in result.stdout


def test_linux_installer_pins_the_validated_kicad_and_kua_revisions() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    assert source.count("#!/usr/bin/env bash") == 1
    assert source.count("check_prerequisites() {") == 1
    assert source.count("package_installed() {") == 1
    assert source.count("installed_kiface() {") == 1
    assert "202612241626+984d9ebb91~194~ubuntu26.04.1" in source
    assert "984d9ebb915cfca766b15527c391174a8afaab23" in source
    assert "0596d2d934fd480e51c6fbdece58335cd1165f01" in source
    assert "Run this installer as your normal desktop user, not as root." in source
    assert 'rm -rf "$PROXY_DIR"' in source


def test_installer_reports_dependencies_without_installing_them() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    assert "The following prerequisites are missing or incompatible:" in source
    assert "install or provide these dependencies manually" in source.lower()
    assert "apt-get install" not in source
    assert "apt-get update" not in source
    assert "add-apt-repository" not in source
    assert "pip install" not in source
    assert "python3 -m venv" not in source
    assert "KiCad will not be installed by this script" in source
