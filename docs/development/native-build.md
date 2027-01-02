# Build and install the native extension (developers)

For a packaged installation, follow [Install through KiCad](../getting-started.md#install-through-kicad). The steps below build the native extension from source on the validated Linux host. The `install_native.py` helper is for developers testing a staged build.

## Check the supported environment

The latest live editor integration was tested on **Ubuntu 26.04 x86_64** with this KiCad nightly package:

`202612241626+984d9ebb91~194~ubuntu26.04.1`

The KUA proxies, Blocks extension and wxWidgets runtime must match the installed KiCad package. Stable KiCad 10.x does not provide the required schematic IPC plugin surface. See [tested builds and platform coverage](../explanation/compatibility.md).

## Build the KUA extension

### Build the matching KUA proxies

The KUA proxies provide native GAL previews, pin-page editing and exact Symbol Editor targeting. Both editor proxies must match the KiCad build. The tested pair is available as a [temporary GitHub Actions artifact](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53069711702/artifacts/18373162309); GitHub expires workflow artifacts, so do not use that link as a permanent release.

To build the proxies yourself, check out the KUA revision pinned in [CMakeLists.txt](../../native/CMakeLists.txt) and the KiCad source revision matching your installed package. The KUA build tool configures the SDK build and stages the proxies without compiling KiCad. Set `KUA_SOURCE`, `KICAD_SOURCE`, `KUA_BUILD`, `KUA_PROXY_DIR` and `KUA_WX_BUILD_CONFIG` to those locations, then run:

```bash
python "$KUA_SOURCE/tools/build_real_kicad_proxy.py" \
  --kicad-source "$KICAD_SOURCE" --kicad-build "$KUA_BUILD" \
  --output-dir "$KUA_PROXY_DIR"
python "$KUA_SOURCE/tools/export_wx_build_config.py" \
  --wx-config "$(command -v wx-config)" \
  --cmake-cache "$KUA_BUILD/CMakeCache.txt" \
  --compile-commands "$KUA_BUILD/compile_commands.json" \
  --output "$KUA_WX_BUILD_CONFIG"
```

### Build and load Blocks

You need a C++17 compiler, CMake, CPython development files and the matching wxWidgets StyledTextCtrl (STC) library. Set `KUA_WX_BUILD_CONFIG` to the metadata JSON exported above.

From the KiCad Blocks repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install uv==0.13.15 pybind11==3.1.0
python -m pip install -r native/requirements.txt
export KICAD_BLOCKS_PYTHON="$VIRTUAL_ENV/bin/python"
cmake -S native -B build/native -DCMAKE_BUILD_TYPE=Release \
  -DKUA_WX_BUILD_CONFIG="$KUA_WX_BUILD_CONFIG" \
  -DPython3_EXECUTABLE="$(command -v python)"
python -m pip install -r build/native/_deps/kua-src/tools/python-sdk-codegen-requirements.txt
cmake --build build/native --parallel 2
```

Close all KiCad processes. Set `KICAD_KIFACE_DIR` to the directory containing the target `_eeschema` and `_pcbnew` modules, and `KUA_PROXY_DIR` to the matching proxies. Install the staged extension:

```bash
python -m pip install build/native/_deps/kua-src
python scripts/install_native.py \
  --install-dir "$KICAD_KIFACE_DIR" \
  --proxy-dir "$KUA_PROXY_DIR"
```

Keep the build interpreter and its base Python installation available. Launch KiCad with `KICAD_BLOCKS_PYTHON` pointing to the environment containing the pinned KiCad IPC bindings. These bindings run in a separate worker process.

For a standalone GUI test, configure a separate build directory with `-DBLOCKS_TEST_HOST=ON` instead of the wxWidgets metadata argument. This requires CMake 3.27 or newer and wxWidgets development libraries. Use that build only for the [native browser tests and image export](../visual-evidence.md#regenerate-the-visual-evidence-locally).

## Package KiCad Blocks Setup

With the matching stock editor files, production proxies and KiCad sources configured as described in the [native source map](../../native/README.md#packaging-and-testing), run

```sh
cmake --build build/native --config Release --target kicad_blocks_native_ipc_installer
```

Distribute `build/native/pcm/kicad_blocks_native.zip` as the Setup ZIP. KUA generates the installer and bundles the worker dependencies. Set `KUA_IPC_EXTRA_PACKAGES` at configure time to include other native builds in one ZIP.

## What KiCad loads

KUA loads the [compiled module](../../native/ui/editor.cpp) specified by the [manifest](../../native/kua-plugin.toml). The [Python entry point](../../native/bridge/extension.py) runs in the editor. A private [worker](../../native/bridge/ipc_worker.py) handles document operations over IPC. All windows belong to the native extension.

For source layout and test details, see the [native source map](../../native/README.md).
