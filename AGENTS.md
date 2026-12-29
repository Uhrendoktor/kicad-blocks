# KiCad Blocks — agent contract

Read this file before changing product code, tests, workflows or acceptance documentation. [Issue #1](https://github.com/Uhrendoktor/kicad-blocks/issues/1) is the durable MVP/behavior ledger. Use [the UI review](docs/ui-review.md), [compatibility guide](docs/explanation/compatibility.md) and [platform acceptance matrix](docs/platform-acceptance-matrix.md) for detailed requirements and evidence.

## KiCad capability boundary

- Use documented, supported KiCad schematic/PCB IPC operations. Current Place Block behavior inserts the facade at the active sheet center, focuses and selects it; the user then uses KiCad's native Move operation. Do not describe this as cursor-attached placement until Eeschema exposes and the integration validates a supported interactive-move API.
- Edit Facade edits the project-local pin layout/catalogue; do not describe it as the native Symbol Editor. Do not call unstable `KiCad.run_action()` unless the exact request handler exists in the target editor and addresses the required library item.
- Never synthesize global keyboard input, mutate foreign native window IDs, or add X11/Wayland/OS-specific production fallbacks. **Production visual UI belongs exclusively in the KUA C++/wxWidgets extension. Do not create or launch Tk/Tcl windows from the native entrypoint, worker, or any normal installed workflow.** When KiCad lacks an operation, state the exact API gap and leave the acceptance requirement open.
- A mocked helper, keypress simulation or source-text assertion is not end-to-end evidence. Exercise the production dispatcher and real Eeschema/PCB process for workflows that depend on editor state.

## Shared UI and data rules

- Reuse KUA-owned wxWidgets theme, geometry, button, tooltip, native file-dialog and window helpers. Avoid dialog-specific conventions, duplicate controls and ornamental UI. Construct controls before measuring geometry; primary actions must be visible at supported display sizes.
- Do not use Tk, ttk, wxPython, GTK or a replacement Python UI framework. Python supplies copied form models and domain results; C++ owns native controls, dialogs, file choosers, confirmations, focus, parenting and event-loop behavior.
- Keep IPC workers headless. They return bounded structured results/errors/choice models to the active KUA editor and never show a dialog, spawn a UI process, or call the legacy visual dispatcher.
- Make the default implementation explicit and editable. An empty `KB_VARIANT` resolves to that default; an unknown explicit selector is an error. Preserve PCB layout metadata when editing/renaming implementations. Every stored PCB layout belongs to at least one implementation; there is no unlink option.
- PCB layout creation must provide the full choose/create, save-to-block, list-refresh and open workflow. Validate generated boards with KiCad CLI or IPC, not string checks alone.

## Create Block from selection or sheet

Test the registered `create-block` action through the production dispatcher. Cover a real hierarchical-sheet selection and active child sheet; mixed component/label selections; symbol definitions, labels, facade pins and source-file preservation; and invalid/unsupported selections. Include component-only, label-only, empty, mixed sheet/circuit, missing UUID/path/embedded symbol, typed-selection failure and registration-failure cases. Invalid operations must not leave partial blocks. Validate hand-written hierarchy fixtures with `kicad-cli sch export svg` before starting IPC; keep root sheet-instance metadata only in the root schematic.

## Verification

Run the relevant unit/contract tests, compile and lint checks, documentation validators, KiCad CLI/IPC checks, and real editor GUI tests. Regenerate and inspect production screenshots in light and dark themes at normal and constrained sizes. State exactly what CI proves and what still requires an interactive desktop check.

Generated inventories are outputs: update their source catalogs, then validate them with `python scripts/dialog_callsite_inventory.py --check` and `python scripts/generate_ui_inventory.py --check`. Follow [contribution validation](docs/contributing.md) for the full check sequence.
