# Edit, publish, and synchronize implementations

Use a shared implementation when a change should be available to every project that uses the library. Use a project-local copy when one project needs an independent implementation.

## Edit the default implementation or a variant

1. Choose **Blocks → Browse and place blocks** and select a block.
2. Choose **Schematic** below the results. Select **Default** or the variant you need.
3. Choose **Open schematic**, edit in Eeschema and save.

For an already placed block, choose **Tools → Edit Block Implementation** or **Actions → Open implementation** in Properties to follow the instance's applied configuration.

Choose **Manage → Implementations…** in the browser to import another schematic, choose the default or edit a variant. **Add implementation…** asks for a unique selector and a source schematic. Choose an existing selector to rename it, replace its schematic or remove the variant.

## Draw a facade in Symbol Editor

A facade is a KiCad library symbol. Use the [matching Eeschema build](../getting-started.md#enable-native-previews) and a saved project. You can start in any of these places.

| Starting point | Action |
| --- | --- |
| New block | In **Tools → Create Block from Selection or Sheet…**, review the pins, choose **Continue** and then **Create and edit facade in Symbol Editor**. |
| Library block | Choose **View → Functional Block Library**, select the block and click **Edit facade** under the **Facade** preview. If asked, confirm registration in the project's KBlocks library. You can edit before placing anything. |
| Placed block | Press **E** on the block and choose **KiCad Blocks → Edit facade in Symbol Editor…**. You can also right-click the block and choose **Edit Block Facade in Symbol Editor**. |

The [symbol context menu](../live-kicad/context-editor.png) contains two similar commands. **Edit with Symbol Editor** (**Ctrl+E**) opens the symbol embedded in the schematic. **Edit Block Facade in Symbol Editor** opens the KBlocks project library symbol, which you can publish.

1. In KiCad's Symbol Editor, keep the generated outline or select it and press **Delete**. Leave the pins in place for now.
2. Use the drawing tools to add lines, arcs, circles, rectangles or text. Set line widths and fills in the shape properties.
3. Hover over a pin and press **M** (Move), move it with the mouse and click to place it. Use **R** to rotate. Keep connection points on the schematic grid. Use the editor's normal Undo and Redo while you work.
4. Save in KiCad with **Ctrl+S**. The project symbol lives in `.kicad_blocks/KBlocks.kicad_sym`. Review the saved drawing on the **Facade** tab.
5. Choose whether to publish the saved drawing to the shared library. Decline to keep it in this project. To share later, select the block and choose **Manage → Publish…**. For existing instances, review **Update Block from Project Library…**. If you moved connection points, the old symbol stays in place until you migrate its wiring.

New facades put hidden fields below the body. Older symbols retain their saved field positions. If you see gray metadata across the drawing, toggle **Show Hidden Fields** in Symbol Editor. This changes the view without changing the block.

The implementation defines pin names, numbers and electrical types. Changing these in Symbol Editor, adding pins or deleting pins can prevent publication. Change the source interface when the block's electrical connections need to change.

### Enter exact pin coordinates

Save or revert and close Symbol Editor first. In the block library choose **Manage → Facade pin table…**. Choose a pin to edit its X/Y position, angle and length. Each accepted change writes the project catalog immediately and queues a reload. Publishing remains a separate step.

## Publish a shared implementation and facade

1. In the **Schematic** view, select the implementation and choose **Open schematic**.
2. Edit the schematic in Eeschema and save it.
3. Return to **Functional Block Library**. Confirm the block is selected and choose **Manage → Publish…**.
4. The browser reports the new revision, how many placed instances were refreshed, and whether any pin migrations are required.

The same **Publish** action incorporates artwork and pin positions saved to the project catalog. Publishing updates the shared library revision, synchronizes facade pins from the implementation's root hierarchical labels, rebuilds child dependencies, and updates the project catalog.

When existing pin numbers, units, body styles, and connection coordinates remain unchanged, already-placed instances are refreshed in place. Pin names, electrical types, and artwork can update without changing connectivity. When pins are added, removed, renumbered, or moved, affected instances are left untouched and identified for explicit migration. The plugin does not silently detach or remap nets.

Publishing a shared library update does not overwrite a project's independent local implementation.

## Create a project-local copy

1. Select exactly one placed, library-linked facade.
2. Press **E** and choose **KiCad Blocks → Manage Local Copy…**. Confirm that you want an independent copy.
3. Open the implementation for that instance and edit the local schematic.

The local implementation is stored under the project's `.kicad_blocks/local/` directory. The facade, symbol KIID, reference, position, and wiring remain associated with the placed instance.

## Synchronize a local copy

1. Select the instance that is linked to a local copy.
2. Press **E** and choose **KiCad Blocks → Manage Local Copy…**.
3. Review the direction for each file and setting. Choose **Synchronize** to apply this exact review or **Cancel** to keep both copies unchanged. If a file changed in the meantime, review again.

Synchronization compares tracked assets with the common baseline:

| Change state | Result |
| --- | --- |
| Only the local copy changed | Publish those local changes to the shared library. |
| Only the shared library changed | Pull the library changes into the local copy. |
| Both sides made the same change | Converge without a conflict. |
| Both sides made different changes to the same file | Stop before overwriting either side; resolve the conflict deliberately. |
| External facade interface changed | Perform an explicit project migration. |

Do not treat synchronization as a three-way graphical schematic merge. A conflicting file must be reviewed and resolved by the designer.
