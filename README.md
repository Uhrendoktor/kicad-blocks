# KiCad Blocks

Turn a circuit selection or a hierarchical sheet into a reusable block. Place it as a symbol, wire its pins in KiCad and open the schematic behind it to edit the circuit. Each placement can have its own parameters, implementation and PCB layout.

[Install](docs/getting-started.md) · [First block](docs/tutorials/first-block.md) · [Documentation](docs/README.md) · [Screenshots](docs/visual-evidence.md) · [STUSB4500 example](examples/stusb4500/README.md)

The ECC83 example shows the schematic preview beside the selected instance’s Properties panel. Switch tabs to inspect the [facade](docs/live-kicad/facade-dock.png) or [routed board](docs/live-kicad/pcb-dock.png).

[![KiCad displaying the ECC83 push-pull schematic and the settings for X1](docs/live-kicad/schematic-editor.png)](docs/visual-evidence.md#live-gal-preview-check)

## Install

For **Ubuntu 26.04 x86_64**, install with one command: `curl -fsSL https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/main/scripts/install_linux.sh | bash`. KiCad must already be installed. The installer checks the exact supported KiCad build and all native/Python build prerequisites together, then builds and installs the extension. It does **not** install KiCad or any dependencies; missing requirements are listed for the user to install manually. See the [installation guide](docs/getting-started.md) for details.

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
