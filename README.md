# KiCad Blocks

Turn selected schematic circuit items or a hierarchical sheet into a reusable circuit. Place a standard KiCad symbol in each project and keep the editable schematic, variants and PCB layouts together in a shared library.

[Install](docs/getting-started.md) · [First block](docs/tutorials/first-block.md) · [Screenshots](docs/visual-evidence.md) · [STUSB4500 example](examples/stusb4500/README.md) · [Documentation](docs/README.md)

The KUA-native browser shows registered blocks and their implementation choices. Use **Libraries…**, **Implementations…**, **PCB layouts…** and **Profiles…** to manage library roots and a block's variants, typed parameters, stored boards and named configurations. Native preview and exact facade editing are being integrated only as their KUA APIs become available.

<a href="docs/visual-evidence.md">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png">
    <img src="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png" alt="Native block browser showing the Buck Converter interface, schematic and placement controls" width="810">
  </picture>
</a>

## Install

Install the **KUA C++ and Python extension** built for your exact KiCad and wxWidgets build. It is the sole supported user-facing integration: **Blocks → Browse and place blocks** opens the native dockable browser. The legacy external IPC plugin is not required and is not the UI fallback; its remaining Tk workflows are being retired as their native equivalents land.

The [loading guide](docs/getting-started.md#what-kicad-loads) explains the native extension, embedded Python and the private headless document-operation worker.

The full IPC integration tests target **KiCad 10.99 nightly on Linux x86_64 with CPython 3.12**. See [compatibility and test coverage](docs/explanation/compatibility.md) for other environments and the limits of schematic placement.

## Use a block

1. Select circuit items (including a component and named net labels), select one hierarchical sheet, or clear the selection to use the open sheet. Choose **Create Block from Selection or Sheet**.
2. Find the new block in the browser and choose **Place block**. On the tested nightly, Eeschema selects the facade at the active sheet’s center. Use **Move** to position it.
3. [Configure the instance](docs/how-to/configure.md) to choose a variant, profile, parameters or stored layout. [Publish revisions](docs/how-to/publish-and-sync.md) to share changes.

KiCad’s project ERC and BOM see the facade and its pins. Use [recursive checks and BOM](docs/how-to/nesting-and-validation.md) to include the stored implementation. [Applying a PCB layout](docs/how-to/pcb-layouts.md) writes a separate board copy.

[Contribute](docs/contributing.md) · [Report an issue](https://github.com/Uhrendoktor/kicad-blocks/issues) · [CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) · [MIT license](LICENSE)
