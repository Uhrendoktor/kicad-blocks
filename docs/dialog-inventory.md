# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1517 |
| choose | Select one option | extension.py · _poll_workers | 1926 |
| confirm | Approve a change | extension.py · _edit_library_facade | 939 |
| confirm | Approve a change | extension.py · _manage_implementations | 1264 |
| confirm | Approve a change | extension.py · _manage_implementations | 1269 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 823 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1468 |
| confirm | Approve a change | extension.py · _manage_parameters | 1148 |
| confirm | Approve a change | extension.py · _manage_profiles | 528 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1027 |
| confirm | Approve a change | extension.py · _poll_workers | 1903 |
| confirm | Approve a change | extension.py · _symbol_command | 974 |
| confirm | Approve a change | extension.py · on_command | 1736 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1351 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1416 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1362 |
| error | Review an error | extension.py · _poll_workers | 1856 |
| error | Review an error | extension.py · _poll_workers | 1871 |
| error | Review an error | extension.py · _poll_workers | 1962 |
| error | Review an error | extension.py · on_command | 1745 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1538 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1220 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1262 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 747 |
| form | Edit typed values | extension.py · _board_form | 1557 |
| form | Edit typed values | extension.py · _creation_form | 1506 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1072 |
| form | Edit typed values | extension.py · _manage_implementations | 1212 |
| form | Edit typed values | extension.py · _manage_layout_add | 712 |
| form | Edit typed values | extension.py · _parameter_details | 1119 |
| form | Edit typed values | extension.py · _profile_details | 481 |
| manage | Choose an action and record | extension.py · _choose_record | 1584 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1060 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1192 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1129 |
| manage | Choose an action and record | extension.py · _manage_profiles | 506 |
| output | Choose a report destination | extension.py · _catalog_report | 1599 |
| output | Choose a report destination | extension.py · on_command | 1661 |
| output | Choose a report destination | properties.py · command | 350 |
| prompt | Enter a value | extension.py · _manage_implementations | 1255 |
| prompt | Enter a value | extension.py · _manage_library_create | 1365 |
| report | Read an operation result | extension.py · _launch | 1830 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1022 |
| report | Read an operation result | extension.py · _poll_workers | 1902 |
| report | Read an operation result | extension.py · _poll_workers | 1973 |
| save_board | Save a new board | extension.py · _board_form | 1569 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 702 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1344 |
