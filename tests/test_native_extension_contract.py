from __future__ import annotations

import json
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin" / "kicad-blocks"


def test_kua_native_manifest_targets_the_blocks_extension_module():
    manifest = tomllib.loads((PLUGIN / "kua-plugin.toml").read_text(encoding="utf-8"))
    settings = manifest["tool"]["kicad-unstable-api"]

    assert settings["manifest-version"] == 1
    assert settings["extension-id"] == "org.uhrendoktor.kicadblocks"
    assert settings["extension-modules"] == ["native/extensions/kicad_blocks_native_extension"]


def test_native_extension_build_requires_exact_kua_and_wx_build_metadata():
    cmake = (ROOT / "native" / "extension" / "CMakeLists.txt").read_text(encoding="utf-8")

    assert "KUA_SOURCE_DIR" in cmake
    assert "KUA_WX_BUILD_CONFIG" in cmake
    assert "KuaExtension.cmake" in cmake
    assert "kua_apply_wx_build_config" in cmake
    assert "find_package(wxWidgets" not in cmake


def test_native_extension_uses_only_kua_handles_for_editor_docking():
    source = (ROOT / "native" / "extension" / "kicad_blocks_native_extension.cpp").read_text(encoding="utf-8")

    assert "KUA_DEFINE_PLUGIN_WITH_INIT" in source
    assert "context->editor_kind != KUA_EDITOR_SCHEMATIC" in source
    assert "wxWindow* parent = native_parent.get()" in source
    assert "ui_window_get_handle(panel)" in source
    assert "ui_aui_get_manager(state->editor_window)" in source
    assert "ui_aui_add_pane" in source
    assert "ui_menu_bind" in source
    assert "catalog.search" in source
    assert "catalog.get" in source
    assert "state->context.editor_id" in source
    assert "state.context.document_id = copy_document_identity(state.editor_window)" in source
    assert "context->editor_window" in source


def test_native_extension_keeps_product_catalog_and_repository_in_python():
    source = (ROOT / "native" / "extension" / "kicad_blocks_native_extension.cpp").read_text(encoding="utf-8")

    assert "BridgeClient" in source
    assert "ParseCatalogSearchItems" in source
    assert "create_block(" not in source
    assert "read_manifest(" not in source
    assert "publish_local_copy(" not in source


def test_native_installer_is_explicit_and_requests_user_confirmed_restart():
    entrypoint = (PLUGIN / "entrypoints" / "install_native_integration.py").read_text(encoding="utf-8")
    plugin_manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    action = next(
        item for item in plugin_manifest["actions"]
        if item["identifier"] == "install-native-integration"
    )

    assert action["entrypoint"] == "entrypoints/install_native_integration.py"
    assert action["scopes"] == ["schematic"]
    assert action["show-button"] is True
    assert "register_plugin" in entrypoint
    assert "prompt_for_restart=True" in entrypoint
    assert "KICAD_UNSTABLE_API_PROXY_DIR" in entrypoint
    assert '"_eeschema", "_pcbnew"' in entrypoint
