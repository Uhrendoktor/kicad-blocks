# KiCad Blocks documentation

Start with [KiCad Blocks Setup](getting-started.md) in the Plugin and Content Manager, then [create and place your first block](tutorials/first-block.md). For a worked example, open the [STUSB4500 circuit](../examples/stusb4500/README.md).

## Work with blocks

| I want to… | Guide |
| --- | --- |
| Understand what a placed symbol shares with its library | [Block ownership and native commands](explanation/block-concept.md) |
| Install a Git library, link a folder or update pinned versions | [Library dependencies](how-to/git-libraries.md) |
| Reuse a circuit selection or sheet, browse libraries and place symbols | [Create and place](how-to/create-and-place.md) |
| Choose a variant, edit parameters or assign pins | [Configure an instance](how-to/configure.md) |
| Draw a facade, publish changes or synchronize a project copy | [Edit, publish and synchronize](how-to/publish-and-sync.md) |
| Connect nested blocks, validate a library or generate recursive reports | [Nesting, BOM and ERC](how-to/nesting-and-validation.md) |
| Store a board or apply a layout to a project copy | [PCB layouts](how-to/pcb-layouts.md) |

## Reference

- [Actions, fields and file formats](reference.md)
- [Architecture and data model](explanation/architecture.md)
- [Supported environments and limitations](explanation/compatibility.md)
- [Screenshots and live KiCad previews](visual-evidence.md)
- [Troubleshooting](getting-started.md#troubleshoot-plugin-startup) and [changelog](../CHANGELOG.md)

## Development

- [Build the native extension (developers)](development/native-build.md)
- [Source map](../native/README.md) and [contribution checks](contributing.md)
- [UI review](ui-review.md) and [platform acceptance](platform-acceptance-matrix.md)
- Generated [screen inventory](ui-inventory.md) and [dialog call sites](dialog-inventory.md)
