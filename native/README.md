# Native extension

Build from the repository root with the [KUA build and installation instructions](../docs/development/native-build.md#build-the-kua-extension). [CMakeLists.txt](CMakeLists.txt) pins the SDK. [kua-plugin.toml](kua-plugin.toml) registers a single module, `kicad_blocks_native`.

## Follow a command

1. [Editor bindings](ui/editor.cpp) attach the wxWidgets controls to KiCad, send commands and release the controls when the editor closes.
2. [The Python entry point](bridge/extension.py) receives the command in the editor’s interpreter. It keeps the browser selection separate from the symbol being edited.
3. [Block services](kicad_blocks/editor_actions.py) read and validate the library and prepare changes. [The IPC worker](bridge/ipc_worker.py) handles document operations in a separate process so KiCad can answer IPC calls on its GUI thread.
4. The worker returns data to the editor. C++ displays the result and handles any follow-up choices.

## Find the code

| Area | Start here |
| --- | --- |
| Library window | [Browser](ui/library/browser.hpp), [details](ui/library/catalog_details.hpp), [GAL previews](ui/library/preview.hpp) |
| Library management | [Folders](ui/library/library_manager.hpp), [dependencies and TOML](ui/library/dependency_dialog.hpp), [PCB layouts](ui/library/layout_manager.hpp) |
| KiCad integration | [Menus](ui/editor/editor_menus.hpp), [Properties panel](ui/editor/instance_panel.hpp), [Symbol Properties](ui/editor/symbol_page.hpp) |
| Shared controls | [Action menus](ui/common/action_menu.hpp), [choices](ui/common/choices.hpp), [forms and dialogs](ui/common/dialogs.hpp) |
| Block files | [Model](kicad_blocks/model.py), [repository](kicad_blocks/repository.py), [extraction](kicad_blocks/extraction.py), [composition](kicad_blocks/composition.py) |
| Library packages | [Resolver](kicad_blocks/packages.py), [version matching](kicad_blocks/versions.py), [editor model](kicad_blocks/dependency_editor.py) |
| Placed blocks | [Instance checks](kicad_blocks/instance.py), [properties](kicad_blocks/properties.py), [board import](kicad_blocks/pcb_layout.py), [placement](kicad_blocks/pcb_placement.py) |

## Packaging and testing

- Add each service module to [domain-files.txt](domain-files.txt). CMake and the source ZIP use the same list. The compiled package still imports `extension` and `kicad_blocks`.
- [pyproject.toml](pyproject.toml) and [uv.lock](uv.lock) pin the embedded Python environment. [requirements.txt](requirements.txt) and [kicad-python.lock](kicad-python.lock) specify the worker dependencies.
- On each native build host, `cmake --build build/native --target kicad_blocks_native_ipc_installer` creates `build/native/pcm/kicad_blocks_native.zip`. KUA generates the setup action and PCM metadata from [kua-plugin.toml](kua-plugin.toml), bundles the production proxies and worker wheels, and verifies installation and removal on disposable copies. The target needs the matching KiCad sources and stock modules, production proxy checksums and build record, and the SDK packaging dependencies.
- KUA can combine Windows, macOS and Linux packages for x64 and ARM64. Set `KUA_IPC_EXTRA_PACKAGES` to a semicolon-separated list of the other native ZIPs when configuring the final build. Each variant needs production proxies and matching editor binaries. The pinned Ubuntu 26.04 x64 nightly is the live-tested build. The installer refuses changes to signed macOS bundles.
- The worker uses the published Linux x64 wheels for CPython 3.12–3.14. Other builds use [worker_requirements.py](worker_requirements.py) to verify and package the generated Python sources from the pinned wheel. The packaging host resolves native dependencies for its own interpreter. The installed worker runs offline.
- `BLOCKS_TEST_HOST=ON` builds the [standalone browser test](tests/smoke.cpp) with a disposable editor. Follow the [capture instructions](../docs/visual-evidence.md#regenerate-the-visual-evidence-locally) to run it.
- `BLOCKS_LIVE_CAPTURE=ON` also builds a separate [KiCad capture driver](tests/live_capture.cpp). The KUA workflow runs [live_capture.sh](tests/live_capture.sh) with its test proxies. Production installations omit this driver.

See [contributing](../docs/contributing.md) for the source checks and generated UI inventories.
