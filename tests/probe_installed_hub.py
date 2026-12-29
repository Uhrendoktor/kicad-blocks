"""Run the task hub in KiCad's managed environment against its installed files."""

import sys

sys.path.insert(0, sys.argv[1])
from kicad_blocks import plugin


def check_hub():
    plugin._load_tkinter()
    root = plugin.tk.Tk()
    try:
        notebook = plugin._show_action_hub(root)
        root.update()
        tab_names = [
            notebook.tab(tab_id, "text")
            for tab_id in notebook.tabs()
        ]

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        buttons = {
            str(widget.cget("text"))
            for widget in descendants(root)
            if isinstance(widget, plugin.ttk.Button)
        }
        expected_tabs = ["Use & build", "Edit & maintain", "Checks & PCB"]
        expected_actions = {
            "Browse and place blocks",
            "Create block from selection or sheet",
            "Open block implementation",
            "Configure selected instance",
            "Edit facade pin geometry",
            "Publish implementation",
            "Make selected instance local",
            "Synchronize local copy",
            "Validate registered libraries",
            "Export recursive BOM",
            "Run recursive ERC",
            "Apply selected PCB layout",
            "Apply multiple PCB layouts",
        }
        missing = sorted(expected_actions - buttons)
        if tab_names != expected_tabs or missing:
            raise AssertionError(
                f"Unexpected task hub UI: tabs={tab_names!r}; missing actions={missing!r}"
            )
        print("KiCad Blocks task hub UI passed.")
    finally:
        root.destroy()


if __name__ == "__main__":
    check_hub()
