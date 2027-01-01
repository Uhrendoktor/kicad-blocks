# Native UI inventory

Generated from the screen catalog. See the [gallery](visual-evidence.md) for light and dark captures, constrained width and real KiCad drawings.

| Surface | Task | Implementation | Standalone capture |
| --- | --- | --- | --- |
| Library browser | Filter library and block columns and place a block | [ui/library/browser.hpp](../native/ui/library/browser.hpp) | native-browser |
| Library tree | Expand libraries and inspect a block while browsing | [ui/library/navigator.hpp](../native/ui/library/navigator.hpp) | tree |
| Preview tabs | Inspect a facade, circuit or board and open its native editor | [ui/library/preview.hpp](../native/ui/library/preview.hpp) | — |
| Block details | Read declarations, pins, profiles, paths and selection | [ui/library/catalog_details.hpp](../native/ui/library/catalog_details.hpp) | details |
| Block picker | Choose a record from Library tools | [ui/editor.cpp](../native/ui/editor.cpp) | picker |
| Registered libraries | Register folders or Git libraries, check versions, set the default and manage dependencies | [ui/library/library_manager.hpp](../native/ui/library/library_manager.hpp) | libraries |
| Library dependencies | Edit library versions, Git sources and local dependencies in a table | [ui/library/dependency_dialog.hpp](../native/ui/library/dependency_dialog.hpp) | dependencies |
| Dependency form | Change a library source or required version without writing TOML | [ui/library/dependency_dialog.hpp](../native/ui/library/dependency_dialog.hpp) | dependency-form |
| Manifest editor | Edit highlighted TOML with suggestions and live checks | [ui/library/dependency_dialog.hpp](../native/ui/library/dependency_dialog.hpp) | toml |
| Dependency errors | Locate version conflicts and missing libraries before saving | [ui/library/dependency_dialog.hpp](../native/ui/library/dependency_dialog.hpp) | diagnostic |
| Instance settings | Configure fields and apply or revert the draft | [ui/editor/instance_panel.hpp](../native/ui/editor/instance_panel.hpp) | source |
| Symbol Properties | Open the selected occurrence’s tools using E | [ui/editor/symbol_page.hpp](../native/ui/editor/symbol_page.hpp) | — |
| Symbol Editor | Save or revert a project facade and review publication | [ui/editor.cpp](../native/ui/editor.cpp) | — |
| Implementations | Open, add, copy, rename or replace implementation schematics | [bridge/extension.py](../native/bridge/extension.py) | implementations |
| Parameters | Edit typed defaults and declarations | [bridge/extension.py](../native/bridge/extension.py) | parameters |
| Profiles | Bind parameter, implementation and layout overrides | [bridge/extension.py](../native/bridge/extension.py) | profiles |
| PCB layouts | Create, import, assign or open boards | [ui/library/layout_manager.hpp](../native/ui/library/layout_manager.hpp) | layouts |
| Create Block | Review the circuit and open the new facade in Symbol Editor | [bridge/extension.py](../native/bridge/extension.py) | create |
| Facade pin table | Adjust pin location, length and angle | [bridge/extension.py](../native/bridge/extension.py) | pins |
| PCB import | Review board copy, ports and transforms | [bridge/extension.py](../native/bridge/extension.py) | board-form |
| PCB Editor | Move an imported group with native placement | [bridge/extension.py](../native/bridge/extension.py) | — |
| Operation results | Inspect reports and errors | [ui/common/dialogs.hpp](../native/ui/common/dialogs.hpp) | activity |
| Parameter form | Edit a parameter name, type, default and description | [bridge/extension.py](../native/bridge/extension.py) | parameter-form |
| Profile form | Set overrides for a named configuration | [bridge/extension.py](../native/bridge/extension.py) | profile-form |
| Pin geometry | Edit the location, angle and length of one facade pin | [bridge/extension.py](../native/bridge/extension.py) | pin-form |
| PCB review | Check board nets and layout coordinates before creating a copy | [ui/common/dialogs.hpp](../native/ui/common/dialogs.hpp) | board-review |
| Manifest error location | Jump to a marked declaration | [ui/library/dependency_dialog.hpp](../native/ui/library/dependency_dialog.hpp) | toml-error |
