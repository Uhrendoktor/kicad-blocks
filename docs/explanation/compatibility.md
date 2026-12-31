# Compatibility and test coverage

This page separates the product's current test evidence from targets that the installer may recognize but that have not yet been validated by the repository's full integration suite.

## Current validated target

| Component | Full integration target |
| --- | --- |
| KiCad | 10.99.0 development nightly |
| Operating system | Linux |
| CPU architecture | x86_64 |
| Python | CPython 3.12 |
| GUI dependencies | C++/wxWidgets matching KiCad, the KUA proxy and the native extension. GAL previews and exact Symbol Editor loading require the [source overlay](../getting-started.md#enable-native-previews). |
| KiCad interfaces | KUA in Eeschema and PCB Editor, schematic and PCB IPC, KiCad CLI |

## Runtime dependency portability

KiCad supplies wxWidgets. The embedded Python environment uses platformdirs and lark. The one-shot worker needs the pinned kicad-python wheel for the target interpreter. Published wheel markers cover Linux x86_64 on CPython 3.12, 3.13 and 3.14. The full stock IPC tests run on 3.12. The other interpreters check dependency imports.

## KiCad API boundary

The KUA proxy and overlay must match the editor build. The overlay supplies GAL previews, exact Symbol Editor loading, library preferences integration, the Symbol Properties tab, point selection and interactive schematic placement. The build instruments a generated copy of the pinned Symbol Properties constructor to obtain the edited UUID. It leaves the original source tree unchanged.

The browser and Properties panel remain available on a stock KIFACE with a matching proxy. The browser reports unavailable previews. Placement through stock IPC selects the inserted symbol at sheet center for Move. Use **Create with generated facade** for new blocks in this setup. Project pin geometry remains editable through **Manage → Facade pin table…**.

## Native file chooser evidence boundary

The packaged browser uses C++ wxWidgets file and directory dialogs. Verify platform-specific filters, extension handling, overwrite prompts, accessibility and cancellation in real desktop sessions. Model tests alone cannot establish how the shell renders a chooser.

## Accessibility evidence boundary

The browser has a keyboard search shortcut, native tree navigation, tab traversal, and labelled buttons. Linux CI exercises wxWidgets under Xvfb. Interactive assistive-technology and desktop testing on all three platforms remains open. See the [acceptance matrix](../platform-acceptance-matrix.md).
