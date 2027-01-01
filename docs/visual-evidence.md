# Visual evidence and provenance

The images below come from the packaged native extension and the live KiCad integration job.

The standalone wx test uses the packaged extension and a test editor. Its screenshots show **Details**, Properties and the native library managers. The test drives preview requests against a substitute service, including load failure, retry, mouse navigation, double-click fit and cleanup. It cannot verify GAL drawing in KiCad. Use the [matching build](getting-started.md#enable-native-previews) for live checks.

## Live GAL preview check

Open **Place → Functional Block…** in the [matching KiCad build](getting-started.md#enable-native-previews). Expand a library in the floating window, choose a block and switch tabs above the drawing. The same [ECC83 demo](https://github.com/KiCad/kicad-source-mirror/tree/984d9ebb915cfca766b15527c391174a8afaab23/demos/ecc83) provides all three drawings here. The facade shows the four external pins, the schematic shows the Push-pull implementation and the Original layout shows the routed board.

| Facade | Schematic | PCB layout |
| --- | --- | --- |
| ![Generated symbol with IN, OUT, POWER and GND pins](live-kicad/facade-canvas.png) | ![Two amplifier stages in the Push-pull implementation](live-kicad/schematic-canvas.png) | ![Tracks and components around the central tube socket](live-kicad/pcb-canvas.png) |

Select a placed instance to edit it in **Properties → Block**. The editor below has X1 selected. KiCad's symbol properties remain visible above the Block tab. The asterisk marks a draft change to BIAS from 2.5 to 1.8. **Revert** restored 2.5 before the test captured the PCB layout, leaving the schematic unmodified.

![Eeschema displaying symbol properties and a Block draft beside the floating schematic preview](live-kicad/schematic-editor.png)

See the floating browser for the [facade](live-kicad/facade-dock.png), [schematic with its sheet picker and Open schematic button](live-kicad/schematic-dock.png) and [board with the Open PCB button](live-kicad/pcb-dock.png).

Right-click X1 to find [Configure Block, Edit Block Facade in Symbol Editor, Edit Block Implementation and Update Block from Project Library](live-kicad/context-editor.png) alongside KiCad’s symbol commands.

Press **E** over a placed block and choose **KiCad Blocks** in Symbol Properties. This tab lists the applied settings, original field names and actions for that instance. Choosing an action applies the edits through KiCad's normal validation and closes the dialog first.

![The KiCad Blocks tab in Symbol Properties showing X1 settings and instance actions](live-kicad/symbol-properties.png)

Choose **Edit facade** under the [Facade preview](live-kicad/facade-dock.png) to [draw in KiCad’s Symbol Editor](how-to/publish-and-sync.md#draw-a-facade-in-symbol-editor). The screenshot shows the project symbol during an edit, before saving.

![KiCad Symbol Editor with the ECC83 block, moved input pin, line and arc](live-kicad/symbol-editor-window.png)

The **Pin Functions** and **Pin Map** pages show the embedded symbol above KiCad’s editing grid. [Select a pin](how-to/configure.md#edit-pin-assignments-on-the-symbol) to inspect its function or edit an available pad assignment.

| Pin Functions | Pin Map |
| --- | --- |
| ![Native Pin Functions page with symbol and assignment table](live-kicad/pin-functions.png) | ![Native Pin Map page with symbol and pad mapping table](live-kicad/pin-map.png) |

The fixture adds an AGND alternate to pin 4 of the embedded test symbol. The test clicks KiCad’s **+** button to create a pin map. With GND selected, a double-click opens the [alternate assignment editor](live-kicad/pin-functions-editing.png) or the [pad editor](live-kicad/pin-map-editing.png). The test checks the pin number, column and active cell editor, then cancels the dialog. A blank pad uses the pin number.

These images come from [KUA run 53069711702](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53069711702) on Linux x86_64 under Xvfb with [Blocks 80ba3337](https://github.com/Uhrendoktor/kicad-blocks/commit/80ba33374d84ff59c5e93ca57672628ea56082c8) and [KUA 2ccba0ce](https://github.com/Uhrendoktor/kicad-unstable-api/commit/2ccba0ce48cd44cd08e73ec073909f7deb698f7d). The [original gallery and log](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53069711702/artifacts/18374100396) include the editor, browser, drawing and Properties panel for each view.

The job installs the official Ubuntu 26.04 amd64 KiCad nightly package at revision `984d9ebb91`. It compares both KiCad editor modules byte for byte with their packaged originals before installation and after cleanup. The production proxy test runs all four native renderer factories with the test driver removed.

The later 0.1.4 manifest requirement makes the installer upgrade existing KUA proxies. The native implementation tested here is unchanged.

For the screenshots, the job enables an extra test entry point in the KUA Eeschema proxy, builds the Blocks test driver with `BLOCKS_LIVE_CAPTURE=ON` and stages the production extension and both proxies in a disposable KiCad install. It validates the one-instance fixture with KiCad CLI, selects X1 through KUA and opens the floating browser from **Place → Functional Block…**. An independent process captures each view and checks the drawings for blank, undersized or repeated content. On each canvas the test sends a wheel event, a middle-button drag and a double-click through Xvfb. It compares drawing bounds before and after each gesture. The test also invokes KiCad’s registered Properties action, visits both pin pages and the KiCad Blocks tab, then cancels. It checks symbol picking, placement, cancellation and Undo. It activates the preview’s **Edit facade** button, checks the exact project symbol and programmatically moves pin 1 and adds a line and an arc in the live editor. It saves through KiCad, publishes to a disposable library and compares the stored pin positions and artwork. Drawing and dragging with a physical mouse remain desktop checks.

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
| Local and Git library dependencies | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-dependencies.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-dependencies.png) |
| Dependency version form | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-dependency-form.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-dependency-form.png) |
| Advanced TOML editor | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-toml.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-toml.png) |
| Jump to the incompatible requirement | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-toml-error.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-toml-error.png) |
| Incompatible dependency version | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light-diagnostic.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark-diagnostic.png) |

## Evidence provenance and coverage

The Blocks workflow captures the packaged wxWidgets browser and managers in both themes. The published manifest records source revision and per-file hashes. The KUA workflow captures real drawings in Eeschema.

## Regenerate the visual evidence locally

Configure the [standalone test host](getting-started.md#build-the-kua-extension), then run the packaged test on a desktop or virtual display.

```sh
GTK_THEME=Adwaita BLOCKS_SCREENSHOT="$PWD/native-browser-light.png" xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native --output-on-failure
GTK_THEME=Adwaita:dark BLOCKS_SCREENSHOT="$PWD/native-browser-dark.png" xvfb-run -a -s "-screen 0 2880x1920x24" ctest --test-dir build/native --output-on-failure
```
