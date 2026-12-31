# Configure a placed block instance

A configuration belongs to one facade symbol instance. Changing it does not edit the shared library or other placed instances.

## Configure the selected instance

1. Select exactly one placed facade symbol in Eeschema.
2. Use the **Block** tab in Properties. **Edit → Configure Block…** brings it into focus. You can also press **E** and choose **KiCad Blocks → Configure this instance…**.
3. Choose a named profile or edit the variant, parameter values, and PCB layout.
4. Choose **Apply** to save or **Revert** to discard the draft.

An asterisk on **Block** marks a draft. **Source and pins** lists the implementation, revision and connections. **Actions** opens or updates the saved instance and offers local copy and reporting commands. Use **Actions → Refresh** to read the current source again.

The configuration is stored in KiCad symbol fields on that instance. You can also inspect or edit the fields through KiCad's **Symbol Properties → Fields** page.

## Edit pin assignments on the symbol

Press **E** over a block. On a matching [preview-enabled build](../getting-started.md#enable-native-previews), the existing **Pin Functions** and **Pin Map** pages show the placed symbol above KiCad’s table. Click a pin, its name or its number to select its row. With the drawing focused, press **E** to edit the selection or **Home** to fit the symbol. Select a row to highlight that pin. The table remains available for keyboard entry, sorting and pasting. Use the wheel to zoom, drag with the middle button to pan or double-click empty space to fit.

- On **Pin Functions**, double-click a pin to choose an alternate assignment. KiCad offers functions defined on that pin. A pin without alternates stays read-only. Use **KiCad Blocks → Edit facade in Symbol Editor…** to work on the project symbol definition.
- On **Pin Map**, add a map with KiCad’s **+** if necessary, then choose a map column. Double-click a pin to edit its pad in that column. A blank cell uses the pin number as the pad number. A different pad appears beside the pin name on the drawing. The status line shows the active map and resolved pad. The first table row associates the footprint. A symbol pin map can be shared by placements of the same symbol. Review that scope before accepting edits.
- Choose **OK** to let KiCad validate and commit the edits or **Cancel** to discard them. Mapping a symbol pin to a footprint pad is separate from mapping a stored PCB layout’s ports to destination board nets.

Use [Edit facade in Symbol Editor](publish-and-sync.md#draw-a-facade-in-symbol-editor) to move pins or change the drawing. The implementation’s hierarchical labels remain authoritative for the published pin names and electrical types.

## Update the embedded symbol

Choose **Tools → Update Block from Project Library…** or press **E** and choose **KiCad Blocks → Update from Project Library…**. Compare the placed pins with the project library. **Update** saves the checked replacement. Cancel to leave the definition alone. If several placements share that definition, the single-instance update stops. See [change scope](../explanation/block-concept.md#which-change-reaches-which-object) before publishing or synchronizing.

## Understand the fields

| Field | Purpose |
| --- | --- |
| `KB_VARIANT` | Selects an alternative implementation schematic. |
| `KB_PROFILE` | Records the selected named profile ID. |
| `KB_LAYOUT` | Selects the associated PCB layout ID. |
| `KB_PARAM_<NAME>` | Stores a typed override for a declared block parameter. |

Changing a field that is linked to a profile makes the configuration custom and clears `KB_PROFILE`. Matching variant names are case-insensitive but otherwise exact. An empty value uses the default implementation. An unknown explicit value is an error.

Parameters support text, number, integer, and boolean values. Tokens in supported quoted implementation text fields are expanded for recursive BOM/ERC processing. Parameter values do not evaluate arbitrary expressions, alter connectivity, or dynamically reconfigure the top-level schematic.

See [per-instance fields](../reference.md#per-instance-fields), [parameters](../reference.md#parameters-and-token-expansion), and [variants and profiles](../reference.md#variants-and-profiles).
