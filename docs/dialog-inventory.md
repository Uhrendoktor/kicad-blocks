# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1516 |
| choose | Select one option | extension.py · _poll_workers | 1924 |
| confirm | Approve a change | extension.py · _edit_library_facade | 939 |
| confirm | Approve a change | extension.py · _manage_implementations | 1263 |
| confirm | Approve a change | extension.py · _manage_implementations | 1268 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 823 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1467 |
| confirm | Approve a change | extension.py · _manage_parameters | 1147 |
| confirm | Approve a change | extension.py · _manage_profiles | 528 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1026 |
| confirm | Approve a change | extension.py · _poll_workers | 1901 |
| confirm | Approve a change | extension.py · _symbol_command | 973 |
| confirm | Approve a change | extension.py · on_command | 1735 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1350 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1415 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1361 |
| error | Review an error | extension.py · _poll_workers | 1854 |
| error | Review an error | extension.py · _poll_workers | 1869 |
| error | Review an error | extension.py · _poll_workers | 1960 |
| error | Review an error | extension.py · on_command | 1743 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1537 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1219 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1261 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 747 |
| form | Edit typed values | extension.py · _board_form | 1556 |
| form | Edit typed values | extension.py · _creation_form | 1505 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1071 |
| form | Edit typed values | extension.py · _manage_implementations | 1211 |
| form | Edit typed values | extension.py · _manage_layout_add | 712 |
| form | Edit typed values | extension.py · _parameter_details | 1118 |
| form | Edit typed values | extension.py · _profile_details | 481 |
| manage | Choose an action and record | extension.py · _choose_record | 1583 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1059 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1191 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1128 |
| manage | Choose an action and record | extension.py · _manage_profiles | 506 |
| output | Choose a report destination | extension.py · _catalog_report | 1598 |
| output | Choose a report destination | extension.py · on_command | 1660 |
| output | Choose a report destination | properties.py · command | 350 |
| prompt | Enter a value | extension.py · _manage_implementations | 1254 |
| prompt | Enter a value | extension.py · _manage_library_create | 1364 |
| report | Read an operation result | extension.py · _launch | 1828 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1021 |
| report | Read an operation result | extension.py · _poll_workers | 1900 |
| report | Read an operation result | extension.py · _poll_workers | 1971 |
| save_board | Save a new board | extension.py · _board_form | 1568 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 702 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1343 |
