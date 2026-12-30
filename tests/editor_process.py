"""Launch and close a disposable real Eeschema process for IPC integration."""
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path


def _find_executable(*names: str) -> str:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    raise RuntimeError(f"None of these executables is available: {', '.join(names)}")


def _windows(xdotool: str) -> list[tuple[str, str, str]]:
    result = subprocess.run(
        [xdotool, "search", "--onlyvisible", "--name", ".*"],
        capture_output=True,
        text=True,
        check=False,
    )
    windows = []
    for candidate in result.stdout.splitlines():
        if not candidate.strip().isdigit():
            continue
        title = subprocess.run(
            [xdotool, "getwindowname", candidate],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        window_class = subprocess.run(
            [xdotool, "getwindowclassname", candidate],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        windows.append((candidate, title, window_class))
    return windows


def _wait_for_editor(
    process: subprocess.Popen,
    schematic: Path,
    xdotool: str,
    log_path: Path,
    timeout_s: float = 45.0,
) -> str:
    deadline = time.monotonic() + timeout_s
    setup_steps = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                f"Eeschema exited before opening {schematic.name} "
                f"(exit {process.returncode}).\n{log_path.read_text(errors='replace')[-8000:]}"
            )
        windows = _windows(xdotool)
        setup = next(
            (
                item
                for item in windows
                if "kicad setup" in (item[1] + " " + item[2]).casefold()
            ),
            None,
        )
        if setup is not None and setup_steps < 12:
            subprocess.run(
                [xdotool, "windowfocus", "--sync", setup[0]],
                check=False,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [xdotool, "key", "--clearmodifiers", "Tab"],
                check=False,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                [xdotool, "key", "--clearmodifiers", "Return"],
                check=False,
                capture_output=True,
                text=True,
            )
            setup_steps += 1
            time.sleep(0.75)
            continue
        editor = next(
            (
                item
                for item in reversed(windows)
                if schematic.stem.casefold() in item[1].casefold()
                and (
                    "schematic editor" in item[1].casefold()
                    or "eeschema" in item[2].casefold()
                )
            ),
            None,
        )
        if editor is not None:
            return editor[0]
        time.sleep(0.25)
    raise TimeoutError(
        f"Eeschema did not open {schematic.name}; process_alive={process.poll() is None}; "
        f"windows={_windows(xdotool)!r}; "
        f"log={log_path.read_text(errors='replace')[-8000:]}"
    )


def _close_editor(process: subprocess.Popen, window_id: str, xdotool: str) -> None:
    subprocess.run(
        [xdotool, "windowclose", window_id],
        check=False,
        capture_output=True,
        text=True,
    )
    try:
        process.wait(timeout=8.0)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5.0)


def _launch(
    eeschema: str,
    schematic: Path,
    env: dict[str, str],
    xdotool: str,
    log_path: Path,
) -> tuple[subprocess.Popen, str]:
    with log_path.open("w", encoding="utf-8") as stream:
        process = subprocess.Popen(
            [eeschema, str(schematic)],
            env=env,
            stdout=stream,
            stderr=subprocess.STDOUT,
            text=True,
        )
    try:
        window_id = _wait_for_editor(process, schematic, xdotool, log_path)
        return process, window_id
    except Exception:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5.0)
        raise
