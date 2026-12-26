# KUA native Blocks browser pilot

This folder builds the first KUA native extension module for KiCad Blocks. The module creates a dockable Eeschema panel and calls the existing Blocks Python service through the local native bridge. It does not duplicate repository, manifest, publishing, synchronization or variant logic.

## Required build inputs

- A checkout of the matching Uhrendoktor/kicad-unstable-api source tree.
- The wx build metadata exported by the exact KiCad build that will load the extension.
- A C++17 toolchain compatible with that KiCad build.
- The normal platform build tools required by KUA.

The CMake helper deliberately rejects a system wxWidgets fallback or a compiler/platform mismatch. The native KIFACE proxy and this extension must use the exact KiCad build configuration.

## Build

From the repository root:

```sh
cmake -S native/extension -B build/native-extension \
  -DCMAKE_BUILD_TYPE=Release \
  -DKUA_SOURCE_DIR=/path/to/kicad-unstable-api \
  -DKUA_WX_BUILD_CONFIG=/path/to/exact-kicad-wx-build.json

cmake --build build/native-extension --config Release
```

The generated module is placed in plugin/kicad-blocks/native/extensions/, matching plugin/kicad-blocks/kua-plugin.toml.

The KUA installer also requires the matching KIFACE proxy binaries for both Eeschema and PCB Editor. Supply those binaries from the matching KUA release/build in plugin/kicad-blocks/native/proxy/ (or set KICAD_UNSTABLE_API_PROXY_DIR to that directory). The proxy version must match the kua-version value in kua-plugin.toml. The extension CMake target does not build or bundle KUA's KIFACE proxies.

## Install into KiCad

Build the module first. In Eeschema, run **Install / Update Native Blocks UI** from the KiCad Blocks action list. That action calls the KUA Python bootstrap installer with its restart confirmation enabled. The native proxy transaction requires KiCad to close normally before it replaces KIFACE files; do not copy binaries over a running KiCad installation.

After KiCad restarts, the KUA extension adds **Functional Block Library** as a dockable Eeschema panel and a **KiCad Blocks → Open Functional Block Library** menu item.

The panel currently supports read-only library search and block details through catalog.search and catalog.get. The bridge service is started by the existing **Browse and Place Functional Blocks** and task hub IPC actions and stays available while that action process is alive. Open either existing Blocks action before searching in the native panel. Closing the action closes its bridge endpoint; the client reconnects when the next Blocks action starts.

## Pilot boundaries

- The panel is Eeschema-only; PCB editor integration is not included.
- Search results and details are read-only. Placement, configuration, publish and synchronization remain in the existing Blocks workflows.
- No native symbol/schematic/PCB preview contexts are provided yet.
- The Tk browser and raster preview remain the fallback.
- The source and bridge tests run in Blocks CI. Production module compilation and live-editor smoke must still be run against the exact target KiCad/wx build supplied through KUA_WX_BUILD_CONFIG before using this pilot for a release.
