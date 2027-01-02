"""Package shape and integrity tests independent of the Linux build host."""
import hashlib
import json
import runpy
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "installer"
BUILD = runpy.run_path(str(TOOLS / "build.py"))


def test_pcm_package_is_only_a_setup_action(tmp_path):
    payload = tmp_path / "input"
    payload.mkdir()
    (payload / "kua-plugin.toml").write_bytes((ROOT / "native/kua-plugin.toml").read_bytes())
    output = tmp_path / "pcm"
    BUILD["package"](payload, output)
    entry = output / "plugins"
    pcm = json.loads((output / "metadata.json").read_text())
    manifest = json.loads((entry / "plugin.json").read_text())
    assert manifest["identifier"] == pcm["identifier"]
    assert pcm["versions"][0]["runtime"] == "ipc"
    assert pcm["versions"][0]["platforms"] == ["linux"]
    assert manifest["runtime"]["type"] == "python"
    action, = manifest["actions"]
    assert set(action["scopes"]) == {"schematic", "pcb"}
    assert not action["show-button"]
    launcher = runpy.run_path(str(entry / action["entrypoint"]))
    archive = entry / "blocks.zip"
    with ZipFile(archive) as z:
        assert z.namelist() == ["kua-plugin.toml"]
    launcher["extract"](archive, tmp_path / "unpacked")
    assert (tmp_path / "unpacked/kua-plugin.toml").is_file()
    archive.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="damaged"):
        launcher["extract"](archive, tmp_path / "unsafe")
    assert not (tmp_path / "unsafe").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux installer")
def test_install_repair_uninstall_and_conflicts(tmp_path, monkeypatch):
    pytest.importorskip("kicad_unstable_api")
    import importlib.util
    import shutil

    spec = importlib.util.spec_from_file_location("blocks_deploy", TOOLS / "deploy.py")
    deploy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(deploy)
    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    # Exercise the isolated interpreter used after desktop authorization.
    # This fixture writes only to the temporary directory and never invokes pkexec.
    archive = tmp_path / "blocks.zip"
    proof = tmp_path / "applied"
    with ZipFile(archive, "w") as payload:
        payload.writestr("deploy.py", f"def apply(action): open({str(proof)!r}, 'w').write(action)")
    args = [sys.executable, "-I", "-B", "-c", deploy.VERIFIED_APPLY, "install",
            str(archive), hashlib.sha256(archive.read_bytes()).hexdigest()]
    subprocess.run(args, check=True)
    assert proof.read_text() == "install"
    proof.unlink()
    with ZipFile(archive, "a") as payload:
        payload.writestr("extra", "modified after confirmation")
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    assert result.returncode and "package changed" in result.stderr and not proof.exists()
    folder = tmp_path / "editor"
    worker = tmp_path / "worker"
    proxies = tmp_path / "native/proxy"
    modules = tmp_path / "native/extensions"
    for path in [folder, worker, proxies, modules]:
        path.mkdir(parents=True)
    shutil.copyfile(ROOT / "native/kua-plugin.toml", tmp_path / "kua-plugin.toml")
    originals = {}
    for name in BUILD["EDITORS"]:
        file = folder / f"_{name}.kiface"
        file.write_text("original " + name)
        originals[name] = BUILD["digest"](file)
        (proxies / file.name).write_text("proxy " + name)
    (tmp_path / "build.json").write_text(json.dumps({"originals": originals}))
    for name in ("kicad_blocks_native.so", "kicad_blocks_native.python.zip", "kua_python_host.so"):
        (modules / name).write_text("module " + name)
    (worker / "binding").write_text("dependency")
    (worker / "blocks-runtime.json").write_text(json.dumps({"binding": BUILD["digest"](worker / "binding")}))
    editor = folder / "_eeschema.kiface"
    editor.write_text("another KiCad build")
    with pytest.raises(ValueError, match="stock KiCad"):
        deploy.transact(folder, "install")
    editor.write_text("original eeschema")
    assert deploy.transact(folder, "install")["kua_action"] == "installed"
    files = folder / "kicad-unstable-api"
    runtime = files / "kicad-blocks-worker"
    (modules / "kicad_blocks_native.so").write_text("updated")
    assert deploy.transact(folder, "install")["kua_action"] == "current"
    assert (files / "extensions/kicad_blocks_native.so").read_text() == "updated"
    assert (runtime / "binding").read_text() == "dependency"
    with monkeypatch.context() as patch:
        def fail(**_kwargs):
            raise OSError("transaction interrupted")
        patch.setattr(deploy, "install_plugin_now", fail)
        with pytest.raises(OSError):
            deploy.transact(folder, "install")
        assert (runtime / "binding").read_text() == "dependency"
    extra = runtime / "unrelated"
    extra.write_text("user data")
    with pytest.raises(ValueError, match="modified"):
        deploy.transact(folder, "remove")
    extra.unlink()
    deploy.transact(folder, "remove")
    assert not runtime.exists()
    assert not (files / "extensions/kicad_blocks_native.so").exists()
    assert editor.read_text() == "proxy eeschema"
    assert (folder / "_eeschema.original.kiface").read_text() == "original eeschema"
