"""Run only on the disposable exact-source KUA runner with a private X display."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path


def fixture(root: Path, source: Path):
    """Use the matching KiCad source tree's ECC83 schematic and its routed board."""
    from kicad_blocks.model import parse_parameters, parse_pins
    from kicad_blocks.repository import create_block

    demo = source / "demos" / "ecc83"
    return create_block(
        root, "ECC83 amplifier", parse_pins("IN:input, OUT:output, POWER:passive, GND:passive"),
        parameters=parse_parameters("BIAS:number=2.5"),
        description="Push-pull amplifier from the KiCad ECC83 demo.",
        variant_files=[{"value": "Push-pull", "path": demo / "ecc83-pp.kicad_sch", "layout_id": "original"}],
        layout_files=[{"id": "original", "name": "Original", "path": demo / "ecc83-pp.kicad_pcb"}],
    )


def placed_fixture(directory, record):
    """Build a disposable schematic with one occurrence of the generated facade."""
    import uuid

    from kicad_blocks.operations import find_kicad_cli
    from kicad_blocks.repository import (
        build_project_symbol_catalog,
        register_project_symbol_library,
    )
    from kicad_blocks.sexpr import _all, _direct, _dump, _Quoted, parse_sexpr

    directory.mkdir()
    catalog = build_project_symbol_catalog(directory, [record.path.parent])
    nickname = record.manifest["library_nickname"]
    register_project_symbol_library(directory, nickname, catalog)
    symbol = _direct(parse_sexpr(catalog.read_text(encoding="utf-8")), "symbol")
    symbol[1] = _Quoted(f'{nickname}:{record.manifest["symbol_name"]}')
    # Give the embedded occurrence a native alternate to exercise the picker.
    # The source and project catalog stay unchanged for the publication check.
    for unit in _all(symbol, "symbol"):
        for pin in _all(unit, "pin"):
            if _direct(pin, "name")[1] == "GND":
                pin.append(["alternate", _Quoted("AGND"), "passive", "line"])
    # Copy the real field defaults onto X1.
    fields = []
    for prop in _all(symbol, "property"):
        at = _direct(prop, "at")
        if prop[1] == "Reference":
            fields.append('(property "Reference" "X1" (at 148.59 93.98 0) (effects (font (size 1.27 1.27))))')
        else:
            fields.append(_dump([*prop[:3], ["at", 148.59, 101.6, 0],
                                 *(child for child in prop[3:] if child is not at)]))
    root = uuid.uuid4()
    item = uuid.uuid4()
    pins = " ".join(f'(pin "{pin["number"]}" (uuid "{uuid.uuid4()}"))' for pin in record.manifest["pins"])
    project = directory / "amplifier.kicad_sch"
    project.write_text(
        f'''(kicad_sch (version 20250114) (generator "kicad_blocks")
          (uuid "{root}") (paper "A4")
          (lib_symbols {_dump(symbol)})
          (symbol (lib_id {_dump(symbol[1])}) (at 148.59 101.6 0) (unit 1)
            (in_bom yes) (on_board yes) (uuid "{item}")
            {" ".join(fields)} {pins}
            (instances (project "amplifier" (path "/{root}" (reference "X1") (unit 1)))))
          (sheet_instances (path "/" (page "1"))))\n''', encoding="utf-8",
    )
    project.with_suffix(".kicad_pro").write_text("{}\n", encoding="utf-8")
    # Keep the live screenshot on the same file format as the pinned KiCad
    # nightly; otherwise Eeschema shows an "older version" upgrade banner.
    cli = find_kicad_cli()
    subprocess.run([cli, "sch", "upgrade", str(project)], timeout=45, check=True)
    upgraded = project.read_text(encoding="utf-8")
    if "(version 20250114)" in upgraded:
        raise RuntimeError("KiCad CLI did not upgrade the live capture schematic format.")
    svg = directory / "validation"
    svg.mkdir()
    subprocess.run([cli, "sch", "export", "svg", "--output", str(svg), str(project)],
                   timeout=45, check=True)
    if not any(svg.glob("*.svg")):
        raise RuntimeError("The live selection fixture failed KiCad validation.")
    return project, str(item), catalog


def _exercise_mouse(output, kind, box):
    """Send real pointer events only inside this job's disposable Xvfb."""
    from PIL import ImageGrab

    def mouse(*args):
        subprocess.run(["xdotool", *map(str, args)], check=True, timeout=3)

    def capture(step):
        time.sleep(0.45)
        screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
        screen.crop(box).save(output / f"{kind}-{step}.png")

    x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    mouse("mousemove", x, y, "sleep", 0.15, "click", 4)
    capture("zoom")
    try:
        mouse("mousedown", 2, "sleep", 0.12, "mousemove", x + 24, y + 10,
              "sleep", 0.1, "mousemove", x + 48, y + 20, "sleep", 0.12)
    finally:
        mouse("mouseup", 2)
    capture("pan")
    mouse("click", "--repeat", 2, "--delay", 90, 1)
    capture("fit")


def _ink_bounds(image):
    from PIL import ImageChops

    red, _, blue = image.convert("RGB").split()
    return ImageChops.difference(red, blue).point(lambda v: 255 if v > 65 else 0).getbbox()


def _capture(process, output):
    """Take a fresh X11 readback for each settled page, outside KiCad's DC cache."""
    from PIL import ImageGrab

    start = time.monotonic()
    requests = [output / f"{kind}.txt" for kind in ("startup-failed", "context", "facade", "schematic", "pcb", "pin-functions", "pin-map", "symbol", "symbol-editor")]
    while process.poll() is None:
        if time.monotonic() - start > 100:
            raise subprocess.TimeoutExpired(process.args, 100)
        for request in requests.copy():
            if not request.is_file():
                continue
            screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
            canvas = None
            dialog_box = None
            for line in request.read_text().splitlines():
                area, *bounds = line.split()
                x, y, w, h = map(int, bounds)
                if area not in ("editor", "dock", "canvas", "properties", "pins", "add-map", "window") or min(x, y) < 0 or (
                        x + w > screen.width or y + h > screen.height):
                    raise ValueError(f"Invalid screen bounds: {line}")
                box = x, y, x + w, y + h
                if area == "add-map":
                    subprocess.run(["xdotool", "mousemove", str(x + w // 2), str(y + h // 2), "click", "1"],
                                   check=True, timeout=3)
                    time.sleep(0.35)
                    screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                    continue
                if request.stem == "context":
                    # X1 is already selected in the editor. Click on the
                    # canvas, then dismiss outside the menu on the empty desktop.
                    subprocess.run(["xdotool", "mousemove", str(x + w * 3 // 5), str(y + h // 2),
                                    "sleep", "0.15", "click", "3"], check=True, timeout=3)
                    time.sleep(0.65)
                    screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                    subprocess.run(["xdotool", "mousemove", str(screen.width - 5), str(screen.height - 5),
                                    "click", "1"], check=True, timeout=3)
                    time.sleep(0.35)
                screen.crop(box).save(output / f"{request.stem}-{area}.png")
                if area == "pins":
                    # The test symbol has two pins on each side. Select the
                    # lower right pin on the GAL canvas, leaving the grid intact.
                    bounds = _ink_bounds(screen.crop(box))
                    if bounds and dialog_box:
                        xx = x + bounds[2] - 8
                        column = screen.crop(box).convert("RGB")
                        rows = [i for i in range(column.height)
                                if abs(column.getpixel((xx - x, i))[0] - column.getpixel((xx - x, i))[2]) > 65]
                        yy = y + (rows[-1] if rows else (bounds[1] + bounds[3]) // 2)
                        subprocess.run(["xdotool", "mousemove", str(xx), str(yy), "click", "1"],
                                       check=True, timeout=3)
                        time.sleep(0.25)
                        active = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                        active.crop(dialog_box).save(output / f"{request.stem}-selected.png")
                        # A single click only selects. Follow it with a separate
                        # double-click to open KiCad's real assignment editor.
                        time.sleep(0.45)
                        subprocess.run(["xdotool", "click", "--repeat", "2", "--delay", "90", "1"],
                                       check=True, timeout=3)
                        time.sleep(0.35)
                        active = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
                        active.crop(dialog_box).save(output / f"{request.stem}-editing.png")
                if area == "properties":
                    dialog_box = box
                if area == "canvas":
                    canvas = box
            if canvas:
                _exercise_mouse(output, request.stem, canvas)
            request.with_suffix(".done").touch()
            requests.remove(request)
        time.sleep(0.05)
    return process.returncode


def _validate_images(output):
    """Reject blank GAL surfaces and stale captures even when the controls differ."""
    from PIL import Image, ImageChops, ImageStat

    for kind in ("pin-functions", "pin-map"):
        with Image.open(output / f"{kind}-pins.png") as drawing:
            box = _ink_bounds(drawing)
            if not box or min(box[2] - box[0], box[3] - box[1]) < drawing.height / 2:
                raise RuntimeError(f"Undersized {kind} symbol {box} on a {drawing.size} canvas.")
        with Image.open(output / f"{kind}-properties.png") as before, Image.open(output / f"{kind}-selected.png") as after:
            diff = ImageChops.difference(before.convert("RGB"), after.convert("RGB"))
            # A shifted cursor or a changed status text alone is insufficient.
            grid = diff.crop((0, before.height // 2, before.width, before.height - 70))
            region = grid.getbbox()
            if not region or region[2] - region[0] < 100:
                raise RuntimeError(f"Selecting the {kind} pin did not highlight its row.")

    previous = []
    for kind in ("facade", "schematic", "pcb"):
        for area in ("canvas", "dock", "editor", "properties"):
            if not (output / f"{kind}-{area}.png").is_file():
                raise RuntimeError(f"Missing {kind} {area} capture.")
        with Image.open(output / f"{kind}-canvas.png") as drawing:
            w, h = drawing.size
            center = drawing.crop((w // 6, h // 4, 5 * w // 6, 3 * h // 4)).convert("RGB")
            if max(upper - lower for lower, upper in center.getextrema()) < 35:
                raise RuntimeError(f"Blank {kind} canvas.")
            # The ECC83 fixture's drawing has red and blue features on
            # muted backgrounds. Exclude the grid when checking the fit.
            box = _ink_bounds(drawing)
            if not box or box[2] - box[0] < w / 3 or box[3] - box[1] < h / 3:
                raise RuntimeError(f"Undersized {kind} drawing {box} on a {w} by {h} canvas.")
            stages = []
            for step in ("zoom", "pan", "fit"):
                with Image.open(output / f"{kind}-{step}.png") as image:
                    stages.append(_ink_bounds(image))
            zoom, pan, fit = stages
            print(f"{kind} drawing bounds at load, wheel, middle drag and double-click", box, *stages)
            if not zoom or zoom[2] - zoom[0] <= box[2] - box[0] + 5:
                raise RuntimeError(f"No wheel zoom on the {kind} canvas.")
            if not pan or pan[0] - zoom[0] < 15:
                raise RuntimeError(f"No middle-button pan on the {kind} canvas.")
            if not fit or any(abs(a - b) > 3 for a, b in zip(box, fit)):
                raise RuntimeError(f"Double-click did not restore the {kind} framing.")
            thumbnail = center.resize((128, 128))
            for other in previous:
                difference = ImageStat.Stat(ImageChops.difference(other, thumbnail))
                if max(difference.mean) < 2:
                    raise RuntimeError(f"Repeated {kind} drawing.")
            previous.append(thumbnail)


def main(kua: Path, build: Path, output: Path):
    if os.environ.get("GITHUB_ACTIONS") != "true" or not os.environ.get("DISPLAY"):
        raise RuntimeError("The live capture driver requires a disposable CI install and Xvfb.")
    package = build / "plugins/kicad_blocks_native/native/extensions"
    sys.path[:0] = [str(kua), str(package / "kicad_blocks_native.python.zip")]
    from kicad_unstable_api import modloader

    output.mkdir(parents=True, exist_ok=True)
    modules = {}
    for key in ("EESCHEMA", "PCBNEW"):
        directory = Path(os.environ[f"KUA_{key}_INSTALL_DIR"]).resolve()
        modules.setdefault(directory, []).append("_" + key.lower())
        if (directory / modloader.MANIFEST_NAME).exists():
            raise RuntimeError("Refusing to overwrite an existing KUA installation.")
    editor = Path(os.environ["KUA_EESCHEMA_BIN"]).resolve()
    plugin_dir = Path(os.environ["KUA_EESCHEMA_INSTALL_DIR"]) / "kicad-unstable-api/extensions"
    if plugin_dir.exists() and any(plugin_dir.iterdir()):
        raise RuntimeError("Refusing to mix live captures with existing extensions.")

    with tempfile.TemporaryDirectory() as work, ExitStack() as cleanup:
        library = Path(work) / "KiCad demos"
        block = fixture(library, kua / ".cache/kicad-source")
        from kicad_blocks.model import parse_pins
        from kicad_blocks.repository import create_block
        second = Path(work) / "Utilities"
        create_block(second, "Supply filter", parse_pins("IN:input, OUT:output, GND:passive"))
        from kicad_blocks.repository import add_library_root, settings_file
        settings = settings_file()
        if settings.exists():
            cleanup.callback(settings.write_bytes, settings.read_bytes())
        else:
            cleanup.callback(settings.unlink, missing_ok=True)
        add_library_root(second)
        project, item, catalog = placed_fixture(Path(work) / "project", block)
        # Use a fresh handoff folder even when rerunning with an existing gallery.
        requests = Path(work) / "capture"
        requests.mkdir()
        staged, installed = [], []
        try:
            plugin_dir.mkdir(parents=True, exist_ok=True)
            for original in (build / "blocks_live_capture.so", package / "kicad_blocks_native.so",
                             package / "kicad_blocks_native.python.zip", package / "kua_python_host.so"):
                dest = plugin_dir / original.name
                shutil.copy2(original, dest)
                staged.append(dest)
            for directory, names in modules.items():
                modloader.install(directory, kua / "build/real-kicad", modules=names, suffix=".kiface")
                installed.append(directory)

            env = dict(os.environ, KICAD_BLOCKS_LIBRARY=str(library), BLOCKS_LIVE_CAPTURE_DIR=str(requests),
                       BLOCKS_LIVE_ITEM=item, BLOCKS_LIVE_LIBRARY=block.manifest["library_nickname"],
                       BLOCKS_LIVE_NAME=block.manifest["symbol_name"], BLOCKS_LIVE_CATALOG=str(catalog),
                       BLOCKS_LIVE_KIFACE=str(plugin_dir.parent.parent / "_eeschema.kiface"))
            log = output / "eeschema.log"
            with log.open("wb") as stream:
                process = subprocess.Popen(
                    [str(editor), str(project)],
                    env=env, cwd=editor.parent, start_new_session=True, stdout=stream, stderr=subprocess.STDOUT,
                )
                try:
                    code = _capture(process, requests)
                except Exception:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                    raise
                finally:
                    for png in requests.glob("*.png"):
                        shutil.copy2(png, output)
            messages = log.read_text(encoding="utf-8", errors="replace")
            print(messages[-3000:])
            if code or "[blocks-live] PASS" not in messages:
                raise RuntimeError(f"Native Blocks preview test failed (Eeschema exit {code}).")
            if f"Activated project facade {block.manifest['symbol_name']} from {catalog}" not in messages:
                raise RuntimeError("The production Edit facade command did not activate this project symbol.")
            # Publish the Symbol Editor file after KiCad has closed. Use the
            # same revision/asset update as the worker, without a live refresh.
            from kicad_blocks.editor_actions import (
                _facade_pin_geometry_rows,
                publish_shared_files,
            )
            from kicad_blocks.repository import read_manifest
            name = block.manifest["symbol_name"]
            asset = block.path / block.manifest["symbol_file"]
            previous, _ = _facade_pin_geometry_rows(asset, name)
            saved, _ = _facade_pin_geometry_rows(catalog, name)
            pin_x = {str(pin["number"]): float(pin["x"]) for pin in previous}
            after_x = {str(pin["number"]): float(pin["x"]) for pin in saved}
            print("Saved pin 1 X (mm)", pin_x["1"], "->", after_x["1"])
            if abs(after_x["1"] - pin_x["1"] + 1.27) > 1e-6:
                raise RuntimeError("The Symbol Editor did not save the changed pin geometry.")
            from kicad_blocks.sexpr import _all, _dump, parse_sexpr

            def artwork(file):
                tree = parse_sexpr(file.read_text(encoding="utf-8"))
                symbol = next(s for s in _all(tree, "symbol") if s[1] == name)
                return {kind: [_dump(item) for unit in _all(symbol, "symbol") for item in _all(unit, kind)]
                        for kind in ("arc", "polyline")}

            drawing = artwork(catalog)
            if not all(drawing.values()) or drawing == artwork(asset):
                raise RuntimeError("The Symbol Editor did not save new native line and arc geometry.")
            if not (requests / "symbol-editor-window.png").is_file():
                raise RuntimeError("No native Symbol Editor screenshot.")
            revision = block.manifest["revision"]
            publish_shared_files([library], block, project.parent)
            published, _ = _facade_pin_geometry_rows(asset, name)
            if artwork(asset) != drawing or artwork(block.symbol_library) != drawing:
                raise RuntimeError("Publication lost the Symbol Editor's line or arc.")
            if published != saved or read_manifest(block.path)["revision"] == revision:
                raise RuntimeError("Publishing did not advance the revision with the edited geometry.")
            print("Verified Symbol Editor save and publication of pin 1 in the disposable library.")
            _validate_images(requests)
        finally:
            for dest in staged:
                dest.unlink(missing_ok=True)
            for directory in reversed(installed):
                modloader.uninstall(directory)


if __name__ == "__main__":
    main(*(Path(value).resolve() for value in sys.argv[1:]))
