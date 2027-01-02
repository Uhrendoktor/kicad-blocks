# Compatibility and test coverage

[KiCad Blocks Setup](../getting-started.md) uses KiCad’s Plugin and Content Manager on Windows, macOS and Linux. A native package must include the matching Blocks extension, worker and KUA proxies for the installed KiCad and wxWidgets build. Signed macOS bundles cannot be modified in place.

## Current validated target

| Check | Environment | Coverage |
| --- | --- | --- |
| [KiCad CLI and live IPC](https://github.com/Uhrendoktor/kicad-blocks/actions/runs/53199727676) | Ubuntu 24.04 x86_64, CPython 3.12, nightly `62d137cec8` on 2027-01-01 | KiCad 11.0.0-rc1 exports, netlist and ERC checks, schematic and PCB operations |
| [KUA inside stock KiCad](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53318121805) | Ubuntu 26.04 x86_64, CPython 3.14.4, nightly `984d9ebb91` | Live GAL drawings, pin interaction and Symbol Editor targeting with matching proxies |
| Standalone native extension | Linux, wxWidgets and Xvfb | Packaged controls, events and screenshots with a test editor |
| [Setup](https://github.com/Uhrendoktor/kicad-unstable-api/actions/runs/53319251634) and [worker dependencies](https://github.com/Uhrendoktor/kicad-blocks/actions/runs/53319175931) | Windows, macOS and Linux on x64 and ARM64 | Install, repair and removal on disposable fixtures and isolated worker imports. Live editor coverage is limited to the Ubuntu build above. |

## Runtime dependency portability

KiCad supplies wxWidgets. The [embedded environment](../../native/pyproject.toml) uses platformdirs, Lark, Pygments and TOML Kit. The worker needs the [pinned kicad-python wheel](../../native/requirements.txt) for its interpreter. Linux x86_64 CI checks worker imports on CPython 3.12, 3.13 and 3.14.

## KiCad API boundary

The KUA proxies provide GAL previews, exact Symbol Editor loading, library preferences integration, the Symbol Properties tab, point selection and interactive schematic placement. The Eeschema adapter reads the symbol bound to the stock dialog when it opens. The packaged KiCad editors remain responsible for the document and tool state.

The developer-only core proxy lacks these native services. With that reduced host, use **Create with generated facade** for new blocks and **Manage → Facade pin table…** for coordinates. The normal proxy build includes native services.

## Native file chooser evidence boundary

The packaged browser uses C++ wxWidgets file and directory dialogs. Verify platform-specific filters, extension handling, overwrite prompts, accessibility and cancellation in real desktop sessions. Model tests alone cannot establish how the shell renders a chooser.

## Accessibility evidence boundary

The browser has a keyboard search shortcut, native tree navigation, tab traversal, and labelled buttons. Linux CI exercises wxWidgets under Xvfb. Interactive assistive-technology and desktop testing on all three platforms remains open. See the [acceptance matrix](../platform-acceptance-matrix.md).
