# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1631 |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2072 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _edit_library_facade | 960 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1287 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1292 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_remove | 843 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_remove | 1582 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1171 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 548 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1048 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2049 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _symbol_command | 995 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1878 |
| confirm | Approve a change | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 364 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1401 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1427 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_add | 1452 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_change | 1518 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1466 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1432 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 1998 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2013 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2108 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1887 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · select | 111 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 232 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 242 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1652 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1243 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1285 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 767 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1681 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1620 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1093 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1235 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 732 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _parameter_details | 1142 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _profile_details | 501 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _choose_record | 1708 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1081 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1215 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1152 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 526 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · _catalog_report | 1723 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1788 |
| output | Choose a report destination | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 357 |
| package_dialog | Edit and install library dependencies | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1423 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1394 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1278 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1469 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _launch | 1972 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1043 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2018 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2048 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2119 |
| save_board | Save a new board | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1693 |
| show_layout_manager | Manage boards | [bridge/extension.py](../native/bridge/extension.py) · _open_layout_manager | 722 |
| show_library_manager | Manage library folders | [bridge/extension.py](../native/bridge/extension.py) · _open_library_manager | 1372 |
