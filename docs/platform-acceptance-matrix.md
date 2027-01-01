# Cross-platform acceptance matrix

| Requirement | Automated evidence | Desktop check still needed |
| --- | --- | --- |
| Source package and editor registration | Release ZIP, installed module comparison and packaged extension startup in Linux CI | Install on matching Windows and macOS builds |
| Floating browser and library folders | Native wxWidgets tree, search, folder counts, hide, restore, reset, light and dark captures | Mixed DPI, multiple monitors and docking |
| Preview tabs and Properties | Stock Linux Eeschema capture checks distinct GAL drawings, wheel zoom, middle-button drag, double-click fit and a real selected instance | Hardware acceleration, custom mouse settings, touchpads and nested sheets |
| Symbol Properties and preferences | Linux Eeschema popup, native menu locations, pin selection, alternate and pad editor activation and dialog cancellation | Project manager rebuilds, localized desktops, keyboard shortcuts, multi-unit functions, saved pad edits and undo |
| Placement and picking | Eeschema tool events for selection, miss, cancel, commit and undo. The fallback for hosts without interactive placement has a separate IPC test | Manual snapping, overlapping symbols, multiple sheet instances |
| Symbol Editor | Open from the preview, move a pin, add a line and arc, save, publish and check the stored symbol in a disposable project. Unit tests cover creation, consent and changed sources | Interactive drawing gestures, native confirmation, simultaneous edits and conflicts |
| Implementations and PCB | GUI schematic edit, publish, sync, CLI validation, real IPC merge and board operations | Real desktop choosers, permissions and linked paths |
| Keyboard and accessibility | Linux wxWidgets event tests and portable Python contract checks on Windows and macOS | Navigation and screen-reader testing with Orca, NVDA and VoiceOver |

Use [the gallery](visual-evidence.md) for images and [the UI inventory](ui-inventory.md) for implementation locations. The KUA workflow pins the Blocks revision and compares both editor modules with the original KiCad package before installation and after removal. Each release needs evidence for the actual pair of revisions being shipped.
