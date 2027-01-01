# What a KiCad block means

**Place a circuit as one symbol. Wire its pins normally. Open the circuit behind it when you need to change it.** A block gives a reusable circuit a stable interface and an editable implementation. The symbol on the consuming schematic is an ordinary KiCad symbol. KiCad owns selection, movement, wiring, annotation and ordinary symbol properties.

For example, consider two instances of an amplifier. X1 and X2 can share the same four pins and library source. X1 can select a push-pull variant and its board while X2 keeps the default. Changing the bias field on X1 should leave X2 alone. Editing the shared schematic behind X1 has a wider scope. Make X1 local first if the circuit change belongs to this project alone.

## What lives where

| Object | What it owns | Where to work |
| --- | --- | --- |
| Library definition | Block identity, revision, interface, source schematics, optional board files, parameters, variants and profiles | Floating Functional Block Library and the native editors |
| Project catalog | Generated symbol definitions in `.kicad_blocks/KBlocks.kicad_sym` under the project root | Symbol Editor for appearance and pin geometry. Publish to share the result. |
| Placed instance | A symbol with its own item ID, reference, transform, fields and connected wires. The sheet path distinguishes occurrences. | Eeschema canvas, **E** and **Properties → Block** |
| Local implementation | An independent project copy under `.kicad_blocks/local/` and an association in `.kicad_blocks/instances.json` | Select the instance before opening, editing or synchronizing it |
| Physical output | A separate board copy and placement information produced from explicitly mapped layout assets | Review in the schematic editor, then open the output in PCB Editor |

The root hierarchical labels of an implementation define the external interface. An implementation can contain a sheet hierarchy or other blocks. For selected circuit items, named labels become interface pins. Wire endpoints alone cannot define a public interface. The [architecture](architecture.md) explains the extraction and dependency rules.

## Where the boundary matters

- **Reuse** keeps the implementation outside the consuming schematic. Creation copies source material into a library. Placement inserts one facade. It neither expands a group of components like a pasted design block nor adds a child sheet to the consuming project.
- **Electrical visibility** stops at the pins for KiCad's ordinary project operations. Standard ERC, BOM and netlist consumers see the facade. Blocks supplies separate recursive reports. A report does not flatten the project for simulation or board synchronization. The library dependency graph follows the saved default implementation.
- **Configuration** selects existing implementations, typed values and compatible layouts. Profiles collect those choices. Supported text substitutions have a limited scope. Changing a parameter cannot synthesize arbitrary circuitry or silently change wiring.
- **Editing** uses KiCad documents and their native Save and Revert behavior. The previews are read-only. Saving a shared schematic changes its file immediately. Publication records the revision, reconciles the interface and dependencies, and can refresh compatible placements. Schematic Undo cannot undo file publication.
- **Layout reuse** requires port mapping and a reviewed output destination. Applying a layout leaves the existing board intact. There is no continuous bidirectional link between a placed facade and a group of PCB objects.

## Workflow audit

These paths describe the [matching KUA build](../getting-started.md#enable-native-previews). The **Blocks** menu remains available as a command index. The editor integrations use registered action IDs, with a translated caption lookup if an ID is unavailable during startup. If an editor lacks an anchor, Blocks omits that shortcut.

| User intent | Entry point | Behavior and limits |
| --- | --- | --- |
| Register or choose libraries | **Preferences → Manage KiCad Blocks Libraries** | Available in Eeschema and its project manager while the Eeschema extension is loaded. Each registered root gets a folder. Removing a registration leaves the files intact. |
| Package a circuit | **Tools → Create Block from Selection or Sheet…** | Review named ports and destination. Use a circuit selection, a single hierarchical sheet or the open sheet with nothing selected. The source remains in place. |
| Find and inspect | **View → Functional Block Library** | Search across roots and switch between **Facade**, **Schematic**, **PCB** and **Details**. Source selectors change the preview. Browsing leaves the placed instance alone. |
| Place | **Place → Functional Block…** | Pick a block and press Enter, double-click it or choose **Place block**. The matching KUA host starts interactive placement with click, Escape and Undo. The IPC fallback inserts at sheet center and selects the symbol for Move. |
| Inspect or configure a placement | **E → KiCad Blocks** or **Edit → Configure Block…** | The dialog shows applied fields and actions for that exact symbol. An action accepts KiCad's edits through OK before continuing. Cancel leaves it alone. The editable configuration lives in **Properties → Block**, with Apply and Revert. |
| Choose a pin function or pad | **E → Pin Functions** or **E → Pin Map** | Pick a pin on the embedded symbol to select its row. Double-click to edit an available assignment. KiCad’s native grid, validation and undo own the change. A named pad map may affect other instances of the same symbol. |
| Edit the circuit behind a symbol | **Tools → Edit Block Implementation** or **E → KiCad Blocks → Open implementation** | Opens the applied variant in Eeschema, following a local association first. Save in Eeschema. Use **Show in block library** to change the definition instead. |
| Draw the symbol or move pins | **Edit facade** on the library preview or **E → KiCad Blocks → Edit facade in Symbol Editor…** | Use KiCad’s Symbol Editor. Save to the project, then review publication separately. Change pin names and electrical types at the source interface. |
| Update one symbol | **Tools → Update Block from Project Library…**, the **E** tab or **Properties → Actions** | Rechecks the catalog and connected pin geometry before replacing the embedded definition. The review compares placed and proposed pin names and electrical types. Shared definitions and incompatible changes require separate review. |
| Keep a private circuit | **E → KiCad Blocks → Manage Local Copy…** | Offers creation for a shared instance and synchronization for an existing local copy. The symbol retains its reference, item ID and wiring. |
| Check internals | **Inspect → Run Block ERC…** or **Tools → Generate Block BOM…** | Select one placed block to use its applied configuration. With no selection, use a library record. Project-wide native commands retain their usual scope. |
| Use a stored layout | **E → KiCad Blocks → Apply PCB layout…**, then **Place → Imported Block Layout…** in PCB Editor | Review ports, position, angle and destination. Open the resulting board copy before placing the imported group. Batch layout import stays under **Blocks → PCB layouts**. |

When KiCad opens its single-symbol context menu for a recognized block, Blocks can add configuration, implementation and update commands beside the corresponding symbol commands. **Shift+right-click** also opens a compact block menu. Other symbol types keep their ordinary workflow.

### Navigate the drawings

On each drawing, use KiCad's configured mouse controls. With default settings, turn the wheel to zoom and drag with the middle button to pan. Double-click the drawing or press **Home** with the canvas focused to fit it. Each tab keeps its own view. Choosing another source starts with a fresh fit. Use **Open schematic** or **Open PCB** to edit the file in KiCad.

## Which change reaches which object

| Operation | Scope | Safeguard |
| --- | --- | --- |
| Refresh | Reload a browser record or reread a selected symbol | Leaves design and library files unchanged |
| Apply or Revert | Commit instance fields or discard the draft | Revalidate the target and original fields. A changed source can invalidate a draft. |
| Update from Project Library | Replace the embedded facade of an isolated placement from the project catalog | Confirm the reviewed definition. Preserve placement, custom fields and pin identities. Reject other occurrences of the same symbol ID, repeated sheets, changed connection points and stale reviews. |
| Publish | Reconcile the shared source, project catalog and compatible placed facades | Confirm the wider scope. Incompatible placements need migration. Independent local implementations remain separate. |
| Synchronize | Compare a local copy with its shared source and their common baseline | Review file directions. Local-only changes can go upstream. Shared-only changes can come down. Divergent edits to the same file stop synchronization. |

### What still differs from a built-in KiCad object

KiCad stores an ordinary symbol. The extension supplies the meaning of its fields and the link to implementation files. A collaborator can read and wire the facade without Blocks, but needs the extension and the source library or local copy to work with the implementation. Keep the project catalog and local data with the project.

The block-specific form and review dialogs run alongside the host's property editor and update tools. The **E** page hands off to the staged form after validation. Using KiCad's generic symbol update does not perform the block review. There is no automatic project-wide migration for changed pins. A missing library, ambiguous instance or unresolved variant needs attention before editing. A standalone project manager cannot install these menus before Eeschema loads.

For evidence and remaining platform checks, see the [live gallery](../visual-evidence.md) and [acceptance matrix](../platform-acceptance-matrix.md). The implementation entry points are [editor menus](../../native/ui/editor/editor_menus.hpp), [Symbol Properties](../../native/ui/editor/symbol_page.hpp), [preview canvases](../../native/ui/library/preview.hpp), [command dispatch](../../native/bridge/extension.py) and [instance validation](../../native/kicad_blocks/instance.py).
