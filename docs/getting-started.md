# Install and enable KiCad Blocks

Choose one integration. Both share the same library format, instance fields and IPC operations. Enable the KiCad API in **Preferences → Plugins** in each editor you use. Save the active document before running a command.

## What KiCad loads

| Component | Who starts it | Purpose |
| --- | --- | --- |
| [KUA manifest](../native/kua-plugin.toml) and [browser.cpp](../native/browser.cpp) | KUA loads one Blocks shared library into the editor | The library owns the wxWidgets menu and attaches a KUA-tracked browser panel to the editor's existing AUI manager; pybind11 exposes its native controls as a plugin-specific Python type. |
| [extension.py](../native/extension.py) | KUA imports this single Python entry for the editor | Handles editor events, search, selection and command dispatch. It imports `kua` inside KiCad. |
| [ipc_worker.py](../native/ipc_worker.py) | KUA starts the packaged worker for one IPC command | Runs in another process so KiCad’s GUI thread can serve IPC. It verifies the target document and uses `kipy`. The build gives it the name `__main__.py` inside the private archive. |
| [IPC manifest](../plugin/kicad-blocks/plugin.json) | KiCad’s external plugin manager, if you install the IPC integration | Five small action scripts dispatch to the same [Python package](../plugin/kicad-blocks/kicad_blocks/__init__.py). Each toolbar or menu action needs a script because KiCad passes manifest arguments to the interpreter before the script path. |

Launch actions from KiCad. The browser is a native dockable pane; closing it hides the pane, and **Blocks → Browse and place blocks** shows it again. The KUA build bundles the Python code and its locked pure-Python dependencies beside the shared library. There is no separate Python plugin to register. The packaged worker has no access to the editor’s in-process `kua` module.

**Blocks → Open block implementation** uses the verified schematic selection. It opens the linked local copy when present and resolves the placed variant using sheet and project variables. The browser’s implementation button instead opens the variant of the highlighted library record. Both paths launch Eeschema directly without a Tk chooser.

## Check the supported environment

The full IPC tests use **KiCad 10.99 nightly, Linux x86_64 and CPython 3.12** with Tkinter. CPython 3.13 and 3.14 have narrower discovery tests. Stable KiCad 10.x lacks the required schematic IPC plugin support. See [compatibility and test coverage](explanation/compatibility.md).

Clone the source once and run the commands below from its root.

~~~bash
git clone https://github.com/Uhrendoktor/kicad-blocks.git
cd kicad-blocks
~~~

## Build the KUA extension

Use a C++17 compiler, CMake, CPython development files and Tk. Set `KUA_WX_BUILD_CONFIG` to the wxWidgets metadata JSON from the **matching KiCad build**. The build fetches the [pinned KUA SDK](../native/CMakeLists.txt). The canonical `native/kua-plugin.toml` manifest declares `python-entry = "extension"`, which must match the CMake `ENTRY extension.py` module name; the pinned KUA revision validates this link during native-header generation, archive packaging and plugin loading.

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15 pybind11==3.1.0 -r plugin/kicad-blocks/requirements.txt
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

Keep the build interpreter and its base Python installation available. `KICAD_BLOCKS_PYTHON` can select a different interpreter with the IPC dependencies for the worker. Restart KiCad and open **Blocks → Browse and place blocks**. The docked browser is a catalog/action surface; **Edit…** hands off to the separate management workflow and does not create an embedded native preview.

For a standalone GUI test, configure a separate build directory with `-DBLOCKS_TEST_HOST=ON` in place of the wxWidgets metadata argument. This requires CMake 3.27 or newer and wxWidgets development libraries. Use that build only for the [browser tests and image export](visual-evidence.md#regenerate-the-visual-evidence-locally).

## Install the IPC plugin

This option uses KiCad’s own Python plugin manager and requires no native build.

~~~bash
python3.12 scripts/install_plugin.py --version 10.99
~~~

1. In Eeschema, open **Preferences → Plugins** and enable the KiCad API.
2. Set **Path to Python interpreter** to the supported Python executable with Tkinter.
3. Restart KiCad. It installs dependencies into its managed environment for `org.uhrendoktor.kicadblocks`.
4. Open **Browse and Place Functional Blocks** on the toolbar. **Tools → External Plugins → KiCad Blocks Tasks** groups maintenance, checks and PCB actions.

## Register a shared library folder

In the native browser, choose **Add library**. In the IPC browser, use **Manage Libraries** to add, create or change folders and set the default. Unregistering a library leaves its files intact.

New blocks go to `~/Documents/KiCad/Blocks/` by default. To override that destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad. Continue with the [first-block tutorial](tutorials/first-block.md).

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **Blocks** menu | Verify that the proxy, wxWidgets metadata and KiCad build match. Check that you installed the staged manifest. |
| Missing IPC actions | Check the interpreter and API settings. Right-click a plugin action in preferences and choose **Recreate Plugin Environment** if dependency installation failed. |
| Empty library | Check the registered folder for `.kicad_block` directories and run **Validate registered libraries**. |
| PCB actions unavailable | Enable the PCB Editor API and check the block’s stored layouts and the destination board’s layers. |

For [IPC diagnostics](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/for-addon-developers/), set `KICAD_ENABLE_WXTRACE=1` and `WXTRACE=KICAD_API` before starting KiCad. To record requests, temporarily set `EnableAPILogging=1` in `kicad_advanced` and inspect `${KICAD_DOCUMENTS_HOME}/<version>/logs/api.log`. Disable logging after reproducing the problem.
