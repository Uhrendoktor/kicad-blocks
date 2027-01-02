# Create, find, and place blocks

Use this guide to turn selected circuit items or a hierarchical sheet into a library block, or place an existing block in a project. For the complete first-use sequence, see the [first-block tutorial](../tutorials/first-block.md).

## Create a block from a selection or sheet

Open the source schematic in Eeschema and choose one of these modes before clicking **Tools → Create Block from Selection or Sheet…**:

- **Circuit selection:** Select the component symbols, wires/connections, and named net labels that make up the circuit you want to reuse. Select at least one component symbol and at least one named label. Selected local, global, and hierarchical labels become facade pins; local labels use the passive electrical type by default, while typed global/hierarchical labels retain their electrical shape. Only the selected circuit items are copied into the block.
- **Hierarchical sheet:** In the parent schematic, select exactly one hierarchical sheet symbol by itself. KiCad Blocks copies that sheet and its child schematic files; hierarchical labels on the copied root sheet define the facade pins, while child-sheet labels remain internal.
- **Open sheet:** Clear the selection to package the sheet currently open in Eeschema, including its child-sheet hierarchy.

Do not mix a hierarchical sheet symbol with ordinary circuit items in one selection. For circuit selection, include the labels that should be exposed as block pins; KiCad Blocks does not infer an electrical interface from wire endpoints alone.

**Shift+right-click** on the Eeschema canvas opens Blocks commands for the current selection, or the open sheet if nothing is selected. Select items first. Ordinary right-click continues to open KiCad's menu.

Review the captured source and derived pins. Set the block name, destination library and optional description. Choose **Continue**. You can add typed parameters and configuration profiles here. Cancelling before creation writes nothing. If the source changes, start again to review the new pins.

Choose **Create and edit facade in Symbol Editor**. [Draw the symbol body and move the pins](../how-to/publish-and-sync.md#draw-a-facade-in-symbol-editor), then save in KiCad. Publish when the drawing is ready for others. To keep the initial drawing and edit it later, choose **Create with generated facade**.

Creation registers a project symbol library and leaves the source schematic intact. Open the generated block in the browser and review its pin list and implementation before sharing it. See [facade pin rules](../reference.md#facade-pins).

## Register an existing library

Choose **Preferences → Manage KiCad Blocks Libraries…** or open **View → Functional Block Library** and choose **Libraries…**.

- Choose **Add library → Add from Git…** to [install an external library and its dependencies](git-libraries.md).
- Double-click a library or choose **Dependencies…** to link a local folder, add a Git dependency or update its locked commits. **Edit library…** changes the package name and version.
- Choose **Add library → Existing folder…** to register an existing folder.
- Choose **Add library → Create library…** to create an empty folder.
- Choose **More → Change folder…** to point a registration at another location.
- Choose **More → Set default** to select the destination for newly created blocks.
- Choose **More → Unregister…** to remove a folder from the list without deleting its files.

The browser searches all registered libraries. A folder that contains no valid `.kicad_block` assets will not show usable entries.

## Find and place a block

1. Open a saved project in Eeschema.
2. Choose **Blocks → Browse and place blocks** in Eeschema.
3. Choose a library or **All libraries**. Press **Ctrl+F** to filter blocks. Search covers the block name, description, pin names, declared parameters, variants, and layout names.
4. Select a result to inspect its description, facade, pins, configurable settings, implementations, profiles, and PCB layout options.
5. Choose **Place block**. For a different configuration, [edit the placed instance](configure.md).

To maintain named presets for a library block, select it in the native browser and choose **Manage → Profiles…**. Add, edit or remove profiles that link an implementation variant, typed parameter overrides and a PCB layout. Removing a profile does not rewrite fields on instances that already use it.

On the matching KUA host the browser hides and KiCad picks up the facade at the cursor. Click to place, press Escape to cancel or use Undo after placing. With IPC-only placement the facade is inserted at sheet center and selected for **Move**.

The project receives a combined `KBlocks.kicad_sym` catalog and `.kicad_blocks/` metadata. The shared library stays in its original folder; implementation schematics are not copied into the parent project.

## Open or manage a stored PCB layout

The browser has two distinct actions:

- **PCB layout → Open PCB** opens a stored board asset in PCB Editor for inspection.
- **Manage → PCB layouts…** opens the block's layout manager, where you can add, remove, set defaults, and link layouts to implementations.

To apply a stored board layout to a project, use the **Apply selected PCB layout** task. Follow [manage and apply PCB layouts](pcb-layouts.md) for the full process.
