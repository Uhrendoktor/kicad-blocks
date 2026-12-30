# UI review and interaction contract

This page is the working design review for the KiCad Blocks desktop UI. It is intentionally explicit about what has and has not been verified. A visually consistent button is not considered complete unless its action is proven against the real editor state and its failure modes are tested.

## Information hierarchy

Dialogs should present, in this order:

1. The task and the object being changed.
2. The fields and actions required to complete that task.
3. Essential consequences or constraints that can prevent data loss or explain a choice.
4. Secondary guidance in keyboard/focus-accessible tooltips or a single subdued tip.

Do not repeat a block description in multiple panels, explain a field immediately below its own label, or show permanent instructions for actions that already have tooltips and keyboard bindings. Keep meaningful button text alongside semantic icons for primary actions. Tooltips supplement labels; they do not replace them.

Every modal must support Escape/cancel where cancellation is safe, have a useful initial focus, and preserve the invoking editor context. Destructive or irreversible actions require a clear consequence and an appropriate confirmation.

## Density and visual hierarchy

The shared panels follow the compact slate treatment established in
`kicad-jlcpcb-interface`: restrained surfaces, a cool accent, quiet secondary
text, flat controls, and compact 29 px table rows. The reusable implementation
now lives in `kicad_blocks.theme` and `kicad_blocks.ui_components`: shared
spacing and typography tokens, semantic light/dark palettes (using an explicit override or KiCad's active color theme, with a platform-neutral light fallback), flat text tabs
with an active underline, and scrollbars that reveal their draggable thumb on
hover or movement. The Functional Block Library uses unbordered preview and
overview surfaces so hierarchy comes from spacing and typography rather than
nested outlines. Use one clear primary action, keep related secondary actions
in the same toolbar, and expose details only where they support the current
task. Preserve KiCad's active color theme, keyboard access, and semantic UI
contracts.

## Window inventory and design decisions

The [inventory](ui-inventory.md) lists the available editors. Use [the dialog inventory](dialog-inventory.md) to trace a file chooser, confirmation or result back to its caller.

Open **Blocks → Browse and place blocks**. The floating window should show registered library folders, search, a selected block, four notebook tabs and a visible Place button. Check both themes and constrained width. A filtered-out selection must not retain an enabled Place button.

With a block under the cursor, press **E**. Check the KiCad Blocks tab, including the reference, source and applied values. Repeat with an ordinary symbol and verify the tab is absent. Accept an action after editing another property, then try cancellation and an invalid field. Verify KiCad validation and Undo.

Check [desktop coverage](platform-acceptance-matrix.md) and [current screenshots](visual-evidence.md) before release.
