# Changelog

Changes are grouped by project version. Items under **Unreleased** describe changes merged after the latest numbered source version.

## Unreleased

### Added

- Create a block from selected circuit items, a hierarchical sheet or the open sheet. Named labels define the external pins.
- Browse multiple libraries in a floating window. Inspect the facade, schematic, PCB and details on separate tabs. Use KiCad mouse controls to zoom and pan.
- Draw and edit facades in Symbol Editor. Preview saved project artwork and review changes before publishing.
- Configure placements in Properties, use block actions in Symbol Properties and pick pins directly on Pin Functions and Pin Map.
- Compare placed pins and project definitions before updating an isolated symbol. Manage project-local copies from the selected occurrence.
- Install Git libraries and link local folders. Declare package versions and Cargo-style requirements in `kicad-blocks.toml` and record resolved revisions in `kicad-blocks.lock`.
- Edit dependencies in a native table or use the TOML editor with suggestions, hover help and inline errors.

### Changed

- Install the compiled KUA extension and matching proxies on stock KiCad. The former standalone plugin and installer have been removed.
- Keep the CMake entry point and worker requirements under `native/`. Group the C++ controls under `native/ui/` and the Python entry points under `native/bridge/`.
- Detect child blocks from placed facades and reconcile dependencies on creation, publication, synchronization, validation and recursive reports.
- Keep descriptions and counts visible across previews. Search details and manager tables with **Ctrl+F**.
- Rotate imported boards in quarter turns and expand **Exact coordinates** for a custom anchor or angle.

### Fixed

- Preserve unpublished facade drawings during catalog rebuilds and keep hidden metadata clear of the symbol body.
- Keep primary actions visible at constrained window sizes.
- Publish the editable STUSB4500 schematic and the KiCad-rendered facade and schematic alongside the native gallery. Check the documented pin table against the generated sheet.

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
