# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1581 |
| choose | Select one option | extension.py · _poll_workers | 1998 |
| confirm | Approve a change | extension.py · _edit_library_facade | 939 |
| confirm | Approve a change | extension.py · _manage_implementations | 1264 |
| confirm | Approve a change | extension.py · _manage_implementations | 1269 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 823 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1532 |
| confirm | Approve a change | extension.py · _manage_parameters | 1148 |
| confirm | Approve a change | extension.py · _manage_profiles | 528 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1027 |
| confirm | Approve a change | extension.py · _poll_workers | 1975 |
| confirm | Approve a change | extension.py · _symbol_command | 974 |
| confirm | Approve a change | extension.py · on_command | 1804 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _add_git_library | 1365 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1400 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1468 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1414 |
| error | Review an error | extension.py · _poll_workers | 1924 |
| error | Review an error | extension.py · _poll_workers | 1939 |
| error | Review an error | extension.py · _poll_workers | 2034 |
| error | Review an error | extension.py · on_command | 1813 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1602 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1220 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1262 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 747 |
| form | Edit typed values | extension.py · _board_form | 1621 |
| form | Edit typed values | extension.py · _creation_form | 1570 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1072 |
| form | Edit typed values | extension.py · _manage_implementations | 1212 |
| form | Edit typed values | extension.py · _manage_layout_add | 712 |
| form | Edit typed values | extension.py · _parameter_details | 1119 |
| form | Edit typed values | extension.py · _profile_details | 481 |
| manage | Choose an action and record | extension.py · _choose_record | 1648 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1060 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1192 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1129 |
| manage | Choose an action and record | extension.py · _manage_profiles | 506 |
| output | Choose a report destination | extension.py · _catalog_report | 1663 |
| output | Choose a report destination | extension.py · on_command | 1725 |
| output | Choose a report destination | properties.py · command | 350 |
| package_dialog | Edit and install library dependencies | extension.py · _library_dependencies | 1383 |
| prompt | Enter a value | extension.py · _add_git_library | 1358 |
| prompt | Enter a value | extension.py · _manage_implementations | 1255 |
| prompt | Enter a value | extension.py · _manage_library_create | 1417 |
| report | Read an operation result | extension.py · _launch | 1898 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1022 |
| report | Read an operation result | extension.py · _poll_workers | 1944 |
| report | Read an operation result | extension.py · _poll_workers | 1974 |
| report | Read an operation result | extension.py · _poll_workers | 2045 |
| save_board | Save a new board | extension.py · _board_form | 1633 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 702 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1344 |
