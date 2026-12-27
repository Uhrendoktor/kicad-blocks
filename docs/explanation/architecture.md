# Architecture and design model

KiCad Blocks separates a circuit's reusable implementation from the symbol that appears in a consuming project's schematic. This page explains that boundary and the consequences for variants, local copies, nested dependencies, and PCB layouts.

## Native UI and Python service boundary

The KUA integration keeps editor ownership, application logic, and KiCad IPC in separate layers:

- `native/browser.cpp` creates the **Blocks** menu and a KUA-tracked wxWidgets panel. The panel is attached to the editor's existing `wxAuiManager` as a movable, resizable, dockable pane. Closing the pane hides it; the menu action shows the same pane again. Editor reset detaches the pane before asking KUA to destroy the tracked window.
- `native/extension.py` runs in the editor-scoped Python subinterpreter. It owns the filtered library-record snapshot and business-layer references, while the native binding owns the actual controls. Only copied strings and stable identifiers cross the C++/Python boundary.
- `native/ipc_worker.py` runs one command in a separate process. The editor must keep servicing its own IPC server, so the GUI thread must not wait for a request to that server. Before applying a design change, the worker rechecks the active document path, hierarchy sheet instance, selected item UUIDs, block ID, and library revision.

The worker is not a general-purpose socket bridge and does not receive native pointers or KUA handles. The Python package remains the authority for block formats, repository operations, validation, variants, publication, and PCB policy. The native layer supplies the editor-owned UI and the narrow host integration required to invoke those operations safely.

## Native KiCad preview surfaces

The current docked wxWidgets browser is a native catalog and action surface; it does not yet host a symbol, schematic or PCB preview canvas. The **Manage block** action still hands off to the existing full management workflow. Do not treat that handoff or the current browser screenshot as evidence of an embedded native preview.

The intended preview is KiCad's existing GAL-backed widgets, not a Blocks-owned renderer. In particular, Eeschema's native `PANEL_SYMBOL_CHOOSER` constructs `SYMBOL_PREVIEW_WIDGET` for the selected symbol and updates it with the selected library ID, unit and body style. Blocks should embed that same widget through a KiCad-owned factory, alongside the native schematic design-block and PCB preview panels; it should not implement a separate symbol renderer. That stack owns a separate model copy, GAL canvas, painter and view; KiCad's native view controller handles mouse-wheel zoom, drag pan/zoom and platform gestures. The corresponding PCB widget must also render into a preview-owned board/view. Each preview needs its own camera and lifetime, and must leave the active editor's viewport, document, selection and undo state unchanged.

KUA now has a narrow exception for one existing exported PCB interface: it can create a native single-footprint preview panel with its own FPHOLDER board and GAL view, behind an opaque window handle. That panel is not a block preview. A facade symbol is a library symbol, the implementation may contain a hierarchy of schematic sheets, and a stored PCB layout is a complete board snapshot; none of those is represented by selecting one footprint. Blocks must not connect the footprint-only operation as its preview surface.

The Eeschema symbol/schematic widget implementations and the complete-board preview implementation are still internal to their owning KIFACEs and are not exposed through supported KUA factories. KUA therefore still needs KiCad-owned symbol/schematic and PCB snapshot services that create those native widgets under a parent window and return opaque preview/window handles. The extension must not link the hidden widget classes directly, capture the active canvas, or substitute KiCad CLI SVG/PNG exports or screenshots for interactive previews. See [KUA's native preview renderer/ownership audit](https://github.com/Uhrendoktor/kicad-unstable-api/blob/main/docs/native-ui-platform-audits.md#native-preview-renderer-and-ownership-boundary) for the source-backed boundary.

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
