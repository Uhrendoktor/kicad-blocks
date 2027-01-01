# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1618 |
| choose | Select one option | extension.py · _poll_workers | 2040 |
| confirm | Approve a change | extension.py · _edit_library_facade | 946 |
| confirm | Approve a change | extension.py · _manage_implementations | 1271 |
| confirm | Approve a change | extension.py · _manage_implementations | 1276 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 830 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1569 |
| confirm | Approve a change | extension.py · _manage_parameters | 1155 |
| confirm | Approve a change | extension.py · _manage_profiles | 535 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1034 |
| confirm | Approve a change | extension.py · _poll_workers | 2017 |
| confirm | Approve a change | extension.py · _symbol_command | 981 |
| confirm | Approve a change | extension.py · on_command | 1846 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _add_git_library | 1385 |
| directory_dialog | Select a folder | extension.py · _library_dependencies | 1414 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1439 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1505 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1453 |
| error | Review an error | extension.py · _library_dependencies | 1419 |
| error | Review an error | extension.py · _poll_workers | 1966 |
| error | Review an error | extension.py · _poll_workers | 1981 |
| error | Review an error | extension.py · _poll_workers | 2076 |
| error | Review an error | extension.py · on_command | 1855 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1639 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1227 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1269 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 754 |
| form | Edit typed values | extension.py · _board_form | 1658 |
| form | Edit typed values | extension.py · _creation_form | 1607 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1079 |
| form | Edit typed values | extension.py · _manage_implementations | 1219 |
| form | Edit typed values | extension.py · _manage_layout_add | 719 |
| form | Edit typed values | extension.py · _parameter_details | 1126 |
| form | Edit typed values | extension.py · _profile_details | 488 |
| manage | Choose an action and record | extension.py · _choose_record | 1685 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1067 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1199 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1136 |
| manage | Choose an action and record | extension.py · _manage_profiles | 513 |
| output | Choose a report destination | extension.py · _catalog_report | 1700 |
| output | Choose a report destination | extension.py · on_command | 1765 |
| output | Choose a report destination | properties.py · command | 350 |
| package_dialog | Edit and install library dependencies | extension.py · _library_dependencies | 1410 |
| prompt | Enter a value | extension.py · _add_git_library | 1378 |
| prompt | Enter a value | extension.py · _manage_implementations | 1262 |
| prompt | Enter a value | extension.py · _manage_library_create | 1456 |
| report | Read an operation result | extension.py · _launch | 1940 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1029 |
| report | Read an operation result | extension.py · _poll_workers | 1986 |
| report | Read an operation result | extension.py · _poll_workers | 2016 |
| report | Read an operation result | extension.py · _poll_workers | 2087 |
| save_board | Save a new board | extension.py · _board_form | 1670 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 709 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1356 |
