# Cross-platform acceptance matrix

This page is the requirement-to-code-to-dependency-to-test traceability record for [issue #41](https://github.com/Uhrendoktor/kicad-blocks/issues/41). It tracks the merged `main` baseline after [PR #60](https://github.com/Uhrendoktor/kicad-blocks/pull/60), plus later verified evidence called out by exact workflow run and commit; it is not a platform-support declaration.

A requirement is **complete** only when the required user workflow has implementation, automated evidence, and the applicable real-platform evidence. A source-level portable API or a passing stubbed contract alone is not proof of end-to-end desktop compatibility.

## Status legend

| Status | Meaning |
| --- | --- |
| **Implemented / locally validated** | The behavior exists and its stated Linux/KiCad workflow is covered by tests. This does not imply every target OS is validated. |
| **Partial** | A supported subset works, but at least one explicit acceptance condition or target environment remains unverified. |
| **Blocked by upstream API** | The current KiCad Eeschema IPC surface lacks the native operation needed to complete the workflow without synthetic input. |
| **Not validated** | No trustworthy end-to-end evidence exists for the target environment or behavior. |

## Requirement traceability

| ID | Requirement | Implementation and dependency boundary | Automated evidence | Current status and remaining acceptance |
| --- | --- | --- | --- | --- |
| R0 | Cross-platform runtime | KUA loads one C++/wxWidgets extension. Embedded Python handles the domain model. The IPC worker has no visual interface. | [Packaged extension CI](https://github.com/Uhrendoktor/kicad-blocks/actions/runs/52507754175) and [live Eeschema](visual-evidence.md#live-gal-preview-check) | **Partial.** End-to-end tests target Linux x86_64 under Xvfb. |
| R1 | Native installation | [Build and install](getting-started.md#build-the-kua-extension) from the source ZIP using matching KiCad, wxWidgets and KUA binaries. | CI builds the packaged source, exercises installation and separately loads the extension in a disposable KiCad install. | **Partial.** Published IPC wheels cover Linux x86_64. Other architectures and the Windows and macOS installation flows need validation. |
| R2 | Place Block inserts the intended facade and hands it to KiCad's native cursor tool | `plugin.py` registers the project catalog, inserts the exact `KBlocks:<symbol>` through schematic IPC, focuses, selects, verifies, and saves. It capability-detects `Schematic.interactive_move` but uses page-centre placement when the connected server lacks it. | `tests/test_library_browser_contracts.py`; `tests/test_ipc_headless.py`; live Eeschema path in `tests/test_plugin_registration.py`; KiCad CLI validation. | **Blocked by upstream API for cursor handoff; partial current workflow.** Page-centre insertion/focus/selection/save are exercised. The tested KiCad server has no schematic `InteractiveMoveItems` handler, so the symbol is not cursor-attached. See [the upstream proposal](upstream/kicad-schematic-interactive-move-proposal.md). |
| R3 | Edit Facade opens the exact library symbol in the native Symbol Editor, with no placed instance required | The dock prepares a project catalog without placement after confirmation. Properties targets the placed facade. The KUA overlay verifies the catalog and symbol in the editor. | `tests/test_kua_extension.py` covers catalog creation, cancellation, stale project and instance guards. KUA's source-injected smoke checks the actual Symbol Editor separately. | **Partial.** Check the complete workflow including saving and publishing edited artwork in an interactive project. Pin geometry remains a separate hash-checked workflow. |
| R4 | Keyboard navigation and accessible controls | KUA and wxWidgets controls in [the browser](../native/browser.cpp), dialogs and Properties. | [Native smoke tests](../native/tests/smoke.cpp) and [UI review](ui-review.md) | **Partial.** Inspect the native controls with platform accessibility tools and screen readers. |
| R5 | Editor-owned windows | KiCad owns the dock, Properties panel and parent frames for dialogs. | [Live capture](visual-evidence.md#live-gal-preview-check) and editor shutdown checks | **Partial.** Verify taskbar grouping, focus and restore with multiple editors on real desktops. |
| R6 | File and directory selection | The invoking editor parents the wxWidgets [file and directory choosers](explanation/compatibility.md#native-file-chooser-evidence-boundary). | [Native dialog calls](../native/browser.cpp) and [command tests](../tests/test_kua_extension.py) | **Partial.** Exercise real dialogs, cancellation and portals on each target platform. |
| R7 | Manage Libraries | **Manage → Libraries** opens the registered roots table and selected-root commands. | [Library management](getting-started.md#register-a-shared-library-folder) and [native tests](../tests/test_kua_extension.py) | **Partial.** Verify layout and keyboard access at constrained display sizes. |
| R8 | Review all windows and primary actions | [Workflow map](explanation/native-workflows.md#where-each-window-goes) and [UI review](ui-review.md) | [Standalone and live captures](visual-evidence.md) | **Partial.** Inspect all dialogs and error paths in both appearances on representative desktops. |
| R9 | Distinguish portable and platform tests | [Compatibility guide](explanation/compatibility.md) | The live capture records the tested KiCad build and both repository revisions. | **Partial.** Windows and macOS wrapper checks do not establish native editor support. |

## Platform-by-feature evidence

The table below preserves earlier IPC and Tk test results. They cover the legacy integration. Use the rows above for the KUA extension.

| Target | Evidence currently available | Not established |
| --- | --- | --- |
| Ubuntu/Linux x86_64, Xvfb | Full CI integration path: CPython 3.12, KiCad CLI, Eeschema GUI/IPC, plugin discovery, PCB IPC, visual capture, and UI contracts. Eeschema AT-SPI smoke passes on CPython 3.12, 3.13, and 3.14. [Run #44730538124](https://github.com/Uhrendoktor/kicad-blocks/actions/runs/44730538124) verifies a standalone custom CPython 3.14.4/Tk 9.1.0 + ATK probe. [Run #44742579015](https://github.com/Uhrendoktor/kicad-blocks/actions/runs/44742579015) configures KiCad's plugin manager to use that interpreter, verifies the manager-created venv's base executable and Tk 9.1.0 runtime, runs managed-runtime plugin UI smoke tests, and inspects a test Tk window through AT-SPI/PyAT-SPI. | The managed-runtime AT-SPI probe is still a purpose-built test window, not a production plugin dialog. Orca speech/braille and keyboard-navigation usability remain untested. Real desktop portal and taskbar/dock behavior are also unvalidated. Xvfb is not a GNOME/KDE/Hyprland desktop validation. |
| Windows | Tk/file-dialog wrapper contracts execute in CI. | KiCad plugin installation/discovery, schematic/PCB IPC workflows, native chooser UI, and KiCad window ownership. |
| macOS | Tk/file-dialog wrapper contracts execute in CI. | KiCad plugin installation/discovery, schematic/PCB IPC workflows, native chooser UI, and dock/window ownership. |
| Linux ARM / other architectures | No full integration evidence is recorded. | IPC wheel availability and end-to-end product validation. |
| GNOME, KDE Plasma, Hyprland/wlroots | No real-session evidence is recorded in the latest CI run. | Native portals, focus/stacking, transient behavior, accessibility services, and compositor-specific regressions. |

The Linux-only IPC wheel is the accepted temporary packaging exception in issue #41. It is not evidence that the Windows/macOS runtime path works, and it is not permission to introduce OS-specific feature fallbacks into the shared plugin package.

## Remaining work, in dependency order

1. Verify Symbol Editor edits through Save, close and Publish. Track interactive schematic placement and authoritative canvas picking in [KUA #31](https://github.com/Uhrendoktor/kicad-unstable-api/issues/31).
2. Extend package and IPC wheel coverage before testing the complete installation and editor workflows on Windows and macOS.
3. Exercise native chooser and parent window behavior on Windows, macOS, GNOME, KDE Plasma and Hyprland. Record KiCad, wxWidgets and portal versions.
4. Inspect the active Block tab, dock and dialogs with platform accessibility tools. Check keyboard navigation and real screen-reader output.
5. **Visual completion:** inspect refreshed light/dark screenshots at normal and constrained display sizes for every top-level window and verify all primary actions remain visible and operable.
6. **CI tiers:** keep fast portability contracts on every PR; schedule the broader product/OS-family integration and targeted compositor validation at merge/release cadence as defined in issue #41.

## Update protocol

When a requirement changes state, update the implementation/test/evidence links in the corresponding row. A row may move to complete only when the new evidence is linked and the platform boundary is explicit. Keep issue #41 open while any mandatory workflow or target remains partial, blocked, or unvalidated.
