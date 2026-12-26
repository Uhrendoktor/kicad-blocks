"""Explicit installer action for the optional KUA native Blocks extension."""

from __future__ import annotations

import logging
import os
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("kicad_blocks.native_install")


def _notify(title: str, message: str, *, error: bool = False) -> None:
    try:
        from tkinter import messagebox

        if error:
            messagebox.showerror(title, message)
        else:
            messagebox.showinfo(title, message)
    except Exception:
        print(f"{title}: {message}")


def main() -> None:
    module_directory = PLUGIN_ROOT / "native" / "extensions"
    module_candidates = [
        path
        for path in module_directory.glob("kicad_blocks_native_extension.*")
        if path.is_file() and path.suffix.casefold() in {".dll", ".dylib", ".so"}
    ]
    if not module_candidates:
        _notify(
            "KiCad Blocks — Native integration",
            "The KUA native module has not been built yet.\n\n"
            "Build it with the native/extension CMake project using the exact "
            "target KiCad and wxWidgets build metadata, then run this action again.",
            error=True,
        )
        return

    manifest = PLUGIN_ROOT / "kua-plugin.toml"
    if not manifest.is_file():
        _notify(
            "KiCad Blocks — Native integration",
            f"The KUA manifest is missing: {manifest}",
            error=True,
        )
        return

    proxy_directory = Path(
        os.environ.get(
            "KICAD_UNSTABLE_API_PROXY_DIR",
            str(PLUGIN_ROOT / "native" / "proxy"),
        )
    ).expanduser()
    missing_proxies = [
        module
        for module in ("_eeschema", "_pcbnew")
        if not any(path.is_file() for path in proxy_directory.glob(f"{module}.*"))
    ]
    if missing_proxies:
        _notify(
            "KiCad Blocks — Native integration",
            "The matching KUA proxy binaries are missing from "
            f"{proxy_directory}.\n\n"
            "Provide both _eeschema and _pcbnew proxy binaries built for this exact "
            "KiCad installation in native/proxy/, or set "
            "KICAD_UNSTABLE_API_PROXY_DIR to their directory.",
            error=True,
        )
        return

    try:
        from kicad_unstable_api import register_plugin
    except ImportError:
        _notify(
            "KiCad Blocks — Native integration",
            "The KUA Python bootstrap package is not available in this KiCad Python environment.\n\n"
            "Install the kicad-unstable-api bootstrap package into the environment used by "
            "the KiCad Blocks IPC add-on, then retry.",
            error=True,
        )
        return

    try:
        result = register_plugin(
            plugin_dir=PLUGIN_ROOT,
            proxy_dir=proxy_directory,
            prompt_for_restart=True,
        )
    except Exception as exc:
        LOG.exception("KUA native extension registration failed.")
        _notify(
            "KiCad Blocks — Native integration",
            f"KUA could not register the native Blocks extension:\n{exc}",
            error=True,
        )
        return

    if result.cancelled:
        _notify(
            "KiCad Blocks — Native integration",
            "Installation was cancelled. No KiCad files were changed.",
        )
    elif result.scheduled:
        _notify(
            "KiCad Blocks — Native integration",
            result.reason or "The KUA installer has been scheduled. Follow the restart instructions.",
        )
    else:
        _notify(
            "KiCad Blocks — Native integration",
            result.reason or "The native Blocks extension is already up to date.",
        )


if __name__ == "__main__":
    main()
