# Native dialog inventory

Generated from Python call sites and the C++ binding catalog. These locations identify requests. Desktop testing covers actual OS dialogs separately.

| Native method | Task | Caller | Line |
| --- | --- | --- | --- |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1630 |
| choose | Select one option | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2071 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _edit_library_facade | 959 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1286 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1291 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_remove | 843 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_remove | 1581 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1170 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 548 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1047 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2048 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · _symbol_command | 994 |
| confirm | Approve a change | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1877 |
| confirm | Approve a change | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 364 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1400 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1426 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_add | 1451 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_change | 1517 |
| directory_dialog | Select a folder | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1465 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1431 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 1997 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2012 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2107 |
| error | Review an error | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1886 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · select | 111 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 232 |
| error | Review an error | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · tick | 242 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1651 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1242 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1284 |
| file_dialog | Open a file | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 767 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1680 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _creation_form | 1619 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1092 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1234 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _manage_layout_add | 732 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _parameter_details | 1141 |
| form | Edit typed values | [bridge/extension.py](../native/bridge/extension.py) · _profile_details | 501 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _choose_record | 1707 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_facade_geometry | 1080 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1214 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_parameters | 1151 |
| manage | Choose an action and record | [bridge/extension.py](../native/bridge/extension.py) · _manage_profiles | 526 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · _catalog_report | 1722 |
| output | Choose a report destination | [bridge/extension.py](../native/bridge/extension.py) · on_command | 1787 |
| output | Choose a report destination | [kicad_blocks/properties.py](../native/kicad_blocks/properties.py) · command | 357 |
| package_dialog | Edit and install library dependencies | [bridge/extension.py](../native/bridge/extension.py) · _library_dependencies | 1422 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _add_git_library | 1393 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_implementations | 1277 |
| prompt | Enter a value | [bridge/extension.py](../native/bridge/extension.py) · _manage_library_create | 1468 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _launch | 1971 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_symbol_editor | 1042 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2017 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2047 |
| report | Read an operation result | [bridge/extension.py](../native/bridge/extension.py) · _poll_workers | 2118 |
| save_board | Save a new board | [bridge/extension.py](../native/bridge/extension.py) · _board_form | 1692 |
| show_layout_manager | Manage boards | [bridge/extension.py](../native/bridge/extension.py) · _open_layout_manager | 722 |
| show_library_manager | Manage library folders | [bridge/extension.py](../native/bridge/extension.py) · _open_library_manager | 1371 |
