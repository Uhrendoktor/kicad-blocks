"""Legacy Tk compatibility frontend. Excluded from the KUA installation."""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import editor_actions
from .auto_dependencies import synchronize_block_dependencies
from .editor_actions import (
    InstanceSaveError,
    _active_sheet_source,
    _apply_facade_pin_geometry,
    _block_record_for_instance,
    _create_and_place,
    _ensure_project_facade_catalog,
    _facade_pin_geometry_rows,
    _field_value,
    _filter_library_records,
    _focus_schematic_items_in_editor,
    _launch_block_asset,
    _layout_choices,
    _library_record_for_instance,
    _library_roots_for,
    _list_library_records,
    _new_blank_pcb_source,
    _new_blank_schematic_source,
    _open_generated_pcb_copy,
    _parameter_values_for_instance,
    _preferred_library_selection,
    _publish_record,
    _refresh_placed_facade_instances,
    _register_block,
    _register_implementation_catalog,
    _reload_symbol_library,
    _resolve_variant_text,
    _safe_schematic_selection,
    _save_block_layouts,
    _save_block_profiles,
    _save_block_variants,
    _schematic_page_center_mm,
    _selected_sheet_symbol_source,
    _selected_symbol,
    _selected_symbols,
    _start_native_symbol_placement,
    _symbol_identifier,
    _update_schematic_item_checked,
    _write_instance_configuration,
    action_groups,
    block_asset,
    instance_configuration_fields,
    instance_layout,
    make_selected_local,
    open_instance_implementation,
    place_library_record,
    project_directory,
    sync_selected_local,
)
from .model import (
    LAYOUT_FIELD_NAME,
    PROFILE_FIELD_NAME,
    VARIANT_FIELD_NAME,
    parameter_field_name,
    resolve_parameter_values,
    resolve_profile_configuration,
    resolve_variant_implementation,
)
from .operations import (
    export_block_bom,
    find_kicad_cli,
    validate_block_library,
    validate_block_tree,
)
from .pcb_layout import BlockLayoutPlacement, merge_block_layout, merge_block_layouts
from .pcb_placement import placement_manifest_path, write_pcb_placement_manifest
from .repository import (
    LIBRARY_CATALOG_NAME,
    LIBRARY_NICKNAME,
    add_library_root,
    atomic_write,
    build_project_symbol_catalog,
    create_block,
    default_library_root,
    link_instance_to_local_copy,
    list_blocks,
    local_copy_for_instance,
    make_local_copy,
    register_project_symbol_library,
    remove_library_root,
    set_library_root,
)
from .repository import library_roots as configured_library_roots

__all__ = [
    "LIBRARY_CATALOG_NAME",
    "_active_sheet_source",
    "_facade_pin_geometry_rows",
    "_focus_schematic_items_in_editor",
    "_library_record_for_instance",
    "_refresh_placed_facade_instances",
    "_register_block",
    "_resolve_variant_text",
    "_save_block_profiles",
    "_schematic_page_center_mm",
    "_start_native_symbol_placement",
    "_symbol_identifier",
    "_update_schematic_item_checked",
    "atomic_write",
    "block_asset",
    "build_project_symbol_catalog",
    "create_block",
    "json",
    "link_instance_to_local_copy",
    "make_local_copy",
    "register_project_symbol_library",
    "shutil",
]

LOG = logging.getLogger("kicad_blocks")

# Load Tk only for a legacy toolbar command.
tk = None
ttk = None
filedialog = None
messagebox = None
simpledialog = None


def _load_tkinter() -> None:
    """Load the optional desktop UI toolkit when the manager is run."""
    global tk, ttk, filedialog, messagebox, simpledialog
    if tk is not None:
        return

    import tkinter as tkinter_module
    from tkinter import filedialog as filedialog_module
    from tkinter import messagebox as messagebox_module
    from tkinter import simpledialog as simpledialog_module
    from tkinter import ttk as ttk_module

    tk = tkinter_module
    ttk = ttk_module
    filedialog = filedialog_module
    messagebox = messagebox_module
    simpledialog = simpledialog_module


def _configure_tk_theme(root):
    """Keep Tk optional for the in-process extension and headless workflows."""
    from .theme import apply_tk_theme

    return apply_tk_theme(root)


def _auto_hide_scrollbar(master, **options):
    """Create the shared compact scrollbar using the window's current palette."""
    from .theme import AutoHideScrollbar, palette_for_theme

    options.pop("style", None)
    owner = master.winfo_toplevel()
    palette = getattr(owner, "_kicad_blocks_palette", None) or palette_for_theme()
    return AutoHideScrollbar(master, palette=palette, **options)


def _visible_table_rows(item_count: int, *, maximum: int = 8) -> int:
    """Return a compact Treeview height based on real rows, capped for long lists."""
    rows = max(0, int(item_count))
    limit = max(1, int(maximum))
    return min(max(1, rows), limit)


def _set_window_geometry(window, width: int, height: int, min_width: int, min_height: int) -> None:
    """Size a completed dialog to its content and keep every action visible."""
    window.update_idletasks()
    sw = max(int(window.winfo_screenwidth()), 640)
    sh = max(int(window.winfo_screenheight()), 480)
    usable_width = max(640, sw - 80)
    usable_height = max(480, sh - 100)
    try:
        requested_width = int(window.winfo_reqwidth())
        requested_height = int(window.winfo_reqheight())
    except Exception:
        # Tests and non-GUI callers can provide lightweight window adapters
        # without Tk's measurement methods; actual Tk sizing failures should
        # also fall back to the explicit geometry instead of aborting startup.
        LOG.debug("Could not query requested Tk geometry; using configured size", exc_info=True)
        requested_width, requested_height = width, height
    w = min(max(width, requested_width), usable_width)
    h = min(max(height, requested_height), usable_height)
    window.geometry(f"{w}x{h}+{max(0, (sw-w)//2)}+{max(0, (sh-h)//2)}")
    window.minsize(min(min_width, w), min(min_height, h))
    master = getattr(window, "master", None)
    if master is not None:
        with contextlib.suppress(tk.TclError):
            window.transient(master)



def _attach_tk_window_to_editor(window, _editor_window_id: str | None = None) -> bool:
    """Associate a Tk dialog with its parent inside this plugin process.

    KiCad IPC does not expose a portable cross-process native window handle or
    transient-owner API. Tk's portable transient relationship is limited to
    windows managed by this Tk interpreter; do not mutate foreign window IDs.
    """
    master = getattr(window, "master", None)
    if master is None:
        return False
    try:
        window.transient(master)
        return True
    except (AttributeError, tk.TclError):
        LOG.debug("Could not associate the Tk dialog with its in-process parent", exc_info=True)
        return False

def _add_tooltip(widget, text: str, *, placement: str = "below-left") -> None:
    """Attach a small themed tooltip without obscuring nearby controls.

    `placement="above-right"` is useful for search fields above a results table:
    keyboard focus can still reveal the hint without covering the table headings.
    """
    if placement not in {"below-left", "above-right"}:
        raise ValueError(f"Unsupported tooltip placement: {placement!r}")
    tooltip = [None]

    def show(_event=None):
        if tooltip[0] is not None or not widget.winfo_exists():
            return
        palette = getattr(widget.winfo_toplevel(), "_kicad_blocks_palette", {})
        background = palette.get("surface_alt", "#e8eaed")
        foreground = palette.get("foreground", "#20252a")
        popup = tk.Toplevel(widget)
        popup.wm_overrideredirect(True)
        with contextlib.suppress(tk.TclError):
            popup.wm_attributes("-topmost", True)
        label = tk.Label(
            popup,
            text=text,
            background=background,
            foreground=foreground,
            relief="solid",
            borderwidth=1,
            padx=7,
            pady=4,
            font=("TkDefaultFont", 9),
        )
        label.pack()
        popup.update_idletasks()
        popup_width = popup.winfo_reqwidth()
        popup_height = popup.winfo_reqheight()
        widget_x = widget.winfo_rootx()
        widget_y = widget.winfo_rooty()
        if placement == "above-right":
            x = widget_x + widget.winfo_width() - popup_width
            y = widget_y - popup_height - 5
        else:
            x = widget_x
            y = widget_y + widget.winfo_height() + 5
        screen_width = widget.winfo_screenwidth()
        screen_height = widget.winfo_screenheight()
        x = max(0, min(x, screen_width - popup_width))
        y = max(0, min(y, screen_height - popup_height))
        popup.geometry(f"+{x}+{y}")
        tooltip[0] = popup

    def hide(_event=None):
        popup = tooltip[0]
        tooltip[0] = None
        if popup is not None:
            with contextlib.suppress(tk.TclError):
                popup.destroy()

    widget.bind("<Enter>", show, add="+")
    widget.bind("<FocusIn>", show, add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<FocusOut>", hide, add="+")
    widget.bind("<ButtonPress>", hide, add="+")


def _create_action_icon(parent, name: str, stroke_color: str | None = None):
    """Render one semantic 20px toolbar icon using the current KiCad palette."""
    drawings = {
        "place": '<rect x="4" y="4" width="12" height="12" rx="2"/><path d="M16 16l4 4M10 7v6M7 10h6"/>',
        "implementation": '<path d="M6 2h8l4 4v16H6z"/><path d="M14 2v5h5M9 11h6M9 15h6M9 19h4"/>',
        "facade": '<rect x="3" y="5" width="14" height="14" rx="2"/><path d="M7 9h6M7 13h4M14 17l6-6 2 2-6 6-3 1z"/>',
        "variants": '<path d="M4 7l8-4 8 4-8 4zM4 12l8 4 8-4M4 17l8 4 8-4"/>',
        "pcb": '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M7 8h3v3H7zM15 13h3v3h-3zM10 9h4v5h-4zM4 18h4M16 6h3"/>',
        "layouts": '<rect x="2" y="5" width="15" height="15" rx="2"/><path d="M7 2h13v14M5 10h9M5 14h6"/>',
        "refresh": '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.5 9A7 7 0 0 1 18 6l2 6M4 12l2 6a7 7 0 0 0 12.5-3"/>',
        "libraries": '<path d="M3 6h18M5 11h14M7 16h10M9 21h6"/><path d="M4 3h16v20H4z"/>',
        "add": '<circle cx="12" cy="12" r="9"/><path d="M12 7v10M7 12h10"/>',
        "create": '<path d="M3 7h7l2 2h9v11H3z"/><path d="M12 11v6M9 14h6"/>',
        "change": '<path d="M3 7h7l2 2h9v11H3z"/><path d="m14 16 5-5 2 2-5 5-3 1z"/>',
        "remove": '<path d="M3 7h18M8 7V4h8v3M6 7l1 14h10l1-14"/><path d="M10 11v6M14 11v6"/>',
        "default": '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z"/>',
        "close": '<path d="m6 6 12 12M18 6 6 18"/>',
        "configure": '<circle cx="12" cy="12" r="3"/><path d="M19 13.5a7.5 7.5 0 0 0 0-3l2-1.5-2-3.5-2.4 1a7.5 7.5 0 0 0-2.6-1.5L13.7 2h-4l-.4 3a7.5 7.5 0 0 0-2.6 1.5l-2.4-1-2 3.5 2 1.5a7.5 7.5 0 0 0 0 3l-2 1.5 2 3.5 2.4-1a7.5 7.5 0 0 0 2.6 1.5l.4 3h4l.4-3a7.5 7.5 0 0 0 2.6-1.5l2.4 1 2-3.5z"/>',
        "publish": '<path d="M12 3v12M7 8l5-5 5 5"/><path d="M4 15v5h16v-5"/>',
        "local": '<path d="M4 4h11l5 5v11H4z"/><path d="M15 4v5h5M8 14h8M8 17h5"/>',
        "sync": '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.5 9A7 7 0 0 1 18 6M18.5 15A7 7 0 0 1 6 18"/>',
        "validate": '<path d="m5 12 4 4L19 6"/><path d="M12 2a10 10 0 1 0 10 10"/>',
        "bom": '<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h6"/>',
        "erc": '<path d="M12 2 20 5v6c0 5-3.5 8.5-8 11-4.5-2.5-8-6-8-11V5z"/><path d="m8 12 2.5 2.5L16 9"/>',
        "save": '<path d="M4 3h14l3 3v15H3V3z"/><path d="M7 3v6h10V3M7 21v-8h10v8"/>',
        "cancel": '<circle cx="12" cy="12" r="9"/><path d="m8 8 8 8M16 8l-8 8"/>',
        "open": '<path d="M3 12 12 3l9 9M12 3v18"/>',
        "select": '<path d="M4 3v18l5-5 3 6 3-1-3-6 7-1z"/>',
        "edit": '<path d="m4 16 11-11 4 4L8 20H4z"/><path d="m13 7 4 4"/>',
        "file": '<path d="M6 2h8l5 5v15H6z"/><path d="M14 2v6h5M9 13h7M9 17h7"/>',
    }
    path_data = drawings.get(name)
    if not path_data:
        return None
    palette = getattr(parent.winfo_toplevel(), "_kicad_blocks_palette", {})
    accent = stroke_color or palette.get("accent", "#4c789f")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
        f'<g fill="none" stroke="{accent}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round">{path_data}</g>'
        '</svg>'
    )
    try:
        import resvg_py

        png = resvg_py.svg_to_bytes(
            svg_string=svg, width=20, height=20
        )
        image = tk.PhotoImage(
            data=base64.b64encode(png).decode("ascii"), master=parent
        )
    except (ImportError, OSError, tk.TclError, ValueError):
        LOG.debug("Could not render toolbar icon %s", name, exc_info=True)
        return None
    owner = parent.winfo_toplevel()
    images = getattr(owner, "_kicad_blocks_action_icons", {})
    images[name] = image
    owner._kicad_blocks_action_icons = images
    return image


def _action_button(
    parent,
    text: str,
    command,
    icon: str,
    tooltip: str,
    *,
    contract_id: str | None = None,
    **button_options,
):
    """Create a consistently padded, semantic icon-and-label action button."""
    palette = getattr(parent.winfo_toplevel(), "_kicad_blocks_palette", {})
    icon_color = (
        palette.get("accent_foreground")
        if button_options.get("style") == "Primary.TButton"
        else None
    )
    image = _create_action_icon(parent, icon, icon_color)
    options = {"text": text, "command": command, "padding": (8, 5)}
    options.update(button_options)
    if image is not None:
        options.update({"image": image, "compound": "left"})
    button = ttk.Button(parent, **options)
    if contract_id is not None:
        # Stable IDs let the UI contract suite discover and execute the same
        # controls that production users see, without relying on screen text.
        button._kicad_ui_contract_id = contract_id
    _add_tooltip(button, tooltip)
    return button


def _show_selected_block_configuration(
    schematic, project_dir: Path, library_root: Path, parent
) -> None:
    """Edit instance-local profile, variant, parameters and PCB layout."""
    _load_tkinter()
    instance = _selected_symbol(schematic)
    block = _block_record_for_instance(library_root, project_dir, instance)
    parameters = block.manifest.get("parameters", [])
    layouts = _layout_choices(block)
    variants = block.manifest.get("variants", [])
    profiles = block.manifest.get("profiles", [])
    current_values = _parameter_values_for_instance(instance, block)
    fields = {
        str(getattr(field, "name", "")): field
        for field in getattr(instance, "user_fields", ())
    }

    required = [parameter_field_name(item["name"]) for item in parameters]
    if variants:
        required.append(VARIANT_FIELD_NAME)
    if layouts:
        required.append(LAYOUT_FIELD_NAME)
    if profiles:
        required.append(PROFILE_FIELD_NAME)
    missing = sorted(set(required) - set(fields))
    if missing:
        raise RuntimeError(
            f"Block instance {instance.reference} is missing field(s): "
            + ", ".join(missing)
            + ". Reload the facade from the block library and replace the instance."
        )

    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "instance-configuration"
    dialog._kicad_ui_contract_id = "instance-configuration.window"
    dialog.title(f"Configure {instance.reference} — {block.name}")
    dialog.transient(parent)

    outer = ttk.Frame(dialog, padding=12)
    outer.pack(fill="both", expand=True)
    ttk.Label(
        outer,
        text=f"{instance.reference}  ·  {block.name}",
    ).pack(anchor="w")
    content = ttk.Frame(outer)
    content.pack(fill="x")
    selector_row = None
    if profiles or variants:
        selector_row = ttk.Frame(content)
        selector_row.pack(fill="x", pady=(0, 6))
        selector_row.columnconfigure(0, weight=1)
        selector_row.columnconfigure(1, weight=1 if profiles and variants else 0)

    profile_var = None
    profile_labels: dict[str, dict] = {}
    if profiles:
        section = ttk.LabelFrame(selector_row, text="Configuration profile", padding=8)
        section.grid(row=0, column=0, sticky="ew", padx=(0, 4) if variants else 0)
        profile_labels = {
            f"{item['name']}  [{item['id']}]": item
            for item in profiles
        }
        profile_labels["Custom (manual settings)"] = None
        current_profile_id = _field_value(instance, PROFILE_FIELD_NAME)
        current_profile_label = next(
            (
                label for label, item in profile_labels.items()
                if item is not None and str(item["id"]).casefold() == current_profile_id.casefold()
            ),
            "Custom (manual settings)",
        )
        profile_var = tk.StringVar(value=current_profile_label)
        profile_combo = ttk.Combobox(
            section,
            textvariable=profile_var,
            values=list(profile_labels),
            width=min(44, max(map(len, profile_labels))),
            state="readonly",
        )
        profile_combo._kicad_ui_contract_id = "instance-configuration.profile"
        profile_combo.pack(fill="x")
        _add_tooltip(profile_combo, "A profile fills the linked variant, parameters and PCB layout.")

    variant_var = None
    variant_combo = None
    if variants:
        section = ttk.LabelFrame(selector_row, text="Implementation variant", padding=8)
        section.grid(row=0, column=1 if profiles else 0, sticky="ew")
        variant_var = tk.StringVar(value=_field_value(instance, VARIANT_FIELD_NAME))
        variant_combo = ttk.Combobox(
            section,
            textvariable=variant_var,
            values=[str(item["value"]) for item in variants],
            state="normal",
        )
        variant_combo._kicad_ui_contract_id = "instance-configuration.variant"
        variant_combo.pack(fill="x")
        _add_tooltip(variant_combo, "Choose a declared variant or enter a KiCad text-variable reference.")

    parameter_vars = {}
    if parameters:
        section = ttk.LabelFrame(content, text="Parameters", padding=8)
        section.pack(fill="x", pady=(0, 6))
        section.columnconfigure(1, weight=1)
        for row, parameter in enumerate(parameters):
            name = parameter["name"]
            ttk.Label(
                section,
                text=f"{name}  ({parameter['type']})",
            ).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=(5, 0))
            variable = tk.StringVar(value=current_values[name])
            parameter_vars[name] = variable
            if parameter["type"] == "boolean":
                widget = ttk.Combobox(
                    section,
                    textvariable=variable,
                    values=("true", "false"),
                    state="readonly",
                )
            else:
                widget = ttk.Entry(section, textvariable=variable)
            widget._kicad_ui_contract_id = (
                f"instance-configuration.parameter.{name}"
            )
            widget.grid(row=row, column=1, sticky="ew", pady=(3, 0))
            description = parameter.get("description") or f"Default: {parameter['default']}"
            _add_tooltip(widget, description)

    layout_var = None
    layout_ids = {}
    if layouts:
        section = ttk.LabelFrame(content, text="PCB layout", padding=8)
        section.pack(fill="x", pady=(0, 6))
        layout_ids = {
            f"{item.get('name', item.get('id'))}  [{item.get('id')}]": str(item.get("id") or "")
            for item in layouts
        }
        current_layout = _field_value(instance, LAYOUT_FIELD_NAME)
        selected_variant_value = variant_var.get() if variant_var is not None else ""
        linked_variant = next(
            (
                item for item in variants
                if str(item.get("value", "")).casefold()
                == selected_variant_value.casefold()
            ),
            None,
        )
        linked_layout_id = str(
            linked_variant.get("layout_id", "") if linked_variant else ""
        )
        if linked_layout_id and (
            not current_layout
            or current_layout.casefold()
            == str(block.manifest.get("default_layout") or "").casefold()
        ):
            current_layout = linked_layout_id
        current_label = next(
            (
                label for label, layout_id in layout_ids.items()
                if layout_id.casefold() == current_layout.casefold()
            ),
            None,
        )
        if current_layout and current_label is None:
            raise ValueError(
                f"Block {block.name!r} instance {instance.reference} selects unknown "
                f"layout {current_layout!r}. Refresh the block or select a valid layout."
            )
        layout_var = tk.StringVar(value=current_label or next(iter(layout_ids)))
        layout_combo = ttk.Combobox(
            section,
            textvariable=layout_var,
            values=list(layout_ids),
            state="readonly",
        )
        layout_combo._kicad_ui_contract_id = "instance-configuration.layout"
        layout_combo.pack(fill="x")
        _add_tooltip(layout_combo, "PCB layout used when applying this block to a board.")

        def update_layout_for_variant(_event=None):
            if variant_var is None:
                return
            selected = next(
                (
                    item for item in variants
                    if str(item.get("value", "")).casefold()
                    == variant_var.get().strip().casefold()
                ),
                None,
            )
            linked_id = str(selected.get("layout_id", "") if selected else "")
            linked_label = next(
                (
                    label for label, layout_id in layout_ids.items()
                    if layout_id.casefold() == linked_id.casefold()
                ),
                None,
            )
            if linked_label is not None:
                layout_var.set(linked_label)

        if variant_combo is not None:
            variant_combo.bind("<<ComboboxSelected>>", update_layout_for_variant)
            variant_combo.bind("<KeyRelease>", update_layout_for_variant)

    profile_application_active = [False]

    def apply_profile(_event=None) -> None:
        if profile_var is None:
            return
        profile = profile_labels.get(profile_var.get())
        if profile is None:
            return
        resolved = resolve_profile_configuration(block.manifest, profile["id"])
        profile_application_active[0] = True
        try:
            if variant_var is not None:
                variant_var.set(resolved["variant"])
            for name, value in resolved["parameters"].items():
                if name in parameter_vars:
                    parameter_vars[name].set(value)
            if layout_var is not None:
                matching_label = next(
                    (
                        label for label, layout_id in layout_ids.items()
                        if layout_id.casefold() == resolved["layout"].casefold()
                    ),
                    None,
                )
                if matching_label is None:
                    raise ValueError(
                        f"Profile {profile['name']!r} references a PCB layout that is not available."
                    )
                layout_var.set(matching_label)
        finally:
            profile_application_active[0] = False

    def mark_profile_custom(*_args) -> None:
        if profile_var is None or profile_application_active[0]:
            return
        if profile_var.get() != "Custom (manual settings)":
            profile_var.set("Custom (manual settings)")

    if profile_var is not None:
        profile_combo.bind("<<ComboboxSelected>>", apply_profile)
        for linked_variable in (
            ([variant_var] if variant_var is not None else [])
            + list(parameter_vars.values())
            + ([layout_var] if layout_var is not None else [])
        ):
            linked_variable.trace_add("write", mark_profile_custom)

    footer = ttk.Frame(outer)
    footer.pack(fill="x", pady=(8, 0))

    def save_configuration() -> None:
        try:
            profile = profile_labels.get(profile_var.get()) if profile_var is not None else None
            updates = instance_configuration_fields(
                block, schematic, instance,
                variant=variant_var.get() if variant_var is not None else "",
                parameters={name: variable.get() for name, variable in parameter_vars.items()},
                layout_id=layout_ids.get(layout_var.get()) if layout_var is not None else None,
                profile_id=profile["id"] if profile else "",
            )
            _write_instance_configuration(schematic, instance, updates)
        except Exception as exc:
            LOG.exception("Could not save block instance %s", instance.reference)
            committed = isinstance(exc, InstanceSaveError)
            title = "Schematic Not Saved" if committed else "Invalid Block Configuration"
            messagebox.showerror(title, str(exc), parent=dialog)
            if committed:
                dialog.destroy()
            return

        LOG.info("%s: %s", "Block Instance Updated", f"Saved configuration for {instance.reference}.\n\n"
            "The schematic was updated through KiCad IPC as one undoable change. "
            "The shared library block was not modified.")
        dialog.destroy()

    _action_button(
        footer, "Cancel", dialog.destroy, "cancel", "Discard instance edits",
        contract_id="instance-configuration.action.cancel",
    ).pack(side="right", padx=(8, 0))
    _action_button(
        footer, "Save instance", save_configuration, "save",
        "Save configuration on the selected instance",
        contract_id="instance-configuration.action.save",
    ).pack(side="right")
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
    _set_window_geometry(
        dialog, 660, max(360, min(680, 260 + 36 * len(parameters))), 540, 340
    )
    dialog.grab_set()
    dialog.wait_window()


def _pick_block_for_placement(records, parent):
    """Choose, inspect and configure a functional block before native placement."""
    if not records:
        raise ValueError("No blocks were found in the registered functional-block libraries.")

    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "functional-block-picker"
    dialog._kicad_ui_contract_id = "functional-block-picker.window"
    dialog.title("Place Functional Block")
    dialog.transient(parent)

    outer = ttk.Frame(dialog, padding=10)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="Search").pack(anchor="w")
    search = tk.StringVar()
    search_entry = ttk.Entry(outer, textvariable=search)
    search_entry._kicad_ui_contract_id = "functional-block-picker.search"
    search_entry.pack(fill="x", pady=(3, 6))

    panes = ttk.Panedwindow(outer, orient="horizontal")
    panes._kicad_ui_contract_id = "functional-block-picker.panes"
    panes.pack(fill="both", expand=True)
    left = ttk.Frame(panes, padding=(0, 0, 8, 0))
    right = ttk.Frame(panes, padding=(8, 0, 0, 0))
    panes.add(left, weight=2)
    panes.add(right, weight=3)
    left.rowconfigure(0, weight=0)
    left.columnconfigure(0, weight=1)

    tree = ttk.Treeview(left, columns=("block", "library"), show="headings", selectmode="browse")
    tree._kicad_ui_contract_id = "functional-block-picker.results"
    tree.heading("block", text="Functional block")
    tree.heading("library", text="Library")
    tree.column("block", width=220, minwidth=160, stretch=True)
    tree.column("library", width=130, minwidth=100, stretch=False)
    scroll = _auto_hide_scrollbar(left, orient="vertical", command=tree.yview, style="Vertical.TScrollbar")
    tree.configure(yscrollcommand=scroll.set)
    palette = getattr(parent, "_kicad_blocks_palette", {})
    tree.tag_configure("even", background=palette.get("surface", "#f4f5f6"))
    tree.tag_configure("odd", background=palette.get("surface_alt", "#e8eaed"))
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    _bind_mousewheel(tree, lambda amount: tree.yview_scroll(amount, "units"))

    name = ttk.Label(right, text="Select a functional block")
    name._kicad_ui_contract_id = "functional-block-picker.name"
    name.pack(anchor="w")
    description = ttk.Label(right, text="", wraplength=620, justify="left")
    description._kicad_ui_contract_id = "functional-block-picker.description"
    description.pack(fill="x", anchor="w", pady=(4, 10))

    config = ttk.Frame(right)
    config.pack(fill="x", pady=(0, 8))
    config.columnconfigure(1, weight=1)
    ttk.Label(config, text="Implementation variant").grid(row=0, column=0, sticky="w", padx=(0, 10))
    variant_value = tk.StringVar()
    variant_combo = ttk.Combobox(config, textvariable=variant_value, state="readonly", width=32)
    variant_combo._kicad_ui_contract_id = "functional-block-picker.variant"
    variant_combo.grid(row=0, column=1, sticky="ew", pady=2)
    ttk.Label(config, text="Configuration profile").grid(row=1, column=0, sticky="w", padx=(0, 10))
    profile_value = tk.StringVar()
    profile_combo = ttk.Combobox(config, textvariable=profile_value, state="readonly", width=32)
    profile_combo._kicad_ui_contract_id = "functional-block-picker.profile"
    profile_combo.grid(row=1, column=1, sticky="ew", pady=2)

    preview_box = ttk.LabelFrame(right, text="KiCad facade preview", padding=5)
    preview_box.pack(fill="both", expand=True)
    preview = tk.Canvas(preview_box, height=270, highlightthickness=0, borderwidth=0)
    preview._kicad_ui_contract_id = "functional-block-picker.preview"
    preview.pack(fill="both", expand=True)
    _bind_mousewheel(preview, lambda amount: preview.yview_scroll(amount, "units"))

    metadata = ttk.Label(right, text="", wraplength=620, justify="left")
    metadata._kicad_ui_contract_id = "functional-block-picker.metadata"
    metadata.pack(fill="x", anchor="w", pady=(6, 0))

    records_by_id = {}
    visible_records = []
    selected_record = [None]
    chosen = [None]
    updating_config = [False]
    preview_size = [None]

    def preview_resized(event) -> None:
        # The chooser builds its widgets before the window is mapped. The first
        # preview render can therefore see a 1 px canvas and be permanently
        # clipped until the user changes the search or selection. Re-render only
        # when Tk reports a real canvas-size change, after layout has settled.
        size = (event.width, event.height)
        if size == preview_size[0]:
            return
        preview_size[0] = size
        record = selected_record[0]
        if record is not None:
            _draw_facade_preview(preview, record)

    preview.bind("<Configure>", preview_resized)

    def update_metadata(record):
        if record is None:
            name.configure(text="No matching functional blocks")
            description.configure(text="")
            metadata.configure(text="")
            preview.delete("all")
            variant_combo.configure(values=(), state="disabled")
            profile_combo.configure(values=(), state="disabled")
            return
        manifest = record.manifest
        name.configure(text=record.name)
        description.configure(text=str(manifest.get("description", "") or "No description provided."))
        variants = [str(item["value"]) for item in manifest.get("variants", [])]
        profiles = manifest.get("profiles", [])
        variant_combo.configure(values=variants or ("(single implementation)",), state="readonly" if variants else "disabled")
        profile_names = ["Custom"] + [
            str(item.get("name", item.get("id", ""))) for item in profiles
        ]
        profile_combo.configure(values=profile_names, state="readonly" if profiles else "disabled")
        variant_value.set(variants[0] if variants else "(single implementation)")
        profile_value.set("Custom" if profiles else "")
        pin_count = len(manifest.get("pins", []))
        parameter_count = len(manifest.get("parameters", []))
        layout_count = len(_layout_choices(record))
        metadata.configure(
            text=(
                f"Interface: {pin_count} pins    Parameters: {parameter_count}    "
                f"PCB layouts: {layout_count}    Version: {manifest.get('version', 1)}"
            )
        )
        _draw_facade_preview(preview, record)

    def render_results(*_args):
        nonlocal visible_records
        visible_records = _filter_library_records(records, search.get())
        tree.delete(*tree.get_children())
        records_by_id.clear()
        for index, record in enumerate(visible_records):
            iid = f"{record.manifest['block_id']}:{index}"
            records_by_id[iid] = record
            tree.insert(
                "", "end", iid=iid,
                values=(record.name, record.path.parent.name),
                tags=("even" if index % 2 == 0 else "odd",),
            )
        tree.configure(height=_visible_table_rows(len(visible_records), maximum=12))
        left.rowconfigure(0, weight=1 if len(visible_records) > 12 else 0)
        preferred = _preferred_library_selection(visible_records, selected_record[0])
        if preferred is None:
            selected_record[0] = None
            update_metadata(None)
            return
        iid = next(key for key, value in records_by_id.items() if value is preferred)
        tree.selection_set(iid)
        tree.focus(iid)
        selected_record[0] = preferred
        update_metadata(preferred)

    def selection_changed(_event=None):
        selection = tree.selection()
        record = records_by_id.get(selection[0]) if selection else None
        selected_record[0] = record
        update_metadata(record)

    def variant_changed(_event=None):
        if updating_config[0]:
            return
        if selected_record[0] is not None and profile_value.get() != "Custom":
            updating_config[0] = True
            profile_value.set("Custom" if selected_record[0].manifest.get("profiles") else "")
            updating_config[0] = False

    def profile_changed(_event=None):
        record = selected_record[0]
        if record is None or profile_value.get() in ("", "Custom"):
            return
        profile = next(
            (item for item in record.manifest.get("profiles", [])
             if str(item.get("name", item.get("id", ""))) == profile_value.get()),
            None,
        )
        if profile is not None:
            variant_value.set(str(profile.get("variant") or "(single implementation)"))

    def choose(_event=None):
        record = selected_record[0]
        if record is None:
            return "break"
        manifest = record.manifest
        profile = None
        if profile_value.get() not in ("", "Custom"):
            profile = next(
                (item for item in manifest.get("profiles", [])
                 if str(item.get("name", item.get("id", ""))) == profile_value.get()),
                None,
            )
        if profile is not None:
            resolved = resolve_profile_configuration(manifest, str(profile["id"]))
            selected_variant = resolved["variant"]
            values = dict(resolved["parameters"])
            layout = resolved["layout"]
            profile_id = str(profile["id"])
        else:
            selected_variant = "" if variant_value.get() == "(single implementation)" else variant_value.get()
            values = resolve_parameter_values(manifest.get("parameters", []))
            layout = str(manifest.get("default_layout") or "")
            profile_id = ""
        chosen[0] = {
            "record": record,
            "variant": selected_variant,
            "profile": profile_id,
            "parameters": values,
            "layout": layout,
        }
        dialog.destroy()
        return "break"

    search.trace_add("write", render_results)
    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Double-1>", choose)
    search_entry.bind("<Return>", lambda _event: (tree.focus_set(), "break"))
    dialog.bind("<Return>", choose)
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    variant_combo.bind("<<ComboboxSelected>>", variant_changed)
    profile_combo.bind("<<ComboboxSelected>>", profile_changed)

    buttons = ttk.Frame(outer)
    buttons.pack(fill="x", pady=(10, 0))
    _action_button(
        buttons, "Cancel", dialog.destroy, "cancel",
        "Cancel and close this dialog",
        contract_id="functional-block-picker.action.cancel",
    ).pack(side="right")
    _action_button(
        buttons, "Place Block", choose, "place",
        "Start native symbol placement with this block",
        contract_id="functional-block-picker.action.place",
    ).pack(side="right", padx=(0, 8))
    render_results()
    _set_window_geometry(dialog, 1080, 640, 900, 520)
    dialog.grab_set()
    search_entry.focus_set()
    dialog.wait_window()
    return chosen[0]


def _pick_record(records, parent, title: str):
    """Show a searchable modal picker for manager actions that need a library block."""
    if not records:
        raise ValueError("No blocks were found in the configured library.")
    if len(records) == 1:
        return records[0]

    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "record-picker"
    dialog._kicad_ui_contract_id = "record-picker.window"
    dialog.title(title)
    dialog.transient(parent)

    outer = ttk.Frame(dialog, padding=12)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="Search the block library").pack(anchor="w")
    search = tk.StringVar()
    search_entry = ttk.Entry(outer, textvariable=search)
    search_entry._kicad_ui_contract_id = "record-picker.search"
    search_entry.pack(fill="x", pady=(4, 3))
    results_frame = ttk.Frame(outer)
    results_frame.pack(fill="both", expand=True)
    results_frame.columnconfigure(0, weight=1)
    results_frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(
        results_frame,
        columns=("block", "library", "pins", "variants", "layouts"),
        show="headings",
        selectmode="browse",
    )
    tree._kicad_ui_contract_id = "record-picker.results"
    tree.heading("block", text="Block")
    tree.heading("library", text="Library")
    tree.heading("pins", text="Pins")
    tree.heading("variants", text="Variants")
    tree.heading("layouts", text="Layouts")
    tree.column("block", width=260, minwidth=180, stretch=True)
    tree.column("library", width=135, minwidth=100, stretch=False)
    tree.column("pins", width=55, minwidth=45, stretch=False, anchor="center")
    tree.column("variants", width=75, minwidth=60, stretch=False, anchor="center")
    tree.column("layouts", width=65, minwidth=55, stretch=False, anchor="center")
    scrollbar = _auto_hide_scrollbar(results_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar")
    tree.configure(yscrollcommand=scrollbar.set)
    palette = getattr(parent, "_kicad_blocks_palette", {})
    tree.tag_configure("even", background=palette.get("surface", "#f4f5f6"))
    tree.tag_configure("odd", background=palette.get("surface_alt", "#e8eaed"))
    tree.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")

    description = ttk.Label(
        outer,
        text="",
        wraplength=700,
        justify="left",
    )
    description._kicad_ui_contract_id = "record-picker.description"
    description.pack(fill="x", anchor="w", pady=(8, 0))
    palette = getattr(parent, "_kicad_blocks_palette", {})
    count_label = ttk.Label(
        outer,
        foreground=palette.get("muted", "#5f6871"),
        font=("TkDefaultFont", 8),
    )
    count_label._kicad_ui_contract_id = "record-picker.count"
    count_label.pack(anchor="w", pady=(3, 0))

    def short_description(record) -> str:
        value = " ".join(str(record.manifest.get("description", "") or "").split())
        return value[:177].rstrip() + "…" if len(value) > 180 else value

    records_by_id: dict[str, object] = {}
    selected_record = [None]
    chosen_record = [None]
    select_button = _action_button(
        outer, "Select block", lambda: None, "select",
        "Use the highlighted block", state="disabled",
        contract_id="record-picker.action.select",
    )
    select_button.pack(side="right", pady=(10, 0))
    _action_button(
        outer, "Cancel", dialog.destroy, "cancel", "Close without selecting a block",
        contract_id="record-picker.action.cancel",
    ).pack(side="right", padx=(0, 8), pady=(10, 0))

    def render_results(*_args):
        visible = _filter_library_records(records, search.get())
        tree.configure(height=_visible_table_rows(len(visible), maximum=8))
        preferred = _preferred_library_selection(visible, selected_record[0])
        children = tree.get_children()
        if children:
            tree.delete(*children)
        records_by_id.clear()
        for index, record in enumerate(visible):
            row_id = f"{record.manifest['block_id']}:{index}"
            records_by_id[row_id] = record
            tree.insert(
                "", "end", iid=row_id,
                values=(
                    record.name,
                    record.path.parent.name,
                    len(record.manifest.get("pins", [])),
                    len(record.manifest.get("variants", [])),
                    len(_layout_choices(record)),
                ),
                tags=("even" if index % 2 == 0 else "odd",),
            )
        count_label.configure(text=f"{len(visible)} of {len(records)} blocks")
        if preferred is None:
            selected_record[0] = None
            description.configure(text="No matching blocks.")
            select_button.configure(state="disabled")
            return
        preferred_id = next(
            key for key, value in records_by_id.items() if value is preferred
        )
        tree.selection_set(preferred_id)
        tree.focus(preferred_id)
        selected_record[0] = preferred
        description.configure(text=short_description(preferred))
        select_button.configure(state="normal")

    def selection_changed(_event=None):
        selection = tree.selection()
        record = records_by_id.get(selection[0]) if selection else None
        selected_record[0] = record
        if record is None:
            description.configure(
                text="No matching blocks." if not tree.get_children() else ""
            )
            select_button.configure(state="disabled")
        else:
            description.configure(text=short_description(record))
            select_button.configure(state="normal")

    def choose_selected(_event=None):
        record = selected_record[0]
        if record is not None:
            chosen_record[0] = record
            dialog.destroy()
        return "break"

    def focus_results(_event=None):
        children = tree.get_children()
        if children:
            selection = tree.selection()
            target = selection[0] if selection else children[0]
            tree.selection_set(target)
            tree.focus(target)
            tree.focus_set()
        return "break"

    def choose_double_clicked(event):
        row_id = tree.identify_row(event.y)
        record = records_by_id.get(row_id) if row_id else None
        if record is None:
            return "break"
        tree.selection_set(row_id)
        tree.focus(row_id)
        selected_record[0] = record
        return choose_selected()

    _bind_mousewheel(tree, lambda amount: tree.yview_scroll(amount, "units"))
    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Return>", choose_selected)
    tree.bind("<Double-1>", choose_double_clicked)
    search_entry.bind("<Down>", focus_results)
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    select_button.configure(command=choose_selected)
    dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
    search.trace_add("write", render_results)
    render_results()
    _set_window_geometry(dialog, 900, 520, 720, 380)
    dialog.grab_set()
    search_entry.focus_set()
    dialog.wait_window()
    return chosen_record[0]


def _choose_block_layout(
    block, parent, title: str = "Select PCB Layout", instance=None
) -> dict | None:
    """Ask only if the occurrence does not already determine the board."""
    layout = instance_layout(block, instance)
    if layout:
        return layout
    layouts = _layout_choices(block)
    labels = [f"{item.get('name', item.get('id'))} [{item.get('id')}]" for item in layouts]
    selected = simpledialog.askstring(
        title,
        "Choose the PCB layout to apply:\n\n" + "\n".join(labels),
        initialvalue=labels[0],
        parent=parent,
    )
    if selected is None:
        return None
    for item, label in zip(layouts, labels):
        if selected.strip().casefold() in {
            label.casefold(),
            str(item.get("name", "")).casefold(),
            str(item.get("id", "")).casefold(),
        }:
            return item
    raise ValueError(f"No PCB layout {selected!r} is defined for block {block.name!r}.")


def _choose_library_root(parent) -> Path:
    default = default_library_root()
    default.mkdir(parents=True, exist_ok=True)
    selected = _pick_directory(
        parent,
        title="Select the shared KiCad block library folder",
        initial_path=default,
    )
    if not selected:
        return default
    return set_library_root(Path(selected))


def _parse_profile_parameter_overrides(text: str, parameters: list[dict]) -> dict[str, str]:
    """Parse typed NAME=VALUE overrides entered for one configuration profile."""
    declarations = {item["name"]: item for item in parameters}
    raw_values = {}
    for entry in str(text or "").split(","):
        token = entry.strip()
        if not token:
            continue
        if "=" not in token:
            raise ValueError(f"Invalid profile parameter {token!r}; use NAME=VALUE.")
        name, value = (part.strip() for part in token.split("=", 1))
        if name not in declarations:
            raise ValueError(f"Unknown profile parameter {name!r}.")
        if name in raw_values:
            raise ValueError(f"Profile parameter {name!r} was entered more than once.")
        raw_values[name] = value
    normalized = resolve_parameter_values(parameters, raw_values)
    return {name: normalized[name] for name in raw_values}


def _collect_block_profiles(parent, parameters, variants, layouts) -> list[dict] | None:
    """Collect optional linked variant/parameter/layout presets during block creation."""
    if not (parameters or variants or layouts):
        return []
    if not messagebox.askyesno(
        "Configuration Profiles",
        "Add named presets that combine an implementation variant, parameter values "
        "and PCB layout? You can also configure each instance manually later.",
        parent=parent,
    ):
        return []

    profiles = []
    while True:
        name = simpledialog.askstring(
            "New Configuration Profile",
            "Profile name:",
            parent=parent,
        )
        if name is None:
            return None
        if not name.strip():
            messagebox.showwarning(
                "Configuration Profile",
                "Enter a profile name or choose No when asked to add profiles.",
                parent=parent,
            )
            return None

        description = simpledialog.askstring(
            "Profile Description",
            "Description (optional):",
            initialvalue="",
            parent=parent,
        )
        if description is None:
            return None

        variant = None
        if variants:
            choices = [str(item["value"]) for item in variants]
            variant = simpledialog.askstring(
                "Profile Implementation Variant",
                "Choose the exact implementation value:\n\n" + "\n".join(choices),
                initialvalue=choices[0],
                parent=parent,
            )
            if variant is None:
                return None
            matched_variant = next(
                (value for value in choices if value.casefold() == variant.strip().casefold()),
                None,
            )
            if matched_variant is None:
                raise ValueError(
                    f"Unknown profile variant {variant!r}. Choose one of: {', '.join(choices)}."
                )
            variant = matched_variant

        parameter_values = {}
        if parameters:
            parameter_text = simpledialog.askstring(
                "Profile Parameter Overrides",
                "Optional typed overrides, comma-separated as NAME=VALUE. "
                "Leave a parameter out to inherit the block default.\n\n"
                + ", ".join(f"{item['name']}={item['default']}" for item in parameters),
                initialvalue="",
                parent=parent,
            )
            if parameter_text is None:
                return None
            parameter_values = _parse_profile_parameter_overrides(
                parameter_text, parameters
            )

        layout_id = None
        if layouts:
            labels = {
                f"{item['name']}  [{item['id']}]": str(item["id"])
                for item in layouts
            }
            selected_layout = simpledialog.askstring(
                "Profile PCB Layout",
                "Choose a PCB layout:\n\n" + "\n".join(labels),
                initialvalue=next(iter(labels)),
                parent=parent,
            )
            if selected_layout is None:
                return None
            layout_aliases = {}
            for item in layouts:
                layout_aliases[item["name"].casefold()] = str(item["id"])
                layout_aliases[str(item["id"]).casefold()] = str(item["id"])
            for label, value in labels.items():
                layout_aliases[label.casefold()] = value
            layout_id = layout_aliases.get(selected_layout.strip().casefold())
            if layout_id is None:
                raise ValueError(
                    f"Unknown profile layout {selected_layout!r}. Choose one of: "
                    + ", ".join(labels)
                )

        profiles.append({
            "name": name.strip(),
            "description": description.strip(),
            "variant": variant,
            "parameters": parameter_values,
            "layout": layout_id,
        })
        if not messagebox.askyesno(
            "Configuration Profiles",
            f"Added profile {name.strip()!r}. Add another profile?",
            parent=parent,
        ):
            break
    return profiles


def _edit_facade_symbol(
    record,
    kicad,
    editor_window_id: str | None = None,
    *,
    project_catalog: Path | None = None,
    parent=None,
) -> bool:
    """Open the portable facade pin-layout editor for one generated symbol.

    The current stable Eeschema IPC surface cannot launch Symbol Editor in GUI
    mode from a separate plugin process. This editor therefore changes the
    project-local KiCad symbol catalog through validated S-expression edits.
    Pin names and electrical types remain implementation-label driven; only
    pin geometry (position, orientation, and length) is edited here.
    """
    del editor_window_id
    from .repository import _named_symbol_node, sha256_file
    from .sexpr import _all, _direct, _head, parse_sexpr

    symbol_name = str(record.manifest.get("symbol_name") or "").strip()
    catalog_path = (
        Path(project_catalog).expanduser().resolve()
        if project_catalog is not None
        else Path(record.symbol_library).expanduser().resolve()
    )
    if not symbol_name or any(char.isspace() for char in symbol_name):
        raise ValueError("The selected block has an invalid library symbol identifier.")
    if not catalog_path.is_file():
        raise FileNotFoundError(f"The project facade catalog is missing: {catalog_path}")

    original_text = catalog_path.read_text(encoding="utf-8")
    catalog = parse_sexpr(original_text)
    symbol = _named_symbol_node(catalog, symbol_name, catalog_path)
    pin_units = [
        child for child in symbol[1:]
        if _head(child) == "symbol" and len(child) >= 2
        and str(child[1]).startswith(symbol_name + "_")
    ]
    pin_rows = []
    for unit in pin_units:
        unit_name = str(unit[1])
        for pin_index, pin in enumerate(_all(unit, "pin")):
            name_node = _direct(pin, "name")
            number_node = _direct(pin, "number")
            at_node = _direct(pin, "at")
            length_node = _direct(pin, "length")
            if (
                name_node is None or len(name_node) < 2
                or number_node is None or len(number_node) < 2
                or at_node is None or len(at_node) < 4
                or length_node is None or len(length_node) < 2
            ):
                raise ValueError(
                    f"Facade pin {unit_name}[{pin_index}] has an incomplete geometry definition."
                )
            pin_rows.append({
                "unit": unit_name,
                "index": pin_index,
                "name": str(name_node[1]),
                "number": str(number_node[1]),
                "electrical_type": str(pin[1]),
                "x": str(at_node[1]),
                "y": str(at_node[2]),
                "angle": str(at_node[3]),
                "length": str(length_node[1]),
            })
    if not pin_rows:
        raise ValueError(f"The facade {symbol_name!r} contains no editable pins.")

    _load_tkinter()
    dialog = tk.Toplevel(parent) if parent is not None else tk.Toplevel()
    _configure_tk_theme(dialog)
    dialog._kicad_ui_screen_id = "facade-editor"
    dialog._kicad_ui_contract_id = "facade-editor.window"
    dialog.title(f"Facade pin layout — {record.name}")
    if parent is not None:
        dialog.transient(parent)
    dialog.minsize(760, 460)

    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(1, weight=1 if len(pin_rows) > 10 else 0)

    ttk.Label(
        frame,
        text=f"{record.name} · {symbol_name}",
        font=("TkDefaultFont", 12, "bold"),
    ).grid(row=0, column=0, sticky="w")

    table_frame = ttk.Frame(frame)
    table_frame.grid(row=1, column=0, sticky="nsew", pady=(10, 8))
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)
    columns = ("pin", "number", "type", "x", "y", "angle", "length")
    tree = ttk.Treeview(
        table_frame, columns=columns, show="headings", selectmode="browse",
        height=_visible_table_rows(len(pin_rows), maximum=10),
    )
    tree._kicad_ui_contract_id = "facade-editor.pins"
    headings = {
        "pin": ("Pin", 190),
        "number": ("Number", 75),
        "type": ("Electrical type", 115),
        "x": ("X (mm)", 85),
        "y": ("Y (mm)", 85),
        "angle": ("Angle", 85),
        "length": ("Length (mm)", 105),
    }
    for column, (label, width) in headings.items():
        tree.heading(column, text=label)
        tree.column(column, width=width, minwidth=60, stretch=column == "pin")
    scrollbar = _auto_hide_scrollbar(
        table_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar"
    )
    tree.configure(yscrollcommand=scrollbar.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")

    selected_pin = [None]
    expected_hash = [sha256_file(catalog_path)]
    pin_by_id = {str(index): row for index, row in enumerate(pin_rows)}
    x_value = tk.StringVar(master=dialog)
    y_value = tk.StringVar(master=dialog)
    angle_value = tk.StringVar(master=dialog)
    length_value = tk.StringVar(master=dialog)
    status_value = tk.StringVar(
        master=dialog,
        value="Select a pin to adjust its position, angle, or length. Changes save immediately.",
    )

    editor = ttk.LabelFrame(frame, text="Selected pin geometry", padding=10)
    editor.grid(row=2, column=0, sticky="ew")
    for column in range(8):
        editor.columnconfigure(column, weight=1 if column in (1, 3, 5, 7) else 0)
    fields = (
        ("X (mm)", x_value, 0),
        ("Y (mm)", y_value, 2),
        ("Angle", angle_value, 4),
        ("Length (mm)", length_value, 6),
    )
    entries = {}
    for label, variable, column in fields:
        ttk.Label(editor, text=label).grid(row=0, column=column, sticky="w", padx=(0, 5))
        entry = ttk.Entry(editor, textvariable=variable, width=12)
        entry._kicad_ui_contract_id = {
            "X (mm)": "facade-editor.x",
            "Y (mm)": "facade-editor.y",
            "Angle": "facade-editor.angle",
            "Length (mm)": "facade-editor.length",
        }[label]
        entry.grid(row=0, column=column + 1, sticky="ew", padx=(0, 10))
        entries[label] = entry

    notice = ttk.Label(
        frame, textvariable=status_value, style="Muted.TLabel", wraplength=1000
    )
    notice._kicad_ui_contract_id = "facade-editor.status"
    notice.grid(row=3, column=0, sticky="ew", pady=(9, 0))

    def render(selected_id: str | None = None) -> None:
        tree.delete(*tree.get_children())
        for row_id, row in pin_by_id.items():
            tree.insert(
                "",
                "end",
                iid=row_id,
                values=(
                    row["name"],
                    row["number"],
                    row["electrical_type"],
                    row["x"],
                    row["y"],
                    row["angle"],
                    row["length"],
                ),
            )
            if row_id == selected_id:
                tree.selection_set(row_id)
                tree.focus(row_id)
        if selected_id is not None:
            on_pin_selected()

    def on_pin_selected(_event=None) -> None:
        selection = tree.selection()
        if not selection:
            selected_pin[0] = None
            return
        row_id = selection[0]
        row = pin_by_id[row_id]
        selected_pin[0] = row_id
        x_value.set(row["x"])
        y_value.set(row["y"])
        angle_value.set(row["angle"])
        length_value.set(row["length"])
        for entry in entries.values():
            entry.configure(state="normal")

    def apply_geometry(_event=None) -> None:
        row_id = selected_pin[0]
        if row_id is None or row_id not in pin_by_id:
            status_value.set("Select a pin first.")
            return
        row = pin_by_id[row_id]
        try:
            x = float(x_value.get().strip())
            y = float(y_value.get().strip())
            angle = float(angle_value.get().strip())
            length = float(length_value.get().strip())
        except ValueError:
            status_value.set("Enter valid numeric values for X, Y, angle, and length.")
            return
        try:
            updated = _apply_facade_pin_geometry(
                catalog_path,
                symbol_name,
                row["unit"],
                row["name"],
                row["number"],
                x_mm=x,
                y_mm=y,
                angle_degrees=angle,
                length_mm=length,
                expected_sha256=expected_hash[0],
            )
        except (OSError, RuntimeError, ValueError) as exc:
            status_value.set(str(exc))
            return

        row["x"] = updated["x"]
        row["y"] = updated["y"]
        row["angle"] = updated["angle"]
        row["length"] = updated["length"]
        expected_hash[0] = updated["sha256"]
        reloaded = _reload_symbol_library(kicad, LIBRARY_NICKNAME)
        if reloaded:
            status_value.set(
                f"Saved {row['name']} (pin {row['number']}) and reloaded the project library."
            )
        else:
            status_value.set(
                f"Saved {row['name']} (pin {row['number']}). {editor_actions._LAST_LIBRARY_RELOAD_WARNING or 'Restart Eeschema to reload the library.'}"
            )
        render(row_id)

    tree.bind("<<TreeviewSelect>>", on_pin_selected)
    for entry in entries.values():
        entry.bind("<Return>", apply_geometry)

    actions = ttk.Frame(frame)
    actions.grid(row=4, column=0, sticky="ew", pady=(10, 0))
    _action_button(
        actions,
        "Apply pin geometry",
        apply_geometry,
        "apply",
        "Persist the selected pin position, angle, and length immediately",
        contract_id="facade-editor.action.apply",
        style="Primary.TButton",
    ).pack(side="left")
    _action_button(
        actions,
        "Close",
        dialog.destroy,
        "close",
        "Close the facade pin-layout editor",
        contract_id="facade-editor.action.close",
    ).pack(side="right")

    render("0")
    tree.focus_set()
    _set_window_geometry(
        dialog, 1020, max(340, min(520, 200 + 30 * min(len(pin_rows), 10))), 760, 320
    )
    return True




def _place_existing(root, schematic, kicad, project_dir, parent) -> None:
    """Open the searchable browser; placement uses page-aware schematic IPC."""
    editor_window_id = getattr(parent, "_kicad_blocks_editor_window_id", None)
    browser = tk.Toplevel(parent)
    _attach_tk_window_to_editor(browser, editor_window_id)
    _show_library_browser(
        browser, schematic, kicad, project_dir,
        default_library_root(), editor_window_id,
    )



def _edit_block_implementation(root, schematic, kicad, project_dir, parent) -> None:
    """Compatibility helper for opening a library implementation from the manager."""
    selected = _safe_schematic_selection(schematic)
    if len(selected) == 1 and hasattr(selected[0], "definition"):
        record = _block_record_for_instance(root, project_dir, selected[0])
    else:
        record = _pick_record(list_blocks(root), parent, "Edit Block Implementation")
    if record is None:
        return None
    _register_implementation_catalog(record, _library_roots_for(root))
    process = _launch_block_asset(
        kicad,
        record.implementation,
        "implementation schematic",
        editor_window_id=getattr(parent, "_kicad_blocks_editor_window_id", None),
    )
    LOG.info("%s: %s", "Block Implementation", f"Opened {record.name} implementation in Eeschema.\n\n"
        "After editing a shared library block, run Publish. "
        "A project-local implementation remains independent until explicitly synchronized.")
    return process


def _library_record_for_tree_row(records_by_id: dict, row_id: str | None):
    """Return the block represented by a clicked result row, never a stale selection."""
    if not row_id:
        return None
    return records_by_id.get(str(row_id))


def _minimize_placement_windows(window) -> list:
    """Minimize the browser and its manager parent so Eeschema's canvas is visible."""
    minimized = []
    current = window
    while current is not None:
        state = None
        with contextlib.suppress(Exception):
            state = current.state()
        if state not in {"iconic", "withdrawn"}:
            try:
                current.iconify()
            except Exception:
                LOG.debug("Could not minimize a placement UI window", exc_info=True)
            else:
                minimized.append(current)
        current = getattr(current, "master", None)
    return minimized


def _restore_placement_windows(windows: list) -> None:
    """Restore windows minimized before a placement handoff failed."""
    for window in reversed(windows):
        with contextlib.suppress(Exception):
            window.deiconify()


def _svg_dimension_to_pixels(value: str | None) -> float | None:
    """Convert an SVG absolute length to CSS pixels, or return None if invalid."""
    if not value:
        return None
    match = re.fullmatch(
        r"\s*([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)(px|pt|pc|mm|cm|in)?\s*",
        value,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    amount = float(match.group(1))
    if not 0 < amount < float("inf"):
        return None
    scale = {
        "px": 1.0,
        "pt": 96.0 / 72.0,
        "pc": 16.0,
        "mm": 96.0 / 25.4,
        "cm": 96.0 / 2.54,
        "in": 96.0,
    }
    return amount * scale[(match.group(2) or "px").lower()]


def _normalize_svg_preview_viewport(root) -> None:
    """Give an SVG a positive pixel viewport that resvg can always rasterize."""
    view_box = root.attrib.get("viewBox") or root.attrib.get("viewbox") or ""
    values = re.findall(
        r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?",
        view_box,
    )
    if len(values) == 4:
        try:
            view_width = float(values[2])
            view_height = float(values[3])
        except ValueError:
            view_width = view_height = 0.0
        if (
            0 < view_width < float("inf")
            and 0 < view_height < float("inf")
        ):
            root.set("width", f"{view_width:g}px")
            root.set("height", f"{view_height:g}px")
            return

    # Without a usable viewBox, preserve KiCad's physical canvas size but
    # express it in CSS pixels. resvg's Python binding rejects some otherwise
    # valid physical-unit exports as having an invalid intrinsic size.
    width = _svg_dimension_to_pixels(root.attrib.get("width"))
    height = _svg_dimension_to_pixels(root.attrib.get("height"))
    if width is None or height is None:
        width, height = 300.0, 150.0
    root.set("width", f"{width:g}px")
    root.set("height", f"{height:g}px")


def _clean_facade_preview_svg(svg_file: Path, record, output_dir: Path) -> Path:
    """Remove component-name and reference placeholder artwork from the SVG."""
    import xml.etree.ElementTree as ET

    root = ET.parse(svg_file).getroot()
    display_labels = {
        str(record.manifest.get("name", "")).strip(),
        str(record.manifest.get("symbol_name", "")).strip(),
    }
    reference_prefix = str(record.manifest.get("reference_prefix", "X") or "X").strip()
    if reference_prefix:
        display_labels.add(f"{reference_prefix}?")
    display_labels.discard("")

    def contained_labels(node) -> set[str]:
        labels = set()
        for child in node.iter():
            if child.tag.rsplit("}", 1)[-1] not in {"text", "desc"}:
                continue
            value = (child.text or "").strip()
            if value:
                labels.add(value)
        return labels

    # KiCad's SVG renderer groups text glyph paths with <text>/<desc> labels.
    # Remove the containing group instead of just its hidden text node.
    for parent_node in list(root.iter()):
        for child_node in list(parent_node):
            if contained_labels(child_node) & display_labels:
                parent_node.remove(child_node)

    _normalize_svg_preview_viewport(root)

    cleaned_svg = output_dir / "facade-preview.svg"
    ET.ElementTree(root).write(
        cleaned_svg, encoding="utf-8", xml_declaration=True
    )
    return cleaned_svg


def _native_symbol_preview_photo(
    record,
    width: int = 680,
    max_height: int = 260,
    *,
    library_file: str | Path | None = None,
):
    """Render the exact catalog symbol used by the current preview/editor workflow."""
    symbol_name = str(record.manifest["symbol_name"])
    library_file = Path(
        library_file or record.symbol_library
    ).expanduser().resolve()
    if not library_file.is_file():
        raise FileNotFoundError(f"Facade symbol library is missing: {library_file}")

    cache_key = (
        str(library_file),
        library_file.stat().st_mtime_ns,
        symbol_name,
        int(width),
        int(max_height),
    )
    png_data = _NATIVE_PREVIEW_CACHE.get(cache_key)
    if png_data is None:
        cli = find_kicad_cli()
        with tempfile.TemporaryDirectory(prefix="kicad-block-preview-") as temporary:
            output_dir = Path(temporary)
            result = subprocess.run(
                [
                    cli, "sym", "export", "svg",
                    "--symbol", symbol_name,
                    "--output", str(output_dir),
                    str(library_file),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                raise RuntimeError(
                    "KiCad could not render the facade symbol"
                    + (f": {detail}" if detail else ".")
                )
            svg_file = output_dir / f"{symbol_name}.svg"
            if not svg_file.is_file():
                candidates = list(output_dir.glob("*.svg"))
                if len(candidates) != 1:
                    raise RuntimeError(
                        "KiCad symbol export did not produce the expected SVG preview."
                    )
                svg_file = candidates[0]

            try:
                import resvg_py
            except ImportError as exc:
                raise RuntimeError(
                    "The native KiCad preview rasterizer is missing. Reinstall KiCad Blocks "
                    "so its resvg_py dependency is installed."
                ) from exc

            svg_file = _clean_facade_preview_svg(svg_file, record, output_dir)
            png_data = resvg_py.svg_to_bytes(
                svg_path=str(svg_file),
                width=int(width),
                height=int(max_height),
            )
            try:
                from io import BytesIO

                from PIL import Image

                image = Image.open(BytesIO(png_data)).convert("RGBA")
                bounds = image.getbbox()
                if bounds:
                    image = image.crop(bounds)
                scale = min(
                    1.0,
                    int(width) / max(1, image.width),
                    int(max_height) / max(1, image.height),
                )
                if scale < 1.0:
                    image = image.resize(
                        (
                            max(1, round(image.width * scale)),
                            max(1, round(image.height * scale)),
                        ),
                        Image.Resampling.LANCZOS,
                    )
                buffer = BytesIO()
                image.save(buffer, format="PNG")
                png_data = buffer.getvalue()
            except (ImportError, OSError, ValueError):
                LOG.warning(
                    "Pillow is unavailable; facade preview could exceed its display area. "
                    "Install the declared Pillow dependency to enable automatic cropping."
                )
        _NATIVE_PREVIEW_CACHE[cache_key] = png_data

    # Tk images belong to a particular Tcl interpreter, so cache only PNG bytes.
    return tk.PhotoImage(data=base64.b64encode(png_data).decode("ascii"))

_NATIVE_PREVIEW_CACHE: dict[tuple, object] = {}


def _normalize_schematic_preview_svg(svg_file: Path, output_dir: Path) -> Path:
    """Give KiCad's SVG export an explicit pixel viewport for resvg."""
    import xml.etree.ElementTree as ET

    root = ET.parse(svg_file).getroot()
    _normalize_svg_preview_viewport(root)
    normalized = output_dir / f"{svg_file.stem}-preview.svg"
    ET.ElementTree(root).write(
        normalized,
        encoding="utf-8",
        xml_declaration=True,
    )
    return normalized


def _native_schematic_preview_pages(
    record,
    implementation: str = "",
    *,
    width: int = 900,
) -> list[tuple[str, bytes]]:
    """Render every sheet of the selected implementation with KiCad CLI."""
    implementation_file = resolve_variant_implementation(
        record.manifest, implementation
    )
    schematic_file = (Path(record.path) / implementation_file).resolve()
    if not schematic_file.is_file():
        raise FileNotFoundError(
            f"Implementation schematic is missing: {schematic_file}"
        )

    block_path = Path(record.path).resolve()
    schematic_assets = tuple(
        sorted(
            (
                path.relative_to(block_path).as_posix(),
                path.stat().st_mtime_ns,
                path.stat().st_size,
            )
            for path in block_path.rglob("*.kicad_sch")
            if path.is_file()
        )
    )
    cache_key = (str(schematic_file), schematic_assets, int(width))
    cached_pages = _SCHEMATIC_PREVIEW_CACHE.get(cache_key)
    if cached_pages is not None:
        return list(cached_pages)

    cli = find_kicad_cli()
    with tempfile.TemporaryDirectory(prefix="kicad-block-schematic-preview-") as temporary:
        output_dir = Path(temporary)
        result = subprocess.run(
            [
                cli,
                "sch",
                "export",
                "svg",
                "--no-background-color",
                "--output",
                str(output_dir),
                str(schematic_file),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(
                "KiCad could not render the implementation schematic"
                + (f": {detail}" if detail else ".")
            )

        svg_files = sorted(output_dir.glob("*.svg"), key=lambda path: path.name.casefold())
        root_svg = output_dir / f"{schematic_file.stem}.svg"
        if root_svg in svg_files:
            svg_files.remove(root_svg)
            svg_files.insert(0, root_svg)
        if not svg_files:
            raise RuntimeError(
                "KiCad schematic export did not produce any SVG preview pages."
            )

        try:
            import resvg_py
        except ImportError as exc:
            raise RuntimeError(
                "The native KiCad preview rasterizer is missing. Reinstall KiCad Blocks "
                "so its resvg_py dependency is installed."
            ) from exc

        pages: list[tuple[str, bytes]] = []
        for index, svg_file in enumerate(svg_files):
            if index == 0:
                label = "Root sheet"
            else:
                suffix = svg_file.stem
                prefix = f"{schematic_file.stem}-"
                if suffix.casefold().startswith(prefix.casefold()):
                    suffix = suffix[len(prefix):]
                suffix = re.sub(r"[-_]+", " ", suffix).strip()
                label = f"Sheet {index + 1}" + (f" · {suffix}" if suffix else "")
            normalized_svg = _normalize_schematic_preview_svg(
                svg_file,
                output_dir,
            )
            png_data = resvg_py.svg_to_bytes(
                svg_path=str(normalized_svg),
                width=int(width),
                height=int(width),
            )
            pages.append((label, bytes(png_data)))

    # Keep the cache bounded: each entry contains rendered pages for one
    # implementation and size, not Tk objects tied to a particular window.
    if len(_SCHEMATIC_PREVIEW_CACHE) >= 24:
        _SCHEMATIC_PREVIEW_CACHE.pop(next(iter(_SCHEMATIC_PREVIEW_CACHE)))
    _SCHEMATIC_PREVIEW_CACHE[cache_key] = tuple(pages)
    return pages


_SCHEMATIC_PREVIEW_CACHE: dict[tuple, tuple[tuple[str, bytes], ...]] = {}


def _draw_schematic_preview(canvas, pages, page_label: str | None = None) -> None:
    """Display one KiCad-rendered schematic sheet in a scrollable canvas."""
    canvas.delete("all")
    selected = next(
        (item for item in pages if item[0] == page_label),
        pages[0] if pages else None,
    )
    if selected is None:
        return
    _label, png_data = selected
    photo = tk.PhotoImage(data=base64.b64encode(png_data).decode("ascii"))
    canvas._native_schematic_preview_photo = photo
    canvas.create_image(8, 8, image=photo, anchor="nw")
    canvas.configure(
        scrollregion=(0, 0, photo.width() + 16, photo.height() + 16)
    )
    canvas.xview_moveto(0)
    canvas.yview_moveto(0)


def _draw_facade_preview(
    canvas,
    record,
    *,
    library_file: str | Path | None = None,
) -> None:
    """Display a faithful KiCad-rendered facade preview; never approximate it."""
    canvas.delete("all")
    height = max(int(canvas.winfo_height()), 250)
    max_preview_height = max(160, min(280, height - 24))
    try:
        photo = _native_symbol_preview_photo(
            record,
            max_height=max_preview_height,
            library_file=library_file,
        )
    except Exception as exc:
        LOG.exception("Native facade preview failed for %s", record.name)
        style = ttk.Style(canvas)
        foreground = style.lookup("TLabel", "foreground") or canvas.cget("foreground")
        canvas.create_text(
            max(int(canvas.winfo_width()), 480) / 2,
            max(int(canvas.winfo_height()), 250) / 2,
            text=f"KiCad preview unavailable\\n{exc}",
            fill=foreground,
            justify="center",
            width=max(int(canvas.winfo_width()), 480) - 32,
        )
        canvas.configure(scrollregion=(0, 0, max(int(canvas.winfo_width()), 480), max(int(canvas.winfo_height()), 250)))
        return

    canvas._native_preview_photo = photo
    width = max(int(canvas.winfo_width()), 480)
    height = max(int(canvas.winfo_height()), 250)
    canvas.create_image(width / 2, height / 2, image=photo, anchor="center")
    canvas.configure(
        scrollregion=(0, 0, max(width, photo.width()), max(height, photo.height()))
    )


def _block_overview_text(record) -> str:
    """Summarize the block's interface and available circuit choices."""
    manifest = record.manifest
    pins = manifest.get("pins", [])
    parameters = manifest.get("parameters", [])
    variants = manifest.get("variants", [])
    layouts = _layout_choices(record)
    profiles = manifest.get("profiles", [])
    lines = [f"Connections · {len(pins)}"]
    if pins:
        lines.extend(
            f"  {pin.get('name', 'Unnamed')}  ·  {str(pin.get('electrical_type', 'passive')).replace('_', ' ').title()}"
            for pin in pins
        )
    if parameters:
        lines.extend(["", "Parameters"])
        lines.extend(
            f"  {item.get('name')}  ·  {item.get('type', 'text')}  ·  default: {item.get('default', '')}"
            for item in parameters
        )
    lines.extend(["", f"Circuit implementations · {len(variants) + 1}"])
    lines.append(f"  Default · {resolve_variant_implementation(manifest, '')}")
    lines.extend(
        f"  {item.get('value')}"
        + (f"  ·  PCB: {item['layout_id']}" if item.get("layout_id") else "")
        for item in variants
    )
    if layouts:
        lines.extend(["", f"PCB layouts · {len(layouts)}"])
        lines.extend(
            f"  {item.get('name', item.get('id'))}"
            + ("  ·  default" if str(item.get("id")) == str(manifest.get("default_layout")) else "")
            for item in layouts
        )
    if profiles:
        lines.extend(["", f"Profiles · {len(profiles)}"])
        lines.extend(
            f"  {item.get('name', item.get('id'))}"
            for item in profiles
        )
    return "\n".join(lines)


def _ask_layout_details(parent, record) -> dict | None:
    """Choose an existing board or create a blank starting point for a named layout."""
    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "add-pcb-layout"
    dialog.title("Add PCB layout")
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=12)
    frame.pack(fill="x")
    ttk.Label(frame, text="PCB layout name").grid(row=0, column=0, sticky="w")
    name_value = tk.StringVar(value="New layout")
    name_entry = ttk.Entry(frame, textvariable=name_value)
    name_entry._kicad_ui_contract_id = "add-pcb-layout.name"
    name_entry.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(3, 8))
    ttk.Label(frame, text="Starting point").grid(row=2, column=0, sticky="w")
    mode_value = tk.StringVar(value="Create a new empty board")
    mode_combo = ttk.Combobox(
        frame,
        textvariable=mode_value,
        values=("Create a new empty board", "Choose an existing PCB file"),
        state="readonly",
    )
    mode_combo._kicad_ui_contract_id = "add-pcb-layout.mode"
    mode_combo.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(3, 8))
    source_value = tk.StringVar()
    source_entry = ttk.Entry(frame, textvariable=source_value)
    source_entry._kicad_ui_contract_id = "add-pcb-layout.source"
    source_entry.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(3, 8))
    browse_button = _action_button(
        frame, "Choose file…", lambda: None, "file", "Choose an existing KiCad PCB file",
        contract_id="add-pcb-layout.browse",
    )
    browse_button.grid(row=4, column=2, sticky="ew", padx=(6, 0), pady=(3, 8))
    implementation_values = ["Default"] + [
        str(item["value"]) for item in record.manifest.get("variants", [])
    ]
    link_value = tk.StringVar(value=implementation_values[0])
    ttk.Label(frame, text="Use for implementation").grid(row=5, column=0, sticky="w")
    link_combo = ttk.Combobox(
        frame,
        textvariable=link_value,
        values=implementation_values,
        state="readonly",
    )
    link_combo._kicad_ui_contract_id = "add-pcb-layout.implementation"
    link_combo.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(3, 2))
    _add_tooltip(
        link_combo,
        "This layout is available when applying the selected implementation to a board.",
        placement="above-right",
    )
    frame.columnconfigure(0, weight=1)
    result = [None]

    def browse():
        selected = _pick_kicad_file(
            dialog,
            title="Choose PCB layout",
            suffix=".kicad_pcb",
            initial_path=source_value.get(),
        )
        if selected:
            source_value.set(selected)

    browse_button.configure(command=browse)

    def update_mode(_event=None):
        use_existing = mode_value.get() == "Choose an existing PCB file"
        if use_existing:
            source_entry.grid()
            browse_button.grid()
            source_entry.configure(state="normal")
            browse_button.configure(state="normal")
        else:
            source_entry.grid_remove()
            browse_button.grid_remove()

    mode_combo.bind("<<ComboboxSelected>>", update_mode)
    update_mode()

    def accept():
        name = name_value.get().strip()
        if not name or len(name) > 80:
            messagebox.showerror("Add PCB layout", "Enter a layout name of 1 to 80 characters.", parent=dialog)
            name_entry.focus_set()
            return
        if mode_value.get() == "Create a new empty board":
            source = _new_blank_pcb_source()
        else:
            source = Path(source_value.get()).expanduser().resolve()
            if not source.is_file() or source.suffix.casefold() != ".kicad_pcb":
                messagebox.showerror(
                    "Add PCB layout", "Choose an existing KiCad .kicad_pcb file.", parent=dialog
                )
                source_entry.focus_set()
                return
        result[0] = {
            "name": name,
            "source": str(source),
            "linked_implementation": link_value.get(),
        }
        dialog.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(6, 0))
    _action_button(
        buttons, "Cancel", dialog.destroy, "cancel", "Cancel layout creation",
        contract_id="add-pcb-layout.cancel",
    ).pack(side="right")
    _action_button(
        buttons, "Add layout", accept, "create", "Add this PCB layout to the block",
        contract_id="add-pcb-layout.add",
    ).pack(side="right", padx=(0, 8))
    dialog.bind("<Return>", lambda _event: accept())
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    _set_window_geometry(dialog, 720, 340, 600, 300)
    dialog.grab_set()
    name_entry.focus_set()
    dialog.wait_window()
    return result[0]


def _show_block_layout_editor(
    record, parent, kicad=None, editor_window_id: str | None = None
) -> Path | None:
    """Manage stored PCB boards and keep every board linked to an implementation."""
    from .model import slugify
    from .repository import read_manifest

    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "pcb-layout-manager"
    dialog._kicad_ui_contract_id = "pcb-layout-manager.window"
    dialog.title(f"PCB layouts — {record.name}")
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(1, weight=0)
    ttk.Label(frame, text="Stored PCB layouts", font=("TkDefaultFont", 12, "bold")).grid(
        row=0, column=0, sticky="w"
    )
    table_frame = ttk.Frame(frame)
    table_frame.grid(row=1, column=0, sticky="nsew", pady=(10, 6))
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(
        table_frame,
        columns=("name", "assigned", "file"),
        show="headings",
        selectmode="browse",
    )
    tree._kicad_ui_contract_id = "pcb-layout-manager.rows"
    tree.heading("name", text="Layout")
    tree.heading("assigned", text="Available to")
    tree.heading("file", text="PCB file")
    tree.column("name", width=190, minwidth=150, stretch=False)
    tree.column("assigned", width=220, minwidth=160, stretch=False)
    tree.column("file", width=470, minwidth=260, stretch=True)
    scroll = _auto_hide_scrollbar(
        table_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar"
    )
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")

    layouts = [dict(item) for item in _layout_choices(record)]
    for item in layouts:
        item["id"] = str(
            item.get("id")
            or slugify(str(item.get("name") or Path(item["file"]).stem))
        ).casefold()
    default_layout_id = str(record.manifest.get("default_layout") or "").casefold()
    if not default_layout_id and layouts:
        default_layout_id = layouts[0]["id"]
    default_layout_id_holder = [default_layout_id]
    variant_layouts = {
        str(item["value"]): str(item.get("layout_id") or default_layout_id).casefold()
        for item in record.manifest.get("variants", [])
        if layouts
    }
    layout_implementations: dict[str, list[str]] = {}
    for item in layouts:
        links = list(item.get("implementations") or [])
        if not links and item["id"] == default_layout_id:
            links = ["Default"]
        if not links:
            links = [
                str(value)
                for value, linked in variant_layouts.items()
                if linked == item["id"]
            ]
        if not links:
            links = ["Default"]
        layout_implementations[item["id"]] = list(dict.fromkeys(links))

    changed = [False]
    added_ids = []
    created_layout_to_open = [None]
    status_value = tk.StringVar(
        value="Each layout remains assigned to one or more implementations."
    )

    def assigned_to(layout_id: str) -> str:
        return ", ".join(layout_implementations.get(layout_id, ["Default"]))

    def render(selected_id: str | None = None):
        tree.configure(height=_visible_table_rows(len(layouts), maximum=8))
        frame.rowconfigure(1, weight=1 if len(layouts) > 8 else 0)
        tree.delete(*tree.get_children())
        for index, item in enumerate(layouts):
            iid = str(index)
            tree.insert(
                "", "end", iid=iid,
                values=(
                    item.get("name", item["id"]),
                    assigned_to(item["id"]),
                    item.get("file")
                    or Path(str(item.get("source") or "")).name
                    or "Pending save",
                ),
                tags=("even" if index % 2 == 0 else "odd",),
            )
            if item["id"] == selected_id:
                tree.selection_set(iid)
                tree.focus(iid)
        if selected_id is not None:
            links = layout_implementations.get(selected_id, ["Default"])
            implementation_value.set(links[0])
        update_actions()

    def selected_layout():
        selection = tree.selection()
        if not selection:
            return None
        index = int(selection[0])
        return layouts[index] if 0 <= index < len(layouts) else None

    def add_layout():
        details = _ask_layout_details(dialog, record)
        if details is None:
            return
        name = details["name"]
        layout_id = slugify(name).casefold()
        if any(
            item["id"] == layout_id or str(item["name"]).casefold() == name.casefold()
            for item in layouts
        ):
            messagebox.showerror(
                "Add PCB layout", f"A layout named {name!r} already exists.", parent=dialog
            )
            return
        linked_implementation = str(details["linked_implementation"])
        item = {
            "id": layout_id,
            "name": name,
            "source": details["source"],
            "project_file": None,
            "implementations": [linked_implementation],
        }
        layouts.append(item)
        layout_implementations[layout_id] = [linked_implementation]
        added_ids.append(layout_id)
        if linked_implementation == "Default":
            default_layout_id_holder[0] = layout_id
        else:
            variant_layouts[linked_implementation] = layout_id
        changed[0] = True
        status_value.set(f"Added {name}; saving to the library.")
        render(layout_id)
        persist_layout_changes()

    def remove_layout():
        item = selected_layout()
        if item is None:
            return
        replacement_id = next(
            (candidate["id"] for candidate in layouts if candidate["id"] != item["id"]),
            None,
        )
        consequence = (
            f" Variants linked to it will use {next((candidate['name'] for candidate in layouts if candidate['id'] == replacement_id), 'the remaining layout')} instead."
            if replacement_id
            else " No PCB layouts will remain; variant layout assignments will be cleared."
        )
        if not messagebox.askyesno(
            "Remove PCB layout",
            f"Remove {item['name']}?{consequence}",
            parent=dialog,
        ):
            return
        removed_id = item["id"]
        layouts.remove(item)
        layout_implementations.pop(removed_id, None)
        added_ids[:] = [item_id for item_id in added_ids if item_id != removed_id]
        if default_layout_id_holder[0] == removed_id:
            default_layout_id_holder[0] = replacement_id
            if replacement_id:
                layout_implementations.setdefault(replacement_id, [])
                if "Default" not in layout_implementations[replacement_id]:
                    layout_implementations[replacement_id].append("Default")
        for value, linked in list(variant_layouts.items()):
            if linked == removed_id:
                if replacement_id:
                    variant_layouts[value] = replacement_id
                    layout_implementations.setdefault(replacement_id, [])
                    if value not in layout_implementations[replacement_id]:
                        layout_implementations[replacement_id].append(value)
                else:
                    variant_layouts.pop(value)
        changed[0] = True
        status_value.set(f"Removed {item['name']}; saving to the library.")
        render(replacement_id)
        persist_layout_changes()

    def make_default():
        item = selected_layout()
        if item is None:
            return
        default_layout_id_holder[0] = item["id"]
        links = layout_implementations.setdefault(item["id"], [])
        if "Default" not in links:
            links.append("Default")
        changed[0] = True
        status_value.set(f"Default: {item['name']}; saving to the library.")
        render(item["id"])
        persist_layout_changes()

    implementation_values = ["Default"] + [
        str(item["value"]) for item in record.manifest.get("variants", [])
    ]
    implementation_value = tk.StringVar(value="Default")

    def link_selected():
        item = selected_layout()
        if item is None:
            return
        selected = implementation_value.get()
        links = layout_implementations.setdefault(item["id"], [])
        if selected not in links:
            links.append(selected)
        if selected == "Default":
            default_layout_id_holder[0] = item["id"]
        else:
            variant_layouts[selected] = item["id"]
        changed[0] = True
        status_value.set(f"Assigned {item['name']} to {selected}; saving to the library.")
        render(item["id"])
        persist_layout_changes()

    def update_actions(_event=None):
        has_selection = selected_layout() is not None
        remove_button.configure(state="normal" if has_selection else "disabled")
        default_button.configure(state="normal" if has_selection else "disabled")
        link_button.configure(state="normal" if has_selection else "disabled")

    palette = getattr(parent, "_kicad_blocks_palette", {})
    status_label = ttk.Label(
        frame,
        textvariable=status_value,
        foreground=palette.get("muted", "#5f6871"),
        font=("TkDefaultFont", 8),
        wraplength=900,
        justify="left",
    )
    status_label._kicad_ui_contract_id = "pcb-layout-manager.status"
    status_label.grid(row=2, column=0, sticky="ew", pady=(2, 4))
    actions = ttk.Frame(frame)
    actions.grid(row=3, column=0, sticky="ew", pady=(8, 0))
    _action_button(
        actions, "Add layout", add_layout, "add", "Add a PCB layout",
        contract_id="pcb-layout-manager.action.add",
    ).pack(side="left")
    remove_button = _action_button(
        actions, "Remove", remove_layout, "remove", "Remove the selected PCB layout",
        state="disabled", contract_id="pcb-layout-manager.action.remove",
    )
    remove_button.pack(side="left", padx=(8, 0))
    default_button = _action_button(
        actions, "Set default", make_default, "default", "Use this layout as the default",
        state="disabled", contract_id="pcb-layout-manager.action.default",
    )
    default_button.pack(side="left", padx=(8, 0))

    link_actions = ttk.Frame(frame)
    link_actions.grid(row=4, column=0, sticky="ew", pady=(8, 0))
    ttk.Label(link_actions, text="Make selected layout available to").pack(side="left")
    implementation_combo = ttk.Combobox(
        link_actions, textvariable=implementation_value,
        values=implementation_values, state="readonly", width=22,
    )
    implementation_combo._kicad_ui_contract_id = "pcb-layout-manager.implementation"
    implementation_combo.pack(side="left", padx=(8, 0))
    link_button = _action_button(
        link_actions, "Assign", link_selected, "select",
        "Associate the selected layout with this implementation", state="disabled",
        contract_id="pcb-layout-manager.action.assign",
    )
    link_button.pack(side="left", padx=(8, 0))


    def close_layout_manager():
        # Mutations save immediately. If a previous write failed, retry here
        # and keep the manager open while that pending change remains unsaved.
        if changed[0] and not persist_layout_changes():
            return
        dialog.destroy()

    footer = ttk.Frame(frame)
    footer.grid(row=5, column=0, sticky="ew", pady=(12, 0))
    _action_button(
        footer, "Close", close_layout_manager, "close",
        "Close the PCB layout manager; changes are saved as you make them",
        contract_id="pcb-layout-manager.action.close",
    ).pack(side="right")

    def persist_layout_changes() -> bool:
        if not changed[0]:
            return True
        try:
            _save_block_layouts(
                record, layouts,
                default_layout_id=default_layout_id_holder[0],
                variant_layouts=variant_layouts,
                layout_implementations=layout_implementations,
            )
            if added_ids:
                updated = read_manifest(Path(record.path))
                new_item = next(
                    item for item in updated.get("layouts", [])
                    if item["id"] == added_ids[-1]
                )
                created_layout_to_open[0] = Path(record.path) / new_item["file"]
            else:
                created_layout_to_open[0] = None
        except (OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as exc:
            status_value.set("Automatic save failed. Close will retry; the pending change is retained.")
            messagebox.showerror("Save PCB layouts", str(exc), parent=dialog)
            update_actions()
            return False
        changed[0] = False
        status_value.set("Saved.")
        update_actions()
        return True

    tree.bind("<<TreeviewSelect>>", update_actions)
    dialog.bind("<Escape>", lambda _event: close_layout_manager())
    render(layouts[0]["id"] if layouts else None)
    dialog.protocol("WM_DELETE_WINDOW", close_layout_manager)
    _set_window_geometry(
        dialog, 1080, max(360, min(540, 270 + 30 * _visible_table_rows(len(layouts)))), 900, 340
    )
    dialog.grab_set()
    dialog.wait_window()
    return created_layout_to_open[0]

def _pick_save_file(
    parent,
    *,
    title: str,
    initial_path: str | Path,
    defaultextension: str,
    filetypes: list[tuple[str, str]],
) -> str | None:
    """Open Tk's native save-file dialog with the block's suggested filename."""
    initial = Path(initial_path).expanduser()
    directory = initial.parent if initial.suffix else initial
    if not directory.is_dir():
        directory = Path.cwd()
    initialfile = initial.name if initial.suffix else ""
    return filedialog.asksaveasfilename(
        title=title,
        initialdir=str(directory),
        initialfile=initialfile,
        defaultextension=defaultextension,
        filetypes=filetypes,
        parent=parent,
    ) or None


def _pick_kicad_file(
    parent,
    *,
    title: str,
    suffix: str,
    initial_path: str | Path = "",
) -> str | None:
    """Open Tk's native file chooser for a KiCad document."""
    initial = Path(initial_path).expanduser() if initial_path else Path.cwd()
    directory = initial.parent if initial.is_file() else initial
    if not directory.is_dir():
        directory = Path.cwd()
    filetypes = [
        (f"KiCad {suffix.upper().lstrip('.')} files", f"*{suffix}"),
        ("All files", "*.*"),
    ]
    return filedialog.askopenfilename(
        title=title,
        initialdir=str(directory),
        initialfile=initial.name if initial.is_file() else "",
        filetypes=filetypes,
        parent=parent,
    ) or None


def _pick_directory(
    parent, *, title: str, initial_path: str | Path | None = None
) -> str | None:
    """Open Tk's native directory chooser with a shared initial-directory policy."""
    initial = Path(initial_path).expanduser() if initial_path else Path.cwd()
    if initial.is_file():
        initial = initial.parent
    if not initial.is_dir():
        initial = Path.cwd()
    return filedialog.askdirectory(
        title=title,
        initialdir=str(initial),
        mustexist=True,
        parent=parent,
    ) or None


def _ask_implementation_details(
    parent,
    *,
    value: str = "",
    source: str = "",
    record=None,
    allow_create: bool = False,
) -> tuple[str, str] | None:
    """Collect an implementation selector and its starting schematic."""
    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "implementation-details"
    dialog._kicad_ui_contract_id = "implementation-details.window"
    dialog.title("Implementation details")
    dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=12)
    frame.pack(fill="x")
    ttk.Label(
        frame,
        text="New circuit implementation",
        font=("TkDefaultFont", 12, "bold"),
    ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

    ttk.Label(frame, text="Variant value").grid(
        row=1, column=0, columnspan=3, sticky="w"
    )
    selector_value = tk.StringVar(value=value)
    selector_entry = ttk.Entry(frame, textvariable=selector_value)
    selector_entry._kicad_ui_contract_id = "implementation-details.variant"
    selector_entry.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(2, 8))
    _add_tooltip(selector_entry, "Stored in KB_VARIANT on the placed facade.")

    mode_value = tk.StringVar(value="Choose a schematic file")
    source_value = tk.StringVar(value=source)
    copy_value = tk.StringVar()
    copy_sources: dict[str, Path] = {}
    if allow_create:
        ttk.Label(frame, text="Starting point").grid(
            row=3, column=0, columnspan=3, sticky="w"
        )
        modes = [
            "Choose a schematic file",
            "Create a new empty schematic",
            "Copy an existing implementation",
        ]
        mode_combo = ttk.Combobox(
            frame, textvariable=mode_value, values=modes, state="readonly"
        )
        mode_combo._kicad_ui_contract_id = "implementation-details.mode"
        mode_combo.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(3, 8))
    else:
        modes = ["Choose a schematic file"]
        mode_combo = None

    source_row = 5 if allow_create else 3
    source_label = ttk.Label(frame, text="Source schematic (.kicad_sch)")
    source_label._kicad_ui_contract_id = "implementation-details.source-label"
    source_label.grid(row=source_row, column=0, columnspan=3, sticky="w")
    source_entry = ttk.Entry(frame, textvariable=source_value)
    source_entry._kicad_ui_contract_id = "implementation-details.source"
    source_entry.grid(row=source_row + 1, column=0, columnspan=2, sticky="ew", pady=(3, 10))
    browse_button = _action_button(
        frame, "Choose file…", lambda: None, "file",
        "Choose an implementation schematic",
        contract_id="implementation-details.action.browse",
    )
    browse_button.grid(row=source_row + 1, column=2, sticky="ew", padx=(8, 0), pady=(4, 14))
    copy_combo = ttk.Combobox(
        frame,
        textvariable=copy_value,
        values=(),
        state="readonly",
    )
    copy_combo._kicad_ui_contract_id = "implementation-details.copy"
    copy_combo.grid(
        row=source_row + 1, column=0, columnspan=3, sticky="ew", pady=(3, 10)
    )
    copy_combo.grid_remove()

    def browse():
        selected = _pick_kicad_file(
            dialog,
            title="Choose implementation schematic",
            suffix=".kicad_sch",
            initial_path=source_value.get(),
        )
        if selected:
            source_value.set(selected)
            source_entry.xview_moveto(1.0)

    browse_button.configure(command=browse)

    def update_source_mode(_event=None):
        mode = mode_value.get()
        copy_combo.grid_remove()
        source_entry.grid_remove()
        browse_button.grid_remove()
        if mode == "Create a new empty schematic":
            source_label.configure(text="The new implementation starts as a blank KiCad schematic.")
        elif mode == "Copy an existing implementation":
            source_label.configure(text="Copy this library implementation:")
            source_entry.grid_remove()
            browse_button.grid_remove()
            copy_combo.grid()
            copy_combo.set(next(iter(copy_sources), ""))
        else:
            source_label.configure(text="Source schematic (.kicad_sch)")
            source_entry.grid()
            browse_button.grid()

    if allow_create:
        for label, path in [
            ("Default", Path(record.path) / resolve_variant_implementation(record.manifest, ""))
        ] + [
            (str(item["value"]), Path(record.path) / str(item["file"]))
            for item in record.manifest.get("variants", [])
        ]:
            copy_sources[label] = path
        copy_combo.configure(values=list(copy_sources))
        mode_combo.bind("<<ComboboxSelected>>", update_source_mode)
    else:
        copy_sources.clear()

    frame.columnconfigure(0, weight=1)
    result = [None]

    def accept():
        selected_value = selector_value.get().strip()
        if not selected_value:
            messagebox.showerror(
                "Implementation details",
                "Enter an implementation selector.",
                parent=dialog,
            )
            selector_entry.focus_set()
            return
        mode = mode_value.get()
        if allow_create and mode == "Create a new empty schematic":
            selected_source = _new_blank_schematic_source()
        elif allow_create and mode == "Copy an existing implementation":
            selected_source = copy_sources.get(copy_value.get())
            if selected_source is None or not selected_source.is_file():
                messagebox.showerror(
                    "Implementation details",
                    "Choose an existing library implementation to copy.",
                    parent=dialog,
                )
                copy_combo.focus_set()
                return
        else:
            selected_source = Path(source_value.get()).expanduser().resolve()
            if (
                not selected_source.is_file()
                or selected_source.suffix.casefold() != ".kicad_sch"
            ):
                messagebox.showerror(
                    "Implementation details",
                    "Choose an existing KiCad .kicad_sch implementation.",
                    parent=dialog,
                )
                source_entry.focus_set()
                return
        result[0] = (selected_value, str(selected_source))
        dialog.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=source_row + 2, column=0, columnspan=3, sticky="ew", pady=(8, 2))
    _action_button(
        buttons, "Cancel", dialog.destroy, "cancel",
        "Cancel implementation setup",
        contract_id="implementation-details.action.cancel",
    ).pack(side="right")
    _action_button(
        buttons, "Use implementation", accept, "select",
        "Use the selected implementation",
        contract_id="implementation-details.action.use",
    ).pack(side="right", padx=(0, 8))
    dialog.bind("<Return>", lambda _event: accept())
    dialog.bind("<Escape>", lambda _event: dialog.destroy())
    source_entry.xview_moveto(1.0)
    selector_entry.focus_set()
    dialog_height = 340 if allow_create else 300
    dialog_min_height = 320 if allow_create else 280
    _set_window_geometry(dialog, 720, dialog_height, 600, dialog_min_height)
    dialog.grab_set()
    dialog.wait_window()
    return result[0]




def _show_block_variant_editor(
    record, parent, *, kicad=None, editor_window_id: str | None = None
) -> Path | None:
    """Manage named implementations and select which one empty KB_VARIANT uses."""
    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "implementations-manager"
    dialog._kicad_ui_contract_id = "implementations-manager.window"
    dialog.title(f"Implementations — {record.name}")
    dialog.transient(parent)

    frame = ttk.Frame(dialog, padding=12)
    frame.pack(fill="both", expand=True)
    palette = getattr(parent, "_kicad_blocks_palette", {})
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(2, weight=0)
    ttk.Label(
        frame, text="Circuit implementations", font=("TkDefaultFont", 12, "bold")
    ).grid(row=0, column=0, sticky="w")
    status_value = tk.StringVar(
        value="Empty KB_VARIANT uses the default implementation."
    )
    status_label = ttk.Label(
        frame,
        textvariable=status_value,
        foreground=palette.get("muted", "#5f6871"),
        font=("TkDefaultFont", 8),
    )
    status_label._kicad_ui_contract_id = "implementations-manager.status"
    status_label.grid(row=1, column=0, sticky="w", pady=(2, 6))

    table_frame = ttk.Frame(frame)
    table_frame.grid(row=2, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(
        table_frame,
        columns=("value", "file", "role"),
        show="headings",
        selectmode="browse",
    )
    tree._kicad_ui_contract_id = "implementations-manager.rows"
    tree.heading("value", text="Implementation")
    tree.heading("file", text="Schematic file")
    tree.heading("role", text="Role")
    tree.column("value", width=190, minwidth=150, stretch=False)
    tree.column("file", width=430, minwidth=260, stretch=True)
    tree.column("role", width=130, minwidth=110, stretch=False)
    scroll = _auto_hide_scrollbar(
        table_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar"
    )
    tree.configure(yscrollcommand=scroll.set)
    tree.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")

    palette = getattr(parent, "_kicad_blocks_palette", {})
    tree.tag_configure("even", background=palette.get("surface", "#f4f5f6"))
    tree.tag_configure("odd", background=palette.get("surface_alt", "#e8eaed"))
    variants = [
        {
            "value": str(item["value"]),
            "file": str(item["file"]),
            **({"layout_id": str(item["layout_id"]).casefold()} if item.get("layout_id") else {}),
        }
        for item in record.manifest.get("variants", [])
    ]
    default_variant = [str(record.manifest.get("default_variant") or "")]
    dirty = [False]
    new_implementation_to_open = [None]

    def default_implementation_path() -> Path:
        selected_default = default_variant[0].casefold()
        selected = next(
            (
                item for item in variants
                if selected_default and item["value"].casefold() == selected_default
            ),
            None,
        )
        filename = selected["file"] if selected is not None else record.manifest["implementation_file"]
        return Path(record.path) / str(filename)

    def alternative_variant_indices() -> list[int]:
        selected_default = default_variant[0].casefold()
        return [
            index for index, item in enumerate(variants)
            if not selected_default or item["value"].casefold() != selected_default
        ]

    def variant_index_for_row(row_index: int | None) -> int | None:
        if row_index is None or row_index <= 0:
            return None
        visible = alternative_variant_indices()
        offset = row_index - 1
        return visible[offset] if offset < len(visible) else None

    def render(selected_index: int | None = None):
        tree.configure(height=_visible_table_rows(len(variants) + 1, maximum=8))
        frame.rowconfigure(2, weight=1 if len(variants) + 1 > 8 else 0)
        tree.delete(*tree.get_children())
        default_path = default_implementation_path()
        tree.insert(
            "", "end", iid="0",
            values=("Default", default_path.name, "Current default"),
            tags=("even",),
        )
        for row_index, variant_index in enumerate(alternative_variant_indices(), start=1):
            item = variants[variant_index]
            tree.insert(
                "", "end", iid=str(row_index),
                values=(
                    item["value"],
                    item.get("file") or Path(str(item.get("source") or "")).name or "Pending save",
                    "Alternative",
                ),
                tags=("odd" if row_index % 2 else "even",),
            )
        if selected_index is not None and 0 <= selected_index <= len(alternative_variant_indices()):
            iid = str(selected_index)
            tree.selection_set(iid)
            tree.focus(iid)
        update_actions()

    def selected_index() -> int | None:
        selection = tree.selection()
        return int(selection[0]) if selection else None

    def update_actions(_event=None):
        row_index = selected_index()
        has_selection = row_index is not None
        edit_button.configure(state="normal" if has_selection else "disabled")
        edit_button.configure(text="Edit default" if row_index == 0 else "Edit implementation")
        remove_button.configure(
            state="normal" if variant_index_for_row(row_index) is not None else "disabled"
        )
        if row_index == 0:
            default_button.configure(text="Default selected", state="disabled")
        elif row_index is not None:
            default_button.configure(text="Set as default", state="normal")
        else:
            default_button.configure(text="Set as default", state="disabled")

    def add_variant():
        details = _ask_implementation_details(dialog, record=record, allow_create=True)
        if details is None:
            return
        value, source = details
        if any(item["value"].casefold() == value.casefold() for item in variants):
            messagebox.showerror(
                "Add implementation", f"The value {value!r} already exists.", parent=dialog
            )
            return
        variants.append({"value": value, "source": source, "open_after_save": True})
        dirty[0] = True
        render(len(alternative_variant_indices()))
        persist_variant_changes()

    def edit_variant():
        row_index = selected_index()
        if row_index is None:
            return
        if row_index == 0:
            finish_manager(default_implementation_path())
            return
        index = variant_index_for_row(row_index)
        if index is None:
            return
        current = variants[index]
        current_source = current.get("source") or str(Path(record.path) / current["file"])
        details = _ask_implementation_details(
            dialog, value=current["value"], source=current_source, record=record
        )
        if details is None:
            return
        value, source = details
        if any(
            other != index and item["value"].casefold() == value.casefold()
            for other, item in enumerate(variants)
        ):
            messagebox.showerror(
                "Edit implementation", f"The value {value!r} already exists.", parent=dialog
            )
            return
        # Keep the existing library filename when a selector is renamed. A
        # different source may still replace its contents at the same path.
        updated = {"value": value, "file": current["file"], "source": source}
        if current.get("layout_id"):
            updated["layout_id"] = current["layout_id"]
        if current.get("open_after_save"):
            updated["open_after_save"] = True
        variants[index] = updated
        dirty[0] = True
        render(row_index)
        persist_variant_changes()

    def remove_variant():
        row_index = selected_index()
        index = variant_index_for_row(row_index)
        if index is None:
            return
        candidate = variants[index]
        referenced_profiles = [
            str(item.get("name", item.get("id", "Unnamed profile")))
            for item in record.manifest.get("profiles", [])
            if str(item.get("variant", "")).casefold()
            == candidate["value"].casefold()
        ]
        if referenced_profiles:
            status_value.set(
                f"Cannot remove {candidate['value']}: update these profiles first — "
                + ", ".join(referenced_profiles)
            )
            return
        if not messagebox.askyesno(
            "Remove implementation",
            f"Remove {candidate['value']}?",
            parent=dialog,
        ):
            return
        variants.pop(index)
        removed_file = candidate.get("file")
        if removed_file and new_implementation_to_open[0] == Path(record.path) / removed_file:
            new_implementation_to_open[0] = None
        dirty[0] = True
        render(min(row_index, len(alternative_variant_indices())))
        persist_variant_changes()

    def make_default():
        row_index = selected_index()
        index = variant_index_for_row(row_index)
        if index is None:
            return
        default_variant[0] = variants[index]["value"]
        dirty[0] = True
        render(0)
        persist_variant_changes()

    def persist_variant_changes() -> bool:
        if not dirty[0]:
            return True
        open_value = next(
            (str(item["value"]) for item in variants if item.get("open_after_save")),
            None,
        )
        try:
            _save_block_variants(
                record, variants, default_variant=default_variant[0] or None
            )
            from .repository import read_manifest

            saved = read_manifest(Path(record.path))
            variants[:] = [
                {
                    "value": str(item["value"]),
                    "file": str(item["file"]),
                    **(
                        {"layout_id": str(item["layout_id"]).casefold()}
                        if item.get("layout_id") else {}
                    ),
                }
                for item in saved.get("variants", [])
            ]
            default_variant[0] = str(saved.get("default_variant") or "")
            if open_value:
                selected = next(
                    item for item in saved.get("variants", [])
                    if str(item["value"]).casefold() == open_value.casefold()
                )
                new_implementation_to_open[0] = Path(record.path) / selected["file"]
        except (OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as exc:
            status_value.set("Automatic save failed. Close will retry; the pending change is retained.")
            messagebox.showerror("Save implementations", str(exc), parent=dialog)
            update_actions()
            return False
        dirty[0] = False
        status_value.set("Saved.")
        update_actions()
        return True

    def finish_manager(open_path: Path | None = None):
        if dirty[0] and not persist_variant_changes():
            return
        if open_path is not None:
            new_implementation_to_open[0] = open_path
        dialog.destroy()

    actions = ttk.Frame(frame)
    actions.grid(row=3, column=0, sticky="ew", pady=(12, 0))
    _action_button(
        actions, "Add variant", add_variant, "add",
        "Add a named implementation variant",
        contract_id="implementations-manager.action.add",
    ).pack(side="left")
    edit_button = _action_button(
        actions, "Edit variant", edit_variant, "edit",
        "Edit the selected implementation", state="disabled",
        contract_id="implementations-manager.action.edit",
    )
    edit_button.pack(side="left", padx=(8, 0))
    default_button = _action_button(
        actions, "Set as default", make_default, "default",
        "Set the selected implementation as default", state="disabled",
        contract_id="implementations-manager.action.default",
    )
    default_button.pack(side="left", padx=(8, 0))
    remove_button = _action_button(
        actions, "Remove", remove_variant, "remove",
        "Remove the selected variant", state="disabled",
        contract_id="implementations-manager.action.remove",
    )
    remove_button.pack(side="left", padx=(8, 0))
    def cancel_variant_edits():
        # Variant mutations save immediately. Retry a failed write on close,
        # and leave the dialog open if persistence still fails.
        finish_manager()

    _action_button(
        actions, "Close", cancel_variant_edits, "cancel",
        "Close the implementation manager",
        contract_id="implementations-manager.action.close",
    ).pack(side="right")

    tree.bind("<<TreeviewSelect>>", update_actions)
    tree.bind("<Double-1>", lambda _event: edit_variant())
    tree.bind("<Delete>", lambda _event: remove_variant())
    dialog.bind("<Escape>", lambda _event: cancel_variant_edits())
    render(0)
    dialog.protocol("WM_DELETE_WINDOW", cancel_variant_edits)
    _set_window_geometry(
        dialog, 980, max(350, min(520, 250 + 30 * _visible_table_rows(len(variants) + 1))), 800, 320
    )
    dialog.grab_set()
    dialog.wait_window()
    return new_implementation_to_open[0]


def _show_library_roots_dialog(parent) -> bool:
    """Manage registered library folders with explicit add/create/edit actions."""
    dialog = tk.Toplevel(parent)
    dialog._kicad_ui_screen_id = "manage-libraries"
    dialog._kicad_ui_contract_id = "manage-libraries.window"
    dialog.title("Manage Libraries")
    dialog.transient(parent)

    outer = ttk.Frame(dialog, padding=10)
    outer.pack(fill="both", expand=True)
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(1, weight=0)
    ttk.Label(
        outer,
        text="Registered libraries",
        font=("TkDefaultFont", 12, "bold"),
    ).grid(row=0, column=0, sticky="w", pady=(0, 8))

    table_frame = ttk.Frame(outer)
    table_frame.grid(row=1, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(
        table_frame,
        columns=("library", "blocks", "role", "path"),
        show="headings",
        selectmode="browse",
    )
    tree._kicad_ui_contract_id = "manage-libraries.rows"
    tree.heading("library", text="Library")
    tree.heading("blocks", text="Blocks")
    tree.heading("role", text="Use")
    tree.heading("path", text="Registered folder")
    tree.column("library", width=190, minwidth=150, stretch=False)
    tree.column("blocks", width=70, minwidth=55, stretch=False, anchor="center")
    tree.column("role", width=140, minwidth=110, stretch=False, anchor="center")
    tree.column("path", width=500, minwidth=220, stretch=True)
    vertical_scroll = _auto_hide_scrollbar(table_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar")
    horizontal_scroll = _auto_hide_scrollbar(table_frame, orient="horizontal", command=tree.xview, style="Horizontal.TScrollbar")
    tree.configure(
        yscrollcommand=vertical_scroll.set,
        xscrollcommand=horizontal_scroll.set,
    )
    palette = getattr(parent, "_kicad_blocks_palette", {})
    tree.tag_configure("even", background=palette.get("surface", "#f4f5f6"))
    tree.tag_configure("odd", background=palette.get("surface_alt", "#e8eaed"))
    tree.grid(row=0, column=0, sticky="nsew")
    vertical_scroll.grid(row=0, column=1, sticky="ns")
    horizontal_scroll.grid(row=1, column=0, sticky="ew")
    _bind_mousewheel(tree, lambda amount: tree.yview_scroll(amount, "units"))

    status = tk.StringVar()
    status_label = ttk.Label(
        outer,
        textvariable=status,
        foreground=getattr(parent, "_kicad_blocks_palette", {}).get("muted", "#5f6871"),
    )
    status_label._kicad_ui_contract_id = "manage-libraries.status"
    status_label.grid(row=2, column=0, sticky="w", pady=(6, 0))

    changed = [False]
    environment_value = os.environ.get("KICAD_BLOCKS_LIBRARY")
    environment_root = (
        Path(environment_value).expanduser().resolve()
        if environment_value else None
    )

    def selected_path() -> Path | None:
        selection = tree.selection()
        if not selection:
            return None
        raw = tree.set(selection[0], "path")
        return Path(raw).expanduser().resolve() if raw else None

    def render(select_path: Path | None = None) -> None:
        previous = select_path or selected_path()
        tree.delete(*tree.get_children())
        roots = configured_library_roots()
        tree.configure(height=_visible_table_rows(len(roots), maximum=8))
        outer.rowconfigure(1, weight=1 if len(roots) > 8 else 0)
        default = default_library_root()
        for index, library_path in enumerate(roots):
            role = (
                "Environment override"
                if library_path == environment_root
                else "Default"
                if library_path == default
                else "Registered"
            )
            try:
                block_count = len(list_blocks(library_path))
            except (OSError, ValueError):
                block_count = "Unavailable"
            tree.insert(
                "",
                "end",
                iid=str(index),
                values=(library_path.name or str(library_path), block_count, role, str(library_path)),
                tags=("even" if index % 2 == 0 else "odd",),
            )
            if previous == library_path:
                tree.selection_set(str(index))
                tree.focus(str(index))
                tree.see(str(index))
        status.set(f"{len(roots)} registered libraries")
        update_selection_actions()

    def add_library() -> None:
        selected = _pick_directory(
            dialog, title="Add existing block library folder"
        )
        if not selected:
            return
        try:
            path = Path(selected).expanduser().resolve()
            add_library_root(path)
            changed[0] = True
            render(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Add existing library", str(exc), parent=dialog)

    def create_library() -> None:
        parent_folder = _pick_directory(
            dialog, title="Choose where to create the new library"
        )
        if not parent_folder:
            return
        name = simpledialog.askstring(
            "Create block library",
            "Name for the new library folder:",
            parent=dialog,
        )
        if name is None:
            return
        name = name.strip()
        if (
            not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or Path(name).is_absolute()
        ):
            messagebox.showerror(
                "Create block library",
                "Enter a single folder name without a path.",
                parent=dialog,
            )
            return
        target = Path(parent_folder).expanduser().resolve() / name
        try:
            target.mkdir(parents=False, exist_ok=False)
            try:
                add_library_root(target)
            except Exception:
                target.rmdir()
                raise
            changed[0] = True
            render(target)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Create block library", str(exc), parent=dialog)

    def change_library_folder() -> None:
        old_path = selected_path()
        if old_path is None or old_path == environment_root:
            return
        selected = _pick_directory(
            dialog,
            title="Choose the replacement registered folder",
            initial_path=old_path.parent,
        )
        if not selected:
            return
        new_path = Path(selected).expanduser().resolve()
        if new_path == old_path:
            return
        registered_before = set(configured_library_roots())
        was_default = environment_root is None and old_path == default_library_root()
        default_changed = False
        try:
            add_library_root(new_path)
            if was_default:
                set_library_root(new_path)
                default_changed = True
            remove_library_root(old_path)
            changed[0] = True
            render(new_path)
        except (OSError, ValueError) as exc:
            # Revert any completed registration/default changes if replacing
            # the selected root fails part-way through.
            if default_changed:
                with contextlib.suppress(OSError, ValueError):
                    set_library_root(old_path)
            if new_path not in registered_before:
                with contextlib.suppress(OSError, ValueError):
                    remove_library_root(new_path)
            messagebox.showerror("Change registered folder", str(exc), parent=dialog)

    def remove_library() -> None:
        path = selected_path()
        if path is None or path == environment_root:
            return
        if not messagebox.askyesno(
            "Unregister library",
            f"Unregister {path.name}? Its files remain on disk, but its blocks will no longer appear in the browser.",
            parent=dialog,
        ):
            return
        try:
            remove_library_root(path)
            changed[0] = True
            render()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Unregister library", str(exc), parent=dialog)

    def make_default() -> None:
        path = selected_path()
        if path is None or environment_root is not None:
            return
        try:
            set_library_root(path)
            changed[0] = True
            render(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Set default library", str(exc), parent=dialog)

    library_actions = ttk.Frame(outer, padding=(0, 7, 0, 5))
    library_actions.grid(row=3, column=0, sticky="ew")
    _action_button(
        library_actions, "Add library", add_library, "add",
        "Register an existing block-library folder",
        contract_id="manage-libraries.action.add",
    ).pack(side="left")
    _action_button(
        library_actions, "Create library", create_library, "create",
        "Create and register a new block-library folder",
        contract_id="manage-libraries.action.create",
    ).pack(side="left", padx=(8, 0))

    ttk.Separator(outer, orient="horizontal").grid(
        row=4, column=0, sticky="ew", pady=(2, 2)
    )
    selected_actions = ttk.Frame(outer, padding=(0, 5, 0, 0))
    selected_actions.grid(row=5, column=0, sticky="ew")
    change_button = _action_button(
        selected_actions, "Change folder", change_library_folder, "change",
        "Replace the selected registered folder without moving its files",
        contract_id="manage-libraries.action.change",
    )
    change_button.pack(side="left")
    remove_button = _action_button(
        selected_actions, "Unregister", remove_library, "remove",
        "Remove the selected folder from the registered list; files remain on disk",
        contract_id="manage-libraries.action.unregister",
    )
    remove_button.pack(side="left", padx=(8, 0))
    default_button = _action_button(
        selected_actions, "Set default", make_default, "default",
        "Use the selected library for newly created blocks",
        contract_id="manage-libraries.action.default",
    )
    default_button.pack(side="left", padx=(8, 0))
    _action_button(
        selected_actions, "Close", dialog.destroy, "close",
        "Close Manage Libraries",
        contract_id="manage-libraries.action.close",
    ).pack(side="right")

    def update_selection_actions(_event=None) -> None:
        path = selected_path()
        fixed = path is None or path == environment_root
        change_button.configure(state="disabled" if fixed else "normal")
        other_roots_remain = any(
            candidate != path for candidate in configured_library_roots()
        )
        remove_button.configure(
            state=(
                "normal"
                if path is not None and path != environment_root and other_roots_remain
                else "disabled"
            )
        )
        already_default = path is not None and path == default_library_root()
        default_button.configure(
            state=(
                "disabled"
                if path is None or environment_root is not None or already_default
                else "normal"
            )
        )

    tree.bind("<<TreeviewSelect>>", update_selection_actions)
    render()
    update_selection_actions()
    library_count = len(configured_library_roots())
    _set_window_geometry(
        dialog, 1040, max(340, min(500, 230 + 30 * _visible_table_rows(library_count))), 820, 300
    )
    dialog.grab_set()
    dialog.wait_window()
    return changed[0]


def _bind_mousewheel(widget, scroll_command, *, include_children: bool = False) -> None:
    """Bind wheel and high-resolution trackpad scrolling to a scrollable pane."""
    remainder = [0.0]

    def on_wheel(event):
        number = getattr(event, "num", None)
        if number == 4:
            amount = -1
        elif number == 5:
            amount = 1
        else:
            try:
                delta = float(getattr(event, "delta", 0) or 0)
            except (TypeError, ValueError):
                delta = 0.0
            if abs(delta) >= 120:
                delta /= 120.0
            remainder[0] -= delta
            amount = int(remainder[0])
            remainder[0] -= amount

        if amount:
            scroll_command(amount)
        return "break"

    def bind_tree(target) -> None:
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            target.bind(sequence, on_wheel, add="+")
        if include_children:
            for child in target.winfo_children():
                bind_tree(child)

    bind_tree(widget)


def _show_library_browser(
    window,
    schematic,
    kicad,
    project_dir: Path,
    library_root: Path | list[Path],
    editor_window_id: str | None,
    initial_record=None,
) -> None:
    """Show every registered block library in one KiCad-themed browser."""
    window._kicad_ui_screen_id = "functional-block-library"
    window.title("Functional Block Library")
    current_roots = [_library_roots_for(library_root)]
    records: list = []
    records_by_id: dict[str, object] = {}

    style = ttk.Style(window)
    palette = getattr(window, "_kicad_blocks_palette", {})
    theme_background = palette.get("background") or style.lookup("TFrame", "background") or window.cget("background")
    theme_foreground = palette.get("foreground") or style.lookup("TLabel", "foreground") or ""
    outer = ttk.Frame(window, padding=8)
    outer.pack(fill="both", expand=True)
    header = ttk.Frame(outer)
    header.pack(fill="x", pady=(0, 6))
    ttk.Label(header, text="Functional Block Library", style="Title.TLabel").pack(side="left")
    library_path = tk.StringVar()
    library_summary = ttk.Label(header, textvariable=library_path, style="Muted.TLabel")
    library_summary._kicad_ui_contract_id = "library-browser.summary"
    library_summary.pack(side="right", padx=(12, 0))

    panes = ttk.Panedwindow(outer, orient="horizontal")
    panes._kicad_ui_contract_id = "library-browser.panes"
    panes.pack(fill="both", expand=True)
    left = ttk.Frame(panes, padding=(0, 0, 6, 0))
    left._kicad_ui_contract_id = "library-browser.results-pane"
    right = ttk.Frame(panes, padding=(6, 0, 0, 0))
    right._kicad_ui_contract_id = "library-browser.preview-pane"
    panes.add(left, weight=3)
    panes.add(right, weight=4)

    left.columnconfigure(0, weight=1)
    left.rowconfigure(2, weight=0)
    ttk.Label(left, text="Search blocks").grid(row=0, column=0, sticky="w")
    search = tk.StringVar()
    search_entry = ttk.Entry(left, textvariable=search)
    search_entry._kicad_ui_contract_id = "library-browser.search"
    search_entry.grid(row=1, column=0, sticky="ew", pady=(3, 6))
    _add_tooltip(
        search_entry,
        "Filter blocks · ↑/↓ browse · Enter place",
        placement="above-right",
    )
    tree_frame = ttk.Frame(left)
    tree_frame.grid(row=2, column=0, sticky="nsew")
    tree_frame.columnconfigure(0, weight=1)
    tree_frame.rowconfigure(0, weight=1)
    tree = ttk.Treeview(
        tree_frame,
        columns=("block", "library", "pins", "variants", "layouts"),
        show="headings",
        selectmode="browse",
    )
    tree._kicad_ui_contract_id = "library-browser.results"
    tree.heading("block", text="Block")
    tree.heading("library", text="Library")
    tree.heading("pins", text="I/O")
    tree.heading("variants", text="Variants")
    tree.heading("layouts", text="PCB")
    tree.column("block", width=165, minwidth=140, stretch=True)
    tree.column("library", width=110, minwidth=90, stretch=False)
    tree.column("pins", width=44, minwidth=40, stretch=False, anchor="center")
    tree.column("variants", width=78, minwidth=72, stretch=False, anchor="center")
    tree.column("layouts", width=52, minwidth=48, stretch=False, anchor="center")
    tree_y_scroll = _auto_hide_scrollbar(tree_frame, orient="vertical", command=tree.yview, style="Vertical.TScrollbar")
    tree_x_scroll = _auto_hide_scrollbar(tree_frame, orient="horizontal", command=tree.xview, style="Horizontal.TScrollbar")
    tree.configure(
        yscrollcommand=tree_y_scroll.set,
        xscrollcommand=tree_x_scroll.set,
    )
    tree.grid(row=0, column=0, sticky="nsew")
    tree_y_scroll.grid(row=0, column=1, sticky="ns")
    tree_x_scroll.grid(row=1, column=0, sticky="ew")
    _bind_mousewheel(tree, lambda amount: tree.yview_scroll(amount, "units"))

    right.columnconfigure(0, weight=1)
    right.rowconfigure(2, weight=1)
    right.rowconfigure(3, weight=0)
    name_label = ttk.Label(right, text="Select a block", style="Title.TLabel")
    name_label._kicad_ui_contract_id = "library-browser.selected-name"
    name_label.grid(row=0, column=0, sticky="ew")
    description_label = ttk.Label(
        right, text="", wraplength=560, justify="left", style="Muted.TLabel"
    )
    description_label.grid(row=1, column=0, sticky="ew", pady=(3, 6))

    preview_box = ttk.Frame(
        right, style="Card.TFrame", padding=(12, 10)
    )
    preview_box.grid(row=2, column=0, sticky="nsew")
    ttk.Label(
        preview_box, text="PREVIEW", style="SectionTitleSurface.TLabel"
    ).pack(anchor="w", pady=(0, 6))
    from .ui_components import FlatTabControl

    preview_notebook = FlatTabControl(
        preview_box, contract_id="library-browser.preview.views"
    )
    preview_notebook.pack(fill="both", expand=True)

    facade_page = ttk.Frame(preview_notebook)
    facade_page._kicad_ui_contract_id = "library-browser.preview.facade"
    preview_notebook.add(facade_page, text="Facade")
    facade_frame = ttk.Frame(facade_page)
    facade_frame.pack(fill="both", expand=True)
    facade_frame.columnconfigure(0, weight=1)
    facade_frame.rowconfigure(0, weight=1)
    preview = tk.Canvas(
        facade_frame,
        height=180,
        background=theme_background,
        highlightthickness=0,
        borderwidth=0,
    )
    preview_y_scroll = _auto_hide_scrollbar(
        facade_frame, orient="vertical", command=preview.yview, style="Vertical.TScrollbar"
    )
    preview_x_scroll = _auto_hide_scrollbar(
        facade_frame, orient="horizontal", command=preview.xview, style="Horizontal.TScrollbar"
    )
    preview.configure(
        yscrollcommand=preview_y_scroll.set,
        xscrollcommand=preview_x_scroll.set,
    )
    preview.grid(row=0, column=0, sticky="nsew")
    preview_y_scroll.grid(row=0, column=1, sticky="ns")
    preview_x_scroll.grid(row=1, column=0, sticky="ew")
    _bind_mousewheel(preview, lambda amount: preview.yview_scroll(amount, "units"))

    schematic_page = ttk.Frame(preview_notebook)
    schematic_page._kicad_ui_contract_id = "library-browser.preview.schematic"
    preview_notebook.add(schematic_page, text="Schematic")
    schematic_page.columnconfigure(0, weight=1)
    schematic_page.rowconfigure(1, weight=1)
    schematic_controls = ttk.Frame(schematic_page)
    schematic_controls.grid(row=0, column=0, sticky="ew", pady=(0, 5))
    ttk.Label(schematic_controls, text="Circuit").pack(side="left")
    implementation_choice = tk.StringVar(value="Default")
    implementation_selector = ttk.Combobox(
        schematic_controls,
        textvariable=implementation_choice,
        values=("Default",),
        state="disabled",
        width=16,
    )
    implementation_selector._kicad_ui_contract_id = "library-browser.implementation"
    implementation_selector.pack(side="left", padx=(5, 0))
    _add_tooltip(implementation_selector, "Choose the implementation shown in the schematic preview")
    page_choice = tk.StringVar()
    page_selector_label = ttk.Label(schematic_controls, text="Sheet")
    page_selector = ttk.Combobox(
        schematic_controls,
        textvariable=page_choice,
        values=(),
        state="disabled",
        width=16,
    )
    page_selector._kicad_ui_contract_id = "library-browser.sheet"
    schematic_frame = ttk.Frame(schematic_page)
    schematic_frame.grid(row=1, column=0, sticky="nsew")
    schematic_frame.columnconfigure(0, weight=1)
    schematic_frame.rowconfigure(0, weight=1)
    schematic_preview = tk.Canvas(
        schematic_frame,
        height=230,
        # KiCad's SVG uses the traditional light-sheet palette. Keep the
        # drawing surface paper-white in both UI themes for readable contrast.
        background="#ffffff",
        highlightthickness=0,
        borderwidth=0,
    )
    schematic_y_scroll = _auto_hide_scrollbar(
        schematic_frame,
        orient="vertical",
        command=schematic_preview.yview,
        style="Vertical.TScrollbar",
    )
    schematic_x_scroll = _auto_hide_scrollbar(
        schematic_frame,
        orient="horizontal",
        command=schematic_preview.xview,
        style="Horizontal.TScrollbar",
    )
    schematic_preview.configure(
        yscrollcommand=schematic_y_scroll.set,
        xscrollcommand=schematic_x_scroll.set,
    )
    schematic_preview.grid(row=0, column=0, sticky="nsew")
    schematic_y_scroll.grid(row=0, column=1, sticky="ns")
    schematic_x_scroll.grid(row=1, column=0, sticky="ew")
    _bind_mousewheel(schematic_preview, lambda amount: schematic_preview.yview_scroll(amount, "units"))

    details_box = ttk.Frame(
        right, style="Card.TFrame", padding=(12, 10)
    )
    details_box.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
    ttk.Label(
        details_box, text="BLOCK OVERVIEW", style="SectionTitleSurface.TLabel"
    ).pack(anchor="w", pady=(0, 6))
    details_frame = ttk.Frame(details_box, style="Card.TFrame")
    details_frame.pack(fill="both", expand=True)
    details = tk.Text(
        details_frame,
        height=7,
        wrap="word",
        relief="flat",
        borderwidth=0,
        background=theme_background,
        foreground=theme_foreground,
        font=("TkDefaultFont", 8),
    )
    details_scroll = _auto_hide_scrollbar(
        details_frame, orient="vertical", command=details.yview, style="Vertical.TScrollbar"
    )
    details.configure(yscrollcommand=details_scroll.set)
    details.pack(side="left", fill="both", expand=True)
    details_scroll.pack(side="right", fill="y")
    details.configure(state="disabled")
    _bind_mousewheel(details, lambda amount: details.yview_scroll(amount, "units"))
    selected_record = [initial_record]
    selected_project_catalog = [None]
    schematic_pages = [[]]
    implementation_choices = [{}]
    facade_button = [None]
    open_layout_button = [None]
    place_button = [None]
    implementation_button = [None]
    variants_button = [None]
    manage_layout_button = [None]
    publish_button = [None]
    notice_value = tk.StringVar(
        master=window,
        value="Select a block, then place it with one click.",
    )

    def update_toolbar_state(record) -> None:
        available = record is not None
        for button in (
            place_button[0],
            implementation_button[0],
            variants_button[0],
            manage_layout_button[0],
            publish_button[0],
        ):
            if button is not None:
                button.configure(state="normal" if available else "disabled")
        if open_layout_button[0] is not None:
            open_layout_button[0].configure(
                state="normal" if available and _layout_choices(record) else "disabled"
            )
        if facade_button[0] is not None:
            facade_button[0].configure(
                state="normal"
                if available and selected_project_catalog[0] is not None
                else "disabled"
            )

    def draw_facade_for_selection():
        record = selected_record[0]
        if record is None:
            preview.delete("all")
            return
        try:
            _draw_facade_preview(
                preview,
                record,
                library_file=selected_project_catalog[0],
            )
        except Exception as exc:
            LOG.exception("Could not render facade preview for %s", record.name)
            preview.delete("all")
            style = ttk.Style(preview)
            preview.create_text(
                max(int(preview.winfo_width()), 480) / 2,
                max(int(preview.winfo_height()), 220) / 2,
                text=f"Facade preview unavailable\n{exc}",
                fill=style.lookup("TLabel", "foreground") or preview.cget("foreground"),
                justify="center",
                width=max(int(preview.winfo_width()), 480) - 32,
            )

    def render_schematic_for_selection():
        record = selected_record[0]
        if record is None:
            schematic_preview.delete("all")
            schematic_preview.create_text(
                max(int(schematic_preview.winfo_width()), 480) / 2,
                max(int(schematic_preview.winfo_height()), 240) / 2,
                text="Select a block to preview its implementation.",
                fill=theme_foreground or schematic_preview.cget("foreground"),
                justify="center",
                width=max(int(schematic_preview.winfo_width()), 480) - 32,
            )
            schematic_pages[0] = []
            return

        selector = implementation_choices[0].get(implementation_choice.get(), "")
        try:
            width = max(720, min(1200, int(schematic_preview.winfo_width())))
            pages = _native_schematic_preview_pages(
                record,
                selector,
                width=width,
            )
            schematic_pages[0] = pages
            page_labels = [item[0] for item in pages]
            page_selector.configure(
                values=page_labels,
                state="readonly" if len(page_labels) > 1 else "disabled",
            )
            if len(page_labels) > 1:
                if page_selector_label.winfo_manager() != "pack":
                    page_selector_label.pack(side="left", padx=(10, 4))
                if page_selector.winfo_manager() != "pack":
                    page_selector.pack(side="left")
            else:
                page_selector_label.pack_forget()
                page_selector.pack_forget()
            page_choice.set(page_labels[0] if page_labels else "")
            if pages:
                _draw_schematic_preview(
                    schematic_preview,
                    pages,
                    page_choice.get(),
                )
        except Exception as exc:
            LOG.exception(
                "Could not render implementation preview for %s",
                record.name,
            )
            schematic_pages[0] = []
            page_selector.configure(values=(), state="disabled")
            page_selector_label.pack_forget()
            page_selector.pack_forget()
            schematic_preview.delete("all")
            style = ttk.Style(schematic_preview)
            schematic_preview.create_text(
                max(int(schematic_preview.winfo_width()), 480) / 2,
                max(int(schematic_preview.winfo_height()), 240) / 2,
                text=f"Schematic preview unavailable\n{exc}",
                fill=style.lookup("TLabel", "foreground") or schematic_preview.cget("foreground"),
                justify="center",
                width=max(int(schematic_preview.winfo_width()), 480) - 32,
            )
            schematic_preview.configure(
                scrollregion=(
                    0,
                    0,
                    max(int(schematic_preview.winfo_width()), 480),
                    max(int(schematic_preview.winfo_height()), 240),
                )
            )

    def set_details(record):
        selected_record[0] = record
        selected_project_catalog[0] = None
        schematic_pages[0] = []
        if record is None:
            name_label.configure(
                text="No matching blocks" if search.get().strip() else "No blocks in registered libraries"
            )
            description_label.configure(text="")
            details.configure(state="normal")
            details.delete("1.0", "end")
            details.configure(state="disabled")
            preview.delete("all")
            schematic_preview.delete("all")
            implementation_selector.configure(values=(), state="disabled")
            implementation_choice.set("")
            implementation_choices[0] = {}
            page_selector.configure(values=(), state="disabled")
            page_choice.set("")
            page_selector_label.pack_forget()
            page_selector.pack_forget()
            return

        name_label.configure(text=record.name)
        description = " ".join(
            str(record.manifest.get("description", "") or "").split()
        )
        if len(description) > 150:
            description = description[:147].rstrip() + "…"
        description_label.configure(text=description)
        details.configure(state="normal")
        details.delete("1.0", "end")
        details.tag_configure(
            "section",
            foreground=palette.get("accent", "#4c789f"),
            font=("TkDefaultFont", 9, "bold"),
            spacing1=8,
            spacing3=2,
        )
        overview = _block_overview_text(record)
        details.insert("1.0", overview)
        for line_number, line in enumerate(overview.splitlines(), start=1):
            if line.startswith((
                "Connections",
                "Parameters",
                "Circuit implementations",
                "PCB layouts",
                "Profiles",
            )):
                details.tag_add("section", f"{line_number}.0", f"{line_number}.end")
        details.configure(state="disabled")

        default_variant = str(record.manifest.get("default_variant") or "").strip()
        default_label = "Default" + (f" · {default_variant}" if default_variant else "")
        choices = {default_label: ""}
        for item in record.manifest.get("variants", []):
            label = str(item.get("value") or "").strip()
            if label:
                choices[label] = label
        implementation_choices[0] = choices
        implementation_selector.configure(
            values=tuple(choices),
            state="readonly",
        )
        implementation_choice.set(default_label)
        page_selector.configure(values=(), state="disabled")
        page_choice.set("")
        page_selector_label.pack_forget()
        page_selector.pack_forget()

        try:
            selected_project_catalog[0] = _ensure_project_facade_catalog(
                project_dir, record, kicad
            )
        except (OSError, RuntimeError, ValueError, LookupError) as exc:
            LOG.exception(
                "Could not resolve the project facade catalog for %s",
                record.name,
            )
            selected_project_catalog[0] = None
            preview.delete("all")
            style = ttk.Style(preview)
            preview.create_text(
                max(int(preview.winfo_width()), 480) / 2,
                max(int(preview.winfo_height()), 220) / 2,
                text=f"Project facade unavailable\n{exc}",
                fill=style.lookup("TLabel", "foreground") or preview.cget("foreground"),
                justify="center",
                width=max(int(preview.winfo_width()), 480) - 32,
            )

        if preview_notebook.index(preview_notebook.select()) == 0:
            draw_facade_for_selection()
        else:
            render_schematic_for_selection()

    def preview_tab_changed(_event=None):
        if preview_notebook.index(preview_notebook.select()) == 0:
            draw_facade_for_selection()
        else:
            render_schematic_for_selection()

    def implementation_changed(_event=None):
        render_schematic_for_selection()

    def sheet_changed(_event=None):
        _draw_schematic_preview(
            schematic_preview,
            schematic_pages[0],
            page_choice.get(),
        )

    implementation_selector.bind("<<ComboboxSelected>>", implementation_changed)
    page_selector.bind("<<ComboboxSelected>>", sheet_changed)
    preview_notebook.bind("<<NotebookTabChanged>>", preview_tab_changed)

    def render_records(*_args):
        visible = _filter_library_records(records, search.get())
        tree.configure(height=_visible_table_rows(len(visible), maximum=12))
        left.rowconfigure(2, weight=1 if len(visible) > 12 else 0)
        preferred = _preferred_library_selection(visible, selected_record[0])
        tree.delete(*tree.get_children())
        records_by_id.clear()
        for index, record in enumerate(visible):
            block_id = str(record.manifest["block_id"])
            row_id = f"{block_id}:{index}"
            records_by_id[row_id] = record
            tree.insert(
                "",
                "end",
                iid=row_id,
                values=(
                    record.name,
                    record.path.parent.name,
                    len(record.manifest.get("pins", [])),
                    len(record.manifest.get("variants", [])),
                    len(_layout_choices(record)),
                ),
                tags=("even" if index % 2 == 0 else "odd",),
            )
        library_path.set(
            f"{len(current_roots[0])} libraries  ·  {len(visible)} of {len(records)} blocks"
        )
        if preferred is not None:
            preferred_id = next(
                (key for key, value in records_by_id.items() if value is preferred),
                None,
            )
            if preferred_id is not None:
                tree.selection_set(preferred_id)
                tree.focus(preferred_id)
        set_details(preferred)
        update_toolbar_state(preferred)

    def refresh_records():
        try:
            current_roots[0] = _library_roots_for(configured_library_roots())
            for root_path in current_roots[0]:
                root_path.mkdir(parents=True, exist_ok=True)
            refreshed = _list_library_records(current_roots[0])
        except Exception as exc:
            LOG.exception("Could not refresh registered block libraries")
            notice_value.set(f"Could not refresh registered libraries: {exc}")
            return False
        records[:] = refreshed
        render_records()
        return True

    def manage_libraries():
        _show_library_roots_dialog(window)
        refresh_records()

    def selection_changed(_event=None):
        selection = tree.selection()
        record = records_by_id.get(selection[0]) if selection else None
        set_details(record)
        update_toolbar_state(record)

    def place_selected(_event=None):
        record = selected_record[0]
        if record is None:
            return
        try:
            placement = place_library_record(
                record, kicad, project_dir, current_roots[0], editor_window_id
            )
            if placement is None:
                notice_value.set(editor_actions._LAST_LIBRARY_RELOAD_WARNING or "Eeschema could not reload the library.")
                return
            _placed, cursor_attached = placement
        except Exception as exc:
            LOG.exception("Schematic IPC block placement failed")
            notice_value.set(f"Placement could not complete: {exc}")
        else:
            if cursor_attached:
                notice_value.set(
                    f"{record.name} is attached to the Eeschema cursor. Click to place; Esc cancels."
                )
            else:
                notice_value.set(
                    f"Placed {record.name} at the active sheet center and selected it in Eeschema."
                )

    def open_implementation(_event=None):
        record = selected_record[0]
        if record is None:
            return
        try:
            _register_implementation_catalog(record, current_roots[0])
        except (OSError, RuntimeError, ValueError) as exc:
            messagebox.showerror("Open implementation", str(exc), parent=window)
            return
        choices = [
            {
                "label": "Default — " + resolve_variant_implementation(record.manifest, ""),
                "file": resolve_variant_implementation(record.manifest, ""),
            },
            *[
                {"label": str(item["value"]), "file": str(item["file"])}
                for item in record.manifest.get("variants", [])
            ],
        ]
        if len(choices) == 1:
            try:
                _launch_block_asset(
                    kicad,
                    record.path / choices[0]["file"],
                    "implementation schematic",
                    editor_window_id=editor_window_id,
                )
            except (OSError, RuntimeError, ValueError) as exc:
                messagebox.showerror("Open implementation", str(exc), parent=window)
            return
        chooser = tk.Toplevel(window)
        chooser._kicad_ui_screen_id = "open-implementation-chooser"
        chooser._kicad_ui_contract_id = "open-implementation-chooser.window"
        chooser.title(f"Open implementation — {record.name}")
        chooser.transient(window)
        chooser.grab_set()
        frame = ttk.Frame(chooser, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Select circuit implementation:").pack(anchor="w")
        choice = tk.StringVar(value=choices[0]["label"])
        combo = ttk.Combobox(
            frame,
            textvariable=choice,
            values=[item["label"] for item in choices],
            state="readonly",
            width=42,
        )
        combo._kicad_ui_contract_id = "open-implementation-chooser.choice"
        combo.pack(fill="x", pady=8)

        def launch_variant():
            selected = next(
                (item for item in choices if item["label"] == choice.get()),
                None,
            )
            if selected is None:
                return
            chooser.destroy()
            try:
                _launch_block_asset(
                    kicad,
                    record.path / selected["file"],
                    "implementation schematic",
                    editor_window_id=editor_window_id,
                )
            except (OSError, RuntimeError, ValueError) as exc:
                messagebox.showerror("Open implementation", str(exc), parent=window)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        _action_button(
            buttons, "Open", launch_variant, "open",
            "Open the selected implementation",
            contract_id="open-implementation-chooser.action.open",
        ).pack(side="right")
        _action_button(
            buttons, "Cancel", chooser.destroy, "cancel",
            "Close without opening an implementation",
            contract_id="open-implementation-chooser.action.cancel",
        ).pack(side="right", padx=(0, 6))
        _set_window_geometry(chooser, 500, 190, 440, 160)
        combo.focus_set()

    def edit_facade(_event=None):
        record = selected_record[0]
        if record is None:
            return
        try:
            project_catalog = selected_project_catalog[0]
            if project_catalog is None:
                raise RuntimeError(
                    "The project facade preview is unavailable. Refresh the library and retry Edit Facade."
                )
            _edit_facade_symbol(
                record,
                kicad,
                project_catalog=project_catalog,
                parent=window,
            )
        except (OSError, RuntimeError, ValueError, LookupError, subprocess.SubprocessError) as exc:
            LOG.exception("Could not open generated library facade")
            messagebox.showerror("Edit facade", str(exc), parent=window)

    def publish_selected(_event=None):
        record = selected_record[0]
        if record is None:
            return
        notice_value.set(f"Publishing {record.name} and refreshing compatible placed instances…")
        window.update_idletasks()
        try:
            outcome = _publish_record(current_roots[0], record, kicad, project_dir, schematic)
            refreshed = outcome["instances"]
            details = (
                f"Published {record.name} · revision {outcome['refresh']['version']}. "
                f"Updated {len(refreshed['updated'])} placed instance(s)."
            )
            if refreshed["topology_skipped"]:
                details += (
                    " Pin topology changed for "
                    + ", ".join(refreshed["topology_skipped"])
                    + "; those instances were left intact and need explicit pin migration."
                )
            if outcome["sync_error"]:
                details += " Placed-instance refresh failed: " + outcome["sync_error"]
            notice_value.set(details)
            refresh_records()
        except Exception as exc:
            LOG.exception("Could not publish selected library block")
            notice_value.set(f"Publish failed: {exc}")

    def manage_layouts(_event=None):
        record = selected_record[0]
        if record is None:
            return
        try:
            created_layout = _show_block_layout_editor(
                record, window, kicad, editor_window_id
            )
            refresh_records()
            if created_layout is not None:
                _launch_block_asset(
                    kicad, created_layout, "PCB layout",
                    editor_window_id=editor_window_id,
                )
        except Exception as exc:
            LOG.exception("Could not update PCB layouts")
            messagebox.showerror("Manage PCB layouts", str(exc), parent=window)

    def edit_variants(_event=None):
        record = selected_record[0]
        if record is None:
            return
        try:
            new_implementation = _show_block_variant_editor(
                record,
                window,
                kicad=kicad,
                editor_window_id=editor_window_id,
            )
            refresh_records()
            if new_implementation is not None:
                _launch_block_asset(
                    kicad,
                    new_implementation,
                    "implementation schematic",
                    editor_window_id=editor_window_id,
                )
        except Exception as exc:
            LOG.exception("Could not update implementation variants")
            messagebox.showerror("Manage implementations", str(exc), parent=window)

    def open_layout(_event=None):
        record = selected_record[0]
        if record is None:
            return
        layouts = _layout_choices(record)
        if not layouts:
            return
        chooser = tk.Toplevel(window)
        chooser._kicad_ui_screen_id = "open-pcb-layout-chooser"
        chooser._kicad_ui_contract_id = "open-pcb-layout-chooser.window"
        chooser.title(f"Open PCB layout — {record.name}")
        chooser.transient(window)
        chooser.grab_set()
        frame = ttk.Frame(chooser, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Select PCB layout:").pack(anchor="w")
        labels = [
            f"{item.get('name', item.get('id'))} [{item.get('id', 'legacy')}]"
            for item in layouts
        ]
        selected_variant = str(record.manifest.get("default_variant") or "").casefold()
        selected_variant_record = next(
            (
                item for item in record.manifest.get("variants", [])
                if str(item.get("value", "")).casefold() == selected_variant
            ),
            None,
        )
        preferred_layout_id = str(
            (selected_variant_record or {}).get("layout_id")
            or record.manifest.get("default_layout")
            or ""
        ).casefold()
        default_label = next(
            (
                labels[index]
                for index, item in enumerate(layouts)
                if str(item.get("id") or "").casefold() == preferred_layout_id
            ),
            labels[0],
        )
        choice = tk.StringVar(value=default_label)
        combo = ttk.Combobox(
            frame, textvariable=choice, values=labels, state="readonly", width=36
        )
        combo._kicad_ui_contract_id = "open-pcb-layout-chooser.choice"
        combo.pack(fill="x", pady=8)

        def launch_layout():
            index = labels.index(choice.get()) if choice.get() in labels else -1
            if index < 0:
                return
            target = record.path / str(layouts[index]["file"])
            chooser.destroy()
            try:
                _launch_block_asset(
                    kicad, target, "PCB layout",
                    editor_window_id=editor_window_id,
                )
            except (OSError, RuntimeError, ValueError) as exc:
                messagebox.showerror("Open PCB layout", str(exc), parent=window)

        def manage_layouts():
            chooser.destroy()
            created_layout = _show_block_layout_editor(
                record, window, kicad, editor_window_id
            )
            refresh_records()
            if created_layout is not None:
                _launch_block_asset(
                    kicad, created_layout, "PCB layout",
                    editor_window_id=editor_window_id,
                )

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        _action_button(
            buttons, "Manage layouts…", manage_layouts, "layouts",
            "Manage stored PCB layouts",
            contract_id="open-pcb-layout-chooser.action.manage",
        ).pack(side="left")
        _action_button(
            buttons, "Open", launch_layout, "open", "Open the selected PCB layout",
            contract_id="open-pcb-layout-chooser.action.open",
        ).pack(side="right")
        _action_button(
            buttons, "Cancel", chooser.destroy, "cancel",
            "Close without opening a PCB layout",
            contract_id="open-pcb-layout-chooser.action.cancel",
        ).pack(side="right", padx=(0, 6))
        _set_window_geometry(chooser, 500, 200, 440, 170)
        combo.focus_set()

    search.trace_add("write", render_records)

    def focus_results(_event=None):
        children = tree.get_children()
        if children:
            selection = tree.selection()
            target = selection[0] if selection else children[0]
            tree.selection_set(target)
            tree.focus(target)
            tree.focus_set()
        return "break"

    def focus_search(_event=None):
        search_entry.focus_set()
        search_entry.icursor("end")
        return "break"

    def place_double_clicked(event):
        row_id = tree.identify_row(event.y)
        record = _library_record_for_tree_row(records_by_id, row_id)
        if record is None:
            return "break"
        tree.selection_set(row_id)
        tree.focus(row_id)
        set_details(record)
        place_selected()
        return "break"

    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Double-1>", place_double_clicked)
    tree.bind("<Return>", place_selected)
    tree.bind("<Escape>", focus_search)
    search_entry.bind("<Down>", focus_results)
    preview.bind(
        "<Configure>",
        lambda _event: (
            draw_facade_for_selection()
            if selected_record[0] is not None
            and preview_notebook.index(preview_notebook.select()) == 0
            else None
        ),
    )

    notice_label = ttk.Label(
        outer,
        textvariable=notice_value,
        style="Muted.TLabel",
        wraplength=1100,
        justify="left",
    )
    notice_label._kicad_ui_contract_id = "library-browser.status"
    notice_label.pack(fill="x", pady=(5, 0))

    action_toolbar = ttk.Frame(outer, padding=(0, 5, 0, 0))
    action_toolbar.pack(fill="x")
    place_button[0] = _action_button(
        action_toolbar, "Place block", place_selected, "place",
        "Insert the selected facade at the active sheet center, focus it, and select it.",
        state="disabled",
        contract_id="library-browser.action.place",
        style="Primary.TButton",
    )
    place_button[0].pack(side="left", padx=(0, 8))
    ttk.Separator(action_toolbar, orient="vertical").pack(
        side="left", fill="y", padx=(0, 9), pady=3
    )

    block_group = ttk.Frame(action_toolbar)
    block_group.pack(side="left", padx=(0, 8))
    ttk.Label(
        block_group, text="BLOCK", style="Muted.TLabel", font=("TkDefaultFont", 8)
    ).pack(anchor="w", pady=(0, 2))
    block_actions = ttk.Frame(block_group)
    block_actions.pack(fill="x")
    implementation_button[0] = _action_button(
        block_actions, "Implementation", open_implementation, "implementation",
        "Open the base or a named circuit implementation",
        state="disabled",
        contract_id="library-browser.action.implementation",
    )
    implementation_button[0].pack(side="left", padx=(0, 4))
    facade_button[0] = _action_button(
        block_actions, "Edit facade", edit_facade, "facade",
        "Open the generated library facade in KiCad Symbol Editor",
        contract_id="library-browser.action.facade",
    )
    facade_button[0].pack(side="left", padx=(0, 4))
    publish_button[0] = _action_button(
        block_actions, "Publish", publish_selected, "publish",
        "Publish the selected block's saved implementation and facade changes",
        state="disabled",
        contract_id="library-browser.action.publish",
    )
    publish_button[0].pack(side="left", padx=(0, 4))
    variants_button[0] = _action_button(
        block_actions, "Variants", edit_variants, "variants",
        "Add, edit, remove, or set the default circuit implementation",
        state="disabled",
        contract_id="library-browser.action.variants",
    )
    variants_button[0].pack(side="left")

    ttk.Separator(action_toolbar, orient="vertical").pack(
        side="left", fill="y", padx=(0, 9), pady=3
    )
    pcb_group = ttk.Frame(action_toolbar)
    pcb_group.pack(side="left", padx=(0, 8))
    ttk.Label(
        pcb_group, text="PCB", style="Muted.TLabel", font=("TkDefaultFont", 8)
    ).pack(anchor="w", pady=(0, 2))
    pcb_actions = ttk.Frame(pcb_group)
    pcb_actions.pack(fill="x")
    open_layout_button[0] = _action_button(
        pcb_actions, "Open PCB", open_layout, "pcb",
        "Open one of the block's stored PCB layouts",
        state="disabled",
        contract_id="library-browser.action.open-pcb",
    )
    open_layout_button[0].pack(side="left", padx=(0, 4))
    manage_layout_button[0] = _action_button(
        pcb_actions, "PCB layouts", manage_layouts, "layouts",
        "Add and associate PCB layouts with implementations",
        state="disabled",
        contract_id="library-browser.action.manage-pcb-layouts",
    )
    manage_layout_button[0].pack(side="left")

    ttk.Separator(action_toolbar, orient="vertical").pack(
        side="left", fill="y", padx=(0, 9), pady=3
    )
    library_group = ttk.Frame(action_toolbar)
    library_group.pack(side="left")
    ttk.Label(
        library_group, text="LIBRARY", style="Muted.TLabel", font=("TkDefaultFont", 8)
    ).pack(anchor="w", pady=(0, 2))
    library_actions = ttk.Frame(library_group)
    library_actions.pack(fill="x")
    refresh_button = _action_button(
        library_actions, "Refresh", refresh_records, "refresh",
        "Reload registered libraries and block details",
        contract_id="library-browser.action.refresh",
    )
    refresh_button.pack(side="left", padx=(0, 4))
    libraries_button = _action_button(
        library_actions, "Libraries", manage_libraries, "libraries",
        "Register, create, change, or unregister block libraries",
        contract_id="library-browser.action.libraries",
    )
    libraries_button.pack(side="left")
    refresh_records()
    selection_changed()
    _set_window_geometry(window, 1440, 820, 1080, 620)
    window.bind("<FocusIn>", lambda _event: selection_changed(), add="+")
    search_entry.focus_set()


def _export_recursive_bom(root: Path | list[Path], parent, schematic=None, project_dir: Path | None = None) -> None:
    parameter_values = None
    selection = _safe_schematic_selection(schematic)
    selected = [
        item for item in selection
        if hasattr(item, "definition") and hasattr(item.definition, "id")
    ]
    if len(selected) == 1:
        record = _block_record_for_instance(root, project_dir, selected[0])
        parameter_values = _parameter_values_for_instance(selected[0], record)
    else:
        record = _pick_record(_list_library_records(root), parent, "Export Recursive Block BOM")
    if record is None:
        return
    dependency_result = synchronize_block_dependencies(
        record, _library_roots_for(root), find_kicad_cli()
    )
    record = dependency_result["block"]
    library_root = record.path.parent
    output = _pick_save_file(
        parent,
        title="Save recursive block BOM",
        initial_path=Path.cwd() / f"{record.manifest['slug']}_bom.csv",
        defaultextension=".csv",
        filetypes=[("CSV", "*.csv"), ("All files", "*.*")],
    )
    if not output:
        return
    result = export_block_bom(
        record, Path(output), find_kicad_cli(), library_root, parameter_values=parameter_values
    )
    LOG.info("%s: %s", "Block BOM Exported", f"Exported {result['row_count']} rows from {result['block_count']} block(s):\n"
        f"{result['output']}")


def _validate_shared_library(root: Path | list[Path], parent) -> None:
    """Validate every registered library, keeping each report in its own folder."""
    output = _pick_directory(
        parent, title="Select a folder for the library validation reports"
    )
    if not output:
        return
    results = []
    library_roots = _library_roots_for(root)
    cli = find_kicad_cli()
    for library_path in library_roots:
        for block in list_blocks(library_path):
            synchronize_block_dependencies(block, library_roots, cli)
        report_dir = Path(output) / library_path.name
        result = validate_block_library(
            library_path,
            report_dir,
            cli,
            run_erc=True,
        )
        results.append((library_path, result))

    blocks = [item for _path, result in results for item in result["blocks"]]
    passed = sum(result["passed_count"] for _path, result in results)
    warnings = sum(result["warning_count"] for _path, result in results)
    failed = sum(result["failed_count"] for _path, result in results)
    details = []
    for library_path, result in results:
        details.append(f"Library: {library_path}")
        for item in result["blocks"]:
            status = str(item["status"]).upper()
            detail = f"{status}: {item['name']}"
            problems = item.get("errors", []) + item.get("warnings", [])
            if problems:
                detail += "\\n  " + "\\n  ".join(problems)
            details.append(detail)
    message = (
        f"Validated {len(blocks)} block(s) across {len(results)} library/libraries.\\n"
        f"Passed: {passed}  |  Warnings: {warnings}  |  Failed: {failed}\\n\\n"
        + ("\\n\\n".join(details) if details else "The registered libraries contain no block assets.")
        + f"\\n\\nReports: {output}"
    )
    if failed:
        messagebox.showwarning("Block Library Validation — problems found", message, parent=parent)
    elif warnings:
        messagebox.showwarning("Block Library Validation — ERC warnings", message, parent=parent)
    else:
        LOG.info("%s: %s", "Block Library Validation Passed", message)


def _validate_recursive_erc(root: Path | list[Path], parent, schematic=None, project_dir: Path | None = None) -> None:
    parameter_values = None
    selection = _safe_schematic_selection(schematic)
    selected = [
        item for item in selection
        if hasattr(item, "definition") and hasattr(item.definition, "id")
    ]
    if len(selected) == 1:
        record = _block_record_for_instance(root, project_dir, selected[0])
        parameter_values = _parameter_values_for_instance(selected[0], record)
    else:
        record = _pick_record(_list_library_records(root), parent, "Validate Block Tree (ERC)")
    if record is None:
        return
    dependency_result = synchronize_block_dependencies(
        record, _library_roots_for(root), find_kicad_cli()
    )
    record = dependency_result["block"]
    library_root = record.path.parent
    output = _pick_directory(
        parent, title="Select a folder for recursive ERC reports"
    )
    if not output:
        return
    reports = validate_block_tree(
        record, Path(output), find_kicad_cli(), library_root, parameter_values=parameter_values
    )
    failed = [item for item in reports if item["violations"]]
    details = "\n".join(
        f"{item['block']}: {'violations found' if item['violations'] else 'no violations'}"
        for item in reports
    )
    LOG.info("%s: %s", "Recursive Block ERC", f"Checked {len(reports)} block implementation(s); "
        f"{len(failed)} reported violations.\n\n{details}\n\nReports: {output}")


def _publish_block(root, kicad, project_dir, parent, schematic=None) -> dict | None:
    """Compatibility picker route; the browser publishes its selected row directly."""
    library_paths = _library_roots_for(root)
    record = _pick_record(_list_library_records(library_paths), parent, "Publish Library Block")
    if record is None:
        return None
    return _publish_record(root, record, kicad, project_dir, schematic)


def _parse_pin_net_map(value: str, pins: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in value.split(","):
        token = entry.strip()
        if not token:
            continue
        if ":" not in token:
            raise ValueError(f"Invalid mapping {token!r}; use FACADE_PIN:BOARD_NET.")
        pin, net = (part.strip() for part in token.split(":", 1))
        if pin in mapping:
            raise ValueError(f"Facade pin {pin!r} is mapped more than once.")
        mapping[pin] = net
    if set(mapping) != set(pins):
        missing = sorted(set(pins) - set(mapping))
        extra = sorted(set(mapping) - set(pins))
        raise ValueError(
            "Map each facade pin exactly once. "
            f"Missing: {missing}; unknown: {extra}."
        )
    return mapping


def _apply_block_pcb_layout(
    schematic, kicad, project_dir: Path, library_root: Path, parent
) -> None:
    """Create a new project-board copy with the selected block's stored PCB layout."""
    instance = _selected_symbol(schematic)
    block = _block_record_for_instance(library_root, project_dir, instance)
    layout = _choose_block_layout(block, parent, f"PCB Layout — {instance.reference}", instance)
    if layout is None:
        return

    pins = [str(pin["name"]) for pin in block.manifest.get("pins", [])]
    board_path = _pick_kicad_file(
        parent,
        title="Select the existing project PCB board",
        suffix=".kicad_pcb",
    )
    if not board_path:
        return

    default_map = ", ".join(f"{pin}:{pin}" for pin in pins)
    map_text = simpledialog.askstring(
        "Map block facade pins to board nets",
        "Enter one mapping for every facade pin.\n"
        "Format: FACADE_PIN:BOARD_NET, comma-separated.",
        initialvalue=default_map,
        parent=parent,
    )
    if map_text is None:
        return
    pin_map = _parse_pin_net_map(map_text, pins)

    # The merged layout is staged at a predictable point. The PCB Editor's
    # Place Imported Block Layout action moves the complete imported object set
    # to the user's cursor/grid position using KiCad's native interactive tool.
    position = (100.0, 100.0)

    anchor_text = simpledialog.askstring(
        "Stored PCB layout origin",
        "Enter the X,Y coordinate in the stored block layout that should be placed at the selected position.",
        initialvalue="0,0",
        parent=parent,
    )
    if anchor_text is None:
        return
    anchor_values = [part.strip() for part in anchor_text.split(",")]
    if len(anchor_values) != 2:
        raise ValueError("Layout anchor must be two comma-separated millimetre coordinates.")
    try:
        anchor = (float(anchor_values[0]), float(anchor_values[1]))
    except ValueError as exc:
        raise ValueError("Layout anchor coordinates must be numeric millimetres.") from exc

    rotation_text = simpledialog.askstring(
        "PCB block rotation",
        "Enter the block rotation in degrees (positive is counter-clockwise).",
        initialvalue="0",
        parent=parent,
    )
    if rotation_text is None:
        return
    try:
        rotation = float(rotation_text)
    except ValueError as exc:
        raise ValueError("Block rotation must be a numeric degree value.") from exc

    source_board = Path(board_path)
    default_output = (
        source_board.with_name(f"{source_board.stem}_{instance.reference}_blocks.kicad_pcb")
    )
    output_path = _pick_save_file(
        parent,
        title="Save merged PCB board copy",
        initial_path=default_output,
        defaultextension=".kicad_pcb",
        filetypes=[("KiCad PCB", "*.kicad_pcb")],
    )
    if not output_path:
        return

    output_board = Path(output_path).expanduser().resolve()
    placement_sidecar = placement_manifest_path(output_board)
    if placement_sidecar.exists():
        raise FileExistsError(
            f"PCB placement sidecar already exists and will not be overwritten: {placement_sidecar}"
        )
    result = merge_block_layout(
        source_board,
        block,
        output_board,
        instance_reference=str(instance.reference),
        position_mm=position,
        pin_to_board_net=pin_map,
        layout_anchor_mm=anchor,
        rotation_deg=rotation,
        layout_id=layout.get("id"),
    )
    placement_sidecar = write_pcb_placement_manifest(output_board, result)
    opened_in_editor = False
    if messagebox.askyesno(
        "Open merged PCB board",
        "The merged board copy has been created without modifying the original. "
        "Open the generated copy in PCB Editor now?",
        parent=parent,
    ):
        _open_generated_pcb_copy(kicad, Path(result["output"]))
        opened_in_editor = True

    warning = result["skipped_top_level_items"]
    message = (
        f"Created a new board copy:\n{result['output']}\n\n"
        f"Footprints added: {result['footprint_count']}\n"
        f"Board objects added: {result['object_count']}\n"
        f"New internal nets: {', '.join(result['new_nets']) or 'none'}\n"
        f"Rotation applied: {result['rotation_deg']:g} degrees counter-clockwise.\n"
        f"Project settings copy: {result['project_file'] or 'not available'}\n"
        f"Merged netclasses: {', '.join(result['merged_netclasses']) or 'none'}\n"
        f"Updated net assignments: {', '.join(result['assigned_project_nets']) or 'none'}\n"
        f"Resolved netclass patterns: {len(result['applied_project_patterns'])}\n"
        f"PCB net chains added: {', '.join(result['merged_board_chains']) or 'none'}\n\n"
        "The original project board and project settings were not modified. "
        f"\nInteractive placement manifest: {placement_sidecar}\n"
        + (
            "In PCB Editor, choose Place Imported Block Layout and position the imported group with the cursor."
            if opened_in_editor
            else "Open the generated copy in PCB Editor, then choose Place Imported Block Layout to position the imported group with the cursor."
        )
    )
    if warning:
        message += "\n\nSkipped board-level item types: " + ", ".join(warning)
    if result["ignored_project_patterns"]:
        message += (
            "\n\nSome block netclass patterns did not match a net in the stored PCB "
            "or used unsupported bus syntax: "
            + (", ".join(result["unmatched_project_patterns"]) or "unknown")
        )
    if result["ignored_project_chain_classes"]:
        message += (
            "\n\nSome project net-chain settings could not be mapped to an actual chain "
            "in the stored PCB: "
            + (", ".join(result["unmatched_project_chains"]) or "unknown")
        )
    LOG.info("%s: %s", "PCB Block Layout Applied", message)


def _apply_selected_block_pcb_layouts(
    schematic, kicad, project_dir: Path, library_root: Path, parent
) -> None:
    """Batch-apply the layouts for all selected block facade instances."""
    instances = _selected_symbols(schematic)
    if len(instances) < 2:
        raise ValueError("Select at least two block symbols for batch PCB layout application.")

    placements: list[BlockLayoutPlacement] = []
    for index, instance in enumerate(instances, start=1):
        block = _block_record_for_instance(library_root, project_dir, instance)
        layout = _choose_block_layout(block, parent, f"PCB Layout — {instance.reference}", instance)
        if layout is None:
            return
        pins = [str(pin["name"]) for pin in block.manifest.get("pins", [])]
        mapping_text = simpledialog.askstring(
            f"PCB nets — {instance.reference}",
            f"Map every facade pin of {block.name} to a net in the project board.\n"
            "Format: FACADE_PIN:BOARD_NET, comma-separated.",
            initialvalue=", ".join(f"{pin}:{pin}" for pin in pins),
            parent=parent,
        )
        if mapping_text is None:
            return
        pin_map = _parse_pin_net_map(mapping_text, pins)

        # Stagger batch imports for visibility before each is moved at cursor
        # from the PCB Editor action. This is only a staging coordinate.
        position = (100.0 + (index - 1) * 80.0, 100.0)

        anchor_text = simpledialog.askstring(
            f"PCB anchor — {instance.reference}",
            "Coordinate X,Y of the anchor in the stored block layout:",
            initialvalue="0,0",
            parent=parent,
        )
        if anchor_text is None:
            return
        anchor_parts = [part.strip() for part in anchor_text.split(",")]
        if len(anchor_parts) != 2:
            raise ValueError(f"Anchor for {instance.reference} must be X,Y.")
        try:
            anchor = (float(anchor_parts[0]), float(anchor_parts[1]))
        except ValueError as exc:
            raise ValueError(f"Anchor for {instance.reference} must be numeric.") from exc

        rotation_text = simpledialog.askstring(
            f"PCB rotation — {instance.reference}",
            "Counter-clockwise rotation in degrees:",
            initialvalue="0",
            parent=parent,
        )
        if rotation_text is None:
            return
        try:
            rotation = float(rotation_text)
        except ValueError as exc:
            raise ValueError(f"Rotation for {instance.reference} must be numeric.") from exc

        placements.append(
            BlockLayoutPlacement(
                block=block,
                instance_reference=str(instance.reference),
                position_mm=position,
                pin_to_board_net=pin_map,
                layout_anchor_mm=anchor,
                rotation_deg=rotation,
                layout_id=layout.get("id"),
            )
        )

    board_path = _pick_kicad_file(
        parent,
        title="Select the existing project PCB board",
        suffix=".kicad_pcb",
    )
    if not board_path:
        return
    source_board = Path(board_path)
    default_output = source_board.with_name(
        f"{source_board.stem}_{len(placements)}blocks.kicad_pcb"
    )
    output_path = _pick_save_file(
        parent,
        title="Save combined PCB block layout copy",
        initial_path=default_output,
        defaultextension=".kicad_pcb",
        filetypes=[("KiCad PCB", "*.kicad_pcb")],
    )
    if not output_path:
        return

    output_board = Path(output_path).expanduser().resolve()
    placement_sidecar = placement_manifest_path(output_board)
    if placement_sidecar.exists():
        raise FileExistsError(
            f"PCB placement sidecar already exists and will not be overwritten: {placement_sidecar}"
        )
    result = merge_block_layouts(source_board, placements, output_board)
    placement_sidecar = write_pcb_placement_manifest(output_board, result)
    if messagebox.askyesno(
        "Open combined PCB board",
        f"Applied {result['block_count']} block layouts to a separate board copy.\n"
        "Open that output copy in PCB Editor now?",
        parent=parent,
    ):
        _open_generated_pcb_copy(kicad, Path(result["output"]))

    LOG.info("%s: %s", "PCB Block Layouts Applied", f"Created board copy: {result['output']}\n"
        f"Block instances: {result['block_count']}\n"
        f"Footprints added: {result['footprint_count']}\n"
        f"Board objects added: {result['object_count']}\n"
        f"Internal nets added: {', '.join(result['new_nets']) or 'none'}\n"
        f"PCB net chains added: {', '.join(result['merged_board_chains']) or 'none'}\n"
        f"Interactive placement manifest: {placement_sidecar}\n"
        "Open the output in PCB Editor and choose Place Imported Block Layout once for each block instance. "
        "The original board and project settings were not modified.")


def _show_action_hub(
    root,
    kicad=None,
    schematic=None,
    project_dir: Path | None = None,
    library_paths: list[Path] | None = None,
):
    """Show the legacy grouped panel with live selection-aware action states."""
    _configure_tk_theme(root)
    root._kicad_ui_screen_id = "task-hub"
    root.title("KiCad Blocks — Legacy Tasks")

    if schematic is None and kicad is not None:
        schematic = kicad.get_schematic()
    if project_dir is None and schematic is not None:
        with contextlib.suppress(Exception):
            project_dir = project_directory(schematic)
    if library_paths is None:
        library_paths = configured_library_roots()
    library_paths = _library_roots_for(library_paths) if library_paths else []

    outer = ttk.Frame(root, padding=12)
    outer.pack(fill="both", expand=True)
    ttk.Label(
        outer,
        text="KiCad Blocks",
        font=("TkDefaultFont", 14, "bold"),
    ).pack(anchor="w", pady=(0, 2))
    ttk.Label(
        outer,
        text="Choose a task for the active sheet or selected block.",
        style="Muted.TLabel",
        wraplength=680,
    ).pack(anchor="w", pady=(0, 7))

    from .ui_components import FlatTabControl

    tabs = FlatTabControl(outer, contract_id="task-hub.views")
    tabs.pack(fill="both", expand=True)

    buttons: dict[str, object] = {}
    status_value = tk.StringVar(
        master=root,
        value="Selection-dependent actions update from the active Eeschema selection.",
    )
    status = ttk.Label(
        outer,
        textvariable=status_value,
        style="Muted.TLabel",
        wraplength=680,
    )
    status._kicad_ui_contract_id = "task-hub.status"
    status.pack(fill="x", pady=(6, 0))

    def refresh_action_states() -> dict[str, bool]:
        """Re-evaluate the current editor selection; never rely on stale UI state."""
        selection_error = None
        from kipy.errors import ApiError

        try:
            selection = _safe_schematic_selection(schematic)
        except (ApiError, OSError, RuntimeError, TypeError, ValueError) as exc:
            selection = []
            selection_error = str(exc)
        symbols = [
            item for item in selection
            if hasattr(item, "definition") and hasattr(item.definition, "id")
        ]
        all_selected_are_symbols = len(selection) == len(symbols)
        selected_record = None
        selected_local = None
        if (
            all_selected_are_symbols
            and len(symbols) == 1
            and project_dir is not None
            and library_paths
        ):
            try:
                selected_record = _block_record_for_instance(
                    library_paths, project_dir, symbols[0]
                )
                selected_local = local_copy_for_instance(
                    project_dir, str(symbols[0].id)
                )
            except (OSError, RuntimeError, ValueError, LookupError):
                selected_record = None
                selected_local = None

        has_schematic = schematic is not None
        create_valid = has_schematic and not selection
        if has_schematic and len(selection) == 1 and not symbols and project_dir is not None:
            try:
                create_valid = _selected_sheet_symbol_source(
                    schematic, project_dir, selection=selection
                ) is not None
            except (OSError, RuntimeError, ValueError, LookupError):
                create_valid = False

        one_block = selected_record is not None
        one_has_layout = bool(
            one_block and _layout_choices(selected_record)
        )
        multiple_records = []
        if (
            all_selected_are_symbols
            and len(symbols) >= 2
            and project_dir is not None
            and library_paths
        ):
            try:
                multiple_records = [
                    _block_record_for_instance(library_paths, project_dir, item)
                    for item in symbols
                ]
            except (OSError, RuntimeError, ValueError, LookupError):
                multiple_records = []
        multiple_have_layouts = len(multiple_records) == len(symbols) and all(
            _layout_choices(record) for record in multiple_records
        )

        enabled = {
            "manage-library": has_schematic,
            "create-block": create_valid,
            "open-implementation": has_schematic and one_block,
            "configure-instance": has_schematic and one_block,
            "edit-facade": has_schematic,
            "publish-block": has_schematic,
            "make-local-copy": has_schematic and one_block and selected_local is None,
            "synchronize-local-copy": has_schematic and one_block and selected_local is not None,
            "validate-libraries": has_schematic,
            "recursive-bom": has_schematic,
            "recursive-erc": has_schematic,
            "apply-pcb-layout": has_schematic and one_has_layout,
            "apply-multiple-pcb-layouts": has_schematic and multiple_have_layouts,
        }
        for action_id, button in buttons.items():
            button.configure(state="normal" if enabled.get(action_id, True) else "disabled")

        if not has_schematic:
            status_value.set("Open a schematic in Eeschema to enable KiCad Blocks actions.")
        elif selection_error:
            status_value.set(f"Could not read the active selection: {selection_error}")
        elif not selection:
            status_value.set(
                "No selection: create from the open sheet or choose a block in the Functional Block Library."
            )
        elif one_block:
            local_text = "local copy" if selected_local is not None else "shared library block"
            status_value.set(
                f"{getattr(symbols[0], 'reference', 'Selected instance')}: {local_text} selected."
            )
        elif len(symbols) >= 2 and multiple_have_layouts:
            status_value.set(f"{len(symbols)} block instances selected; batch PCB layout is available.")
        elif len(selection) == 1:
            status_value.set(
                "The selection is not a registered KiCad Blocks facade. Select one block instance or a sheet symbol."
            )
        else:
            status_value.set(
                "Selection does not meet the requirements of the disabled actions."
            )
        root._kicad_blocks_hub_enabled_actions = {
            action_id for action_id, active in enabled.items() if active
        }
        return enabled

    def dispatch(selected_action: str) -> None:
        # Selection can change in Eeschema while this compatibility panel is
        # open. Re-read it at click time, before closing the panel.
        enabled = refresh_action_states()
        if not enabled.get(selected_action, True):
            return
        root.destroy()
        run_action(selected_action)

    for tab_name, actions in action_groups():
        tab = ttk.Frame(tabs, padding=(8, 7))
        tabs.add(tab, text=tab_name)
        tab.columnconfigure(0, weight=1, uniform="task-actions")
        tab.columnconfigure(1, weight=1, uniform="task-actions")
        for index, (title, description, action_id, icon_name) in enumerate(actions):
            row, column = divmod(index, 2)
            column_span = 2 if len(actions) % 2 and index == len(actions) - 1 else 1
            cell = ttk.Frame(tab)
            cell.grid(
                row=row, column=column, columnspan=column_span,
                sticky="ew", padx=4, pady=3,
            )
            needs_selection = action_id in {
                "create-block",
                "open-implementation",
                "configure-instance",
                "make-local-copy",
                "synchronize-local-copy",
                "apply-pcb-layout",
                "apply-multiple-pcb-layouts",
            }
            button = _action_button(
                cell,
                title,
                command=lambda selected=action_id: dispatch(selected),
                icon=icon_name,
                tooltip=description,
                state="disabled" if needs_selection else "normal",
                contract_id=f"task-hub.action.{action_id}",
            )
            buttons[action_id] = button
            button.pack(fill="x", expand=True)

    footer = ttk.Frame(outer)
    footer.pack(fill="x", pady=(8, 0))
    _action_button(
        footer,
        "Refresh selection",
        refresh_action_states,
        "refresh",
        "Re-read the active Eeschema selection and update available actions",
        contract_id="task-hub.action.refresh-selection",
    ).pack(side="left")
    _action_button(
        footer,
        "Close",
        root.destroy,
        "close",
        "Close the compatibility panel",
        contract_id="task-hub.close",
    ).pack(side="right")

    refresh_action_states()
    root.bind("<FocusIn>", lambda _event: refresh_action_states(), add="+")
    refresh_id = [None]

    def poll_selection():
        if not root.winfo_exists():
            return
        refresh_action_states()
        refresh_id[0] = root.after(400, poll_selection)

    refresh_id[0] = root.after(400, poll_selection)

    def stop_polling(_event=None):
        if refresh_id[0] is not None:
            with contextlib.suppress(tk.TclError):
                root.after_cancel(refresh_id[0])
            refresh_id[0] = None

    root.bind("<Destroy>", lambda event: stop_polling() if event.widget is root else None, add="+")
    _set_window_geometry(root, 760, 550, 640, 470)
    return tabs


def run_action(action: str, *, editor_window_id: str | None = None, client=None, initial_record=None) -> None:
    """Run one operation from the task hub or KiCad's PCB Editor action."""
    # Older installations may still invoke this identifier; route it to the
    # one library-browser selection and placement workflow.
    if action == "place-block":
        action = "manage-library"

    valid_actions = {item[2] for _, group in action_groups() for item in group}
    valid_actions.add("open-hub")
    if action not in valid_actions:
        raise ValueError(f"Unknown KiCad Blocks action: {action!r}")

    # KiCad Blocks uses the portable schematic IPC surface; the plugin UI
    # does not inspect or control native Eeschema window IDs.
    editor_window_id = None
    _load_tkinter()
    root = tk.Tk()
    _configure_tk_theme(root)
    root.title("KiCad Blocks — Tasks" if action == "open-hub" else "KiCad Blocks")
    _attach_tk_window_to_editor(root, editor_window_id)
    try:
        from kipy import KiCad

        kicad = client if client is not None else KiCad()
        if action == "open-hub":
            schematic = kicad.get_schematic()
            project_dir = project_directory(schematic) if schematic is not None else None
            _show_action_hub(
                root,
                kicad,
                schematic=schematic,
                project_dir=project_dir,
                library_paths=configured_library_roots(),
            )
            root.mainloop()
            return

        schematic = kicad.get_schematic()
        if schematic is None:
            raise ValueError("No active schematic was found. Open and save a project first.")
        project_dir = project_directory(schematic)
        library_paths = configured_library_roots()
        library_root = default_library_root()
        library_root.mkdir(parents=True, exist_ok=True)

        if action == "manage-library":
            _show_library_browser(
                root, schematic, kicad, project_dir, library_paths, editor_window_id, initial_record
            )
            root.mainloop()
            return

        if action == "create-block":
            # The creation form is hosted by the Tk root itself. Keeping this
            # owner mapped avoids a transient modal becoming hidden behind
            # KiCad when its parent has already been withdrawn.
            root._kicad_blocks_reuse_for_create = True
            _create_and_place(
                library_root, schematic, kicad, project_dir, root, editor_window_id
            )
        elif action != "edit-facade":
            root.withdraw()
        if action == "open-implementation":
            open_instance_implementation(
                library_paths, schematic, kicad, project_dir, _selected_symbol(schematic)
            )
        elif action == "configure-instance":
            _show_selected_block_configuration(
                schematic, project_dir, library_paths, root
            )
        elif action == "make-local-copy":
            path = make_selected_local(
                schematic, kicad, project_dir, library_paths
            )
            LOG.info("%s: %s", "Local Copy Created", f"The selected instance now uses an independent project-local block:\n{path}")
        elif action == "synchronize-local-copy":
            result = sync_selected_local(schematic, kicad, project_dir)
            LOG.info("%s: %s", "Local Block Synchronized", "Published local edits: " + (", ".join(result["published"]) or "none") +
                "\\nPulled library edits: " + (", ".join(result["pulled"]) or "none") +
                "\\nConverged edits: " + (", ".join(result["converged"]) or "none"))
        elif action == "edit-facade":
            record = _pick_record(
                _list_library_records(library_paths), root, "Edit Facade"
            )
            if record is not None:
                project_catalog = _ensure_project_facade_catalog(
                    project_dir, record, kicad
                )
                opened = _edit_facade_symbol(
                    record,
                    kicad,
                    project_catalog=project_catalog,
                    parent=root,
                )
                if opened:
                    root.title(f"KiCad Blocks — Facade layout: {record.name}")
                    ttk.Label(
                        root,
                        text="Edit the selected block's facade pin geometry. Changes are saved as you apply them.",
                        padding=12,
                    ).pack(fill="x")
                    root.mainloop()
        elif action == "publish-block":
            _publish_block(library_paths, kicad, project_dir, root, schematic)
        elif action == "recursive-bom":
            _export_recursive_bom(library_paths, root, schematic, project_dir)
        elif action == "recursive-erc":
            _validate_recursive_erc(library_paths, root, schematic, project_dir)
        elif action == "validate-libraries":
            _validate_shared_library(library_paths, root)
        elif action == "apply-pcb-layout":
            _apply_block_pcb_layout(
                schematic, kicad, project_dir, library_paths, root
            )
        elif action == "apply-multiple-pcb-layouts":
            _apply_selected_block_pcb_layouts(
                schematic, kicad, project_dir, library_paths, root
            )
    except (ValueError, LookupError, FileNotFoundError, PermissionError) as exc:
        LOG.info("KiCad Blocks action needs user input or context (%s): %s", action, exc)
        messagebox.showwarning(
            "Action needs attention",
            f"{exc}\n\nReview the task description and the required selection or project context.",
            parent=root,
        )
    except Exception as exc:
        LOG.exception("KiCad Blocks action failed: %s", action)
        messagebox.showerror(
            "KiCad Blocks",
            f"The action could not be completed: {exc}",
            parent=root,
        )
    finally:
        with contextlib.suppress(tk.TclError):
            root.destroy()
