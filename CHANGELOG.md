# Changelog

Changes are grouped by project version. Items under **Unreleased** describe changes merged after the latest numbered source version.

## Unreleased

### Added

- Double-click a library to edit its package version and local or Git requirements in a native table. Check local conflicts immediately and jump to a marked line in the highlighted TOML editor. Press **Ctrl+Space** for keys and examples.
- Link a sibling library by name with the short form `power = "1.2"`. Check dependency requirements against Cargo’s own offline resolver in CI.

- Set a library version and Cargo-style dependency requirements in `kicad-blocks.toml`. The library manager displays versions and includes the linked library’s declared version in new path entries.
- Link local folders and install Git libraries from the native library manager. Declare nested `path` and `git` dependencies in `kicad-blocks.toml`, lock Git commits and restore them on another machine.
- Draw facades and move pins in KiCad’s Symbol Editor directly from block creation, the library preview, Tools or the symbol context menu. Keep the optional numeric pin table in Manage.
- Preview saved project artwork and preserve unpublished drawings when rebuilding the catalog for other blocks.
- Open the floating browser from Place and View. Find creation, configuration, updates, recursive reports and layout placement beside the corresponding KiCad actions.
- Review placed and project pins side by side before updating a single block. Start an update or manage a local copy directly from Symbol Properties.
- Select a pin on the drawing in Pin Functions and Pin Map. Double-click the pin to use KiCad’s assignment editor on supported cells.
- Use KiCad mouse controls for zoom and pan on the three preview tabs. Double-click the drawing to fit it.
- Create reusable blocks from selected schematic circuit items. Selected net labels become facade pins; hierarchical-sheet and open-sheet creation remain available.

### Changed

- Consolidate the extension and its worker under `native/`. Install the Python worker requirements from `native/requirements.txt`. Existing projects and block libraries need no migration.

- Keep the block description and counts visible across preview tabs. Search full details by section, field or value.
- Use the Scintilla editor for automatic TOML suggestions, key help and errors under the affected lines.
- Rotate imported layouts in quarter turns. Expand **Exact coordinates** for a custom anchor or angle.

- Open Libraries directly from the floating browser. Search manager tables with **Ctrl+F**, see the number of matches and copy full paths and applied field values.

- Use the original KiCad package with matching compiled KUA proxies for native previews, interactive pin assignments and the Symbol Editor. All KUA extensions share one proxy installation.
- Place hidden fields below the body of newly generated symbols so block metadata stays clear of the drawing when KiCad displays hidden fields.
- Replace the standalone Python UI and installer with the KUA extension. The floating library browser groups blocks by library and uses separate preview tabs.


### Added
- Create blocks from either a selected hierarchical sheet symbol in its parent schematic or the currently open hierarchical sheet when no sheet symbol is selected.
- Use one name-and-description form when creating a block.
- Add browser actions for opening implementations, editing the facade in KiCad Symbol Editor, and managing default and named implementations.
- Show a designer-oriented block overview with the purpose, external interface, configurable settings, implementations, PCB layouts, and profiles.
- Extend the generated UI evidence with the PCB layout manager and both Add PCB layout starting modes.

### Changed
- Detect child-block dependencies from placed facade symbols and KiCad schematic connectivity instead of requiring a manual Nest a block action, pin map, or rotation prompt.
- Register the shared facade catalog when opening an implementation so child blocks can be placed through Eeschema's normal Add Symbol command.
- Reconcile dependency metadata automatically on block creation, publishing, local-copy creation/synchronization, library validation, and recursive BOM/ERC export.
- Reorganize the documentation around a first-use tutorial, task-focused how-to guides, conceptual explanations, and technical reference.
- Update the compatibility guide to distinguish the full CPython 3.12 KiCad integration run from CPython 3.13/3.14 plugin-discovery smoke tests.
- Refresh the action map and procedures for the current library browser, implementation editor, and PCB layout manager.

### Fixed
- Size and center the library browser and Manage Libraries window within the usable display area; keep action buttons visible and prevent the first table row from being clipped.
- Add library management in Preferences and block actions to native Symbol Properties on the matching overlay.
- Hide the generated facade Value field by default and remove it from native SVG previews so the symbol artwork remains the focus.
- Avoid GUI-only calls to KiCad's headless `LoadAllLibraries` API; report reload warnings only when GUI reload fails after the block has been saved.
- Keep visual-capture and publishing inventories in one shared module so new screenshots remain included in provenance-checked publishing.
- Document the current toolbar action name, **Create Block from Selection or Sheet**, and the working **Edit default** implementation action.
- Correct installation guidance so a source checkout is not presented as a published plugin release package.
- Add automated checks for broken local Markdown/HTML links, heading anchors, and missing image descriptions.

## 1.1.0 — 2026-11-12

### Added
- Restore standalone toolbar actions for browsing/placing blocks, creating from a selected sheet, and opening an implementation; retain the grouped task hub as a menu command.
- Add explicit create, change-path, unregister, and default-folder controls to library management.
- Follow desktop light/dark appearance, with a `KICAD_BLOCKS_THEME` override, and support high-resolution trackpad scrolling in the task hub and library dialogs.
- Add named instance profiles that bind a variant, typed parameters, and an optional PCB layout.
- Add multiple named PCB layouts and support an optional matching `.kicad_pro` sidecar.
- Validate shared libraries, manifests, revisions, dependency graphs, and recursive ERC.

### Changed
- Remove the duplicate “Quick place a block” picker; block selection now happens in the library browser.
- Create opaque blocks from selected hierarchical sheets; facade pins and electrical types are derived from root-sheet hierarchical labels.
- Preserve nested hierarchical-sheet trees inside a block by copying child schematics, rewriting `Sheetfile` references, and rebasing instance paths.
- Edit facade symbols in KiCad Symbol Editor and reconcile catalog artwork with revisioned block assets.
- Use KiCad's native cursor-move tool to position imported PCB block layouts.

### Verification and support
- Full KiCad integration validated on KiCad nightly 10.99.0, Linux x86_64, with CPython 3.12.
- Plugin discovery and managed-environment checks also pass with CPython 3.13 and 3.14 on Linux x86_64; these are not full KiCad integration runs for those interpreters.
- Stable KiCad 10.x, KiCad 11 stable, Windows, macOS, ARM, and untested KiCad builds are not yet validated by this repository's full integration suite.
- The historical V1 `v1` tag remains unchanged.

### Known test-coverage limits
- The Symbol Editor shortcut handoff is unit-tested, but a complete live GUI save/edit/publish sequence is not automated.
- The PCB imported-group action is exercised, but the full mouse-driven commit/cancel sequence is not automated end to end.
- Recursive hierarchical-sheet extraction is tested with a two-level fixture and KiCad CLI validation; a manual GUI exercise on a complex multi-sheet design remains recommended.
