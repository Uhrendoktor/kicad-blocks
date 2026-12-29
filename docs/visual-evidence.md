# Visual evidence and provenance

This gallery deliberately separates current KUA-native evidence from screenshots of the retired Tk compatibility interface. Historical images are retained to document earlier workflows and test fixtures; they are **not** screenshots of the current production UI and do not imply that a corresponding native workflow is available.

The standalone wx test uses the packaged extension and a test editor. Its screenshots show **Details**, Properties and the native library managers. The test drives preview requests against a substitute service, including load failure, retry, Fit, zoom and cleanup. It cannot verify GAL drawing in KiCad. Use the [matching build](getting-started.md#enable-native-previews) for live checks.

## Live GAL preview check

Open **Blocks → Browse and place blocks** in the [matching KiCad build](getting-started.md#enable-native-previews). Select a block and switch the view below the results. The same [ECC83 demo](https://github.com/KiCad/kicad-source-mirror/tree/984d9ebb915cfca766b15527c391174a8afaab23/demos/ecc83) provides all three drawings here. The facade shows the four external pins, the schematic shows the Push-pull implementation and the Original layout shows the routed board.

| Facade | Schematic | PCB layout |
| --- | --- | --- |
| ![Generated symbol with IN, OUT, POWER and GND pins](live-kicad/facade-canvas.png) | ![Two amplifier stages in the Push-pull implementation](live-kicad/schematic-canvas.png) | ![Tracks and components around the central tube socket](live-kicad/pcb-canvas.png) |

Select a placed instance to edit it in **Properties → Block**. The editor below has X1 selected. KiCad's symbol properties remain visible above the Block tab. The asterisk marks a draft change to BIAS from 2.5 to 1.8. **Revert** restored 2.5 before the test captured the PCB layout, leaving the schematic unmodified.

![Eeschema displaying symbol properties and a Block draft beside the docked schematic preview](live-kicad/schematic-editor.png)

See the complete dock for the [facade](live-kicad/facade-dock.png), [schematic with its sheet picker and Open schematic button](live-kicad/schematic-dock.png) and [board with the Open PCB button](live-kicad/pcb-dock.png).

These images come from [KUA run 52602733873](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/52602733873/job/162772534093) on Linux x86_64 under Xvfb with [Blocks 76189e22](https://github.com/Uhrendoktor/kicad-blocks/commit/76189e229d6711e54933142b7403fba189346d34) and [KUA 511f3d69](https://github.com/Uhrendoktor/kicad-unstable-api/commit/511f3d69b2789c47842680bfca7566086f98b703). The [original gallery and log](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/52602733873/artifacts/18178614088) include the editor, dock, canvas and Properties pane for each view.

The exact-source job builds the optional test module with `BLOCKS_LIVE_CAPTURE=ON` and stages the production extension and both proxies in a disposable KiCad install. It validates the one-instance fixture with KiCad CLI, selects X1 through KUA and opens the dock through the Eeschema menu. An independent process captures each settled view from the private display and rejects blank or repeated drawings. Applying changes to a saved project is a separate IPC test.

## Current KUA-native evidence

| View | Light | Dark |
| --- | --- | --- |
| Native Blocks browser and placement actions | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png) |
| Narrow dock and instance Properties | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-narrow.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-narrow.png) |
| Applied values, pins and source files | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-source.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-source.png) |
| Full block details and selection IDs | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-details.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-details.png) |
| Library tools block chooser | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-picker.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-picker.png) |
| Base schematic and implementation actions | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-implementations.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-implementations.png) |
| Parameter declarations | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-parameters.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-parameters.png) |
| Configuration profiles | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-profiles.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-profiles.png) |
| PCB layouts and implementation assignment | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-layouts.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-layouts.png) |
| Registered library folders | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-libraries.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-libraries.png) |

## Historical Tk compatibility UI captures

These images depict the previous custom library editor, chooser and management dialogs. They are historical reference only; the separate external IPC/Tk integration is not the supported KUA UI and is not used as a fallback for workflows that have not yet been ported.

Open a capture at full resolution when comparing the former workflow or reviewing legacy visual-contract coverage.

| View | Light | Dark |
| --- | --- | --- |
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
