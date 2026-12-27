"""Exercise the packaged browser and capture its asynchronous IPC request."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

host, module = sys.argv[1:]
archive = str(Path(module).with_suffix(".python.zip"))
sys.path.insert(0, archive)
from kicad_blocks.model import parse_pins
from kicad_blocks.repository import create_block

with tempfile.TemporaryDirectory() as home:
    library = Path(home) / "Power stages"
    buck = create_block(
        library, "Buck Converter", parse_pins("VIN:input, GND:passive, VOUT:output"),
        description="Step down a 12 V supply to a regulated 3.3 V rail.",
        parameters=[{"name": "OUTPUT_VOLTAGE", "type": "number", "default": "3.3"}],
    )
    create_block(library, "Signal Driver", parse_pins("IN:input, OUT:output"))

    # Capture the actual argv and inherited appearance without contacting a live editor.
    recorder = Path(home) / "worker probe"
    recorder.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "result = Path.home() / 'result.tmp'\n"
        "result.write_text(json.dumps([os.environ['KUA_APPEARANCE'], *sys.argv[1:]]))\n"
        "result.rename(result.with_suffix('.json'))\n"
    )
    recorder.chmod(0o700)
    env = dict(
        os.environ,
        HOME=home,
        XDG_CONFIG_HOME=home,
        KICAD_BLOCKS_LIBRARY=str(library),
        KICAD_BLOCKS_PYTHON=str(recorder),
        KICAD_BLOCKS_TEST_BLOCK_ID=buck.manifest["block_id"],
    )
    subprocess.run([host, module], env=env, check=True)
    result = Path(home) / "result.json"
    deadline = time.monotonic() + 5
    while not result.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    theme, *args = json.loads(result.read_text())
    expected = {"Adwaita": "light", "Adwaita:dark": "dark"}.get(env.get("GTK_THEME"))
    assert theme in ("light", "dark") and (not expected or theme == expected), theme
    assert args == [
        "-E", archive, "place", "/tmp/Power stage.kicad_sch", "/root", "selected-block-symbol", str(buck.path),
        buck.manifest["block_id"], buck.manifest["revision"], "",
    ], args
