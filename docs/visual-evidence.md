# Screenshot gallery

The native-browser captures document the current wxWidgets catalog/action shell only; they do not contain an embedded preview canvas. The facade and schematic preview images further below document the legacy Tk management workflow. They are retained as fallback-workflow evidence, not as the target preview implementation.

The target native block previews are KiCad's GAL-backed symbol, schematic and PCB widgets, with independent model/view state and native pan, zoom and fit interaction. KUA currently exposes a single-footprint panel only; it cannot represent a facade symbol, a hierarchical schematic implementation or a full PCB layout, so it is not shown or used as a Blocks preview. The Eeschema symbol/schematic and complete-board preview factories are still missing. This gallery intentionally does not substitute exported SVGs, rasterized images or editor screenshots for an interactive preview.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-dark.png">
  <img src="https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-light.png" alt="The STUSB4500 USB-PD Sink selected in the full library editor, with its facade preview, connections and available actions">
</picture>

## Windows and dialogs

Open any capture at full resolution. The native browser runs in the standalone wxWidgets test host. The remaining windows are production Tk dialogs with sample data.

| View | Light | Dark |
| --- | --- | --- |
| Native browser and placement | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/native-browser-dark.png) |
| Search across libraries | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-dark.png) |
| Inspect the facade and pins | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-details-dark.png) |
| Preview the implementation | [Light](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-schematic-light.png) | [Dark](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/library-browser-schematic-dark.png) |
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

## Placement chooser

The animation shows the [initial list](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-initial.png), [USB search results](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-filtered.png) and [selected profile](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-profile.png).

![Filtering the placement chooser for USB and selecting the 5 V profile](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/block-picker-workflow.gif)

## Native KiCad output

Compare the [facade symbol](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-facade.svg) with the [implementation schematic](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.svg) exported by KiCad CLI. The [editable schematic](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/functional-block-implementation.kicad_sch) and [circuit notes](../examples/stusb4500/README.md) explain the example.

## Evidence provenance and coverage

[CI](https://github.com/Uhrendoktor/kicad-blocks/actions/workflows/ci.yml) captures the browser in both appearances and combines those images with the Tk and KiCad CLI exports. On successful main builds, the publisher checks the commit and every asset hash before updating `docs/previews`. The [provenance record](https://raw.githubusercontent.com/Uhrendoktor/kicad-blocks/refs/heads/docs/previews/previews/provenance.json) identifies the source commit and run. See [desktop coverage](platform-acceptance-matrix.md) for what screenshots cannot establish.

## Regenerate the visual evidence locally

Build the [standalone test host](getting-started.md#build-the-kua-extension) in `build/native-test`. Use the same environment with Tk, KiCad CLI, the [pinned symbols](../examples/stusb4500/README.md), Xvfb, xdotool and the Adwaita GTK themes.

~~~bash
out="$PWD/artifacts/visual-docs"
mkdir -p "$out"
GTK_THEME=Adwaita BLOCKS_SCREENSHOT="$out/native-browser-light.png" \
  xvfb-run -a -s "-screen 0 1024x700x24" ctest --test-dir build/native-test --output-on-failure
GTK_THEME=Adwaita:dark BLOCKS_SCREENSHOT="$out/native-browser-dark.png" \
  xvfb-run -a -s "-screen 0 1024x700x24" ctest --test-dir build/native-test --output-on-failure
xvfb-run -a -s "-screen 0 1600x1000x24" python tests/capture_visual_docs.py --output-dir "$out"
~~~
