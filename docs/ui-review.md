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

Use native wxWidgets controls, system fonts and KiCad's active appearance. Keep the search and library folders on the left. The right side needs space for the drawing and the active source selector. Keep navigation on the canvas. Verify wheel zoom, middle-button pan and double-click fit on each drawing. Hide controls that do not apply to the current tab. The action row stays visible when browsing a long list or scrolling through Details.

Use the same action names in the browser, menu and Properties. Show both the setting name and its actual symbol field in the KiCad Blocks tab. Long field values should be available by scrolling or copying from Source and pins.

Check each list with a single row and at a narrow width. Primary commands and Close should share one row. Check **Ctrl+F** on a short list, filter for a value in the second row, then use **Ctrl+C** to verify the copied row. Right-click to copy a single field. Confirm that **More** protects the base schematic and registrations set by the environment.

## Dependency editor

Double-click a registered library. Check a local folder and a tagged Git dependency in the same table. Edit the local requirement to exclude its version. The form should stay open and explain the mismatch. Correct it and verify that the TOML tab reflects the edit. Type an incompatible requirement there and return to the table. Both save actions should be disabled. **Show line** should open the underlined declaration without discarding other edits.

Check that **Ctrl+Space** offers a version for a folder and omits Git selectors. The native Scintilla editor uses Pygments for colours and TOML Kit to preserve comments on field edits. Both views use the package manager’s validators. Network access and full graph checks belong to the install worker.

## Window inventory and design decisions

The [inventory](ui-inventory.md) lists the available editors. Use [the dialog inventory](dialog-inventory.md) to trace a file chooser, confirmation or result back to its caller.

Open **Place → Functional Block…**. Verify that **View → Functional Block Library** brings back the same browser. The floating window should show registered library folders, search, a selected block, four notebook tabs and a visible Place button. Check both themes and constrained width. A filtered-out selection must not retain an enabled Place button.

With a block under the cursor, press **E**. Check the KiCad Blocks tab, including the reference, source and applied values. Repeat with an ordinary symbol and verify the tab is absent. Accept an action after editing another property, then try cancellation and an invalid field. Verify KiCad validation and Undo.

On **Pin Functions** and **Pin Map**, test selection in both directions. Check a sorted pin table, a pin without alternates, multiple map columns and a footprint row. After zooming and panning, double-click a pin to edit its assignment. Verify that Cancel discards the edited grid and OK participates in native validation and Undo. Repeat with an ordinary symbol to check that no block view appears.

Check [desktop coverage](platform-acceptance-matrix.md) and [current screenshots](visual-evidence.md) before release.
