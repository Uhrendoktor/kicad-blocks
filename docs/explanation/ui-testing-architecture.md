# Native UI testing

The [screen catalog](../../tests/ui_contract_catalog.json) maps tasks to production source and screenshots. The [dialog catalog](../../tests/dialog_callsite_catalog.json) describes native binding methods. The inventory scripts verify source markers, image names, method bindings and callers. Regenerate the inventories after changing either source or catalog.

The production Python dispatcher and worker are tested with copied editor identities, live temporary libraries, changed revisions and consent decisions. A separate boundary test inspects every runtime and installer module for Python GUI imports.

The packaged extension runs inside a real wxWidgets test application with a disposable editor adapter. Its [smoke test](../../native/tests/smoke.cpp) exercises native controls, managers, Properties and teardown. It uses test preview surfaces to check routing. The [live driver](../../native/tests/live_capture.cpp) runs inside the pinned Eeschema process to check actual GAL drawings and tool behavior. It runs only in the disposable exact-source job.

See [platform acceptance](../platform-acceptance-matrix.md) for remaining human checks.
