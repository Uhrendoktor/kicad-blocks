# Install and enable KiCad Blocks

The supported architecture is the **KUA native extension**. It owns every production visual surface inside KiCad through C++/wxWidgets and keeps Python for the Blocks domain/application layer. The separate external IPC plugin is a legacy compatibility integration, not the target product; do not install both integrations or use the legacy plugin to access workflows that have not yet been migrated.

Enable the KiCad API in **Preferences → Plugins** in each editor you use. Save the active document before running a command.

## What KiCad loads

| Component | Who starts it | Purpose |
| --- | --- | --- |
| [KUA manifest](../native/kua-plugin.toml) and [browser.cpp](../native/browser.cpp) | KUA loads one Blocks shared library into the editor | Owns the **Blocks** menu, dockable wxWidgets browser, native dialogs, file choosers and the editor-owned Properties child panel. |
| [extension.py](../native/extension.py) | KUA imports this single Python entry for the editor | Handles editor lifecycle, selection snapshots, catalog/domain operations and commands inside the plugin's managed Python subinterpreter. |
| [ipc_worker.py](../native/ipc_worker.py) | KUA starts a private one-shot worker only for document operations that must run outside the editor GUI thread | Reopens the supported KiCad IPC client, revalidates copied document/sheet/selection identity and returns bounded structured results. It owns **no UI**, never opens Tk, and is not a second plugin or socket bridge. |
| [Python domain package](../plugin/kicad-blocks/kicad_blocks/__init__.py) | Imported by the native extension and worker | Keeps block repositories, manifests, variants, profiles, typed parameters, revisions, publishing, synchronization, validation and PCB policy in Python. |

Launch **Blocks → Browse and place blocks** from Eeschema to open the native dockable pane. Closing the pane hides it; the menu shows the same pane again. The KUA build bundles the Python entry and its declared pure-Python dependencies beside the shared library. There is one user-facing KUA plugin entrypoint.

The native menu currently exposes the KUA-owned browser, Create Block, Open implementation and selected-instance configuration workflows. The browser's **Libraries…** action opens a native table for registering an existing folder, creating a named library, changing a registered folder, unregistering a library without deleting its files, and selecting the default destination. The table marks any `KICAD_BLOCKS_LIBRARY` override as fixed. **Implementations…** opens the native variant manager for adding a schematic, opening a variant in Eeschema, renaming a selector, replacing its source file, changing the default or removing an unreferenced variant. Existing Python repository and manifest operations remain responsible for validating and persisting these changes. Actions that still require an unported Tk window are intentionally not routed through the old dialog dispatcher. Those workflows remain migration work tracked in [architecture issue #72](https://github.com/Uhrendoktor/kicad-blocks/issues/72).

**Blocks → Open block implementation** uses the verified schematic selection. It opens the linked local copy when present and resolves the placed variant using sheet and project variables. The browser's implementation button instead opens the variant of the highlighted library record. Both paths use the KiCad document API without creating a separate window.

## Check the supported environment

The full integrated test target is **KiCad 10.99 nightly, Linux x86_64 and CPython 3.12**. CPython 3.13 and 3.14 have narrower plugin-discovery checks. Stable KiCad 10.x does not expose the required schematic IPC plugin surface. Windows/macOS CI wrapper checks are not proof of a production KiCad binary load on those platforms. See [compatibility and test coverage](explanation/compatibility.md).

Clone the source once and run the commands below from its root.

~~~bash
git clone https://github.com/Uhrendoktor/kicad-blocks.git
cd kicad-blocks
~~~

## Build the KUA extension

Use a C++17 compiler, CMake and CPython development files. **Tk/Tcl and wxPython are not build or production UI dependencies.** Set `KUA_WX_BUILD_CONFIG` to the wxWidgets metadata JSON from the **matching KiCad build**. The build fetches the [pinned KUA SDK](../native/CMakeLists.txt). The canonical `native/kua-plugin.toml` manifest declares `python-entry = "extension"`, which must match the CMake `ENTRY extension.py` module name; the pinned KUA revision validates this link during native-header generation, archive packaging and plugin loading.

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15 pybind11==3.1.0
cmake -S native -B build/native -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$KUA_WX_BUILD_CONFIG" -DPython3_EXECUTABLE="$(command -v python)"
python -m pip install -r build/native/_deps/kua-src/tools/python-sdk-codegen-requirements.txt
cmake --build build/native --parallel 2
~~~

Close all KiCad processes. Set `KICAD_KIFACE_DIR` to the directory containing the target `_eeschema` and `_pcbnew` modules and `KUA_PROXY_DIR` to the matching [KUA proxies](https://github.com/Uhrendoktor/kicad-unstable-api). Use the staged manifest so the installer can find the compiled module, Python archive and host.

~~~bash
python -m pip install build/native/_deps/kua-src
python - <<'PY'
import os
from kicad_unstable_api.plugin import install_plugin_now

install_plugin_now(
    install_dir=os.environ["KICAD_KIFACE_DIR"],
    proxy_dir=os.environ["KUA_PROXY_DIR"],
    kua_version="0.1.0",
    plugin_manifest="build/native/plugins/kicad_blocks_native/kua-plugin.toml",
)
PY
~~~

Keep the build interpreter and its base Python installation available. The private IPC worker uses the interpreter provisioned by KUA; `KICAD_BLOCKS_PYTHON` can override it when a separate environment with the required KiCad IPC dependencies is needed. Restart KiCad and open **Blocks → Browse and place blocks**.

For a standalone GUI test, configure a separate build directory with `-DBLOCKS_TEST_HOST=ON` in place of the wxWidgets metadata argument. This requires CMake 3.27 or newer and wxWidgets development libraries. Use that build only for the [native browser tests and image export](visual-evidence.md#regenerate-the-visual-evidence-locally).

## Legacy external IPC integration

The older `plugin/kicad-blocks/plugin.json` package is retained temporarily for compatibility and migration testing. It registers a second set of Python actions and some old code paths still contain Tk dialogs. It is **not** the recommended installation, does not satisfy the native UI target, and must not be used as a fallback for missing KUA workflows. The migration is tracked in [issue #72](https://github.com/Uhrendoktor/kicad-blocks/issues/72); the package will be retired after native feature parity and exact-build acceptance.

## Register a shared library folder

In the KUA native browser, choose **Libraries…** to manage registered roots. You can add an existing folder, create a named folder, replace a registered folder, unregister it without deleting its files, or change the default destination. An environment override set through `KICAD_BLOCKS_LIBRARY` is displayed as fixed and cannot be changed or removed from the manager. At least one registered root must remain.

New blocks go to `~/Documents/KiCad/Blocks/` by default. To override that destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad. Continue with the [first-block tutorial](tutorials/first-block.md).

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **Blocks** menu | Verify that the proxy, wxWidgets metadata and KiCad build match. Check that you installed the staged KUA manifest. |
| A workflow reports that it is not yet available natively | It has not been migrated from the legacy visual implementation. Do not enable a Tk fallback; track the missing native surface in issue #72. |
| Empty library | Check the registered folder for `.kicad_block` directories and complete the native library registration workflow. |
| PCB actions unavailable | Enable the PCB Editor API and check the block's stored layouts and the destination board's layers. |

For [IPC diagnostics](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/for-addon-developers/), set `KICAD_ENABLE_WXTRACE=1` and `WXTRACE=KICAD_API` before starting KiCad. To record requests, temporarily set `EnableAPILogging=1` in `kicad_advanced` and inspect `${KICAD_DOCUMENTS_HOME}/<version>/logs/api.log`. Disable logging after reproducing the problem.
