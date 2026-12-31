# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1487 |
| choose | Select one option | extension.py · _poll_workers | 1895 |
| confirm | Approve a change | extension.py · _edit_library_facade | 914 |
| confirm | Approve a change | extension.py · _manage_implementations | 1234 |
| confirm | Approve a change | extension.py · _manage_implementations | 1239 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 798 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1438 |
| confirm | Approve a change | extension.py · _manage_parameters | 1118 |
| confirm | Approve a change | extension.py · _manage_profiles | 503 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1001 |
| confirm | Approve a change | extension.py · _poll_workers | 1872 |
| confirm | Approve a change | extension.py · _symbol_command | 948 |
| confirm | Approve a change | extension.py · on_command | 1706 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1321 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1386 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1332 |
| error | Review an error | extension.py · _poll_workers | 1825 |
| error | Review an error | extension.py · _poll_workers | 1840 |
| error | Review an error | extension.py · _poll_workers | 1931 |
| error | Review an error | extension.py · on_command | 1714 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1508 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1190 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1232 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 722 |
| form | Edit typed values | extension.py · _board_form | 1527 |
| form | Edit typed values | extension.py · _creation_form | 1476 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1046 |
| form | Edit typed values | extension.py · _manage_implementations | 1182 |
| form | Edit typed values | extension.py · _manage_layout_add | 687 |
| form | Edit typed values | extension.py · _parameter_details | 1089 |
| form | Edit typed values | extension.py · _profile_details | 456 |
| manage | Choose an action and record | extension.py · _choose_record | 1554 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1034 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1162 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1099 |
| manage | Choose an action and record | extension.py · _manage_profiles | 481 |
| output | Choose a report destination | extension.py · _catalog_report | 1569 |
| output | Choose a report destination | extension.py · on_command | 1631 |
| output | Choose a report destination | properties.py · command | 350 |
| prompt | Enter a value | extension.py · _manage_implementations | 1225 |
| prompt | Enter a value | extension.py · _manage_library_create | 1335 |
| report | Read an operation result | extension.py · _launch | 1799 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 996 |
| report | Read an operation result | extension.py · _poll_workers | 1871 |
| report | Read an operation result | extension.py · _poll_workers | 1942 |
| save_board | Save a new board | extension.py · _board_form | 1539 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 677 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1314 |
