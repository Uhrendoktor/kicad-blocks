# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | extension.py · _creation_form | 1616 |
| choose | Select one option | extension.py · _poll_workers | 2038 |
| confirm | Approve a change | extension.py · _edit_library_facade | 947 |
| confirm | Approve a change | extension.py · _manage_implementations | 1272 |
| confirm | Approve a change | extension.py · _manage_implementations | 1277 |
| confirm | Approve a change | extension.py · _manage_layout_remove | 831 |
| confirm | Approve a change | extension.py · _manage_library_remove | 1567 |
| confirm | Approve a change | extension.py · _manage_parameters | 1156 |
| confirm | Approve a change | extension.py · _manage_profiles | 536 |
| confirm | Approve a change | extension.py · _poll_symbol_editor | 1035 |
| confirm | Approve a change | extension.py · _poll_workers | 2015 |
| confirm | Approve a change | extension.py · _symbol_command | 982 |
| confirm | Approve a change | extension.py · on_command | 1844 |
| confirm | Approve a change | properties.py · command | 357 |
| directory_dialog | Select a folder | extension.py · _add_git_library | 1386 |
| directory_dialog | Select a folder | extension.py · _library_dependencies | 1412 |
| directory_dialog | Select a folder | extension.py · _manage_library_add | 1437 |
| directory_dialog | Select a folder | extension.py · _manage_library_change | 1503 |
| directory_dialog | Select a folder | extension.py · _manage_library_create | 1451 |
| error | Review an error | extension.py · _library_dependencies | 1417 |
| error | Review an error | extension.py · _poll_workers | 1964 |
| error | Review an error | extension.py · _poll_workers | 1979 |
| error | Review an error | extension.py · _poll_workers | 2074 |
| error | Review an error | extension.py · on_command | 1853 |
| error | Review an error | properties.py · select | 111 |
| error | Review an error | properties.py · tick | 225 |
| error | Review an error | properties.py · tick | 235 |
| file_dialog | Open a file | extension.py · _board_form | 1637 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1228 |
| file_dialog | Open a file | extension.py · _manage_implementations | 1270 |
| file_dialog | Open a file | extension.py · _manage_layout_add | 755 |
| form | Edit typed values | extension.py · _board_form | 1656 |
| form | Edit typed values | extension.py · _creation_form | 1605 |
| form | Edit typed values | extension.py · _manage_facade_geometry | 1080 |
| form | Edit typed values | extension.py · _manage_implementations | 1220 |
| form | Edit typed values | extension.py · _manage_layout_add | 720 |
| form | Edit typed values | extension.py · _parameter_details | 1127 |
| form | Edit typed values | extension.py · _profile_details | 489 |
| manage | Choose an action and record | extension.py · _choose_record | 1683 |
| manage | Choose an action and record | extension.py · _manage_facade_geometry | 1068 |
| manage | Choose an action and record | extension.py · _manage_implementations | 1200 |
| manage | Choose an action and record | extension.py · _manage_parameters | 1137 |
| manage | Choose an action and record | extension.py · _manage_profiles | 514 |
| output | Choose a report destination | extension.py · _catalog_report | 1698 |
| output | Choose a report destination | extension.py · on_command | 1763 |
| output | Choose a report destination | properties.py · command | 350 |
| package_dialog | Edit and install library dependencies | extension.py · _library_dependencies | 1408 |
| prompt | Enter a value | extension.py · _add_git_library | 1379 |
| prompt | Enter a value | extension.py · _manage_implementations | 1263 |
| prompt | Enter a value | extension.py · _manage_library_create | 1454 |
| report | Read an operation result | extension.py · _launch | 1938 |
| report | Read an operation result | extension.py · _poll_symbol_editor | 1030 |
| report | Read an operation result | extension.py · _poll_workers | 1984 |
| report | Read an operation result | extension.py · _poll_workers | 2014 |
| report | Read an operation result | extension.py · _poll_workers | 2085 |
| save_board | Save a new board | extension.py · _board_form | 1668 |
| show_layout_manager | Manage boards | extension.py · _open_layout_manager | 710 |
| show_library_manager | Manage library folders | extension.py · _open_library_manager | 1357 |
