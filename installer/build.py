"""Build a PCM add-on from the exact live-tested Ubuntu build, without test modules."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
EDITORS = ("eeschema", "pcbnew")
TARGET = "202612241626+984d9ebb91~194~ubuntu26.04.1"
WX = "3.4.0+dfsg-2~kicad26.04.1"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def validate(schema, path, definition):
    import jsonschema

    spec = json.loads(schema.read_text())
    spec["$ref"] = f"#/definitions/{definition}"
    jsonschema.Draft7Validator(spec).validate(json.loads(path.read_text()))


def files(directory):
    for item in sorted(directory.rglob("*")):
        if item.is_symlink():
            raise ValueError(f"Unexpected symlink in setup payload {item}")
        if item.is_file() and "__pycache__" not in item.parts and item.suffix != ".pyc":
            yield item


def stage(payload, kua, native, proxies, stock, install):
    if not (proxies / "BUILD.txt").read_text().startswith("KiCad package " + TARGET + "\n"):
        raise ValueError("KUA and KiCad build identities do not match.")
    subprocess.run(["sha256sum", "--check", "SHA256SUMS"], cwd=proxies, check=True)
    metadata = {
        "originals": {name: digest(stock / f"_{name}.kiface") for name in EDITORS},
        "install_dir": str(install.resolve()),
        "packages": {"kicad-nightly": TARGET, "libwxgtk3.4-0": WX},
        "python": list(sys.version_info[:2]),
        "source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip(),
    }
    (payload / "build.json").write_text(json.dumps(metadata, indent=2))
    shutil.copyfile(HERE / "deploy.py", payload / "deploy.py")
    shutil.copyfile(REPO / "LICENSE", payload / "LICENSE")
    shutil.copyfile(proxies / "BUILD.txt", payload / "BUILD.txt")
    shutil.copyfile(native / "kua-plugin.toml", payload / "kua-plugin.toml")
    shutil.copytree(kua / "kicad_unstable_api", payload / "kicad_unstable_api",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("proxy", "extensions"):
        (payload / "native" / name).mkdir(parents=True)
    for name in EDITORS:
        binary = proxies / f"_{name}.kiface"
        symbols = subprocess.check_output(["nm", "-D", "--defined-only", binary], text=True)
        if "KUA_TestToolStep" in symbols or "KIFACE_1" not in symbols:
            raise ValueError("Only production KUA proxies may be shipped.")
        shutil.copyfile(binary, payload / "native/proxy" / binary.name)
    for name in ("kicad_blocks_native.so", "kicad_blocks_native.python.zip", "kua_python_host.so"):
        source = native / "native/extensions" / name
        if name.endswith(".so"):
            deps = subprocess.check_output(["ldd", source], text=True)
            if "not found" in deps or f"libpython{sys.version_info.major}.{sys.version_info.minor}" not in deps:
                raise ValueError(f"Unresolved or incompatible native dependency in {name}\n{deps}")
        shutil.copyfile(source, payload / "native/extensions" / name)

    wx = shlex.split(subprocess.check_output(["wx-config", "--cxxflags", "--libs", "core,base"], text=True))
    subprocess.run(["c++", "-std=c++17", "-O2", HERE / "dialog.cpp", "-o", payload / "dialog", *wx], check=True)
    pip = ["uv", "pip", "install", "--no-cache", "--only-binary", ":all:", "--python", "/usr/bin/python3"]
    with tempfile.TemporaryDirectory() as libs:
        subprocess.run([*pip, "--target", libs, "psutil==7.2.2", "portalocker==4.5.0"], check=True)
        shutil.copytree(libs, payload, dirs_exist_ok=True)
    worker = payload / "worker"
    subprocess.run([*pip, "--target", worker, "-r", REPO / "native/requirements.txt"], check=True)
    hashes = {p.relative_to(worker).as_posix(): digest(p) for p in files(worker)}
    (worker / "blocks-runtime.json").write_text(json.dumps(hashes, sort_keys=True))


def package(payload, output):
    version = tomllib.loads((payload / "kua-plugin.toml").read_text())["project"]["version"]
    plugin = output / "plugins"
    plugin.mkdir(parents=True)
    (output / "metadata.json").write_text((HERE / "metadata.json.in").read_text().replace("@VERSION@", version))
    shutil.copyfile(HERE / "plugin.json.in", plugin / "plugin.json")
    # Avoid a missing-requirements warning in KiCad's plugin manager.
    (plugin / "requirements.txt").write_text("# Setup uses only the standard library before extraction.\n")
    archive = plugin / "blocks.zip"
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=5) as bundle:
        for path in files(payload):
            bundle.write(path, path.relative_to(payload))
    (plugin / "setup.py").write_text((HERE / "setup.py").read_text().replace("@SHA256@", digest(archive)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kua", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    kua = args.kua.resolve()
    source = kua / ".cache/kicad-source"
    native = kua / "build/blocks-capture/plugins/kicad_blocks_native"
    stock = Path(os.environ["KUA_STOCK_KIFACE_DIR"])
    install = Path(os.environ["KUA_EESCHEMA_INSTALL_DIR"])
    if install != Path(os.environ["KUA_PCBNEW_INSTALL_DIR"]):
        raise ValueError("Both editors must share a module directory.")
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        stage(root, kua, native, kua / "build/stock-proxies", stock, install)
        package(root, args.output)
    validate(source / "api/schemas/api.v1.schema.json", args.output / "plugins/plugin.json", "Plugin")
    for schema in ("pcm.v1.schema.json", "pcm.v2.schema.json"):
        validate(source / "kicad/pcm/schemas" / schema, args.output / "metadata.json", "Package")
    subprocess.run(["/usr/bin/python3", "-I", "-B", HERE / "verify.py", args.output, stock], check=True)


if __name__ == "__main__":
    main()
