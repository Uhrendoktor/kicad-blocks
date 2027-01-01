#pragma once

// Match registered action names, then let wxWidgets find the containing
// menu by UI id. Captions and menu positions change with language and port.
namespace
{
class EditorMenus final : public wxEvtHandler, public wxEventFilter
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
    // KiCad creates a temporary selection menu. Its hover selection can
    // disappear before the asynchronous inspector has seen the item.
    std::vector<Entry> context;
    std::optional<kua::item_ref> target;
    wxTimer startup{this};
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

    std::optional<kua::item_ref> selected_block() const
    {
        if (editor.selection_count() != 1)
            return {};
        const auto selected = editor.selected(0);
        if (!selected || selected->class_name != "SCH_SYMBOL")
            return {};
        const auto symbol = editor.symbol(selected->item);
        if (!symbol || symbol->library != "KBlocks" || symbol->name.empty())
            return {};
        return selected->item;
    }

    void run_context(const kua::item_ref& item, const std::string& command)
    {
        const auto scope = editor.active_scope();
        if (!frame || !scope || scope->document_uuid != item.scope.document_uuid ||
            scope->sheet_path != item.scope.sheet_path)
            return;
        // Eeschema clears temporary hover selections on menu dismissal.
        // Restore only the original occurrence and never clear another pick.
        if (editor.selection_count() == 0 && editor.symbol(item) &&
            editor.set_selected(item, true) != kua::editor_result::applied)
            return;
        const auto current = selected_block();
        if (current && current->uuid == item.uuid)
            send("selected-block", command);
    }

    void insert(Entry& entry, wxMenu* menu, wxMenuItem* anchor, bool active)
    {
        size_t pos = 0;
        while (pos < menu->GetMenuItemCount() && menu->FindItemByPosition(pos) != anchor)
            ++pos;
        if (pos == menu->GetMenuItemCount())
            return;
        auto* item = menu->Insert(pos + 1, wxID_ANY, wxString::FromUTF8(entry.caption));
        if (!item)
            return;
        entry.owner = menu;
        entry.id = item->GetId();
        item->Enable(active);
        menu->Bind(wxEVT_MENU, &EditorMenus::invoke, this, entry.id);
    }

    wxMenuItem* popup_anchor(wxMenu* menu, const Entry& entry) const
    {
        const auto id = ids.find(entry.anchor);
        if (id != ids.end()) {
            auto* item = menu->FindItem(id->second);
            if (item && item->GetMenu() == menu)
                return item;
        }
        // Some builds expose only a subset of the action descriptors.
        const auto label = translated_label(entry.anchor);
        if (!label.empty())
            for (auto* item : menu->GetMenuItems())
                if (!item->IsSeparator() && item->GetItemLabelText() == label)
                    return item;
        return nullptr;
    }

    int FilterEvent(wxEvent& event) override
    {
        if (!frame)
            return Event_Skip;
        wxMenu* menu = nullptr;
        if (event.GetEventType() == wxEVT_UPDATE_UI) {
            // PopupMenu calls UpdateUI for each item before the platform
            // measures the popup. On GTK the open event arrives after mapping.
            menu = wxDynamicCast(event.GetEventObject(), wxMenu);
        } else if (event.GetEventType() == wxEVT_MENU_OPEN) {
            menu = static_cast<wxMenuEvent&>(event).GetMenu();
        } else {
            return Event_Skip;
        }
        if (!owns_popup(menu))
            return Event_Skip;
        if (event.GetEventType() == wxEVT_UPDATE_UI) {
            // Each update pass visits the Properties command once.
            auto* properties = popup_anchor(menu, context.front());
            if (!properties || properties->GetId() != event.GetId())
                return Event_Skip;
        } else {
            // ACTION_MENU::OnMenuEvent can rebuild a dirty CONDITIONAL_MENU
            // after the wx event filters have returned. Reconcile only the
            // still-open copy, without retaining its owner or item pointers.
            CallAfter([this, live = wxWeakRef<wxMenu>(menu)] {
                if (owns_popup(live.get()))
                    populate_popup(live.get());
            });
        }
        populate_popup(menu);
        return Event_Skip;
    }

    bool owns_popup(wxMenu* menu) const
    {
        return frame && menu && !menu->GetParent() && !menu->IsAttached() && menu->GetWindow() &&
               wxGetTopLevelParent(menu->GetWindow()) == frame.get();
    }

    void populate_popup(wxMenu* menu)
    {
        if (std::all_of(context.begin(), context.end(), [menu](const Entry& entry) {
                return entry.owner.get() == menu && menu->FindItem(entry.id);
            }))
            return;
        // Match only the single-symbol popup. Leave KiCad's tools, shortcut
        // handling, disambiguation and all other context menus untouched.
        std::vector<wxMenuItem*> anchors;
        for (const auto& entry : context) {
            auto* anchor = popup_anchor(menu, entry);
            if (!anchor)
                return;
            anchors.push_back(anchor);
        }
        for (auto& entry : context)
            remove(entry);
        target = selected_block();
        if (target)
            for (size_t i = 0; i < context.size(); ++i)
                insert(context[i], menu, anchors[i], true);
    }

    void invoke(wxCommandEvent& event)
    {
        for (const auto& entry : context) {
            if (entry.id == event.GetId() && entry.owner && target) {
                CallAfter([this, item = *target, action = entry.command] { run_context(item, action); });
                return;
            }
        }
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

    // A cold editor may report actions before it assigns their final UI IDs.
    // Use the host's own translated name only if the ID lookup failed.
    static wxString translated_label(const std::string& action)
    {
        static const std::map<std::string, const char*> labels{
            {"eeschema.InteractiveEdit.properties", "Properties..."},
            {"eeschema.EditorControl.editWithSymbolEditor", "Edit with Symbol Editor"},
            {"eeschema.InteractiveEdit.updateSymbol", "Update Symbol..."},
            {"eeschema.InteractiveDrawing.placeSymbol", "Place Symbols"},
            {"common.Control.showSymbolBrowser", "Symbol Library Browser"},
            {"eeschema.InteractiveEdit.changeSymbols", "Change Symbols..."},
            {"common.Control.showSymbolEditor", "Symbol Editor"},
            {"eeschema.InteractiveEdit.updateSymbols", "Update Symbols from Library..."},
            {"eeschema.EditorControl.editSymbolLibraryLinks", "Bulk Edit Symbol Library Links..."},
            {"eeschema.InspectionTool.runERC", "Electrical Rules Checker"},
            {"eeschema.EditorControl.generateBOM", "Generate Bill of Materials..."},
            {"pcbnew.EditorControl.placeFootprint", "Place Footprints"},
        };
        auto it = labels.find(action);
        return it == labels.end() ? wxString{} : wxGetTranslation(wxString::FromUTF8(it->second));
    }

    static wxMenuItem* translated_anchor(wxMenuBar* bar, const std::string& action, wxMenu*& menu)
    {
        const auto label = translated_label(action);
        if (label.empty())
            return nullptr;
        for (size_t i = 0; i < bar->GetMenuCount(); ++i) {
            auto* section = bar->GetMenu(i);
            for (auto* item : section->GetMenuItems()) {
                if (!item->IsSeparator() && item->GetItemLabelText() == label) {
                    menu = section;
                    return item;
                }
            }
        }
        return nullptr;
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
                {"common.Control.showSymbolEditor", "edit-symbol", "Edit Block Facade in Symbol Editor", Scope::instance},
                {"eeschema.InteractiveEdit.updateSymbols", "review", "Update Block from Project Library…", Scope::instance},
                {"eeschema.EditorControl.editSymbolLibraryLinks", "create-block", "Create Block from Selection or Sheet…", Scope::circuit},
                {"eeschema.InspectionTool.runERC", "recursive-erc", "Run Block ERC…", Scope::report},
                {"eeschema.EditorControl.generateBOM", "recursive-bom", "Generate Block BOM…", Scope::report},
            };
            context = {
                {"eeschema.InteractiveEdit.properties", "configure-instance", "Configure Block…", Scope::instance},
                {"eeschema.EditorControl.editWithSymbolEditor", "open-implementation", "Edit Block Implementation", Scope::instance},
                {"eeschema.EditorControl.editWithSymbolEditor", "edit-symbol", "Edit Block Facade in Symbol Editor", Scope::instance},
                {"eeschema.InteractiveEdit.updateSymbol", "review", "Update Block from Project Library…", Scope::instance},
            };
            wxEvtHandler::AddFilter(this);
        } else if (api->editor_kind == KUA_EDITOR_PCB) {
            entries = {{"pcbnew.EditorControl.placeFootprint", "place-imported-layout", "Imported Block Layout…", Scope::always}};
        }
        Bind(wxEVT_TIMER, [this](wxTimerEvent&) {
            if (frame && !frame->IsBeingDeleted())
                install(true);
        }, startup.GetId());
        startup.StartOnce(650);
    }

    void selection(int count, int symbols, bool sheet)
    {
        empty = count == 0;
        canCreate = empty || sheet || symbols > 0;
        block = count == 1 && symbols == 1 && selected_block().has_value();
        for (auto& entry : entries)
            if (entry.owner && entry.owner->FindItem(entry.id))
                entry.owner->Enable(entry.id, enabled(entry.scope));
    }

    void install(bool retry = false)
    {
        auto* bar = frame ? frame->GetMenuBar() : nullptr;
        if (!bar)
            return;
        // A language or preference change can rebuild menus in the same bar.
        if (!retry && installed.get() == bar && std::none_of(entries.begin(), entries.end(), [](const Entry& entry) {
                return entry.id != wxID_NONE && (!entry.owner || !entry.owner->FindItem(entry.id));
            }))
            return;
        for (auto& entry : entries)
            remove(entry);
        read_actions();
        installed = bar;
        for (auto& entry : entries) {
            const auto found = ids.find(entry.anchor);
            wxMenu* menu = nullptr;
            auto* anchor = found != ids.end() ? bar->FindItem(found->second, &menu) : nullptr;
            if (!anchor)
                anchor = translated_anchor(bar, entry.anchor, menu);
            if (!menu || !anchor)
                continue;
            insert(entry, menu, anchor, enabled(entry.scope));
        }
    }

    ~EditorMenus() override
    {
        startup.Stop();
        if (!context.empty())
            wxEvtHandler::RemoveFilter(this);
        for (auto& entry : context)
            remove(entry);
        for (auto& entry : entries)
            remove(entry);
    }
};
} // namespace
