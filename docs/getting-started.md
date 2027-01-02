# Install and set up KiCad Blocks

## Choose a Setup ZIP

KiCad Blocks uses one installation procedure on Windows, macOS and Linux. A ZIP can contain several builds. Setup checks the operating system, CPU, Python version and both KiCad editor binaries before installing anything.

**[Download KiCad Blocks Setup for Ubuntu 26.04 x64](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53318121805/artifacts/18473259720)**. This build requires KiCad Nightly `202612241626+984d9ebb91~194~ubuntu26.04.1` and CPython 3.14.4. Sign in to GitHub to download the Actions artifact. If the link expires, check the [native builds](https://github.com/Uhrendoktor/kicad-unstable-api/actions/workflows/native-loader.yml) for a matching `KiCad-Blocks-Setup` artifact.

Packaging and worker tests cover x64 and ARM64 on all three systems. Only the Ubuntu build above has been validated in live editors. If your system is missing, you need a matching native build. Setup leaves signed macOS application bundles intact. See [platform coverage](explanation/compatibility.md).

## Install through KiCad

1. Save the Setup ZIP without extracting it. Source archives and the standalone KUA proxy downloads are for developers.
2. Open the KiCad project manager. Choose **Plugin and Content Manager → Install from File…** and select the ZIP. Apply any pending changes. This adds the Setup action.
3. In the editor preferences, open **Plugins** and enable the KiCad API. Restart the editor if needed.
4. In PCB Editor, choose **Tools → External Plugins → KiCad Blocks Setup…**. The Setup action is also available in the schematic editor.
5. Check the installation folder, choose **Install**, save your work and close every KiCad window, including the project manager. Approve the system prompt if requested. Wait for Setup to confirm installation before reopening KiCad.
6. In the schematic editor, choose **View → Functional Block Library**. Enable the API in each editor you use.

## Update, repair or uninstall

For an update, install the newer matching Setup ZIP through the Plugin and Content Manager. Run **KiCad Blocks Setup…** again and choose **Update / Repair**. For repairs, use the existing Setup action.

To remove Blocks, run **KiCad Blocks Setup… → Uninstall…** first. Close KiCad and wait for confirmation. Shared KUA files stay in place for other extensions. You can then remove **KiCad Blocks Setup** from the Plugin and Content Manager. Removing only the Setup action leaves the native extension installed.

## Enable native previews

The **Facade**, **Schematic** and **PCB** previews use KiCad's native GAL renderer. They require both matching KUA proxies; the Blocks extension alone is not enough. Press **E** over a KBlocks symbol to open its **KiCad Blocks** page in Symbol Properties.

## Register a shared library folder

In the project manager or Eeschema, choose **Preferences → Manage KiCad Blocks Libraries**. Open **Add library** and choose **Existing folder…** or **Create library…**. New blocks are saved to `~/Documents/KiCad/Blocks/` by default.

To install a shared library from Git, choose **Add library → Add from Git…**, enter its public HTTPS repository URL and choose an installation folder. KiCad Blocks reads `kicad-blocks.toml` and `kicad-blocks.lock` to install dependencies and reuse pinned commits. See the [Git library guide](how-to/git-libraries.md) for versioning and updates.

To change the default destination, set `KICAD_BLOCKS_LIBRARY` before launching KiCad.

## Troubleshoot plugin startup

| Symptom | Check |
| --- | --- |
| Missing **KiCad Blocks Setup…** | Check that the Setup package is installed, enable the KiCad API and restart the editor. |
| No matching installer or editor modules | Check your processor, Python version and exact KiCad build against the package. |
| Missing **Blocks** menu | Confirm that the native extension and both KUA proxies were built for the installed KiCad package. |
| Preview reports a missing GAL factory | Check that both KUA proxies match the installed KiCad build. |
| Empty library | Check that the library folder is registered and contains `.kicad_block` directories. |
| PCB actions unavailable | Enable the PCB Editor API and check the block's stored layouts and the destination board's layers. |

For source builds and worker interpreter overrides, see the [developer guide](development/native-build.md).
