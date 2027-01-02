# Install and set up KiCad Blocks

## Install (one command)

The installer supports **Ubuntu 26.04 on 64-bit x86_64**. It assumes KiCad is already installed. Open a terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh | bash
```

Run it as your normal desktop user, **not** with `sudo`. Close all KiCad windows first.

The installer checks for the exact supported KiCad Nightly build, its matching wxWidgets 3.4 development files, the C++ build tools, KiCad development libraries and the required Python environment. It checks everything before making changes and prints **all missing or incompatible dependencies together**. It does not install KiCad, system packages or Python packages. Install missing dependencies yourself, then rerun the same command.

After the checks pass, the installer downloads pinned source code, builds the matching KUA proxies and Blocks extension, then installs the extension into your existing KiCad directory. The native build can take a while and needs temporary disk space. Sudo is requested only for the final write into KiCad's plugin directory.

The currently supported target is KiCad Nightly package `202612241626+984d9ebb91~194~ubuntu26.04.1`. Stable KiCad, other KiCad builds, Windows and macOS are not currently supported by this installer. To check dependencies without building or installing, run the downloaded script with `--check`.

To update or repair the extension, run the same installation command again. To remove KiCad Blocks, run:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh) --uninstall
```

The uninstaller removes Blocks but leaves the shared KUA proxies in place so other KUA extensions are not broken.

## Current tested environment

The latest live editor integration was tested on:

- Ubuntu 26.04, 64-bit (x86_64).
- KiCad nightly package `202612241626+984d9ebb91~194~ubuntu26.04.1`.
- KUA proxies built for that same KiCad version.

Stable KiCad 10.x does not provide the required schematic IPC plugin surface. Other operating systems and KiCad builds are not currently covered by equivalent live-editor validation. See [compatibility and test coverage](explanation/compatibility.md).

## After the extension has been installed

After the installer reports success:

1. Launch **KiCad Nightly**.
2. In each editor you use, open **Preferences → Plugins** and enable the KiCad API.
3. Restart the editor, then choose **View → Functional Block Library**.

The Python interpreter selected during preflight is also used as the worker's default interpreter. No environment-variable setup is required after installation. To override it at launch, set `KICAD_BLOCKS_PYTHON` to another compatible Python environment. The manual [developer build guide](development/native-build.md) explains the worker interpreter setting used for source builds.

## Enable native previews

The **Facade**, **Schematic** and **PCB** previews use KiCad's native GAL renderer. They require both matching KUA proxies; the Blocks extension alone is not enough. Press **E** over a KBlocks symbol to open its **KiCad Blocks** page in Symbol Properties.

## Register a shared library folder

In the project manager or Eeschema, choose **Preferences → Manage KiCad Blocks Libraries**. Open **Add library** and choose **Existing folder…** or **Create library…**. New blocks are saved to `~/Documents/KiCad/Blocks/` by default.

To install a shared library from Git, choose **Add library → Add from Git…**, enter its public HTTPS repository URL and choose an installation folder. KiCad Blocks reads `kicad-blocks.toml` and `kicad-blocks.lock` to install dependencies and reuse pinned commits. See the [Git library guide](how-to/git-libraries.md) for versioning and updates.

To change the default destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad.

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **Blocks** menu | Confirm that the native extension and both KUA proxies were built for the installed KiCad package. |
| Preview reports a missing GAL factory | Check that both KUA proxies match the installed KiCad build. |
| Empty library | Check that the library folder is registered and contains `.kicad_block` directories. |
| PCB actions unavailable | Enable the PCB Editor API and check the block's stored layouts and the destination board's layers. |

The one-command installer currently supports only the exact Ubuntu 26.04/KiCad Nightly combination listed above. For other environments, see the [manual developer build guide](development/native-build.md).
