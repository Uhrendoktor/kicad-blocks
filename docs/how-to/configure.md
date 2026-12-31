# Configure a placed block instance

A configuration belongs to one facade symbol instance. Changing it does not edit the shared library or other placed instances.

## Configure the selected instance

1. Select exactly one placed facade symbol in Eeschema.
2. Use the **Block** tab in Properties. **Edit → Configure Block…** brings it into focus. You can also press **E** and choose **KiCad Blocks → Configure this instance…**.
3. Choose a named profile or edit the variant, parameter values, and PCB layout.
4. Choose **Apply** to save or **Revert** to discard the draft.

An asterisk on **Block** marks a draft. **Source and pins** lists the implementation, revision and connections. **Actions** opens or updates the saved instance and offers local copy and reporting commands. Use **Actions → Refresh** to read the current source again.

The configuration is stored in KiCad symbol fields on that instance. You can also inspect or edit the fields through KiCad's **Symbol Properties → Fields** page.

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
