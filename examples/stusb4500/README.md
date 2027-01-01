# STUSB4500 USB-C / USB Power Delivery sink

An editable KiCad reconstruction of STMicroelectronics' **STUSB4500QTR** USB Type-C / USB Power Delivery sink application circuit. The circuit is based on **DS12499 Rev. 8, Figure 10, “Typical schematic with MCU” (page 26/42)**.

The project uses the facade symbol. The editable schematic holds the circuit behind its pins.

## See the circuit

The full A3 schematic is rendered by KiCad CLI from the editable `.kicad_sch` file. Open the image at full size to inspect component values, pin connections and the labelled circuit sections.

<p align="center">
  <a href="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.svg">
    <img src="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.svg" alt="A3 KiCad-rendered STUSB4500 schematic showing USB-C input, VBUS filtering, the controller, power switches and host interface" width="1100">
  </a>
</p>

[Open the editable KiCad schematic](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.kicad_sch) · [Open the full-size SVG render](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.svg)

## See how it appears as a block

The seven facade pins come from hierarchical labels on the schematic. VBUS, CC1 and CC2 stay inside the circuit with the USB-C receptacle.

<p align="center">
  <a href="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-facade.svg">
    <img src="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-facade.svg" alt="KiCad-rendered STUSB4500 facade symbol with VSYS, GND, VSNK, SCL, SDA, ALERT# and RESET" width="520">
  </a>
</p>

To [create this block](../../docs/how-to/create-and-place.md), open the downloaded schematic in Eeschema, clear the selection and choose **Tools → Create Block from Selection or Sheet…**. Open **View → Functional Block Library** to compare the facade and schematic tabs.

## External interface

| Pin | Electrical type | Purpose |
| --- | --- | --- |
| VSYS | Input | System supply at U1 pin 22 |
| GND | Passive | Ground return |
| VSNK | Output | Protected sink output |
| SCL | Input | Optional host I²C clock |
| SDA | Bidirectional | Optional host I²C data |
| ALERT# | Output | Optional host alert |
| RESET | Input | Optional host reset control |

## Circuit sections

The sheet follows the signal flow of the reference drawing.

| Section | What is included |
| --- | --- |
| USB-C input | Type-C receptacle and CC-line protection. |
| VBUS filter and monitor | Input capacitance, transient protection, VBUS filtering and the VBUS_VS_DISCH network. |
| PD controller | STUSB4500QTR, regulator decoupling and I²C address straps. |
| Power path | Back-to-back P-channel VBUS switches, discharge/control network and protected VSNK output. |
| Optional host | SCL, SDA, ALERT# and RESET ports for the parent schematic. |

The sheet uses A3 landscape and a 2.54 mm placement grid. Functional sections read left to right, from the receptacle and CC protection to VBUS sensing, the controller, the power switches and the protected output. The optional host interface and address/reset straps form a separate lower band.

Electrical relationships use orthogonal KiCad wires for local connections. Longer control and supply nets use matching labels or hierarchical ports rather than long wires across the sheet.

U1 pin 22 connects to the VSYS port. The regulator bypass network and the VBUS filter/sense
network use short, explicit pin-level wiring. See the
[STUSB4500 schematic style and electrical checklist](SCHEMATIC_STYLE_CHECKLIST.md)
for the layout, labeling, and electrical-routing rules applied to this example.

## Declarative groups and automatic layout

The generator groups components by function. It measures member pins from the loaded KiCad symbols, derives each group's box/title/description panel, and packs the primary stages left-to-right with a constant 2.54 mm gap. The address straps form a secondary row aligned to the controller. Group descriptions cite the shared document, page and figure without repeating a datasheet URL in every group; the primary datasheet link is kept here and in U1's hidden KiCad part property. A screenshot-asset field is reserved, but automatic datasheet image embedding is not implemented yet.

The generator positions components using relative offsets, midpoints (R10 between T4 and T1) and pin locations (R55 relative to U1 pin 6). The symbol specification no longer carries per-component sheet coordinates. The group packer translates the resolved component topology as a unit and derives the frame from member-pin extents. The constraints are explicit schematic-design intent rather than an automatic net-graph optimizer; a future placer can infer more relationships from connectivity and symbol roles. Each group retains one vertical anchor baseline as a layout tuning parameter; primary horizontal placement, component-relative positions, and frame dimensions are derived.

The schematic Clippy checker runs as part of KiCad CLI validation and exposes 20 stable IDs (SCH001–SCH020). Generic rules cover orthogonal wire geometry, label topology/collisions, symbol-field clearance, single-line block titles, bordered comment panels, wire-vs-symbol obstacles and annotation geometry. Profile rules add this design's physical-net contracts, shared C2/C3 GND, the required U1.3 no-connect marker, group padding, component function/rationale documentation and a scored wire-length budget for the back-to-back FET stage. D50, T1 and T4 also have tighter symbol-field distance limits than the generic default. Run `python scripts/validate_schematic_style.py --list-rules` to list IDs and scope; run `python scripts/validate_schematic_style.py --generic-only PATH_TO_SCHEMATIC` to apply the reusable presentation/geometry subset without importing this example's generator or electrical contracts. See [SCHEMATIC_STYLE_CHECKLIST.md](SCHEMATIC_STYLE_CHECKLIST.md) for details.

## Component set

| Reference(s) | Value / part | Role |
|---|---|---|
| U1 | STUSB4500QTR | USB Power Delivery sink controller |
| J1 | USB Type-C receptacle | USB-C input |
| C1 | 1 µF | VREG_1V2 decoupling |
| C2, C3 | 1 µF | VREG_2V7 regulator/reference decoupling |
| C4 | 1 µF | VBUS_VS_DISCH filter capacitor |
| C10 | 100 nF | VSNK output bypass capacitor |
| C50 | 4.7 µF | VBUS input capacitance |
| D4 |  | Series path associated with the C4 VBUS filter; select and rate the diode for the target design |
| D1 | ESDA25W | Dual CC-line protection array |
| D50, D11 | ESDA25P35-1U1M | VBUS / VSNK transient protection |
| R1 | 470 Ω | Series current limiter at U1's VBUS_VS_DISCH pin; limits current during receptacle-side VBUS discharge |
| R2 | 1 kΩ | External discharge resistor from VSNK to U1 DISCH; limits pin current while output capacitance is discharged |
| R4 | 1 kΩ | Bias from VREG_2V7 to the VBUS_VS_DISCH sense node in the reference monitor network |
| R10 | 100 kΩ | Power-switch gate network |
| R11 | 22 kΩ | Power-switch gate network |
| R13 | 100 Ω | Power-switch control network |
| R51, R52 | 100 kΩ, DNP | Optional address pull-up positions |
| R53, R54 | 100 kΩ | Address pull-downs |
| R55 | 10 kΩ | RESET pull-down |
| T1, T4 | STL6P3LLH6 | P-channel VBUS power-path switches |

## Rebuild the schematic

The [generator](generate_reference.py) uses KiCad CLI and the standard symbol libraries. Run it from the repository root.

```bash
python examples/stusb4500/generate_reference.py
```

The script writes `examples/stusb4500/implementation.kicad_sch` by default. Pass `--output PATH` to write it elsewhere.

CI exports the generated schematic to SVG and validates its netlist. The standard symbols come from the official [KiCad symbol library repository](https://gitlab.com/kicad/libraries/kicad-symbols), pinned to the revision recorded in `kicad-symbols.lock`. The three-pin ESDA25W symbol is a local functional representation based on ST's datasheet.

## Electrical scope and safety

This is a **datasheet-derived reference reconstruction**, not a production design or production compliance sign-off.

ST does not specify an order code for D4. Before using this circuit, verify the selected diode, protection ratings, component footprints, thermal/current capability, USB Type-C/PD compliance and configured NVM PDO profile for the target application. Confirm all power-path component ratings and the PCB layout for the expected operating conditions.

The CI child-block validation exports a KiCad netlist and checks the critical
pin-to-net assignments. Its standalone ERC profile suppresses only checks that
cannot be resolved for an isolated child sheet: root-sheet hierarchical ports,
externally driven input/power pins, isolated hierarchical-port labels, and
missing project library tables. Internal shorts, pin conflicts, dangling wires
and dangling local labels remain subject to ERC. This is a child-block
validation profile, not a substitute for ERC in the consuming parent project.

**Primary source:** [STUSB4500 datasheet DS12499, Rev. 8](https://www.st.com/resource/en/datasheet/stusb4500.pdf), Figure 10 and Table 1.

**Supporting source:** [ST's explanation of the D4/C4/R1/R4 discharge/filter network](https://community.st.com/interface-and-connectivity-ics-52/stusb4500-can-i-remove-the-typical-circuit-on-stusb4500-s-vbus-vs-disch-pin-38015).
