#pragma once

// Match registered action names, then let wxWidgets find the containing
// menu by UI id. Captions and menu positions change with language and port.
namespace
{
class EditorMenus final : public wxEvtHandler
{
    enum class Scope { always, circuit, instance, report };
    struct Entry {
        const char* anchor;
        const char* command;
        const char* caption;
        Scope scope;
        wxWeakRef<wxMenu> owner{};
        int id = wxID_NONE;
    };

    wxWeakRef<wxFrame> frame;
    kua::editor_client editor;
    Send send;
    std::vector<Entry> entries;
    std::map<std::string, int> ids;
    wxWeakRef<wxMenuBar> installed;
    bool block = false;
    bool canCreate = true;
    bool empty = true;

    bool enabled(Scope scope) const
    {
        switch (scope) {
        case Scope::instance: return block;
        case Scope::circuit: return canCreate;
        case Scope::report: return empty || block;
        case Scope::always: return true;
        }
        return false;
    }

    void remove(Entry& entry)
    {
        if (entry.owner) {
            entry.owner->Unbind(wxEVT_MENU, &EditorMenus::invoke, this, entry.id);
            if (entry.owner->FindItem(entry.id))
                entry.owner->Destroy(entry.id);
            entry.owner = nullptr;
        }
        entry.id = wxID_NONE;
    }

    void invoke(wxCommandEvent& event)
    {
        for (const auto& entry : entries) {
            if (entry.id != event.GetId() || !entry.owner)
                continue;
            if (enabled(entry.scope)) {
                if (entry.scope == Scope::instance || (entry.scope == Scope::report && !empty))
                    send("selected-block", entry.command);
                else
                    send(entry.command, "");
            }
            return;
        }
        event.Skip();
    }

    void read_actions()
    {
        ids.clear();
        const auto count = editor.action_count().value_or(0);
        for (uint32_t i = 0; i < count; ++i) {
            const auto action = editor.action(i);
            if (action && action->descriptor && action->descriptor->ui_id > 0)
                ids.emplace(action->name, action->descriptor->ui_id);
        }
    }

  public:
    EditorMenus(wxFrame* owner, const KUA_HostApi* api, kua::editor_frame_handle handle, Send callback)
        : frame(owner), editor(api, handle), send(std::move(callback))
    {
        if (api->editor_kind == KUA_EDITOR_SCHEMATIC) {
            entries = {
                {"eeschema.InteractiveDrawing.placeSymbol", "manage-library", "Functional Block…", Scope::always},
                {"common.Control.showSymbolBrowser", "manage-library", "Functional Block Library", Scope::always},
                {"eeschema.InteractiveEdit.changeSymbols", "configure-instance", "Configure Block…", Scope::instance},
                {"common.Control.showSymbolEditor", "open-implementation", "Edit Block Implementation", Scope::instance},
                {"eeschema.InteractiveEdit.updateSymbols", "review", "Update Block from Project Library…", Scope::instance},
                {"eeschema.EditorControl.editSymbolLibraryLinks", "create-block", "Create Block from Selection or Sheet…", Scope::circuit},
                {"eeschema.InspectionTool.runERC", "recursive-erc", "Run Block ERC…", Scope::report},
                {"eeschema.EditorControl.generateBOM", "recursive-bom", "Generate Block BOM…", Scope::report},
            };
        } else if (api->editor_kind == KUA_EDITOR_PCB) {
            entries = {{"pcbnew.EditorControl.placeFootprint", "place-imported-layout", "Imported Block Layout…", Scope::always}};
        }
    }

    void selection(int count, int symbols, bool sheet)
    {
        empty = count == 0;
        canCreate = empty || sheet || symbols > 0;
        block = false;
        if (count == 1 && symbols == 1) {
            auto selected = editor.selected(0);
            if (selected && selected->class_name == "SCH_SYMBOL") {
                const auto symbol = editor.symbol(selected->item);
                block = symbol && symbol->library == "KBlocks" && !symbol->name.empty();
            }
        }
        for (auto& entry : entries)
            if (entry.owner && entry.owner->FindItem(entry.id))
                entry.owner->Enable(entry.id, enabled(entry.scope));
    }

    void install()
    {
        auto* bar = frame ? frame->GetMenuBar() : nullptr;
        if (!bar)
            return;
        // A language or preference change can rebuild menus in the same bar.
        if (installed.get() == bar && std::none_of(entries.begin(), entries.end(), [](const Entry& entry) {
                return entry.id != wxID_NONE && (!entry.owner || !entry.owner->FindItem(entry.id));
            }))
            return;
        for (auto& entry : entries)
            remove(entry);
        read_actions();
        installed = bar;
        for (auto& entry : entries) {
            const auto found = ids.find(entry.anchor);
            if (found == ids.end())
                continue;
            wxMenu* menu = nullptr;
            auto* anchor = bar->FindItem(found->second, &menu);
            if (!menu || !anchor)
                continue;
            size_t pos = 0;
            while (pos < menu->GetMenuItemCount() && menu->FindItemByPosition(pos) != anchor)
                ++pos;
            if (pos == menu->GetMenuItemCount())
                continue;
            auto* item = menu->Insert(pos + 1, wxID_ANY, wxString::FromUTF8(entry.caption));
            if (!item)
                continue;
            entry.owner = menu;
            entry.id = item->GetId();
            item->Enable(enabled(entry.scope));
            menu->Bind(wxEVT_MENU, &EditorMenus::invoke, this, entry.id);
        }
    }

    ~EditorMenus() override
    {
        for (auto& entry : entries)
            remove(entry);
    }
};
} // namespace
