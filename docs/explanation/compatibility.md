# Compatibility and test coverage

This page separates the product's current test evidence from targets that the installer may recognize but that have not yet been validated by the repository's full integration suite.

## Current validated target

| Component | Full integration target |
| --- | --- |
| KiCad | 10.99.0 development nightly |
| Operating system | Linux |
| CPU architecture | x86_64 |
| Python | CPython 3.12 |
| GUI dependencies | C++/wxWidgets matching KiCad, the KUA proxy and the native extension. GAL previews and exact Symbol Editor loading require the [KUA host](../getting-started.md#enable-native-previews). |
| KiCad interfaces | KUA in Eeschema and PCB Editor, schematic and PCB IPC, KiCad CLI |

## Runtime dependency portability

KiCad supplies wxWidgets. The embedded Python environment uses platformdirs and lark. The one-shot worker needs the pinned kicad-python wheel for the target interpreter. Published wheel markers cover Linux x86_64 on CPython 3.12, 3.13 and 3.14. The full stock IPC tests run on 3.12. All three interpreters check dependency imports. The live GAL and Symbol Editor test also runs the native extension with CPython 3.13 on the packaged Ubuntu 26.04 nightly at KiCad revision `984d9ebb91`.

## KiCad API boundary

The KUA proxies provide GAL previews, exact Symbol Editor loading, library preferences integration, the Symbol Properties tab, point selection and interactive schematic placement. The Eeschema adapter reads the symbol bound to the stock dialog when it opens. The packaged KiCad editors remain responsible for the document and tool state.

The developer-only core proxy lacks these native services. With that reduced host, use **Create with generated facade** for new blocks and **Manage → Facade pin table…** for coordinates. The normal proxy build includes native services.

## Native file chooser evidence boundary

The packaged browser uses C++ wxWidgets file and directory dialogs. Verify platform-specific filters, extension handling, overwrite prompts, accessibility and cancellation in real desktop sessions. Model tests alone cannot establish how the shell renders a chooser.

## Accessibility evidence boundary

The browser has a keyboard search shortcut, native tree navigation, tab traversal, and labelled buttons. Linux CI exercises wxWidgets under Xvfb. Interactive assistive-technology and desktop testing on all three platforms remains open. See the [acceptance matrix](../platform-acceptance-matrix.md).
