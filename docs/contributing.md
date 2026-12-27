# Contribute to KiCad Blocks

Contributions are welcome for code, tests, examples, and documentation. Start with an issue for a substantial change, then open a pull request that explains the problem, the chosen approach, and the evidence used to validate it.

## Documentation

Keep each topic in one place. Start from the [documentation map](README.md), update the guide for the affected workflow and link the [reference](reference.md) for exact action names, fields and compatibility limits. Keep screenshots accessible with descriptive alt text and a written explanation.

## Accessible visual evidence

Screenshots and recordings should explain a real application state or interaction, not replace the procedure or the underlying technical information.

- Give every informative image concise alt text that describes its purpose. Put detailed context, caveats, and important values in nearby text.
- Introduce each figure with a complete sentence. Explain the user action and the resulting state; do not assume that the image alone communicates the workflow.
- For a GIF that demonstrates a meaningful interaction, link to representative still frames or provide a text description of the state changes. Avoid flashing effects and rapid transitions.
- Do not encode pin identity, electrical meaning, success, or error state through color alone. Pair color with labels, symbols, or text.
- Prefer KiCad-generated SVG for schematic and symbol renders when available. Use PNG for genuine application screenshots; do not use raster images of text, code, or terminal output.
- Capture the real application at a readable size. Correct the UI or capture fixture and regenerate the evidence instead of retouching a generated screenshot.

These rules follow Google's [accessible documentation guidance](https://developers.google.com/style/accessibility) and [image guidance](https://developers.google.com/style/images).

## Keep technical claims current

Compatibility pages and installation instructions contain facts that can change independently of the plugin code.

- Date claims about current stable releases and identify development nightlies as development builds.
- Link version-specific claims to the primary KiCad release notes, download pages, or API documentation.
- Distinguish a version accepted by the installer from a version covered by the full integration suite.
- Record the tested operating system, architecture, Python version, and KiCad interfaces separately when their coverage differs.
- Recheck external links and platform-specific paths when their related dependency or KiCad release changes.

Treat an undated statement about the latest release as temporary. Prefer describing the tested capability boundary and adding a dated observation when the exact current version matters.

## Update documentation with behavior

When a code change changes a user-visible action, dialog, field, workflow, compatibility boundary, or error condition, update the relevant documentation in the same pull request. Update the action map and screenshots when UI labels or screen layouts change.

Keep one canonical home for each detailed topic. Other pages should summarize the relevant point and link to the canonical section rather than maintaining competing copies of the same reference.

## Validate documentation changes

Run from the repository root in the test environment.

~~~bash
python -m pip install -r docs/requirements.txt
python scripts/validate_docs.py
python scripts/dialog_callsite_inventory.py --check
python scripts/generate_ui_inventory.py --check
~~~

The documentation check covers local Markdown and HTML links, heading anchors and image descriptions. For UI changes, [regenerate the visual evidence](visual-evidence.md#regenerate-the-visual-evidence-locally) and inspect both appearances.
