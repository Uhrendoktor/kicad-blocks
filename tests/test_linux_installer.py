from __future__ import annotations

import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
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
    assert "--uninstall" in result.stdout


def test_linux_installer_pins_the_validated_kicad_and_kua_revisions() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    assert "202612241626+984d9ebb91~194~ubuntu26.04.1" in source
    assert "984d9ebb915cfca766b15527c391174a8afaab23" in source
    assert "0596d2d934fd480e51c6fbdece58335cd1165f01" in source
    assert "Do not run the installer with sudo" in source
    assert 'rm -rf "$PROXY_DIR"' in source
