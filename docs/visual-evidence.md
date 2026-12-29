# Visual evidence and provenance

This gallery deliberately separates current KUA-native evidence from screenshots of the retired Tk compatibility interface. Historical images are retained to document earlier workflows and test fixtures; they are **not** screenshots of the current production UI and do not imply that a corresponding native workflow is available.

The standalone wx test uses the packaged extension and a test editor. Its screenshot shows **Details**. The test drives preview requests against a substitute service, including load failure, retry, Fit, zoom and cleanup. It cannot verify GAL drawing in KiCad. Use the [matching build](getting-started.md#enable-native-previews) for live checks.

## Live GAL preview check

The separate live capture module is an opt-in test tool. The normal Blocks package excludes it. The exact-source KUA job can build it with `BLOCKS_LIVE_CAPTURE=ON` and stage the packaged Blocks extension and both matching proxies in a disposable KiCad install. It runs Eeschema in a private virtual display and opens **Blocks → Browse and place blocks** through the editor menu.

The fixture uses the [ECC83 demo from the matching KiCad source](https://github.com/KiCad/kicad-source-mirror/tree/984d9ebb915cfca766b15527c391174a8afaab23/demos/ecc83). Blocks generates the facade and imports the Push-pull schematic variant and Original board. The test switches the dock's own selector. An independent test process reads the private display for each settled page, saves the canvas, dock and editor, and rejects blank or repeated drawings. Inspect all three drawings before accepting the result. A toolbar or an error message alone cannot pass the test.

[Live Eeschema gallery from run 52425535389](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/52425535389/artifacts/18106436715) contains the three rendered drawings. That run used Blocks `28175388` with KUA `5e306666` on Linux. It validated drawing, independent switching and shutdown. It did not interact with a placed instance.

The current capture driver also generates a one-instance project, validates it with KiCad CLI, selects X1 through KUA and checks the **Block** tab in the editor's Properties pane. It stages a bias change during the schematic capture and reverts it before the board capture. The probe leaves the schematic unmodified. Applying changes to a saved project is a separate IPC test.

## Current KUA-native evidence

| View | Light | Dark |
| --- | --- | --- |
| Native Blocks browser and placement actions | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png) |

## Historical Tk compatibility UI captures

These images depict the previous custom library editor, chooser and management dialogs. They are historical reference only; the separate external IPC/Tk integration is not the supported KUA UI and is not used as a fallback for workflows that have not yet been ported.

Open a capture at full resolution when comparing the former workflow or reviewing legacy visual-contract coverage.

| View | Light | Dark |
| --- | --- | --- |
| Native catalog browser and placement controls (no embedded preview) | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png) |
| Search across libraries | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-dark.png) |
| Inspect the facade and pins | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-dark.png) |
| Implementation schematic shown in a management-workflow capture | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-schematic-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-schematic-dark.png) |
| Manage library folders | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-folders-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-folders-dark.png) |
| Edit facade pin geometry | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/facade-editor-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/facade-editor-dark.png) |
| Configure a placed instance | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/instance-configuration-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/instance-configuration-dark.png) |
| Manage implementation variants | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/implementation-variants-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/implementation-variants-dark.png) |
| Add an implementation | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/implementation-details-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/implementation-details-dark.png) |
| Manage stored PCB layouts | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/pcb-layout-manager-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/pcb-layout-manager-dark.png) |
| Start with an empty board | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/add-pcb-layout-blank-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/add-pcb-layout-blank-dark.png) |
| Use an existing board | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/add-pcb-layout-file-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/add-pcb-layout-file-dark.png) |
| Use and build | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-dark.png) |
| Edit and maintain | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-edit-maintain-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-edit-maintain-dark.png) |
| Run checks and PCB actions | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-checks-pcb-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/task-hub-checks-pcb-dark.png) |

## Historical Tk placement chooser

The historical Tk animation shows the [initial list](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-initial.png), [USB search results](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-filtered.png) and [selected profile](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-profile.png).

![Filtering the placement chooser for USB and selecting the 5 V profile](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-workflow.gif)

## Native KiCad document output

Compare the [facade symbol](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-facade.svg) with the [implementation schematic](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.svg) exported by KiCad CLI. The [editable schematic](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.kicad_sch) and [circuit notes](../examples/stusb4500/README.md) explain the example.

## Evidence provenance and coverage

[CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) captures the KUA-native browser in both appearances and separately exercises legacy Tk contracts and KiCad CLI document exports. On successful main builds, the publisher checks the commit and every asset hash before updating `docs/previews`. The [provenance record](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/provenance.json) identifies the source commit and run. Screenshots do not establish production module loading or live editor behavior; see [desktop coverage](platform-acceptance-matrix.md).

## Regenerate the visual evidence locally

Build the [standalone test host](getting-started.md#build-the-kua-extension) in `build/native-test`. Use the same environment with Tk, KiCad CLI, the [pinned symbols](../examples/stusb4500/README.md), Xvfb, xdotool and the Adwaita GTK themes.

~~~bash
out="$PWD/artifacts/visual-docs"
mkdir -p "$out"
GTK_THEME=Adwaita BLOCKS_SCREENSHOT="$out/native-browser-light.png" \
  xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native-test --output-on-failure
GTK_THEME=Adwaita:dark BLOCKS_SCREENSHOT="$out/native-browser-dark.png" \
  xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native-test --output-on-failure
xvfb-run -a -s "-screen 0 1600x1000x24" python tests/capture_visual_docs.py --output-dir "$out"
~~~
