# KiCad Blocks

Turn selected schematic circuit items or a hierarchical sheet into a reusable circuit. Place a standard KiCad symbol in each project and keep the editable schematic, variants and PCB layouts together in a shared library.

Choose **Manage → Libraries… → Add from Git…** to install an external library and its dependencies. Use [`kicad-blocks.toml`](docs/how-to/git-libraries.md) to set the library version under `[package]` and record compatible versions under `[dependencies]`. For example, `power = { path = "../power", version = "1.2" }` links a sibling library and accepts versions from 1.2.0 up to 2.0.0, exclusive. Commit the generated lockfile.

[What a block means](docs/explanation/block-concept.md) · [Install](docs/getting-started.md) · [First block](docs/tutorials/first-block.md) · [Screenshots](docs/visual-evidence.md) · [STUSB4500 example](examples/stusb4500/README.md) · [Documentation](docs/README.md)

Choose **Place → Functional Block…** to place a circuit or **View → Functional Block Library** to search across libraries in a floating window. The [KUA host](docs/getting-started.md#enable-native-previews) shows **Facade**, **Schematic**, **PCB** and **Details** tabs. Manage folders in **Preferences → Manage KiCad Blocks Libraries** in Eeschema or its project manager while Eeschema is open.

Press **E** over a placed block and choose **KiCad Blocks** to configure the instance, review an update, manage a local copy, edit its facade, find its source or open its schematic and PCB. The **Pin Functions** and **Pin Map** tabs let you [pick pins on the symbol](docs/how-to/configure.md#edit-pin-assignments-on-the-symbol). Select the block on the sheet to keep its editable parameters visible in Eeschema’s **Properties** panel.

Choose **Create and edit facade in Symbol Editor** when making a block, or **Edit facade** under the library preview. [Draw lines and arcs, move pins and save](docs/how-to/publish-and-sync.md#draw-a-facade-in-symbol-editor) in [KiCad’s Symbol Editor](docs/live-kicad/symbol-editor-window.png). Publish when you want to share the drawing.

The ECC83 example shows the [Push-pull schematic](docs/live-kicad/schematic-dock.png) in the browser while X1 has a draft BIAS value in Properties. Switch views to inspect the [facade](docs/live-kicad/facade-dock.png) or [routed PCB layout](docs/live-kicad/pcb-dock.png).

[![KiCad displaying the ECC83 schematic preview beside the native Block form](docs/live-kicad/schematic-editor.png)](docs/visual-evidence.md#live-gal-preview-check)

## Install

Use the [KUA proxies](docs/getting-started.md#enable-native-previews) and **Blocks extension** compiled for the installed stock KiCad package and wxWidgets runtime. You can use the packaged editor binaries without rebuilding KiCad. Leave the legacy IPC toolbar plugin disabled.

The [loading guide](docs/getting-started.md#what-kicad-loads) explains the native extension, embedded Python and the private headless document-operation worker.

The full IPC integration tests target **KiCad 10.99 nightly on Linux x86_64 with CPython 3.12**. See [compatibility and test coverage](docs/explanation/compatibility.md) for other environments and the limits of schematic placement.

## Use a block

1. Select circuit items (including a component and named net labels), select one hierarchical sheet, or clear the selection to use the open sheet. Choose **Tools → Create Block from Selection or Sheet…**.
2. Expand a library in the floating browser and choose **Place block**. With the matching KUA Eeschema proxy, click to place the facade or press Escape to cancel. Hosts with only IPC placement insert at sheet center and select the symbol for **Move**.
3. [Configure the instance](docs/how-to/configure.md) to choose a variant, profile, parameters or stored layout. [Publish revisions](docs/how-to/publish-and-sync.md) to share changes.

KiCad’s project ERC and BOM see the facade and its pins. Use [recursive checks and BOM](docs/how-to/nesting-and-validation.md) to include the stored implementation. [Applying a PCB layout](docs/how-to/pcb-layouts.md) writes a separate board copy.

[Contribute](docs/contributing.md) · [Report an issue](https://github.com/Uhrendoktor/kicad-blocks/issues) · [CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) · [MIT license](LICENSE)
