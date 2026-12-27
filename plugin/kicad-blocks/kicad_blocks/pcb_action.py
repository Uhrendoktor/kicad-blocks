"""Headless PCB placement operations for the KUA-native editor UI.

This module contains no visual presentation. Multiple imported groups are
returned as copied choice data for the owning KUA editor to display using
KiCad's native wxWidgets controls.
"""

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


def placement_choice_request(board_path: Path) -> dict[str, Any]:
    """Build a copied native choice model from the board's validated sidecar."""
    board_path = Path(board_path).expanduser().resolve()
    manifest = read_pcb_placement_manifest(board_path)
    choices = [
        {
            "id": str(item["id"]),
            "label": (
                f"{item['instance_reference']} — {item.get('block', 'Block')} / "
                f"{item.get('layout_name', 'Layout')} ({len(item['item_uuids'])} board objects)"
            ),
        }
        for item in manifest["placements"]
    ]
    if not choices:
        raise ValueError("No imported KiCad Blocks placements are available on this board.")
    return {
        "title": "Place Imported Block Layout",
        "prompt": "Select the imported block group to move with KiCad's cursor tool:",
        "choices": choices,
    }


def run_native_placement(
    *,
    expected_board: Path | None = None,
    placement_id: str | None = None,
) -> dict[str, Any] | None:
    """Run the active-board operation or return a native choice request.

    If the sidecar contains one placement it is selected automatically. When
    several groups exist, the first call returns copied choices to KUA. The
    user selection is passed to the second call and validated again against
    the current board sidecar before any item handles are resolved.
    """
    from kipy import KiCad

    kicad = KiCad()
    try:
        board = kicad.get_board()
        if board is None:
            raise RuntimeError("No PCB board is open in PCB Editor.")

        board_path = _active_board_path(board)
        if expected_board is not None and board_path != Path(expected_board).expanduser().resolve():
            raise RuntimeError("The active PCB changed before placement.")

        manifest = read_pcb_placement_manifest(board_path)
        placements = manifest["placements"]
        if placement_id is None:
            if len(placements) > 1:
                return {"choice_request": placement_choice_request(board_path)}
            placement = placements[0]
        else:
            matches = [item for item in placements if str(item["id"]) == str(placement_id)]
            if len(matches) != 1:
                raise RuntimeError(
                    "The selected imported block group changed or no longer exists. "
                    "Reopen the native placement chooser and try again."
                )
            placement = matches[0]

        moved = move_placement_at_cursor(board, placement)
        return {
            "moved_items": moved,
            "instance_reference": str(placement["instance_reference"]),
        }
    finally:
        close = getattr(kicad, "close", None)
        if callable(close):
            close()


def main(*, expected_board: Path | None = None, placement_id: str | None = None):
    """Legacy script entrypoint; all multi-choice presentation requires KUA."""
    result = run_native_placement(expected_board=expected_board, placement_id=placement_id)
    if result and "choice_request" in result:
        raise RuntimeError(
            "Selecting among multiple imported block groups requires the KUA-native "
            "PCB Editor action. Enable the KiCad Blocks KUA extension."
        )
    return result
