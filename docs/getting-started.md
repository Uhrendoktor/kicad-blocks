# Install and set up KiCad Blocks

## Installation status

KiCad Blocks is currently a **developer preview**. There is not yet a complete prebuilt installer or a one-command installation for ordinary users.

The project publishes source code and its Python worker dependency, but not the complete set of matching native binaries. A working installation needs both KUA editor proxies and the compiled Blocks extension, built for the exact same KiCad package and wxWidgets runtime. It cannot currently be installed as a normal KiCad Plugin and Content Manager add-on.

This is why the previous instructions involved CMake, C++ and matching KiCad source: they describe a developer build, not a normal user installation. The [developer build guide](development/native-build.md) preserves those instructions.

## Current tested environment

The latest live editor integration was tested on:

- Ubuntu 26.04, 64-bit (x86_64).
- KiCad nightly package `202612241626+984d9ebb91~194~ubuntu26.04.1`.
- KUA proxies built for that same KiCad version.

Stable KiCad 10.x does not provide the required schematic IPC plugin surface. Other operating systems and KiCad builds are not currently covered by equivalent live-editor validation. See [compatibility and test coverage](explanation/compatibility.md).

## After the extension has been installed

These steps apply only after a developer has built and installed the matching native extension and KUA proxies:

1. Launch KiCad with `KICAD_BLOCKS_PYTHON` set to the Python environment containing the pinned KiCad IPC bindings. The [developer build guide](development/native-build.md) explains this setting.
2. In each editor you use, open **Preferences → Plugins** and enable the KiCad API.
3. Restart the editor, then choose **View → Functional Block Library**.

## Enable native previews

The **Facade**, **Schematic** and **PCB** previews use KiCad's native GAL renderer. They require both matching KUA proxies; the Blocks extension alone is not enough. Press **E** over a KBlocks symbol to open its **KiCad Blocks** page in Symbol Properties.

## Register a shared library folder

In the project manager or Eeschema, choose **Preferences → Manage KiCad Blocks Libraries**. Add an existing folder or create a named library. New blocks are saved to `~/Documents/KiCad/Blocks/` by default.

To install a shared library from Git, choose **Add from Git…**, enter its public HTTPS repository URL and choose an installation folder. KiCad Blocks reads `kicad-blocks.toml` and `kicad-blocks.lock` to install dependencies and reuse pinned commits. See the [Git library guide](how-to/git-libraries.md) for versioning and updates.

To change the default destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad.

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **Blocks** menu | Confirm that the native extension and both KUA proxies were built for the installed KiCad package. |
| Preview reports a missing GAL factory | Check that both KUA proxies match the installed KiCad build. |
| Empty library | Check that the library folder is registered and contains `.kicad_block` directories. |
| PCB actions unavailable | Enable the PCB Editor API and check the block's stored layouts and the destination board's layers. |

For a normal user installation, a complete prebuilt bundle is still needed. Follow the [installation status](#installation-status) before attempting a source build.
