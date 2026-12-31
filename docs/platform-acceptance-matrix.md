# Cross-platform acceptance matrix

| Requirement | Automated evidence | Desktop check still needed |
| --- | --- | --- |
| Source package and editor registration | Release ZIP, installed module comparison and packaged extension startup in Linux CI | Install on matching Windows and macOS builds |
| Floating browser and library folders | Native wxWidgets tree, search, folder counts, hide, restore, reset, light and dark captures | Mixed DPI, multiple monitors and docking |
| Preview tabs and Properties | Exact-source Linux Eeschema capture checks distinct, nonblank GAL content on three pages and a real selected instance | Hardware acceleration, camera gestures and nested sheets |
| Symbol Properties and preferences | Exact-build dialog fixture, native menu lookup and scoped action tests | Project manager rebuilds, localized menus, keyboard acceptance and cancellation |
| Placement and picking | Eeschema tool events for selection, miss, cancel, commit and undo. Stock fallback has a separate IPC test | Manual snapping, overlapping symbols, multiple sheet instances |
| Symbol Editor | Disposable project pin edit, save, publication and revision check. Unit tests cover consent and changed sources | Native confirmation, simultaneous edits and conflicts |
| Implementations and PCB | GUI schematic edit, publish, sync, CLI validation, real IPC merge and board operations | Real desktop choosers, permissions and linked paths |
| Keyboard and accessibility | Linux wxWidgets event tests and portable Python contract checks on Windows and macOS | Navigation and screen-reader testing with Orca, NVDA and VoiceOver |

Use [the gallery](visual-evidence.md) for images and [the UI inventory](ui-inventory.md) for implementation locations. The exact-source checks run in the KUA workflow with the Blocks revision pinned. Each release needs evidence for the actual pair of revisions being shipped.
