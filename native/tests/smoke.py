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
    )
    create_block(library, "Signal Driver", parse_pins("IN:input, OUT:output"))

    # Capture the actual argv and inherited appearance without contacting a live editor.
    recorder = Path(home) / "worker probe"
    recorder.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "calls = Path.home() / 'calls.jsonl'\n"
        "with calls.open('a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps(args) + '\\n')\n"
        "state_file = Path.home() / 'field_state.json'\n"
        "if not state_file.exists():\n"
        "    state_file.write_text(json.dumps({'KB_VARIANT': 'variant-default', 'KB_PARAM_FREQUENCY': '250'}))\n"
        "values = json.loads(state_file.read_text())\n"
        "if len(args) > 2 and args[2] in ('read-instance-configuration', 'write-instance-configuration'):\n"
        "    payload = {\n"
        "        'request_id': args[6], 'ok': True, 'document_path': args[3],\n"
        "        'sheet_path': args[4], 'item_uuid': args[5],\n"
        "        'block_name': 'Buck Converter', 'block_id': 'test-block-id',\n"
        "        'revision': 'a' * 64,\n"
        "    }\n"
        "    if args[2] == 'write-instance-configuration':\n"
        "        field_name, proposed = args[10], args[11]\n"
        "        if field_name == 'KB_VARIANT' and proposed == 'variant-default':\n"
        "            payload['ok'] = False\n"
        "            payload['error'] = 'Simulated KiCad update rejection'\n"
        "        else:\n"
        "            values[field_name] = proposed\n"
        "            state_file.write_text(json.dumps(values))\n"
        "    payload['fields'] = [\n"
        "        {'field_name': 'KB_VARIANT', 'label': 'Implementation variant',\n"
        "         'value': values['KB_VARIANT'], 'kind': 'variant',\n"
        "         'choices': ['variant-default', 'variant-high'], 'editable': True},\n"
        "        {'field_name': 'KB_PARAM_FREQUENCY', 'label': 'Parameter · Frequency',\n"
        "         'value': values['KB_PARAM_FREQUENCY'], 'kind': 'parameter',\n"
        "         'parameter': {'name': 'FREQUENCY', 'type': 'integer', 'default': '250'},\n"
        "         'editable': True},\n"
        "    ]\n"
        "    output = Path(args[7])\n"
        "    temporary = output.with_name(output.name + '.tmp')\n"
        "    temporary.write_text(json.dumps(payload), encoding='utf-8')\n"
        "    temporary.replace(output)\n"
        "else:\n"
        "    result = Path.home() / 'result.tmp'\n"
        "    result.write_text(json.dumps([os.environ['KUA_APPEARANCE'], *args]))\n"
        "    result.rename(result.with_suffix('.json'))\n"
    )
    recorder.chmod(0o700)
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, KICAD_BLOCKS_LIBRARY=str(library),
               KICAD_BLOCKS_PYTHON=str(recorder))
    subprocess.run([host, module], env=env, check=True)
    result = Path(home) / "result.json"
    deadline = time.monotonic() + 5
    while not result.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    theme, *args = json.loads(result.read_text())
    expected = {"Adwaita": "light", "Adwaita:dark": "dark"}.get(env.get("GTK_THEME"))
    assert theme in ("light", "dark") and (not expected or theme == expected), theme
    assert args == [
        "-E", archive, "place", "/tmp/Power stage.kicad_sch", "/root", "root-sheet-symbol", str(buck.path),
        buck.manifest["block_id"], buck.manifest["revision"], "",
    ], args
    calls = [json.loads(line) for line in (Path(home) / "calls.jsonl").read_text().splitlines()]
    configuration = next(call for call in calls if call[2] == "read-instance-configuration")
    assert configuration[:6] == [
        "-E", archive, "read-instance-configuration", "/tmp/Power stage.kicad_sch",
        "/root", "selected-block-symbol",
    ], configuration
    assert len(configuration) == 8 and configuration[6] and configuration[7].endswith(".json"), configuration
    root_configuration = next(
        call for call in calls
        if call[2] == "read-instance-configuration" and call[5] == "root-sheet-symbol"
    )
    assert root_configuration[:6] == [
        "-E", archive, "read-instance-configuration", "/tmp/Power stage.kicad_sch",
        "/root", "root-sheet-symbol",
    ], root_configuration
    assert len(root_configuration) == 8 and root_configuration[6] and root_configuration[7].endswith(".json"), root_configuration
    writes = [call for call in calls if call[2] == "write-instance-configuration"]
    assert len(writes) == 2, writes
    assert writes[0][3:6] == [
        "/tmp/Power stage.kicad_sch", "/root", "selected-block-symbol",
    ], writes[0]
    assert writes[0][10:] == ["KB_VARIANT", "variant-high"], writes[0]
    assert writes[1][10:] == ["KB_VARIANT", "variant-default"], writes[1]
    assert all(len(call) == 12 and call[6] and call[7].endswith(".json") for call in writes), writes
