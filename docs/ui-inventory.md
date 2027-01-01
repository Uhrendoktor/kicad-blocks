# Native UI inventory

Generated from the screen catalog. See the [gallery](visual-evidence.md) for light and dark captures, constrained width and real KiCad drawings.

| Surface | Task | Implementation | Standalone capture |
| --- | --- | --- | --- |
| Library browser | Search libraries, expand folders and place a block | [browser.cpp](../native/browser.cpp) | native-browser |
| Preview tabs | Inspect a facade, circuit or board and open its native editor | [preview.hpp](../native/preview.hpp) | — |
| Block details | Read declarations, pins, profiles, paths and selection | [catalog_details.hpp](../native/catalog_details.hpp) | details |
| Block picker | Choose a record from Library tools | [browser.cpp](../native/browser.cpp) | picker |
| Registered libraries | Register folders or Git libraries, check versions, set the default and manage dependencies | [browser.cpp](../native/browser.cpp) | libraries |
| Library dependencies | Edit library versions, Git sources and local dependencies in a table | [dependency_dialog.hpp](../native/dependency_dialog.hpp) | dependencies |
| Dependency form | Change a library source or required version without writing TOML | [dependency_dialog.hpp](../native/dependency_dialog.hpp) | dependency-form |
| Manifest editor | Edit highlighted TOML with suggestions and live checks | [dependency_dialog.hpp](../native/dependency_dialog.hpp) | toml |
| Dependency errors | Locate version conflicts and missing libraries before saving | [dependency_dialog.hpp](../native/dependency_dialog.hpp) | diagnostic |
| Instance settings | Configure fields and apply or revert the draft | [instance_panel.hpp](../native/instance_panel.hpp) | source |
| Symbol Properties | Open the selected occurrence’s tools using E | [symbol_page.hpp](../native/symbol_page.hpp) | — |
| Symbol Editor | Save or revert a project facade and review publication | [browser.cpp](../native/browser.cpp) | — |
| Implementations | Open, add, copy, rename or replace implementation schematics | [extension.py](../native/extension.py) | implementations |
| Parameters | Edit typed defaults and declarations | [extension.py](../native/extension.py) | parameters |
| Profiles | Bind parameter, implementation and layout overrides | [extension.py](../native/extension.py) | profiles |
| PCB layouts | Create, import, assign or open boards | [browser.cpp](../native/browser.cpp) | layouts |
| Create Block | Review the circuit and open the new facade in Symbol Editor | [extension.py](../native/extension.py) | create |
| Facade pin table | Adjust pin location, length and angle | [extension.py](../native/extension.py) | pins |
| PCB import | Review board copy, ports and transforms | [extension.py](../native/extension.py) | board-form |
| PCB Editor | Move an imported group with native placement | [extension.py](../native/extension.py) | — |
| Operation results | Inspect reports and errors | [dialogs.hpp](../native/dialogs.hpp) | activity |
| Parameter form | Edit a parameter name, type, default and description | [extension.py](../native/extension.py) | parameter-form |
| Profile form | Set overrides for a named configuration | [extension.py](../native/extension.py) | profile-form |
| Pin geometry | Edit the location, angle and length of one facade pin | [extension.py](../native/extension.py) | pin-form |
| PCB review | Check board nets and layout coordinates before creating a copy | [dialogs.hpp](../native/dialogs.hpp) | board-review |
| Manifest error location | Jump to a marked declaration | [dependency_dialog.hpp](../native/dependency_dialog.hpp) | toml-error |
