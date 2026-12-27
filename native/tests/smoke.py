"""Seed a disposable library using the actual packaged model."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

host, module = sys.argv[1:]
sys.path.insert(0, str(Path(module).with_suffix(".python.zip")))
from kicad_blocks.model import parse_pins
from kicad_blocks.repository import create_block

with tempfile.TemporaryDirectory() as home:
    os.environ.update(HOME=home, XDG_CONFIG_HOME=home, KICAD_BLOCKS_LIBRARY=home + "/Library")
    for name in ("Buck Converter", "Signal Driver"):
        create_block(Path(home) / "Library", name, parse_pins("VIN:input, GND:passive, VOUT:output"))
    subprocess.run([host, module], check=True)
