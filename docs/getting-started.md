# Install and enable KiCad Blocks

KiCad Blocks uses one KUA extension and a matching pair of editor proxies. You can keep the stock KiCad executables and original editor modules. Remove any older standalone IPC toolbar installation before enabling KUA.

[Check compatibility](#check-the-supported-environment) · [Build and install](#build-the-kua-extension) · [Register a library](#register-a-shared-library-folder) · [Troubleshoot](#troubleshoot-plugin-startup)

## Check the supported environment

The full integrated test target is **KiCad 10.99 nightly, Linux x86_64 and CPython 3.12**. CPython 3.13 and 3.14 also run worker import checks. Stable KiCad 10.x does not expose the required schematic IPC plugin surface. Windows/macOS CI wrapper checks are not proof of a production KiCad binary load on those platforms. See [compatibility and test coverage](explanation/compatibility.md).

Extract the native source ZIP and work from its root. The ZIP includes the KUA commit in `RELEASE_INFO.json`. Build the extension for the KiCad installation you use. To build directly from a checkout, clone the source first.

~~~bash
git clone https://github.com/Uhrendoktor/kicad-blocks.git
cd kicad-blocks
~~~

## Build the KUA extension

### Enable native previews

Use the stock KiCad package that matches the compiled extension and the two [KUA proxies](https://github.com/Uhrendoktor/kicad-unstable-api/tree/0596d2d934fd480e51c6fbdece58335cd1165f01). The proxies provide native GAL previews, editing on the pin pages and exact Symbol Editor targeting. The same pair serves every KUA extension in that installation.

**Installing compiled files** requires no KiCad build. Keep the packaged KiCad executable, editor modules and runtime libraries. The [installer](../scripts/install_native.py) puts KUA at the editor entry points and preserves each original module alongside it. KUA loads those originals to run the editors. Close KiCad before installing or uninstalling. A KiCad update needs a compatible proxy pair.

**Upgrading from KUA 0.1.3** on stock KiCad uses the same installer. Blocks now requests KUA 0.1.4 so both older proxies are replaced together. If you previously installed custom editor modules, uninstall the old proxies and restore the packaged KiCad modules before installing this pair.

The [tested proxy pair](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53069711702/artifacts/18373162309) targets **Ubuntu 26.04 amd64** with `kicad-nightly` version `202612241626+984d9ebb91~194~ubuntu26.04.1`. The archive contains KUA only. Check `BUILD.txt` against your installed version and run `sha256sum -c SHA256SUMS` in the extracted folder before using it as `KUA_PROXY_DIR`. GitHub retains this artifact for 30 days. The [KUA workflow](https://github.com/Uhrendoktor/kicad-unstable-api/actions/workflows/native-loader.yml) can rebuild the pair with `stock_services` enabled.

**Building from source** requires the matching [KiCad source](https://github.com/KiCad/kicad-source-mirror/tree/984d9ebb915cfca766b15527c391174a8afaab23) as a build dependency for KUA. Build the proxies once using the tool in the KUA revision pinned by [CMakeLists.txt](../native/CMakeLists.txt). Set `KUA_SOURCE` and `KICAD_SOURCE` to those checkouts. Point `KUA_BUILD` at a separate SDK build directory, `KUA_PROXY_DIR` at an empty staging directory and `KUA_WX_BUILD_CONFIG` at an output JSON path. The tool builds the KUA proxies and their private dependencies without installing KiCad.

~~~bash
python "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
  --kicad-source "$KICAD_SOURCE" --kicad-build "$KUA_BUILD" \
  --output-dir "$KUA_PROXY_DIR"
python "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$KUA_WX_BUILD_CONFIG"
~~~

### Build and load Blocks

Use a C++17 compiler, CMake, CPython development files and the matching wxWidgets StyledTextCtrl (STC) library. Set `KUA_WX_BUILD_CONFIG` to the wxWidgets metadata JSON for the **matching KiCad package**. The build fetches the [pinned KUA SDK](../native/CMakeLists.txt). See the [source map](../native/README.md) for the manifest, module names and worker dependencies.

~~~bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15 pybind11==3.1.0
# Install the pinned IPC bindings in the worker interpreter on Linux x86_64.
python -m pip install -r native/requirements.txt
export KICAD_BLOCKS_PYTHON="$VIRTUAL_ENV/bin/python"
cmake -S native -B build/native -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$KUA_WX_BUILD_CONFIG" -DPython3_EXECUTABLE="$(command -v python)"
python -m pip install -r build/native/_deps/kua-src/tools/python-sdk-codegen-requirements.txt
cmake --build build/native --parallel 2
~~~

Close all KiCad processes. Set `KICAD_KIFACE_DIR` to the directory containing the target `_eeschema` and `_pcbnew` modules and `KUA_PROXY_DIR` to the matching [KUA proxies](https://github.com/Uhrendoktor/kicad-unstable-api). Use the staged manifest so the installer can find the compiled module, Python archive and host.

~~~bash
python -m pip install build/native/_deps/kua-src
python scripts/install_native.py --install-dir "$KICAD_KIFACE_DIR" --proxy-dir "$KUA_PROXY_DIR"
~~~

Keep the build interpreter and its base Python installation available. Launch KiCad with `KICAD_BLOCKS_PYTHON` pointing to the environment containing the pinned KiCad IPC bindings. These bindings run in a separate worker process. Restart KiCad and open **Blocks → Browse and place blocks**.

For a standalone GUI test, configure a separate build directory with `-DBLOCKS_TEST_HOST=ON` in place of the wxWidgets metadata argument. This requires CMake 3.27 or newer and wxWidgets development libraries. Use that build only for the [native browser tests and image export](visual-evidence.md#regenerate-the-visual-evidence-locally).

## What KiCad loads

KUA loads the [compiled module](../native/ui/editor.cpp) specified by the [manifest](../native/kua-plugin.toml). The [Python entry point](../native/bridge/extension.py) runs in the editor. A private [worker](../native/bridge/ipc_worker.py) handles document operations over IPC. All windows belong to the native extension.

## Use the editor integration

Enable the KiCad API in **Preferences → Plugins** in each editor you use. Save the document, choose **View → Functional Block Library** and expand a library. Check that the **Facade**, **Schematic** and **PCB** tabs show the selected block's drawings where available. [Navigate the previews](explanation/block-concept.md#navigate-the-drawings) with KiCad's mouse controls.

With the matching KUA proxies, press **E** over a KBlocks symbol and select **KiCad Blocks**. The tab shows the applied settings for that exact occurrence. Its actions accept the dialog edits before continuing. Choose **Update from Project Library…** to compare the placed pins with the catalog or **Manage Local Copy…** to create or synchronize a project copy. Use Cancel to discard edits. Shift+right-click invokes Eeschema’s symbol picker, including its ambiguity menu.

In **Symbol Editor → Blocks**, choose **Save project library and review facade** or **Revert project facade**. Saving covers every pending edit in the project KBlocks library. A separate confirmation controls shared publication. Ordinary saves are also detected on the clean active tab or on close.

See [native commands](explanation/block-concept.md#workflow-audit) and the [gallery](visual-evidence.md) for the library tools and instance actions.

## Register a shared library folder

For an external library, choose **Add from Git…** in the library manager. Enter its public HTTPS repository URL and choose where to install it. KiCad Blocks installs dependencies from `kicad-blocks.toml` and reuses pinned commits from `kicad-blocks.lock`. Double-click the library and choose **Edit library…** to set its version. The **Dependencies** table compares requested and installed versions. **Link folder…** adds a relative path and the linked library’s version when available. [Install, inspect and update local and Git dependencies](how-to/git-libraries.md).

With the matching KUA host and Eeschema open, choose **Preferences → Manage KiCad Blocks Libraries** in the project manager or Eeschema. You can also choose **Libraries…** in the floating browser. Add an existing folder, create a named library, change a registered folder, unregister it without deleting files, or set the default destination. A `KICAD_BLOCKS_LIBRARY` environment override is shown as fixed, and the final registered root cannot be removed.

New blocks go to `~/Documents/KiCad/Blocks/` by default. To override that destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad. Continue with the [first-block tutorial](tutorials/first-block.md).

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **Blocks** menu | Verify that the proxy, wxWidgets metadata and KiCad build match. Check that you installed the staged KUA manifest. |
| Preview reports a missing GAL factory | Check that both [KUA proxies](#enable-native-previews) match the installed KiCad package. **Details** remains available. |
| Empty library | Check the registered folder for `.kicad_block` directories and complete the native library registration workflow. |
| PCB actions unavailable | Enable the PCB Editor API and check the block's stored layouts and the destination board's layers. |

For [IPC diagnostics](https://dev-docs.kicad.org/en/apis-and-binding/ipc-api/for-addon-developers/), set `KICAD_ENABLE_WXTRACE=1` and `WXTRACE=KICAD_API` before starting KiCad. To record requests, temporarily set `EnableAPILogging=1` in `kicad_advanced` and inspect `${KICAD_DOCUMENTS_HOME}/<version>/logs/api.log`. Disable logging after reproducing the problem.
