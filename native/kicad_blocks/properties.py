"""Controller for the editor-owned Block tab. No GUI or IPC imports here."""

import json
import tempfile
import time
from pathlib import Path

from .instance import read_symbol
from .model import LAYOUT_FIELD_NAME as LAYOUT
from .model import PROFILE_FIELD_NAME as PROFILE
from .model import VARIANT_FIELD_NAME as VARIANT
from .model import (
    parameter_field_name,
    validate_parameter_value,
)


def target(editor, items):
    """Include the full sheet path since one file may appear more than once."""
    if len(items) != 1 or items[0].item_class != "SCH_SYMBOL":
        return None
    item = items[0]
    path, sheet, document = editor.path(), editor.sheet_path(), editor.document_uuid()
    if not path or not Path(path).is_absolute() or not document or not sheet or not item.uuid:
        return None
    if item.document_uuid and item.document_uuid != document:
        return None
    if item.sheet_path != sheet and (item.sheet_path or len(sheet.strip("/").split("/")) != 1):
        return None
    return path, sheet, item.uuid, document


def parameter_label(code):
    """Keep short identifiers such as VIN intact and format longer names for display."""
    words = code.replace("_", " ")
    return words.capitalize() if len(code) > 4 and code.isupper() else words


def _fields(model):
    if model["profiles"]:
        yield PROFILE, "Profile", "Choose a preset or edit individual settings.", [
            ("", "Custom"), *((p["id"], p["name"]) for p in model["profiles"]),
        ]
    if model["variants"]:
        default = f"Default · {model['default']}" if model["default"] else "Default"
        yield VARIANT, "Variant", "Choose an implementation variant or enter a KiCad variable.", [
            ("", default), *((v["value"], v["value"]) for v in model["variants"]),
        ]
    for p in model["parameters"]:
        choices = [("true", "Yes"), ("false", "No")] if p["type"] == "boolean" else []
        code = p["name"]
        label = parameter_label(code)
        tip = f"{code} ({p['type']}) · Default {p['default']}".strip()
        if p.get("description"):
            tip += "\n" + p["description"]
        yield parameter_field_name(code), label, tip, choices
    if model["layouts"]:
        yield LAYOUT, "PCB layout", "Stored board for this instance", [
            (x.get("id") or "", x.get("name") or x["file"]) for x in model["layouts"]
        ]


def _edit(model, values, key):
    """Change linked values only on user intent, never while populating the form."""
    if key == PROFILE:
        profile = next((p for p in model["profiles"] if p["id"] == values[PROFILE]), None)
        if profile:
            linked = {VARIANT: profile["variant"], LAYOUT: profile["layout"]}
            linked.update({parameter_field_name(k): v for k, v in profile["parameters"].items()})
            values.update({k: v for k, v in linked.items() if k in values})
        return
    if key == VARIANT and LAYOUT in values:
        selector = values[key] or model["default"]
        for variant in model["variants"]:
            if variant["value"].casefold() == selector.casefold() and variant.get("layout_id"):
                values[LAYOUT] = variant["layout_id"]
    if PROFILE in values:
        values[PROFILE] = ""


class Inspector:
    """One coalesced reader per editor. Only Apply starts a configuration write."""

    def __init__(self, ui, launch):
        self.ui = ui
        self.launch = launch
        self.current = self.model = self.pending = self.last_symbol = None
        self.drafts = {}
        self.focus = False
        self.message = ""

    def close(self):
        if self.pending:
            self.pending[0].cleanup()
            self.pending = None
        self.drafts.clear()

    def select(self, key, *, focus=False):
        if key != self.current:
            self.message = ""
            self.focus = False
        self.focus |= focus
        self.current = key
        self.model = None
        self.last_symbol = None
        self.ui.visible(False, False)
        if key:
            # Coalesce rapid selection changes before looking up the source on disk.
            self.ui.schedule(1 if focus else 100)
        elif focus:
            self.ui.error("Select a single block in a saved schematic with Properties available.")

    def _render(self, model):
        self.model = model
        saved = self.drafts.get(self.current)
        conflict = saved and saved[0] != model["identity"]
        if conflict:
            self.message = "Source changed. Revert the old draft before editing."
        values = saved[1] if saved and not conflict else model["values"]
        scope = "Local" if model["local"] else "Shared"
        title = f"{model['title']} · {scope}"
        actions = [
            ("show-source", "Show in library"),
            ("edit-symbol", "Edit facade in Symbol Editor"),
            ("synchronize-local-copy", "Synchronize…") if model["local"] else ("make-local-copy", "Make local…"),
            ("recursive-bom", "Export BOM…"), ("recursive-erc", "Run ERC…"),
        ]
        if model["layouts"]:
            actions.insert(0, ("open-board", "Open PCB"))
        if model["parameters"]:
            actions.insert(0, ("defaults", "Reset parameters to defaults"))
        path, block_id, revision, _ = model["identity"]
        sections = [("Block", [("Version", str(model["version"])), ("Implementation", model["implementation"])])]
        if model["pins"]:
            sections.append(("Pins", [
                (f"{p['number']}   {p['name']}", p["electrical_type"].replace("_", " ").title())
                for p in model["pins"]
            ]))
        if model["parameters"]:
            sections.append(("Applied parameters", [
                (item["name"], str(model["values"].get(parameter_field_name(item["name"]), "")))
                for item in model["parameters"]
            ]))
            sections.append(("Defaults", [
                (f"{item['name']} ({item['type']})", str(item["default"])) for item in model["parameters"]
            ]))
            descriptions = [(item["name"], item["description"]) for item in model["parameters"]
                            if item.get("description")]
            if descriptions:
                sections.append(("Descriptions", descriptions))
        if model["layouts"]:
            sections.append(("PCB layouts", [
                ((item.get("name") or item["id"]) + (" (applied)" if item.get("id") == model["values"].get(LAYOUT)
                                                     else ""), item["file"])
                for item in model["layouts"]
            ]))
        for profile in model["profiles"]:
            rows = [("Implementation", profile.get("variant") or model["default"] or "Base")]
            if profile.get("layout"):
                rows.append(("PCB layout", profile["layout"]))
            rows.extend((key, str(value)) for key, value in profile.get("parameters", {}).items())
            sections.append((f"Profile · {profile['name']}", rows))
        sections.append(("Source", [("Folder", path), ("Source", model["source"]),
                                    ("Block ID", block_id), ("Revision", revision)]))
        # Keep the grid compact. The full title, filename and revision are selectable in Source and pins.
        reference = model["title"].partition(" · ")[0]
        implementation = model["values"].get(VARIANT) or model["default"] or "Base"
        self.summary = [f"{reference} · {scope}", f"Version {model['version']} · {revision[:8]}", implementation]
        self.ui.render(title, list(_fields(model)), values, sections, actions, self.summary,
                       not model["missing"] and not conflict)
        self.ui.visible(True, self.focus)
        self.focus = False
        warning = model["warning"]
        if model["missing"]:
            warning = "Missing fields: " + ", ".join(model["missing"])
        self.ui.state(self.message or warning, bool(saved), False)
        self.ui.schedule(900)
        self.message = ""

    def _render_unavailable(self, message):
        """Clear stale controls when the live library no longer has a usable schema."""
        self.model = {"unavailable": True}
        self.ui.render("Block unavailable", [], {}, [], [], [], False)
        self.ui.visible(True, False)
        self.ui.state(message, False, False)

    def _start(self, action, **data):
        if self.pending or not self.current:
            return
        self.ui.state("Working…", False, True)
        data["identity"] = self.model["identity"]
        directory = tempfile.TemporaryDirectory(prefix="kicad-blocks-")
        try:
            request = Path(directory.name) / "request.json"
            request.write_text(json.dumps(dict(data, action=action)), encoding="utf-8")
            self.launch(["instance", *self.current[:3], directory.name])
        except Exception:
            directory.cleanup()
            self.ui.state("Worker could not start.", self.current in self.drafts, False)
            raise
        self.pending = directory, self.current, time.monotonic()
        self.ui.schedule(80)

    def tick(self, editor):
        """Read a copied symbol on the GUI thread or collect a completed operation."""
        items = editor.selection()
        active = target(editor, items)
        if active != self.current:
            self.select(active)
        if not self.pending:
            if active and not (self.model and self.model.get("unavailable")):
                try:
                    # Selection notifications only cover identity. Undo, redo and
                    # native property edits can change this same symbol in place.
                    symbol = editor.symbol(items[0])
                    signature = (symbol.root_file, symbol.library, symbol.name,
                                 symbol.reference, tuple(symbol.fields)) if symbol else None
                    if self.model and signature == self.last_symbol:
                        if self.ui.restore_summary(self.summary):
                            self.ui.schedule(900)
                        elif self.ui.attach():
                            self._render(self.model)
                        return
                    self.last_symbol = signature
                    model = read_symbol(symbol, items[0].uuid)
                except (ValueError, RuntimeError, OSError, KeyError) as exc:
                    # Selection is passive. Keep recovery in the Properties panel
                    # even when the source library has been removed or moved.
                    if self.ui.attach():
                        self._render_unavailable(str(exc))
                    elif self.focus:
                        self.ui.error(str(exc))
                    self.focus = False
                    return
                if model and self.ui.attach():
                    self._render(model)
                else:
                    self.model = None
                    self.ui.visible(False, False)
                    if self.focus:
                        self.focus = False
                        self.ui.error("Open Properties and select a registered block.")
            return
        directory, key, started = self.pending
        path = Path(directory.name) / "reply.json"
        if not path.exists() and time.monotonic() - started < 90:
            self.ui.schedule(100)
            return
        try:
            if path.stat().st_size > 2_000_000:
                raise ValueError("Block data exceeds the Properties limit.")
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = {"error": "No valid worker reply. Refresh to check the live instance."}
        finally:
            directory.cleanup()
            self.pending = None
        if result.get("reload") or result.get("stale"):
            self.drafts.pop(key, None)
        if key != self.current:
            if self.current:
                self.ui.schedule(1)
            return
        if self.model and not self.model.get("unavailable"):
            self.ui.schedule(900)
        if result.get("stale"):
            self.message = result.get("reason") or result.get("message") or "Library changed"
            refreshed = result.get("snapshot")
            if isinstance(refreshed, dict) and refreshed.get("identity"):
                self._render(refreshed)
            else:
                self._render_unavailable(self.message)
        elif "error" in result:
            if self.model:
                self.ui.state(result["error"], key in self.drafts, False)
            else:
                self.message = result["error"]
                self.ui.schedule(1)
        elif result.get("reload"):
            self.message = result["message"]
            self.select(key)
        elif "sync_review" in result and self.model:
            self.ui.state("", False, False)
            model = self.model
            approved = self.ui.review(
                "Synchronize local copy", f"{model['title']} · Changes affect shared files and cannot be undone in KiCad.",
                ["Direction", "File or setting"], result["changes"], "Synchronize",
            )
            if approved and self.current == key and self.model is model:
                self._start("synchronize-local-copy", review=result["sync_review"])
        elif "review" in result and self.model:
            self.ui.state("", False, False)
            model = self.model
            approved = self.ui.review(
                "Update Block from Project Library",
                f"{model['title']} · Replace the embedded facade and save the schematic. "
                "Keep placement, wiring and custom fields.",
                ["Pin", "Placed symbol", "Project library"], result["pins"], "Update",
            )
            if approved and self.current == key and self.model is model:
                self._start("update", review=result["review"])
        elif self.model:
            self.ui.state(result.get("message", ""), False, False)
        elif key:
            self.ui.schedule(1)

    def command(self, action, value):
        """Handle a form event. Fields are stored by ID, never by translated label."""
        model = self.model
        if self.pending:
            return
        if not model:
            return
        if model.get("unavailable"):
            if action == "reread" and self.current:
                self.select(self.current)
            return
        if action in ("draft", "defaults"):
            values = self.ui.values()
            if action == "defaults":
                saved = self.drafts.get(self.current)
                if model["missing"] or (saved and saved[0] != model["identity"]):
                    return
                for item in model["parameters"]:
                    values[parameter_field_name(item["name"])] = str(item["default"])
                if PROFILE in values:
                    values[PROFILE] = ""
            else:
                _edit(model, values, value)
            self.ui.set_values(values)
            dirty = values != model["values"]
            if dirty:
                self.drafts[self.current] = model["identity"], values
            else:
                self.drafts.pop(self.current, None)
            self.ui.state("", dirty, False)
        elif action == "revert":
            self.drafts.pop(self.current, None)
            self._render(model)
        elif action == "reread":
            self.select(self.current)
        elif action == "apply":
            saved = self.drafts.get(self.current)
            if not saved or saved[0] != model["identity"] or model["missing"]:
                return
            values = self.ui.values()
            try:
                for p in model["parameters"]:
                    validate_parameter_value(p, values[parameter_field_name(p["name"])])
            except ValueError as exc:
                self.ui.state(str(exc), True, False)
                return
            self._start(action, values=values)
        elif self.current in self.drafts:
            self.ui.state("Apply or revert the draft first.", True, False)
        elif action in ("recursive-bom", "recursive-erc"):
            output = self.ui.output(action == "recursive-bom")
            if output and self.model is model:
                self._start(action, output=output)
        elif action == "synchronize-local-copy":
            self._start("review-sync")
        elif action == "make-local-copy":
            prompt = "Give this instance an independent project-local implementation?"
            if self.ui.confirm(prompt) and self.model is model:
                self._start(action)
        else:
            self._start(action)
