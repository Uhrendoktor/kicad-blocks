# KiCad Blocks documentation

Start with [installation and loading](getting-started.md), then [create and place your first block](tutorials/first-block.md). The [screenshot gallery](visual-evidence.md) shows the integrations.

| Task | Guide |
| --- | --- |
| Understand block ownership, native commands and update scope | [Block concept and workflow audit](explanation/block-concept.md) |
| Build the native extension or inspect Python entry points | [What KiCad loads](getting-started.md#what-kicad-loads) |
| Link local folders, install Git libraries and lock revisions | [Library dependencies](how-to/git-libraries.md) |
| Create, place, configure or publish a block | [How-to guides](workflows.md) |
| Look up actions, fields, file formats or settings | [Feature reference](reference.md) |
| Understand facades, implementations and dependencies | [Architecture](explanation/architecture.md) |
| Check tested versions and limitations | [Compatibility](explanation/compatibility.md) |
| Inspect the USB-C example | [STUSB4500 example](../examples/stusb4500/README.md) |

## Development and acceptance

- [Contributing](contributing.md) and [changelog](../CHANGELOG.md)
- [Native workflow and migration plan](explanation/native-workflows.md) for the floating library browser, Properties panel and Symbol Properties tab
- [UI review](ui-review.md), [platform acceptance matrix](platform-acceptance-matrix.md), and [automated UI testing](explanation/ui-testing-architecture.md)

The compatibility guide is the concise product-facing summary. The platform matrix is the detailed requirement-to-code-to-test record; consult it when changing or reporting platform acceptance.

## Generated inventories

[UI inventory](ui-inventory.md) and [dialog inventory](dialog-inventory.md) are generated outputs, not source contracts. Do not load either full inventory for routine work; search only the relevant screen/action or inspect its source catalog:

- `tests/ui_contract_catalog.json` → `docs/ui-inventory.md`
- `tests/dialog_callsite_catalog.json` → `docs/dialog-inventory.md`

Edit the catalogs, then regenerate/check with `python scripts/generate_ui_inventory.py --check` and `python scripts/dialog_callsite_inventory.py --check`. See [UI testing architecture](explanation/ui-testing-architecture.md) for the contract and generation model.
