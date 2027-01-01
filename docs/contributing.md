# Contribute to KiCad Blocks

Start with the [native source map](../native/README.md). In a pull request, describe the affected workflow, the change and how you tested it.

## Test the extension

Run the following checks from a checkout with the worker and test dependencies installed.

~~~bash
PYTHONPATH=native python -m pytest -q
python -m ruff check native tests scripts/validate_schematic_style.py
~~~

The Python tests exercise the dispatcher, worker and service modules with temporary libraries. The [standalone wxWidgets host](../native/tests/smoke.cpp) loads the packaged module and checks controls, event handling and teardown. It supplies test preview surfaces. The [live driver](../native/tests/live_capture.cpp) runs inside Eeschema with KUA test proxies to check actual GAL drawings and tool behavior.

For UI changes, [regenerate the screenshots](visual-evidence.md#regenerate-the-visual-evidence-locally) and inspect light and dark themes at both widths. Follow the [UI review](ui-review.md) and record desktop coverage in the [platform matrix](platform-acceptance-matrix.md).

## Update the inventories

Update `tests/ui_contract_catalog.json` for new screens and `tests/dialog_callsite_catalog.json` for dialog bindings. Regenerate the [screen inventory](ui-inventory.md) and [dialog inventory](dialog-inventory.md) when sources or catalogs change.

~~~bash
python scripts/generate_ui_inventory.py
python scripts/dialog_callsite_inventory.py
~~~

## Documentation

Update the affected [task guide](README.md#work-with-blocks) and link to the [reference](reference.md) for exact actions and fields. Record the tested operating system, architecture, Python version and KiCad build. Link version claims to primary documentation and distinguish installer checks from full editor tests.

## Accessible visual evidence

Screenshots and recordings should explain a real application state or interaction, not replace the procedure or the underlying technical information.

- Give every informative image concise alt text that describes its purpose. Put detailed context, caveats, and important values in nearby text.
- Introduce each figure with a complete sentence. Explain the user action and the resulting state; do not assume that the image alone communicates the workflow.
- For a GIF that demonstrates a meaningful interaction, link to representative still frames or provide a text description of the state changes. Avoid flashing effects and rapid transitions.
- Do not encode pin identity, electrical meaning, success, or error state through color alone. Pair color with labels, symbols, or text.
- Prefer KiCad-generated SVG for schematic and symbol renders when available. Use PNG for genuine application screenshots; do not use raster images of text, code, or terminal output.
- Capture the real application at a readable size. Correct the UI or capture fixture and regenerate the evidence instead of retouching a generated screenshot.

These rules follow Google's [accessible documentation guidance](https://developers.google.com/style/accessibility) and [image guidance](https://developers.google.com/style/images).

## Validate documentation changes

Run from the repository root in the test environment.

~~~bash
python -m pip install -r docs/requirements.txt
python scripts/validate_docs.py
python scripts/dialog_callsite_inventory.py --check
python scripts/generate_ui_inventory.py --check
~~~

The documentation check covers local links, heading anchors and image descriptions. The release test also verifies that local Markdown links resolve inside the source archive.
