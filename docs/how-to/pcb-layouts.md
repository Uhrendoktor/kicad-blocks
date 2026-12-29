# Manage and apply PCB layouts

A block can store multiple named pre-routed PCB layouts. A layout can be associated with the default implementation or a named variant. Applying it creates a new board copy; it does not modify an already open project board.

## Add a stored layout

1. Open **Blocks → Browse and place blocks** and select the block.
2. Choose **Manage → PCB layouts…**.
3. Choose **Add layout**.
4. Enter a layout name.
5. Choose **Create a new empty board** or **Choose an existing PCB file**.
6. When using an existing file, choose the `.kicad_pcb` source file.
7. Set **Use for implementation** to **Default** or a named variant.
8. Choose **Add layout**. The manager immediately saves the new layout, refreshes the table, and opens the saved board in PCB Editor.

The file chooser appears only when you use an existing board.

An optional matching `.kicad_pro` project-settings sidecar can be imported with the layout. The plugin copies the selected PCB assets into the block library; it does not use the source board in place.

## Link a layout to an implementation

The PCB layout manager shows each stored board, its linked implementation, and its PCB filename.

1. Select a layout row.
2. Set **Assign selected layout to** to **Default** or a named variant.
3. Choose **Assign**.
4. Use **Set default** when the selected layout should be used by the Default implementation.
Each accepted Add, Remove, Assign, or Set default operation is persisted immediately. The table refreshes after the operation. **Close** retries a failed write, then exits the manager.

**Default** is used when `KB_VARIANT` is empty. A named variant can use its own linked layout. Every stored layout remains associated with at least one implementation; there is no unlinked-layout state.

The **Open PCB** button in the browser's **PCB layout** view opens a stored board for inspection. **Manage → PCB layouts…** changes the library's stored files and implementation links. These are separate operations.

Before starting the native move tool, KiCad Blocks resolves every item UUID recorded for the imported group against the active board. A missing or duplicate match stops the operation before movement begins; the action does not move only the subset it could resolve.

## Apply a layout to a project

Before applying a layout, enable the IPC API in PCB Editor and confirm that the destination board contains every layer used by the stored layout.

1. In Eeschema, select one eligible block instance and choose **Apply selected PCB layout**. To apply more than one instance in one operation, select the eligible instances and choose **Apply multiple PCB layouts**.
2. Choose the destination project board. For each selected reference, choose the stored layout, specify the source anchor and rotation, and map each pin to a destination net. Choose a new output file and confirm the review.
3. KiCad Blocks creates a separate copy of the project board and merges the selected block layout data into that copy.
4. Open the generated board copy in PCB Editor.
5. Choose **Blocks → Place imported layout**.
6. Select the imported instance group and move it with KiCad's native placement tool.
7. Click to commit the placement. Press **Esc** to cancel the active placement.

The original project board is not overwritten and is not edited in place. Review the generated board and project settings before adopting them.

## Merge behavior and limitations

The merge maps facade pins to layout nets, namespaces internal nets and footprint references, transforms geometry around the declared anchor, and copies supported footprints, tracks, vias, zones, and graphics. An optional project-settings sidecar can contribute named netclasses and safe net assignments. Unmatched or unsupported rules are reported rather than broadly copied.

The target board must already contain the required layers. Unrelated global board setup is not imported. The full mouse-driven commit/cancel sequence is not yet covered end to end by CI. See [PCB layout descriptors and merge behavior](../reference.md#pcb-layout-descriptors-and-merge-behavior).
