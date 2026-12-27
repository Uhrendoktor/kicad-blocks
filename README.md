# KiCad Blocks

Turn selected schematic circuit items or a hierarchical sheet into a reusable circuit. Place a standard KiCad symbol in each project and keep the editable schematic, variants and PCB layouts together in a shared library.

[Install](docs/getting-started.md) · [First block](docs/tutorials/first-block.md) · [Screenshots](docs/visual-evidence.md) · [STUSB4500 example](examples/stusb4500/README.md) · [Documentation](docs/README.md)

The docked native browser is a catalog and placement surface for library search, block details and workflow actions. It does **not** embed an interactive native block-preview canvas. The current **Edit…** action hands off to the separate management workflow; it is not an embedded preview. A complete in-dock preview still requires KiCad-owned GAL-backed factories for facade symbols, hierarchical schematic implementations and PCB layouts. Do not treat screenshots or CLI-exported SVG/PNG images as an interactive preview.

<a href="docs/visual-evidence.md">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png">
    <img src="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png" alt="Native wxWidgets Blocks library browser and KiCad Properties pane; no embedded GAL preview canvas yet" width="1024">
  </picture>
</a>

## Choose an integration

| To use | Install | Open in Eeschema |
| --- | --- | --- |
| The native **Blocks** menu and browser | [KUA C++ and Python extension](docs/getting-started.md#build-the-kua-extension) built for your exact KiCad and wxWidgets build | **Blocks → Browse and place blocks** |
| KiCad’s external plugin toolbar | [IPC plugin](docs/getting-started.md#install-the-ipc-plugin) in KiCad’s managed Python environment | **Browse and Place Functional Blocks** |

Choose one. Both use the same libraries and require KiCad IPC for editor operations. The [loading guide](docs/getting-started.md#what-kicad-loads) explains the shared library, embedded Python and worker.

The full IPC integration tests target **KiCad 10.99 nightly on Linux x86_64 with CPython 3.12**. See [compatibility and test coverage](docs/explanation/compatibility.md) for other environments and the limits of schematic placement.

## Use a block

1. Select circuit items (including a component and named net labels), select one hierarchical sheet, or clear the selection to use the open sheet. Choose **Create Block from Selection or Sheet**.
2. Find the new block in the browser and choose **Place block**. On the tested nightly, Eeschema selects the facade at the active sheet’s center. Use **Move** to position it.
3. [Configure the instance](docs/how-to/configure.md) to choose a variant, profile, parameters or stored layout. [Publish revisions](docs/how-to/publish-and-sync.md) to share changes.

KiCad’s project ERC and BOM see the facade and its pins. Use [recursive checks and BOM](docs/how-to/nesting-and-validation.md) to include the stored implementation. [Applying a PCB layout](docs/how-to/pcb-layouts.md) writes a separate board copy.

[Contribute](docs/contributing.md) · [Report an issue](https://github.com/Uhrendoktor/kicad-blocks/issues) · [CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) · [MIT license](LICENSE)
