"""Check the Blocks-specific contents of the SDK-generated setup package."""

import io
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

with ZipFile(sys.argv[1]) as pcm, tempfile.TemporaryDirectory() as work:
    metadata = json.loads(pcm.read("metadata.json"))
    assert metadata["identifier"] == "org.uhrendoktor.kicadblocks.setup"
    assert metadata["name"] == "KiCad Blocks Setup"
    system = {"win32": "windows", "darwin": "macos", "linux": "linux"}[sys.platform]
    suffix = {"windows": ".dll", "macos": ".dylib", "linux": ".so"}[system]
    with ZipFile(io.BytesIO(pcm.read("plugins/payload.zip"))) as payload:
        assert json.loads(payload.read("build.json"))["device"]["system"] == system
        assert {name for name in payload.namelist() if name.startswith("native/extensions/")} == {
            f"native/extensions/kicad_blocks_native{suffix}",
            "native/extensions/kicad_blocks_native.python.zip",
            f"native/extensions/kua_python_host{suffix}",
        }
        with ZipFile(io.BytesIO(payload.read("native/extensions/kicad_blocks_native.python.zip"))) as plugin:
            assert json.loads(plugin.read("__kua__/plugin.json"))["format_version"] == 4
        payload.extractall(work, [name for name in payload.namelist() if name.startswith("worker/")])
    # No site-packages, venv or network. These imports must come from the packaged wheels.
    sys.path.insert(0, str(Path(work) / "worker"))
    from kipy import KiCad
    from kipy.schematic import Schematic

    print(f"Verified the offline {KiCad.__name__} and {Schematic.__name__} IPC bindings.")
