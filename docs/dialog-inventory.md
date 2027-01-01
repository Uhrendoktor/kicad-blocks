# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1591 |
| choose | Select one option | extension.py · _poll_workers | 2013 |
| confirm | Approve a change | extension.py · _edit_library_facade | 941 |
| confirm | Approve a change | extension.py · _manage_implementations | 1266 |
| confirm | Approve a change | extension.py · _manage_implementations | 1271 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 825 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1542 |
| confirm | Approve a change | extension.py · _manage_parameters | 1150 |
| confirm | Approve a change | extension.py · _manage_profiles | 530 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1029 |
| confirm | Approve a change | extension.py · _poll_workers | 1990 |
| confirm | Approve a change | extension.py · _symbol_command | 976 |
| confirm | Approve a change | extension.py · on_command | 1819 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _add_git_library | 1375 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1410 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1478 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1424 |
| error | Review an error | extension.py · _poll_workers | 1939 |
| error | Review an error | extension.py · _poll_workers | 1954 |
| error | Review an error | extension.py · _poll_workers | 2049 |
| error | Review an error | extension.py · on_command | 1828 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1612 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1222 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1264 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 749 |
| form | Edit typed values | extension.py · _board_form | 1631 |
| form | Edit typed values | extension.py · _creation_form | 1580 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1074 |
| form | Edit typed values | extension.py · _manage_implementations | 1214 |
| form | Edit typed values | extension.py · _manage_layout_add | 714 |
| form | Edit typed values | extension.py · _parameter_details | 1121 |
| form | Edit typed values | extension.py · _profile_details | 483 |
| manage | Choose an action and record | extension.py · _choose_record | 1658 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1062 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1194 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1131 |
| manage | Choose an action and record | extension.py · _manage_profiles | 508 |
| output | Choose a report destination | extension.py · _catalog_report | 1673 |
| output | Choose a report destination | extension.py · on_command | 1738 |
| output | Choose a report destination | properties.py · command | 350 |
| package_dialog | Edit and install library dependencies | extension.py · _library_dependencies | 1393 |
| prompt | Enter a value | extension.py · _add_git_library | 1368 |
| prompt | Enter a value | extension.py · _manage_implementations | 1257 |
| prompt | Enter a value | extension.py · _manage_library_create | 1427 |
| report | Read an operation result | extension.py · _launch | 1913 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1024 |
| report | Read an operation result | extension.py · _poll_workers | 1959 |
| report | Read an operation result | extension.py · _poll_workers | 1989 |
| report | Read an operation result | extension.py · _poll_workers | 2060 |
| save_board | Save a new board | extension.py · _board_form | 1643 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 704 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1346 |
