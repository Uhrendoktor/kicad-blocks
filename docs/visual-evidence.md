# Visual evidence and provenance

The images below come from the packaged native extension and the live KiCad integration job.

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
| Constrained floating browser | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-narrow.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-narrow.png) |
| Applied values, pins and source files | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-source.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-source.png) |
| Full block details and selection IDs | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-details.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-details.png) |
| Library tools block chooser | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-picker.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-picker.png) |
| Base schematic and implementation actions | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-implementations.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-implementations.png) |
| Parameter declarations | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-parameters.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-parameters.png) |
| Configuration profiles | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-profiles.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-profiles.png) |
| PCB layouts and implementation assignment | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-layouts.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-layouts.png) |
| Registered library folders | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-libraries.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-libraries.png) |

## Evidence provenance and coverage

The Blocks workflow captures the packaged wxWidgets browser and managers in both themes. The published manifest records source revision and per-file hashes. The KUA workflow captures real drawings in Eeschema. Older live images below the preview heading retain the UI layout of the recorded revision.

## Regenerate the visual evidence locally

Configure the [standalone test host](getting-started.md#build-the-kua-extension), then run the packaged test on a desktop or virtual display.

```sh
GTK_THEME=Adwaita BLOCKS_SCREENSHOT="$PWD/native-browser-light.png" xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native --output-on-failure
GTK_THEME=Adwaita:dark BLOCKS_SCREENSHOT="$PWD/native-browser-dark.png" xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native --output-on-failure
```
