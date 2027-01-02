# KiCad Blocks

Turn a circuit selection or a hierarchical sheet into a reusable block. Place it as a symbol, wire its pins in KiCad and open the schematic behind it to edit the circuit. Each placement can have its own parameters, implementation and PCB layout.

[Install](docs/getting-started.md) · [First block](docs/tutorials/first-block.md) · [Documentation](docs/README.md) · [Screenshots](docs/visual-evidence.md) · [STUSB4500 example](examples/stusb4500/README.md)

[![Block library with connections, parameter defaults and linked designs](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png)](docs/visual-evidence.md)

The browser above shows the native test host. The [live KiCad example](docs/visual-evidence.md#live-gal-preview-check) shows the ECC83 [facade](docs/live-kicad/facade-dock.png), [schematic](docs/live-kicad/schematic-editor.png) and [routed board](docs/live-kicad/pcb-dock.png) in an earlier build.

## Install

**KiCad Blocks Setup** uses the same steps on Windows, macOS and Linux. First check that a Setup ZIP is available for your KiCad build and processor.

1. In KiCad’s project manager, open **Plugin and Content Manager → Install from File…** and select the Setup ZIP without extracting it.
2. Enable the KiCad API under **Preferences → Plugins**. In PCB Editor, choose **Tools → External Plugins → KiCad Blocks Setup…**.
3. Choose **Install**, save your work and close all KiCad windows. Wait for confirmation, then reopen KiCad.

**Available build** — [Download KiCad Blocks Setup for Ubuntu 26.04 x64](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53318121805/artifacts/18473259720) for KiCad Nightly `202612241626+984d9ebb91~194~ubuntu26.04.1` and Python 3.14.4. Other desktops still need matching native builds. See the [installation guide](docs/getting-started.md) for availability, updates and removal.

## Work in KiCad

| Task | Where to start |
| --- | --- |
| [Add a library](docs/how-to/git-libraries.md) | **Preferences → Manage KiCad Blocks Libraries**. Link a folder or install a Git repository and its dependencies. |
| [Create a block](docs/how-to/create-and-place.md) | **Tools → Create Block from Selection or Sheet…**. Select a circuit with named labels, select one sheet or clear the selection to use the open sheet. |
| [Draw its symbol](docs/how-to/publish-and-sync.md#draw-a-facade-in-symbol-editor) | Choose **Edit facade** in the library preview. Draw lines and arcs and move pins in Symbol Editor. Save to the project and publish to share. |
| [Browse and place](docs/how-to/create-and-place.md) | **View → Functional Block Library** or **Place → Functional Block…**. Search across libraries and double-click a block. |
| [Configure an instance](docs/how-to/configure.md) | Select it in **Properties → Block** or press **E** over the symbol. **KiCad Blocks** opens instance actions. **Pin Functions** and **Pin Map** let you pick pins on the drawing. |

KiCad’s ordinary ERC and BOM see the [facade and its pins](docs/explanation/block-concept.md). Use [recursive reports](docs/how-to/nesting-and-validation.md) to include the internal circuit. [Applying a PCB layout](docs/how-to/pcb-layouts.md) writes a separate board copy.

[Contribute](docs/contributing.md) · [Source map](native/README.md) · [Report an issue](https://github.com/Uhrendoktor/kicad-blocks/issues) · [CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) · [MIT license](LICENSE)
