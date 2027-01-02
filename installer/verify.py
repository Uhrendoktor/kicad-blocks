"""Check the extracted IPC installer on disposable copies of both original KIFACEs."""

import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def main(output, stock):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work) / "setup"
        plugin = output / "plugins"
        runpy.run_path(str(plugin / "setup.py"))["extract"](plugin / "blocks.zip", root)
        sys.path.insert(0, str(root))
        import deploy

        deploy.target()
        folder = Path(work) / "editor"
        folder.mkdir()
        for name in ("_eeschema.kiface", "_pcbnew.kiface"):
            shutil.copyfile(stock / name, folder / name)
        first = deploy.transact(folder, "install")
        assert first["kua_action"] == "installed"
        installed = folder / "kicad-unstable-api"
        worker = installed / "kicad-blocks-worker"
        for name in first["extensions"]:
            assert (installed / "extensions" / name).is_file()
        subprocess.run([
            sys.executable, "-I", "-B", "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); from kipy import KiCad; from kipy.schematic import Schematic",
            worker,
        ], check=True)
        assert deploy.transact(folder, "install")["kua_action"] == "current"
        deploy.transact(folder, "remove")
        assert not worker.exists() and not deploy.registration(folder).exists()
        assert all(not (installed / "extensions" / name).exists() for name in first["extensions"])
        assert (folder / "_eeschema.original.kiface").is_file()
        assert (folder / "_pcbnew.original.kiface").is_file()
        print("Verified installer, repair, system Python IPC bindings and uninstall with shared KUA retained.")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
