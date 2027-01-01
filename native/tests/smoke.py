"""Exercise the packaged browser and capture its asynchronous IPC request."""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

host, module = sys.argv[1:]
archive = str(Path(module).with_suffix(".python.zip"))
# Check every module in the actual installed import archive.
with ZipFile(archive) as bundle:
    modules = {name.split("/", 1)[1] for name in bundle.namelist()
               if name.startswith("kicad_blocks/") and name.endswith(".py")}
    expected = Path(__file__).resolve().parents[1] / "domain-files.txt"
    assert modules == set(expected.read_text(encoding="utf-8").splitlines())
    assert not modules.intersection({"plugin.py", "theme.py", "theme_tokens.py", "ui_components.py"})
    assert "editor_actions.py" in modules
    for name in modules:
        assert b"tkinter" not in bundle.read(f"kicad_blocks/{name}").lower(), name

sys.path.insert(0, archive)
from kicad_blocks.dependency_editor import ManifestEditor
from kicad_blocks.instance import snapshot
from kicad_blocks.model import parse_parameters, parse_pins
from kicad_blocks.package_manager import install
from kicad_blocks.repository import create_block

with tempfile.TemporaryDirectory() as home:
    library = Path(home) / "Power stages"
    board = Path(home) / "Compact.kicad_pcb"
    board.write_text('(kicad_pcb (net 0 "") (net 1 "VIN") (net 2 "GND") (net 3 "VOUT"))')
    buck = create_block(
        library, "Buck Converter", parse_pins("VIN:input, GND:passive, VOUT:output"),
        description="Step down a 12 V supply to a regulated 3.3 V rail.",
        parameters=parse_parameters("OUTPUT_VOLTAGE:number=3.3, ENABLE:boolean=true"),
        profiles=[{"id": "standard", "name": "Standard 3.3 V", "parameters": {}}],
        layout_files=[{"id": "compact", "name": "Compact", "path": board}],
    )
    project = Path(home) / "Power stage.kicad_sch"
    project_catalog = project.parent / ".kicad_blocks" / "KBlocks.kicad_sym"
    project_catalog.parent.mkdir()
    project_catalog.write_bytes(buck.symbol_library.read_bytes())
    signals = Path(home) / "signals"
    create_block(signals, "Signal Driver", parse_pins("IN:input, OUT:output"))
    (signals / "kicad-blocks.toml").write_text('[package]\nname = "signals"\nversion = "1.2.0"\n')
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "Signal library"], ["tag", "v1.2.0"]):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=tests@example.invalid",
                        "-c", "commit.gpgSign=false", *args], cwd=signals, check=True)
    support = Path(home) / "support"
    support.mkdir()
    (support / "kicad-blocks.toml").write_text('[package]\nname = "support"\nversion = "0.2.0"\n')
    (library / "kicad-blocks.toml").write_text(
        '[package]\nname = "power-stages"\nversion = "1.5.0"\n\n[dependencies]\n'
        f'signals = {{ git = "{signals.as_uri()}", tag = "v1.2.0", version = "1.2" }}\n'
        'support = { path = "../support", version = "0.2.0" }\n'
    )
    install(library, allow_local=True)

    # Use the packaged TOML parser and lexer, including a non-ASCII comment.
    editor = ManifestEditor(library)
    original = '# Versorgung – µA\n[package]\nname = "power-stages"\nversion = "1.5.0"\n[dependencies]\n'
    values = {"name": "logic", "kind": "Git", "source": "https://example.org/logic.git",
              "selector": "tag", "ref": "v1.0", "version": "1"}
    draft, problem = editor.change(original, "edit", "", values)
    assert not problem and draft.startswith(original) and 'tag = "v1.0"' in draft
    assert {style for _, _, style in editor.styles(draft)} == {0, 1, 2, 3}
    runs = editor.styles(draft)
    assert any(draft.encode()[a:b] == b"version" for a, b, style in runs if style == 1)
    assert "compatible" in editor.help_for("version", draft)
    assert "Package version" in editor.help_for("version", "[package]")
    edited, problem = editor.change(draft, "edit", "logic", dict(values, selector="branch", ref="main"))
    assert not problem and 'branch = "main"' in edited and "tag =" not in edited
    assert editor.change(edited, "edit", "", values)[0] == edited
    assert editor.change(edited, "remove", "logic", {}) == (original, "")
    updated, problem = editor.change(edited, "package", "", {"name": "power-stages", "version": "1.6.0"})
    assert not problem and 'version = "1.6.0"' in updated and updated.startswith("# Versorgung")

    fields = {"KB_PARAM_OUTPUT_VOLTAGE": "3.3", "KB_PARAM_ENABLE": "true",
              "KB_PROFILE": "standard", "KB_LAYOUT": "compact"}
    model = snapshot(buck, "X1", fields.items())
    (Path(home) / "model.json").write_text(json.dumps(model))
    # Capture the actual argv and inherited appearance without contacting a live editor.
    recorder = Path(home) / "worker probe"
    recorder.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        """if sys.argv[3] == 'create-block':
    assert sys.argv[7] == '--result-file'
    path = Path(sys.argv[-1])
    payload = {'ok': True, 'create_review': {
        'name': 'New power stage', 'roots': [os.environ['KICAD_BLOCKS_LIBRARY']],
        'source': {'kind': 'active sheet', 'file': sys.argv[4], 'pins': [
            {'name': 'VIN', 'electrical_type': 'input'}]},
    }}
    path.with_suffix('.tmp').write_text(json.dumps(payload))
    path.with_suffix('.tmp').replace(path)
    sys.exit(0)
if sys.argv[3] in ('apply-pcb-layout', 'validate-libraries'):
    path = Path(sys.argv[-1])
    payload = {'ok': True}
    if sys.argv[3] == 'apply-pcb-layout':
        payload['board_review'] = [{'reference': 'X1', 'layouts': [{'label': 'Compact'}],
                                    'preferred': 0, 'pins': ['VIN', 'GND', 'VOUT']}]
    else:
        payload['message'] = 'Power stages · Buck Converter\\n3 pins · 1 implementation · 1 PCB layout'
    path.with_suffix('.tmp').write_text(json.dumps(payload))
    path.with_suffix('.tmp').replace(path)
    sys.exit(0)
if sys.argv[3] == 'instance':
    assert sys.argv[4:7] == [os.environ['BLOCKS_PROJECT'], '/root', 'x1']
    directory = Path(sys.argv[7])
    request = json.loads((directory / 'request.json').read_text())
    path = Path.home() / 'model.json'
    model = json.loads(path.read_text())
    assert request['action'] == 'apply'  # Selection and refresh must use the SDK only.
    assert request['identity'] == model['identity']
    assert request['values'] == model['values'] | {'KB_PARAM_OUTPUT_VOLTAGE': '1.8', 'KB_PROFILE': ''}
    (Path.home() / 'applied').touch()
    reply = {'reload': True, 'message': 'Applied'}
    temp = directory / 'reply.tmp'
    temp.write_text(json.dumps(reply))
    temp.rename(directory / 'reply.json')
    sys.exit(0)
"""
        "if len(sys.argv) >= 3 and sys.argv[-2] == '--result-file':\n"
        "    status = Path(sys.argv[-1])\n"
        "    try:\n"
        "        status.write_text(json.dumps({'ok': True}))\n"
        "    except FileNotFoundError:\n"
        "        pass  # The editor reset owns cancellation of this pending reply.\n"
        "result = Path.home() / 'result.tmp'\n"
        "result.write_text(json.dumps([os.environ['KUA_APPEARANCE'], *sys.argv[1:]]))\n"
        "result.rename(result.with_suffix('.json'))\n"
    )
    recorder.chmod(0o700)
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, KICAD_BLOCKS_LIBRARY=str(library),
               BLOCKS_PROJECT=str(project), BLOCKS_SYMBOL=buck.manifest["symbol_name"], KICAD_BLOCKS_PYTHON=str(recorder))
    # Launch at each real client size. Resizing the top level and capturing
    # before GTK finishes the configure/paint cycle can crop the previous frame.
    for narrow in (False, True):
        run_env = env.copy()
        if narrow:
            run_env["BLOCKS_NARROW"] = "1"
            if "BLOCKS_SCREENSHOT" in run_env:
                shot = Path(run_env["BLOCKS_SCREENSHOT"])
                run_env["BLOCKS_SCREENSHOT"] = str(shot.with_stem(shot.stem + "-narrow"))
        (Path(home) / "applied").unlink(missing_ok=True)
        (Path(home) / "result.json").unlink(missing_ok=True)
        subprocess.run([host, module], env=run_env, check=True)
        assert (Path(home) / "applied").exists()
        result = Path(home) / "result.json"
        deadline = time.monotonic() + 5
        while not result.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        theme, *args = json.loads(result.read_text())
        expected = {"Adwaita": "light", "Adwaita:dark": "dark"}.get(env.get("GTK_THEME"))
        assert theme in ("light", "dark") and (not expected or theme == expected), theme
        assert args[:-2] == [
            "-E", archive, "place", str(project), "/root", "", str(buck.path),
            buck.manifest["block_id"], buck.manifest["revision"], "",
        ], args
        assert args[-2] == "--result-file", args
        assert Path(args[-1]).name == "result.json", args
