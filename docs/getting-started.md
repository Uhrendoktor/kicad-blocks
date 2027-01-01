# Install and set up KiCad Blocks

## Install (one command)

The installer supports **Ubuntu 26.04 on 64-bit x86_64**. Open a terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh | bash
```

Run it as your normal desktop user, **not** with `sudo`. It asks for your password when system changes are needed. Close all KiCad windows first.

The installer automatically installs the tested KiCad Nightly package when it is not already present, builds the matching KUA editor proxies and KiCad Blocks extension, installs the worker's Python dependencies, and registers the extension with KiCad. It does not rebuild KiCad itself. The native proxy build is substantial and can take a while; it needs an internet connection, a C++ build toolchain and temporary disk space.

The installer will not replace a different KiCad Nightly version already installed. It supports the exact build listed below; it does not support stable KiCad 10.x, Windows or macOS.

To update or repair the installation, run the same command again. To remove KiCad Blocks, run:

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

The installer manages the separate Python worker environment automatically. No environment-variable setup is required. The manual [developer build guide](development/native-build.md) explains the worker interpreter setting used for source builds.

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

The one-command installer currently supports only the exact Ubuntu 26.04/KiCad Nightly combination listed above. For other environments, see the [manual developer build guide](development/native-build.md).
