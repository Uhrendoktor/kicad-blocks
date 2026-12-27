"""PCB Editor action for moving a previously imported block layout at the cursor."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kicad_blocks.pcb_placement import (
    move_placement_at_cursor,
    read_pcb_placement_manifest,
)


def _active_board_path(board) -> Path:
    """Resolve the active board filename, using the KiCad project path if relative.

    Raises when the active document has no usable filename or a relative
    filename has no project directory.
    """
    document = board.document
    filename = str(getattr(document, "board_filename", "") or getattr(board, "name", "")).strip()
    if not filename:
        raise RuntimeError("KiCad did not report a file name for the active PCB board.")
    candidate = Path(filename).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()

    project = getattr(document, "project", None)
    project_path = str(getattr(project, "path", "") or "").strip()
    if not project_path:
        raise RuntimeError(
            "KiCad did not report the project directory for the active PCB board. "
            "Save the board in a KiCad project before using interactive block placement."
        )
    return (Path(project_path).expanduser() / candidate).resolve()


def _choose_placement(placements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the sole placement or show a chooser for multiple imported groups.

    Returns None when the user cancels or closes the chooser.
    """
    if len(placements) == 1:
        return placements[0]

    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Place Imported Block Layout")
    root.resizable(False, False)
    root.geometry("520x150")
    selected: dict[str, Any] = {"placement": None}
    labels = [
        f"{item['instance_reference']} — {item.get('block', 'Block')} / {item.get('layout_name', 'Layout')} "
        f"({len(item['item_uuids'])} board objects)"
        for item in placements
    ]

    ttk.Label(
        root,
        text="Select the imported block group to move with KiCad's cursor tool:",
        wraplength=480,
    ).pack(padx=16, pady=(16, 8), anchor="w")
    choice = tk.StringVar(value=labels[0])
    combo = ttk.Combobox(root, textvariable=choice, values=labels, state="readonly", width=68)
    combo.pack(padx=16, fill="x")
    combo.current(0)

    buttons = ttk.Frame(root)
    buttons.pack(padx=16, pady=16, anchor="e")

    def accept() -> None:
        try:
            selected["placement"] = placements[labels.index(choice.get())]
        except ValueError:
            selected["placement"] = None
        root.destroy()

    def cancel() -> None:
        root.destroy()

    ttk.Button(buttons, text="Move at cursor", command=accept).pack(side="right", padx=(8, 0))
    ttk.Button(buttons, text="Cancel", command=cancel).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", cancel)
    combo.bind("<Return>", lambda _event: accept())
    root.bind("<Escape>", lambda _event: cancel())
    root.mainloop()
    return selected["placement"]


def _show_error(error: Exception, *, title: str = "KiCad Blocks — PCB placement") -> None:
    """Present a placement failure in a Tk error dialog with a console fallback."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, str(error), parent=root)
        root.destroy()
    except (ImportError, RuntimeError):
        print(f"{title} failed: {error}")


def main(*, expected_board: Path | None = None) -> None:
    """Run the active-board imported-block placement action.

    expected_board prevents a delayed action from targeting a different
    document than the one that launched it. The sidecar selects the imported
    item group; KiCad owns the interactive move/confirm/cancel loop. Errors
    are shown to the user rather than escaping the IPC entry point.
    """
    try:
        from kipy import KiCad

        kicad = KiCad()
        board = kicad.get_board()
        if board is None:
            raise RuntimeError("No PCB board is open in PCB Editor.")

        board_path = _active_board_path(board)
        if expected_board is not None and board_path != expected_board.resolve():
            raise RuntimeError("The active PCB changed before placement.")
        manifest = read_pcb_placement_manifest(board_path)
        placement = _choose_placement(manifest["placements"])
        if placement is None:
            return

        print(
            "KiCad Blocks: moving imported block "
            f"{placement['instance_reference']} using native PCB cursor placement."
        )
        # This is the final IPC request: KiCad keeps its server busy until the
        # user commits or cancels the interactive move with its normal UI.
        move_placement_at_cursor(board, placement)
    except Exception as exc:  # noqa: BLE001 - present IPC and data errors to the KiCad user
        _show_error(exc)
