# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1619 |
| choose | Select one option | extension.py · _poll_workers | 2041 |
| confirm | Approve a change | extension.py · _edit_library_facade | 947 |
| confirm | Approve a change | extension.py · _manage_implementations | 1272 |
| confirm | Approve a change | extension.py · _manage_implementations | 1277 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 831 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1570 |
| confirm | Approve a change | extension.py · _manage_parameters | 1156 |
| confirm | Approve a change | extension.py · _manage_profiles | 536 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1035 |
| confirm | Approve a change | extension.py · _poll_workers | 2018 |
| confirm | Approve a change | extension.py · _symbol_command | 982 |
| confirm | Approve a change | extension.py · on_command | 1847 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _add_git_library | 1386 |
| directory_dialog | Select a folder | extension.py · _library_dependencies | 1415 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1440 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1506 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1454 |
| error | Review an error | extension.py · _library_dependencies | 1420 |
| error | Review an error | extension.py · _poll_workers | 1967 |
| error | Review an error | extension.py · _poll_workers | 1982 |
| error | Review an error | extension.py · _poll_workers | 2077 |
| error | Review an error | extension.py · on_command | 1856 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1640 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1228 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1270 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 755 |
| form | Edit typed values | extension.py · _board_form | 1659 |
| form | Edit typed values | extension.py · _creation_form | 1608 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1080 |
| form | Edit typed values | extension.py · _manage_implementations | 1220 |
| form | Edit typed values | extension.py · _manage_layout_add | 720 |
| form | Edit typed values | extension.py · _parameter_details | 1127 |
| form | Edit typed values | extension.py · _profile_details | 489 |
| manage | Choose an action and record | extension.py · _choose_record | 1686 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1068 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1200 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1137 |
| manage | Choose an action and record | extension.py · _manage_profiles | 514 |
| output | Choose a report destination | extension.py · _catalog_report | 1701 |
| output | Choose a report destination | extension.py · on_command | 1766 |
| output | Choose a report destination | properties.py · command | 350 |
| package_dialog | Edit and install library dependencies | extension.py · _library_dependencies | 1411 |
| prompt | Enter a value | extension.py · _add_git_library | 1379 |
| prompt | Enter a value | extension.py · _manage_implementations | 1263 |
| prompt | Enter a value | extension.py · _manage_library_create | 1457 |
| report | Read an operation result | extension.py · _launch | 1941 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1030 |
| report | Read an operation result | extension.py · _poll_workers | 1987 |
| report | Read an operation result | extension.py · _poll_workers | 2017 |
| report | Read an operation result | extension.py · _poll_workers | 2088 |
| save_board | Save a new board | extension.py · _board_form | 1671 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 710 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1357 |
