# Architecture and design model

KiCad Blocks separates a circuit's reusable implementation from the symbol that appears in a consuming project's schematic. This page explains that boundary and the consequences for variants, local copies, nested dependencies, and PCB layouts.

## Native UI and Python service boundary

The KUA native extension is the sole intended user-facing integration. It separates editor ownership, application logic and document operations:

- `native/browser.cpp` creates the **Blocks** menu and a KUA-tracked wxWidgets browser panel. The panel is attached to the editor's existing `wxAuiManager` as a movable, resizable, dockable pane. It also owns the modeless Library Manager and PCB Layout Manager tables, the native implementation/profile/parameter dialogs, prompt/file/directory/choice dialogs, confirmations, errors and the child control hosted in KiCad's existing Properties panel. Closing the browser hides it; editor reset detaches owned panes and controls before KUA reclaims the editor tree.
- `native/instance_panel.hpp` implements the staged selected-instance form using wxWidgets controls. The form and browser stay owned by the active editor; no Tk/Tcl top-level window or wxPython bridge is used.
- `native/extension.py` runs in the editor-scoped Python subinterpreter. It owns the filtered library-record snapshot, business-layer references and command orchestration. The native binding owns controls and the GUI-thread event loop. Only copied values, choice models and stable identifiers cross the C++/Python boundary.
- `native/ipc_worker.py` is a private, one-shot document-operation adapter for calls that must execute outside the editor GUI thread because KiCad must service its IPC request on that same thread. It rechecks active document path, hierarchy sheet instance, selected item UUIDs, block ID and library revision before side effects. Results/errors and native choice models return as bounded structured data for the owning editor to display; the worker creates no windows and calls no visual dispatcher.

The worker is not a general-purpose socket bridge, a second plugin or a UI process. It receives no native pointers or KUA handles. The Python package remains authoritative for block formats, repository operations, validation, variants, profiles, publishing, synchronization and PCB policy. The native layer owns every visual surface and the editor integration. Library registration, implementation variants, typed parameters, profiles and PCB layouts are managed with KUA-owned wxWidgets controls while Python retains the existing repository and manifest transactions. Facade editing remains gated on a player-scoped KUA Symbol Editor API: opening or reusing the Symbol Editor root does not target an exact library item. Native preview rendering is separately gated on the KUA preview-context provider and a Blocks consumer validation.

The legacy external IPC plugin remains only as a temporary compatibility package while feature parity is migrated. It is not the KUA UI fallback and is not the target architecture.

See the [native workflow and migration plan](native-workflows.md) for how the dock and Properties panel divide library and instance operations.


## Native preview boundary

The docked wxWidgets browser is a catalog/action surface: it lists library blocks, shows copied details and exposes workflow controls. It does not embed a GAL-backed symbol, schematic or PCB preview widget. The current **Edit…** action hands off to the separate management workflow; it must not be described as a preview embedded in the native dock.

A true in-dock preview must use KiCad-owned native widgets and their own model/view state, camera and lifetime. The required surfaces are the facade symbol, the hierarchical schematic implementation and the complete PCB layout. Each must preserve KiCad's native pan, zoom and fit behavior without changing the active editor's viewport, document, selection or undo state. The current KUA host does not expose the factories needed to create those preview surfaces under an extension-owned parent window, so this remains an integration gap.

Do not fill that gap with a screenshot, bitmap, CLI-exported SVG/PNG or a lookalike renderer. Such assets can document an example, but they are not an interactive native preview and cannot replace KiCad's GAL-backed widgets.

## Facade and implementation

A block has two main parts:

- The **facade symbol** is an ordinary KiCad library symbol. Its pins are the block's external electrical interface.
- The **implementation** is an editable hierarchical schematic tree stored in a shared `.kicad_block` library directory.

A block can be created from one of three sources:

- **Selected circuit items:** The designer selects component symbols, wiring/graphics and named labels on the active sheet. KiCad Blocks copies only those selected objects into a standalone schematic. At least one component symbol and one named label are required. Selected local/global labels are promoted to hierarchical labels so they become facade pins; local labels default to passive electrical type because ordinary local labels have no electrical shape. Existing typed global/hierarchical label shapes are retained. The extraction keeps the embedded library definitions for selected symbols and does not infer a public interface from wire endpoints.
- **Selected hierarchical sheet:** The selected sheet and its child sheets are copied into the library. Hierarchical labels on the copied root sheet define the facade pins; child-sheet labels remain internal.
- **Currently open sheet:** With an empty selection, the active sheet and its child-sheet hierarchy are copied as the implementation.

A hierarchical sheet symbol cannot be combined with ordinary selected circuit items. Each creation mode writes a new library asset; the source project remains unchanged.

A consuming project gets a combined `KBlocks.kicad_sym` catalog under `.kicad_blocks/` and a normal symbol instance in the schematic. The implementation tree is not inserted as a child sheet in that project.

## What the parent project sees

The facade is the boundary between the consuming project and the stored implementation.

Native project-level schematic ERC, netlist, and BOM see the facade symbol and its external pins. They do not automatically traverse the separately stored implementation. Use KiCad Blocks' recursive ERC and BOM actions to inspect the stored implementation and nested dependency tree.

This distinction is intentional: the project schematic stays compact and the library remains the source of the complete circuit. It also means the designer must validate the hidden implementation with the recursive tools and review that the facade accurately represents the intended external interface.

## Variants, profiles, and parameters

These concepts answer different questions:

- A **variant** chooses which complete schematic implementation is associated with a placed instance.
- A **profile** is a named preset that can select a variant, typed parameter overrides, and an optional PCB layout.
- A **parameter** is a declared typed value. Tokens in supported quoted implementation text fields can be expanded during recursive BOM/ERC processing.

A variant does not dynamically rewrite the parent schematic or automatically alter arbitrary nested instances. A parameter does not evaluate arbitrary expressions or change electrical connectivity. Parameters are metadata and supported text-token substitutions, not a general circuit simulator or schematic compiler.

The fields are stored on each placed facade, so two instances of the same library block can use different configurations.

## Shared libraries and local copies

The shared library is the source used to create and publish reusable blocks. Projects can register one or more shared library roots, then browse them from different projects.

A project can also convert one placed shared-library instance into a local copy. The local implementation is stored under `.kicad_blocks/local/` and linked to the facade's KiCad symbol KIID through project metadata. The facade, reference, position, and wiring remain associated with that instance.

Synchronization compares local and shared assets against a common baseline. One-sided changes can be published or pulled. Identical changes converge. Different changes to the same tracked file stop for deliberate resolution; the plugin does not attempt a graphical three-way schematic merge.

## Automatic block composition

Child blocks are ordinary facade symbols inside a parent's editable implementation. When opening an implementation, KiCad Blocks registers the facade catalog from all configured shared libraries so the designer can use Eeschema's normal **Add Symbol** command. The designer places a child facade and connects its pins with ordinary schematic wires and labels.

The saved schematic is the source of truth. On block creation, publish, local-copy creation or synchronization, and before recursive BOM/ERC export or registered-library validation, KiCad Blocks exports the implementation's KiCad XML netlist, recognizes each placed `KBlocks` facade by library symbol ID, and maps its manifest pin numbers to the actual net names. It derives reference, position, orientation, and connectivity from the schematic, then rebuilds the parent's dependency metadata. A pin with no net remains unconnected; pin names are never used to guess connectivity.

Removing a child facade removes its dependency the next time the parent is reconciled. Existing child occurrences retain their IDs when the child and reference remain the same. Missing or unresolved facades, reference or pin-interface mismatches, and dependency cycles are reported as errors. This mechanism does not add global labels, alter the designer's wiring, or create native hierarchical sheet symbols. The child implementation stays a separate, reusable library asset.

The library-wide dependency graph currently follows the default implementation. Named variants remain separate implementation files.

## PCB layouts

A block can contain multiple named PCB board files, optional KiCad project settings, and pin-to-net mappings. The default layout can be selected for the block; named variants can have their own associated layouts.

Applying a block layout maps the facade interface to board nets and merges supported board objects into a separate copy of the destination project board. The output is intentionally separate so the source board is not silently overwritten. The destination must already contain the layers required by the imported layout.

## When this model is a good fit

Use KiCad Blocks when a circuit should be shared as a library asset, represented by a normal symbol in each project, configured independently per instance, and maintained through explicit library/local synchronization.

Use native hierarchical sheets or KiCad's native Design Blocks when the design should remain inside the project and the native project-level tools should operate directly on its full hierarchy. These tools solve related but different problems.
