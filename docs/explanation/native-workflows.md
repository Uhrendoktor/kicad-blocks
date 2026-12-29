# Native Blocks workflow and migration plan

This page tracks the [KUA migration](https://github.com/Uhrendoktor/kicad-blocks/issues/70) and [mixed C++/Python architecture](https://github.com/Uhrendoktor/kicad-blocks/issues/72). The native entry point routes all schematic menu actions and PCB placement through editor-owned wxWidgets controls. The worker returns data for creation, batch layout review and reports. The [gallery](../visual-evidence.md) distinguishes standalone wx tests from historical Tk captures. The sections below also describe acceptance goals that require live-editor verification.

## Two places to work

**Select a placed facade to work on that instance.** Eeschema's persistent **Properties → Block** tab follows the canvas. For example, with X1 selected, switch its profile, inspect the resolved variant and layout, and choose **Apply**. **Actions → Open implementation** opens X1's resolved schematic. X2 can use the same library block with a different configuration. Neither operation requires opening the browser.

**Open the Blocks dock to work on definitions.** Search, create, place and manage registered library assets here. Browsing another record never retargets Properties. Selecting X2 never changes the browser search. **Actions → Show in library** explicitly locates the source, preserving the instance selection. After placement the new facade becomes the Properties target.

Menu entries and canvas commands call the same actions. **Configure selected instance** reveals Properties and focuses the form. Ordinary selection respects pane visibility. Use **Shift+right-click** for the selected block's commands.

## Properties → Block

While a registered instance is selected, Blocks compares the current symbol fields and reference with its last snapshot every 900 ms. This catches edits, undo and redo that preserve the selected UUID. An unchanged snapshot skips library I/O. If KiCad rebuilt the grid, Blocks restores the missing summary rows without replacing the form. A changed field conflicts with a pending draft and disables **Apply** until **Revert**. Use **Actions → Refresh** to reread the library after external file changes.

Use **Block** for the editable fields. Hover a label to see its exact parameter name, type, default and description. **Source and pins** shows copyable paths, the revision, pins, applied parameter values, profiles and PCB files. **Actions → Reset parameters to defaults** stages a custom configuration and keeps the selected implementation and layout. **Actions** groups refresh, open, update, synchronization and report commands for the selected instance. **Apply** and **Revert** remain visible when the form scrolls. KiCad's existing grid stays available for ordinary symbol fields and geometry.

| Group | What the selected instance shows or does |
| --- | --- |
| Source | Reference, block name, sheet, local or shared path, version, available revision and last known source revision. Show **Unknown** if there is no trustworthy baseline. Offer Refresh, Show in library, Make local copy or Synchronize local copy as applicable. |
| Configuration | Named profile or Custom, implementation variant including the explicit default, and every declared parameter with its type, allowed values, description, default, effective value and reset. Show variable expressions alongside resolved values. |
| Implementation | Show the resolved file and scope of edits. Open the implementation or locate its definition in the dock. **Edit facade in Symbol Editor** targets the generated project symbol. The editor owns Save and Revert. |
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
| Update this instance | Preview the selected reference, source revision, facade and field differences. Preserve identity, annotation, transform, pin IDs, wiring, local link and valid overrides. Block incompatible pin changes and unresolved overrides. Confirm and commit once, then verify the result after reopening. |
| Synchronize local copy | Compare local and shared files with their common baseline. Show direction and conflicts per file before writing. Never pull over divergent local work. |
| Publish | From the dock, review shared library writes and the list of compatible placements to refresh or skip. Report publication and schematic refresh separately. KiCad undo cannot roll back library writes. |

The current publication path scans all matching symbols. **Update this instance** must never call that path. If a shared embedded definition or repeated sheet would change additional occurrences, disable the single-instance write and list the affected occurrences for a separately confirmed project update. Prove isolation by saving and reopening a design containing two instances before enabling this command.

## Where each window goes

The [screen catalog](../../tests/ui_contract_catalog.json) and [dialog calls](../../tests/dialog_callsite_catalog.json) define the coverage to preserve. Group related tasks into the same editor surface.

| Existing window or prompt | Native destination |
| --- | --- |
| Legacy Task Hub | Blocks menu and context actions. Retire the duplicate launcher. |
| Functional Block Library, Place Functional Block chooser, Record picker | The dock offers search, results, full details and Place. **Blocks → Library tools** includes a searchable block chooser for opening editors, with the selected library path shown in full. |
| Instance configuration, Open implementation chooser, Open PCB layout chooser | Properties for a placement. In the dock, use the displayed record's variant and layout selectors for library assets. |
| Manage Libraries | The browser's **Manage → Libraries…** action opens an editor-owned modeless wxWidgets table with add, create, change folder, unregister and set default. Environment overrides are fixed; unregister leaves files intact and the last root cannot be removed. |
| Create Block from Selection or Sheet | A short, editor-owned form showing the captured source, destination and derived pins. Support a selected circuit, a selected sheet or the active sheet. Validate before registering anything. |
| Implementations manager and Implementation details | Open **Manage → Implementations…** to start with a blank schematic, import a file or copy an existing circuit. Double-click to open a file. The base schematic remains accessible when a named implementation becomes the default. The table also offers rename, replacement, removal and the parameter editor. Parameter declarations use typed defaults and descriptions; saves check block identity, asset revision and manifest version, then revalidate all profiles. |
| PCB Layout Manager and Add PCB layout | **Manage → PCB layouts…** lists stored boards, their implementation links and file names. Double-click to open the selected PCB. Add from a blank or existing board, assign implementations, set the default or remove a layout. Every mutation uses the validated manifest transaction and revalidates the captured block identity/revision; a newly added board opens in PCB Editor. |
| Profile manager | The dock's **Manage → Profiles…** action adds, edits and removes named profiles for blocks with parameters, variants or layouts. A single form collects the profile name, description, implementation variant, typed parameter overrides and PCB layout. Changes validate against the current block schema and reject stale block identity, asset revision or manifest version. Existing placed instances retain their current fields if a profile is later removed. |
| Single and batch layout prompts | Map each instance’s ports, anchor and rotation. Review the combined table and output path before writing. Create a separate board copy. Continue placement in PCB Editor. |
| Facade and pin geometry | Open the generated project symbol in KiCad with the matching KUA overlay. The searchable pin table displays and edits X/Y/angle/length in `KBlocks.kicad_sym` with a SHA-256 precondition. Save or revert in the Symbol Editor before editing the catalog elsewhere. When the editor closes, Blocks compares the saved project definition and offers the normal conflict-checked publish for an unchanged shared source. Programmatic Save and Revert remain open in [KUA #31](https://github.com/Uhrendoktor/kicad-unstable-api/issues/31). |
| Errors, confirmations and reports | Inline field errors, editor-owned confirmations for destructive or wider changes, and a reusable results view with paths to reports. |
| KiCad editors and file choosers | Activate the exact native document. Use parented system file and directory pickers. Cancel leaves the draft and files untouched. |

## What changes with KUA

The separate IPC client could issue commands but had no persistent place in the editor to follow selection, host controls or share a live tool. This explains the pickers, repeated prompts and separate configuration window. The duplicate task hub and free-text mapping prompts were UI choices. Local copies, conflict detection, separate implementations and non-destructive board copies are product safeguards and stay.

Extend the [existing integration](architecture.md#native-ui-and-python-service-boundary) in this order. Each step retires the corresponding KUA-to-Tk route once the real editor passes its checks.

1. **One selection and configuration service.** Extract validation from the Tk callback. Share it across both front ends and the IPC worker. Use copied project, document, sheet instance path and symbol UUID plus source identity, revision and original fields. Resolve from live data, never translated grid labels, a browser index or a saved-file approximation. Coalesce reads and discard late replies. Keep blocking IPC off the editor thread.
2. **Editable Properties and navigation.** Mount one revocable page in KiCad's Properties panel. If the pinned SDK lacks a safe slot, add generic page registration in KUA. Preserve KiCad's grid parent and panel identity. Disconnect events and release only extension-owned controls on reset. Deliver Apply, Revert and Open first, then scoped update, local operations, checks and PCB review.
3. **Check the dock and creation flow.** Test the headless creation, profile and batch PCB reviews through the native forms. Check that the selected facade and the catalog item open the same project symbol. Verify save, close, external edits and publishing separately.
4. **Replace rendering and tool workarounds as capabilities land.** Require isolated KiCad GAL views for facade, multi-sheet schematic and PCB with pan, zoom and fit. Preserve the active viewport, selection and undo stack. Offer hover and context actions only on a verified hit. Keep ordinary KiCad input untouched. Retain page-centre placement and normal Move until a supported schematic tool can snap, confirm, cancel cleanly and undo in one step. Verify PCB move and exact Symbol Editor targeting independently.
5. **Retire compatibility UI.** Run every mapped action with Tk unavailable in the installed KUA extension. Drop the separate IPC plugin manifest/action scripts and Tk dependencies from the supported package when native feature parity and exact-build acceptance are met. Keep one KUA extension entry point; retain only a private headless document-operation worker where KiCad IPC still requires another process.

### Remaining KiCad and KUA integration gaps

| Capability | Current behavior | Remaining work |
| --- | --- | --- |
| Native preview factories | [Linux live captures](../visual-evidence.md#live-gal-preview-check) show all three drawings with the overlay in both KIFACEs. The editor smoke test checked shutdown. | Verify sheet switching and mouse interaction on representative multi-sheet designs and other platforms. |
| Native Properties | KUA’s [properties_slot](https://github.com/Uhrendoktor/kicad-unstable-api/blob/41aebd129755032fd934ee3a5e449f26efdf0f58/include/kicad_unstable_api/properties_slot.hpp) attaches the Block form alongside KiCad's grid. The live test checks both views of X1 and draft reversion. | The helper depends on KiCad's panel layout. Retest after host layout changes. |
| Native library chooser | The Blocks dock and searchable chooser list registered libraries. | KUA needs a provider for extension records in the built-in KiCad chooser. |
| Context and placement | Shift+right-click uses the existing selection. Placement inserts and selects the facade at sheet center. | Authoritative topmost canvas picking and an Eeschema interactive placement transaction with cancel and undo. |
| Facade editing | The overlay opens the exact project symbol and guards against switching with unsaved edits. Blocks checks the saved file on editor close. | Verify editing, saving, closing and publishing together on a desktop. KiCad owns Save and Revert. KUA lacks direct save notifications. |

Follow [KUA #31](https://github.com/Uhrendoktor/kicad-unstable-api/issues/31) for shared API gaps. Preserve the existing KiCad object ownership boundaries when adding these services.

## Release evidence

In a real Eeschema session, select X1 while browsing a different definition. Change a profile, verify one undo and redo, open its exact implementation, then check X2 and the reopened project. Repeat with a local copy, repeated sheets, stale replies, an invalid value, a changed source, cancellation and reset. Verify ordinary KiCad properties and hotkeys still work.

Capture the full editor with the dock, canvas selection and Block tab visible together. Include a narrow layout, a scoped update review, a conflict and PCB placement in light and dark appearances. Keep the [Linux live captures](../visual-evidence.md#live-gal-preview-check) tied to the exact pair of builds that produced them. Label standalone wx tests and legacy Tk captures separately. Link each capture to the workflow it demonstrates and keep behavioral checks independent of screenshots.
