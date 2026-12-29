"""Run only on the disposable exact-source KUA runner with a private X display."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def fixture(root: Path, source: Path):
    """Use the matching KiCad source tree's ECC83 schematic and its routed board."""
    from kicad_blocks.model import parse_pins
    from kicad_blocks.repository import create_block

    demo = source / "demos" / "ecc83"
    return create_block(
        root, "ECC83 amplifier", parse_pins("IN:input, OUT:output, POWER:passive, GND:passive"),
        description="Push-pull amplifier from the KiCad ECC83 demo.",
        variant_files=[{"value": "Push-pull", "path": demo / "ecc83-pp.kicad_sch", "layout_id": "original"}],
        layout_files=[{"id": "original", "name": "Original", "path": demo / "ecc83-pp.kicad_pcb"}],
    )


def _capture(process, output):
    """Take a fresh X11 readback for each settled page, outside KiCad's DC cache."""
    from PIL import ImageGrab

    start = time.monotonic()
    requests = [output / f"{kind}.txt" for kind in ("startup-failed", "facade", "schematic", "pcb")]
    while process.poll() is None:
        if time.monotonic() - start > 100:
            raise subprocess.TimeoutExpired(process.args, 100)
        for request in requests.copy():
            if not request.is_file():
                continue
            screen = ImageGrab.grab(xdisplay=os.environ["DISPLAY"])
            for line in request.read_text().splitlines():
                area, *bounds = line.split()
                x, y, w, h = map(int, bounds)
                if area not in ("editor", "dock", "canvas") or min(x, y) < 0 or (
                        x + w > screen.width or y + h > screen.height):
                    raise ValueError(f"Invalid screen bounds: {line}")
                screen.crop((x, y, x + w, y + h)).save(output / f"{request.stem}-{area}.png")
            request.with_suffix(".done").touch()
            requests.remove(request)
        time.sleep(0.05)
    return process.returncode


def _validate_images(output):
    """Reject blank GAL surfaces and stale captures even when the controls differ."""
    from PIL import Image, ImageChops, ImageStat

    previous = []
    for kind in ("facade", "schematic", "pcb"):
        for area in ("canvas", "dock", "editor"):
            if not (output / f"{kind}-{area}.png").is_file():
                raise RuntimeError(f"Missing {kind} {area} capture.")
        with Image.open(output / f"{kind}-canvas.png") as drawing:
            w, h = drawing.size
            center = drawing.crop((w // 6, h // 4, 5 * w // 6, 3 * h // 4)).convert("RGB")
            if max(upper - lower for lower, upper in center.getextrema()) < 35:
                raise RuntimeError(f"Blank {kind} canvas.")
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

    with tempfile.TemporaryDirectory() as work:
        library = Path(work) / "KiCad demos"
        fixture(library, kua / ".cache/kicad-source")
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

            env = dict(os.environ, KICAD_BLOCKS_LIBRARY=str(library), BLOCKS_LIVE_CAPTURE_DIR=str(requests))
            log = output / "eeschema.log"
            with log.open("wb") as stream:
                process = subprocess.Popen(
                    [str(editor), str(kua / "tests/fixtures/modal_properties_flat_smoke.kicad_sch")],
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
            _validate_images(requests)
        finally:
            for dest in staged:
                dest.unlink(missing_ok=True)
            for directory in reversed(installed):
                modloader.uninstall(directory)


if __name__ == "__main__":
    main(*(Path(value).resolve() for value in sys.argv[1:]))
