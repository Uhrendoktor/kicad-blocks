# Native Blocks workflow and migration plan

See [what a block means](block-concept.md) for the current command locations, data ownership and limitations. The [native screen inventory](../ui-inventory.md) maps each task to its implementation. The [gallery](../visual-evidence.md) distinguishes standalone wxWidgets captures from live KiCad drawings.

## Two places to work

**Select a placed facade to work on that instance.** Eeschema's persistent **Properties → Block** tab follows the canvas. For example, with X1 selected, switch its profile, inspect the resolved variant and layout, and choose **Apply**. **Actions → Open implementation** opens X1's resolved schematic. X2 can use the same library block with a different configuration. Neither operation requires opening the browser.

**Open the floating block library to work on definitions.** Search, create, place and manage registered library assets here. Browsing another record never retargets Properties. Selecting X2 never changes the browser search. **Actions → Show in library** explicitly locates the source, preserving the instance selection. After placement the new facade becomes the Properties target.

With the matching Eeschema overlay, press **E** over the symbol and choose **KiCad Blocks** in Symbol Properties. Review the applied fields or choose an action for this occurrence. The action accepts pending edits through KiCad's validation before closing the dialog. Cancel leaves the symbol unchanged.

Menu entries and canvas commands call the same actions. **Edit → Configure Block…** reveals Properties and focuses the form. Ordinary selection respects pane visibility. The single-symbol context menu offers block commands beside KiCad’s native actions. Use **Shift+right-click** for a compact list.

## Properties → Block

While a registered instance is selected, Blocks compares the current symbol fields and reference with its last snapshot every 900 ms. This catches edits, undo and redo that preserve the selected UUID. An unchanged snapshot skips library I/O. If KiCad rebuilt the grid, Blocks restores the missing summary rows without replacing the form. A changed field conflicts with a pending draft and disables **Apply** until **Revert**. Use **Actions → Refresh** to reread the library after external file changes.

Use **Block** for the editable fields. Hover a label to see its exact parameter name, type, default and description. **Source and pins** shows copyable paths, the revision, pins, applied parameter values, profiles and PCB files. **Actions → Reset parameters to defaults** stages a custom configuration and keeps the selected implementation and layout. **Actions** groups refresh, open, update, synchronization and report commands for the selected instance. **Apply** and **Revert** remain visible when the form scrolls. KiCad's existing grid stays available for ordinary symbol fields and geometry.

| Group | What the selected instance shows or does |
| --- | --- |
| Source | Reference, block name, sheet, local or shared path, version, available revision and last known source revision. Show **Unknown** if there is no trustworthy baseline. Offer Refresh, Show in library, Make local copy or Synchronize local copy as applicable. |
| Configuration | Named profile or Custom, implementation variant including the explicit default, and every declared parameter with its type, allowed values, description, default, effective value and reset. Show variable expressions alongside resolved values. |
| Implementation | Show the resolved file and scope of edits. Open the implementation or locate its definition in the browser. **Edit facade in Symbol Editor** targets the generated project symbol. The editor owns Save and Revert. |
| PCB | Selected layout and compatible alternatives, implementation links, port mapping, anchor and rotation. Open the stored board or review and apply it to a board copy. Keep placement inputs separate from saved facade fields. |
| Interface and checks | Inspect pin numbers, names, types and verified connections. Show missing or incompatible pins. Run recursive BOM and ERC for this occurrence and open reports. Interface definitions belong to the implementation. |

Use the [existing field semantics](../reference.md). A profile populates variant, typed parameters and layout together. A differing override makes the configuration custom. Preserve raw expressions. Empty variant means the declared default. An unknown explicit value stays visible with an inline error and never opens a substitute file. Open resolves the applied local copy first, then the exact shared record. Require Apply or Revert before actions that depend on pending edits.

### Selection and edits

- **Empty or unrelated selection** removes the Block controls and leaves KiCad's own properties alone. A selected sheet or circuit can still enable **Create block**.
- **One recognized facade** loads its live fields. Missing fields, ambiguous sources or broken local links show the exact problem and recovery action. Disable only operations whose targets or values cannot be verified.
- **Multiple items** clear single-instance editing. Offer a batch PCB review only for eligible block selections. Never pick the first item implicitly.
- **Selection, sheet, project or editor changes** invalidate outstanding reads immediately. Keep any unsaved draft bound to its original target until reverted or the editor closes. Restore it only on an exact match. If the underlying values changed, show a conflict before allowing another edit. Never apply on focus loss.
- **Apply** rechecks the target and original fields, validates the complete draft and writes changed fields in one checked IPC commit. Revert discards only the draft. On rejection drop the pending commit. Report a save failure after commit separately. Re-read after success, undo, redo or external edits.

### What “update” means

| Command | Scope and safety |
| --- | --- |
| Refresh | Re-read the live instance and its source. No design or library writes. |
| Update from Project Library | Compare placed and project pin names and electrical types side by side. Confirm before replacing the isolated embedded definition. Preserve identity, placement, pin IDs and custom fields. Reject incompatible geometry and stale reviews. |
| Synchronize local copy | Compare local and shared files with their common baseline. Show direction and conflicts per file before writing. Never pull over divergent local work. |
| Publish | From the browser, review shared library writes and the list of compatible placements to refresh or skip. Report publication and schematic refresh separately. KiCad undo cannot roll back library writes. |

**Tools → Update Block from Project Library…** also appears in Symbol Properties and the instance Actions menu. If multiple occurrences use the same project definition, Blocks lists the matching references and refuses the isolated replacement. Publishing has a separate path that scans matching symbols.

## Where each window goes

The [screen catalog](../../tests/ui_contract_catalog.json) and [dialog calls](../../tests/dialog_callsite_catalog.json) define the coverage to preserve. Group related tasks into the same editor surface.

| Existing window or prompt | Native destination |
| --- | --- |
| Legacy Task Hub | Blocks menu and context actions. Retire the duplicate launcher. |
| Functional Block Library, Place Functional Block chooser, Record picker | The floating browser offers search, a library tree, preview tabs, full details and Place. **Blocks → Library tools** includes a searchable block chooser for opening editors, with the selected library path shown in full. |
| Instance configuration, Open implementation chooser, Open PCB layout chooser | Properties for a placement. In the browser, use the displayed record's variant and layout selectors for library assets. |
| Manage Libraries | The browser's **Manage → Libraries…** action opens an editor-owned modeless wxWidgets table with add, create, change folder, unregister and set default. Environment overrides are fixed; unregister leaves files intact and the last root cannot be removed. |
| Create Block from Selection or Sheet | A short, editor-owned form showing the captured source, destination and derived pins. Support a selected circuit, a selected sheet or the active sheet. Validate before registering anything. |
| Implementations manager and Implementation details | Open **Manage → Implementations…** to start with a blank schematic, import a file or copy an existing circuit. Double-click to open a file. The base schematic remains accessible when a named implementation becomes the default. The table also offers rename, replacement, removal and the parameter editor. Parameter declarations use typed defaults and descriptions; saves check block identity, asset revision and manifest version, then revalidate all profiles. |
| PCB Layout Manager and Add PCB layout | **Manage → PCB layouts…** lists stored boards, their implementation links and file names. Double-click to open the selected PCB. Add from a blank or existing board, assign implementations, set the default or remove a layout. Every mutation uses the validated manifest transaction and revalidates the captured block identity/revision; a newly added board opens in PCB Editor. |
| Profile manager | The browser's **Manage → Profiles…** action adds, edits and removes named profiles for blocks with parameters, variants or layouts. A single form collects the profile name, description, implementation variant, typed parameter overrides and PCB layout. Changes validate against the current block schema and reject stale block identity, asset revision or manifest version. Existing placed instances retain their current fields if a profile is later removed. |
| Single and batch layout prompts | Map each instance’s ports, anchor and rotation. Review the combined table and output path before writing. Create a separate board copy. Continue placement in PCB Editor. |
| Facade and pin geometry | Open the generated project symbol in KiCad with the matching KUA overlay. The searchable pin table displays and edits X/Y/angle/length in `KBlocks.kicad_sym` with a SHA-256 precondition. Save or revert in the Symbol Editor before editing the catalog elsewhere. When the editor closes, Blocks compares the saved project definition and offers the normal conflict-checked publish for an unchanged shared source. On the matching overlay the Symbol Editor’s **Blocks** menu provides Save and Revert for the project facade. |
| Errors, confirmations and reports | Inline field errors, editor-owned confirmations for destructive or wider changes, and a reusable results view with paths to reports. |
| KiCad editors and file choosers | Activate the exact native document. Use parented system file and directory pickers. Cancel leaves the draft and files untouched. |

## Editor integration

The browser floats by default and can be docked. The library tree includes every registered root. Selecting a folder clears the previous block so placement cannot reuse a hidden selection. Each drawing has its own GAL view and camera.

On the exact Eeschema overlay, the **KiCad Blocks** page in Symbol Properties uses the dialog constructor’s UUID. An action accepts the dialog through its normal OK handler, then checks the active sheet and selects that occurrence before dispatch. The ordinary Properties panel remains available for draft editing.

**Preferences → Manage KiCad Blocks Libraries** uses KiCad’s native library action ID to locate the insertion point. The project manager receives this addition while the schematic extension is loaded. Closing the editor removes its menu entries.

Shift+right-click uses Eeschema’s symbol-only point selection. An ambiguous hit uses KiCad’s chooser. A miss cannot reuse an unrelated selected block. This does not provide generic picking across other object types.

## Release evidence

See [platform acceptance](../platform-acceptance-matrix.md) for executable checks and desktop gaps.
