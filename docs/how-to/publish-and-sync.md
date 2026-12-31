# Edit, publish, and synchronize implementations

Use a shared implementation when a change should be available to every project that uses the library. Use a project-local copy when one project needs an independent implementation.

## Edit the default implementation or a variant

1. Choose **Blocks → Browse and place blocks** and select a block.
2. Choose **Schematic** below the results. Select **Default** or the variant you need.
3. Choose **Open schematic**, edit in Eeschema and save.

For an already placed block, choose **Tools → Edit Block Implementation** or **Actions → Open implementation** in Properties to follow the instance's applied configuration.

Choose **Manage → Implementations…** in the browser to import another schematic, choose the default or edit a variant. **Add implementation…** asks for a unique selector and a source schematic. Choose an existing selector to rename it, replace its schematic or remove the variant.

## Edit facade pin geometry

1. Open **Blocks → Browse and place blocks** and select the block.
2. Choose **Edit facade pin geometry**.
3. Select a pin and enter its X/Y position, angle, and length in the native editor.
4. The project catalog is written atomically and KiCad's project library reload is queued. There is no separate save step.

Pin names, numbers, and electrical types are intentionally read-only in this editor because the implementation's root hierarchical labels are the interface source of truth. Publish the block to copy the changed facade geometry into the shared library revision. Publish uses three-way conflict detection and reports any already-placed instances that need an explicit interface migration.

To edit in KiCad's Symbol Editor, use **Manage → Edit project facade in Symbol Editor** in the [native browser](../getting-started.md#what-kicad-loads). Confirm the project catalog update. For a placed facade, use **Properties → Actions → Edit facade in Symbol Editor**. Both commands require the matching [Eeschema overlay](../getting-started.md#enable-native-previews). Save or revert in KiCad before switching to another symbol. After saving, review whether to publish the changed facade. On older overlays this prompt appears when you close the editor. Blocks rechecks the symbol and source revision before publishing. Changing pin numbers, names or electrical types here prevents publishing. Edit the implementation interface instead.

## Publish a shared implementation and facade

1. In the **Schematic** view, select the implementation and choose **Open schematic**.
2. Edit the schematic in Eeschema and save it.
3. Return to **Functional Block Library**. Confirm the block is selected and choose **Manage → Publish…**.
4. The browser reports the new revision, how many placed instances were refreshed, and whether any pin migrations are required.

The same **Publish** action incorporates facade pin-layout edits saved to the project catalog. Publishing updates the shared library revision, synchronizes facade pins from the implementation's root hierarchical labels, rebuilds child dependencies, and updates the project catalog.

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
