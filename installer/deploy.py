"""Offline KUA deployment for the one Linux build identified by this PCM package."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil
from kicad_unstable_api import install_plugin_now, read_plugin_manifest
from kicad_unstable_api._plugin_installation import uninstall_plugin
from kicad_unstable_api._plugin_process import (
    HostProcessSet,
    _is_kicad_process_name,
    discover_kicad_host,
    wait_for_hosts,
)
from kicad_unstable_api._plugin_worker import _installation_lock
from kicad_unstable_api.modloader import MANIFEST_NAME

ROOT = Path(__file__).resolve().parent
EXTENSION = "org.uhrendoktor.kicadblocks"
SYSTEM = "/usr/bin/python3"


def show(mode, *args):
    helper = ROOT / "dialog"
    helper.chmod(0o700)
    code = subprocess.run([helper, mode, *args], check=False).returncode
    if code not in (0, 10, 11):
        raise RuntimeError("KiCad Blocks Setup could not display its window.")
    return code


def target():
    """Only permit the packaged editor directory, never a path passed to pkexec."""
    build = json.loads((ROOT / "build.json").read_text())
    folder = Path(build["install_dir"])
    if not folder.is_absolute() or folder.resolve() != folder:
        raise ValueError("Invalid editor installation path.")
    if platform.machine() != "x86_64" or tuple(sys.version_info[:2]) != tuple(build["python"]):
        raise ValueError("This package requires the Ubuntu 26.04 amd64 system Python.")
    for package, version in build["packages"].items():
        result = subprocess.run(
            ["/usr/bin/dpkg-query", "-W", "-f=${Version}", package],
            capture_output=True, text=True, check=False,
        )
        if result.returncode or result.stdout != version:
            raise ValueError(f"Requires {package} {version}.\nFound {result.stdout or 'no installation'}.")
    return folder


def registration(folder):
    return folder / "kicad-unstable-api" / "extensions" / f".kua-plugin-{EXTENSION}.json"


def discover():
    folder, hosts = discover_kicad_host()
    if folder.resolve() != target():
        raise ValueError("Start Setup from the supported KiCad Nightly installation.")
    info = read_plugin_manifest(ROOT / "kua-plugin.toml")
    status = ""
    if registration(folder).exists():
        try:
            status = json.loads(registration(folder).read_text())["plugin_version"]
        except PermissionError:
            status = "Installed"
    choice = show("choose", info.plugin_version, status, str(folder))
    if choice == 0:
        return None
    return json.dumps({"action": "install" if choice == 10 else "remove", "hosts": hosts.to_payload()})


def require_closed(folder):
    # Also refuse editors opened since the initial IPC action.
    for proc in psutil.process_iter(["name"]):
        if not _is_kicad_process_name(proc.info["name"] or ""):
            continue
        try:
            if Path(proc.exe()).resolve().parent == folder:
                raise RuntimeError("Close all KiCad windows and run Setup again.")
        except psutil.NoSuchProcess:
            continue


def verify_originals(folder, expected):
    for editor, digest in expected.items():
        name = f"_{editor}.original.kiface" if (folder / MANIFEST_NAME).exists() else f"_{editor}.kiface"
        path = folder / name
        if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} does not match the supported stock KiCad build.")


def check_runtime(directory):
    if not directory.exists():
        return
    marker = directory / "blocks-runtime.json"
    if not marker.is_file() or marker.is_symlink():
        raise ValueError(f"Unmanaged worker directory {directory}.")
    expected = json.loads(marker.read_text())
    actual = {}
    for item in directory.rglob("*"):
        if item.is_symlink():
            raise ValueError(f"Unsafe runtime link {item}.")
        if item.is_file() and item != marker:
            actual[item.relative_to(directory).as_posix()] = hashlib.sha256(item.read_bytes()).hexdigest()
    if expected != actual:
        raise ValueError("The installed worker files were modified. Check the installation before continuing.")


def transact(folder, action):
    with _installation_lock(folder):
        require_closed(folder)
        runtime = folder / "kicad-unstable-api/kicad-blocks-worker"
        for directory in (runtime.parent, registration(folder).parent, runtime):
            if directory.is_symlink():
                raise ValueError(f"Refusing a linked installation directory {directory}.")
        if action not in {"install", "remove"}:
            raise ValueError("Unknown setup action.")
        check_runtime(runtime)
        if action == "remove":
            if not registration(folder).is_file():
                raise ValueError("KiCad Blocks is not registered with KUA.")
            uninstall_plugin(folder, EXTENSION, uninstall_kua=False)
            if runtime.exists():
                shutil.rmtree(runtime)
            return
        verify_originals(folder, json.loads((ROOT / "build.json").read_text())["originals"])
        manifest = read_plugin_manifest(ROOT / "kua-plugin.toml")
        if manifest.extension_id != EXTENSION or manifest.python_entry != "extension":
            raise ValueError("Unexpected native extension identity.")
        # Stage the IPC bindings on the target filesystem, then let KUA own the
        # shared host, both proxies, extension files and their rollback records.
        with TemporaryDirectory(dir=folder, prefix=".blocks-") as work:
            stage, old = Path(work) / "new", Path(work) / "old"
            shutil.copytree(ROOT / "worker", stage)
            check_runtime(stage)
            runtime.parent.mkdir(exist_ok=True)
            if runtime.exists():
                runtime.rename(old)
            try:
                stage.rename(runtime)
                return install_plugin_now(
                    install_dir=folder, proxy_dir=ROOT / "native/proxy",
                    kua_version=manifest.kua_version, plugin_manifest=manifest.path,
                )
            except Exception:
                if runtime.exists():
                    runtime.rename(stage)
                if old.exists():
                    old.rename(runtime)
                raise


def apply(action):
    transact(target(), action)


# Keep the already verified launcher in memory across the authorization prompt.
# Never ask an elevated interpreter to reopen a user-writable Python script.
VERIFIED_APPLY = """
import hashlib, io, os, sys, tempfile, zipfile
from pathlib import Path
action, payload, expected = sys.argv[1:]
data = Path(payload).read_bytes()
if hashlib.sha256(data).hexdigest() != expected:
    raise ValueError("The setup package changed. Please run KiCad Blocks Setup again.")
os.umask(0o022)
with tempfile.TemporaryDirectory(prefix="blocks-install-") as root:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(root)
    sys.path.insert(0, root)
    from deploy import apply
    apply(action)
"""


def finish(launcher, request, digest):
    operation = json.loads(request)
    wait_for_hosts(HostProcessSet.from_payload(operation["hosts"]))
    folder = target()
    require_closed(folder)
    action = operation["action"]
    if os.access(folder, os.W_OK):
        apply(action)
    else:
        if not Path("/usr/bin/pkexec").is_file():
            raise RuntimeError("The desktop authorization tool pkexec is missing. Install it and retry.")
        result = subprocess.run(
            ["/usr/bin/pkexec", SYSTEM, "-I", "-B", "-c", VERIFIED_APPLY,
             action, str(launcher.with_name("blocks.zip")), digest],
            text=True, capture_output=True, check=False, cwd="/",
        )
        if result.returncode:
            if result.returncode in (126, 127):
                raise RuntimeError("Installation was not authorized.")
            raise RuntimeError(result.stderr.strip().splitlines()[-1] if result.stderr.strip()
                               else "Unable to update KiCad Blocks.")
    show("info", "KiCad Blocks was removed. Shared KUA files were retained." if action == "remove"
         else "KiCad Blocks is ready. Reopen KiCad and choose View → Functional Block Library.")
