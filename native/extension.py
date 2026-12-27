"""Per-editor KUA entry point for the Functional Block Library.

KUA imports this module in the editor's embedded-Python interpreter. The native
binding owns the wxWidgets menu, browser and their callbacks; this module owns
the per-editor library records, filtering and selected-record identity.

All UI callbacks run on the owning KiCad GUI thread. Keep editor operations
short: capture the active file, full sheet-instance path, selected UUIDs and
selected block revision, then launch native.launch_worker(). The worker has a
separate interpreter and official KiCad IPC client; never wait synchronously
for that worker from the GUI thread. Only copied strings and stable identifiers
cross that process boundary. Reset and shutdown must close the native UI and
drop editor-scoped records before the KUA interpreter is torn down.
"""