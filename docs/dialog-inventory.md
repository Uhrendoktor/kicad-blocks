# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1628 |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2069 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _edit_library_facade | 959 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1284 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1289 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_remove | 843 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_remove | 1579 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1168 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 548 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1047 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2046 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _symbol_command | 994 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1875 |
| confirm | Approve a change | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 364 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1398 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1424 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_add | 1449 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_change | 1515 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1463 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1429 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 1995 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2010 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2105 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1884 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · select | 111 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 232 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 242 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1649 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1240 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1282 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 767 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1678 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1617 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1092 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1232 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 732 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _parameter_details | 1139 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _profile_details | 501 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _choose_record | 1705 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1080 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1212 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1149 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 526 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · _catalog_report | 1720 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1785 |
| output | Choose a report destination | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 357 |
| package_dialog | Edit and install library dependencies | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1420 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1391 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1275 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1466 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _launch | 1969 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1042 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2015 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2045 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2116 |
| save_board | Save a new board | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1690 |
| show_layout_manager | Manage boards | [bridge/extension.py](../native/bridge/extension.py) · _open_layout_manager | 722 |
| show_library_manager | Manage library folders | [bridge/extension.py](../native/bridge/extension.py) · _open_library_manager | 1369 |
