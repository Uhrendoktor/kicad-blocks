#pragma once

#include <wx/listctrl.h>
#include <wx/statline.h>

namespace
{
// Keep all additions scoped to an existing Eeschema frame. A project
// manager can outlive that frame and KiCad can rebuild either menu bar.
class SymbolIntegration final : public wxEvtHandler, public wxEventFilter
{
    const KUA_HostApi* host;
    kua::editor_client editor;
    Send send;
    wxWeakRef<wxNotebook> book;
    wxWeakRef<wxPanel> page;
    struct MenuEntry {
        wxWeakRef<wxMenu> menu;
        int id = wxID_NONE;

        void clear()
        {
            if (menu && menu->FindItem(id))
                menu->Destroy(id);
            menu = nullptr;
        }
    };
    MenuEntry entries[2];

    void open(const kua::item_ref& target, const std::string& command)
    {
        const auto scope = editor.active_scope();
        const auto symbol = editor.symbol(target);
        if (!scope || scope->document_uuid != target.scope.document_uuid ||
            scope->sheet_path != target.scope.sheet_path || !symbol || symbol->library != "KBlocks" ||
            editor.clear_selection(*scope) != kua::editor_result::applied ||
            editor.set_selected(target, true) != kua::editor_result::applied) {
            wxMessageBox("The block or active sheet changed. Reopen Symbol Properties.",
                         "KiCad Blocks", wxOK | wxICON_INFORMATION,
                         kua::borrowed_wx_window(host, editor.frame().value()).get());
            return;
        }
        send("symbol-properties", command);
    }

    void attach(wxDialog* dialog)
    {
        char uuid[37]{};
        const auto notebook = schematic_ui->symbol_properties(editor.frame().value(), uuid, sizeof(uuid));
        if (!notebook)
            return;
        auto* tabs = wxDynamicCast(kua::borrowed_wx_window(host, notebook).get(), wxNotebook);
        if (!tabs || tabs == book.get() || wxGetTopLevelParent(tabs) != dialog)
            return;
        const auto scope = editor.active_scope();
        if (!scope)
            return;
        const kua::item_ref target{*scope, uuid};
        const auto symbol = editor.symbol(target);
        if (!symbol || symbol->library != "KBlocks" || symbol->name.empty())
            return;

        // Matched KUA builds provide dormant, native pin editors. Activate
        // them only in this occurrence's dialog, leaving other symbols alone.
        for (const char* name : {"kua.pin-functions", "kua.pin-map"}) {
            if (auto* pins = wxWindow::FindWindowByName(name, tabs)) {
                pins->Show();
                pins->GetParent()->Layout();
            }
        }
        book = tabs;
        page = new wxPanel(tabs);
        page->SetName("kicad.blocks.symbol-page");
        const int gap = page->FromDIP(10);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* title = new wxStaticText(page.get(), wxID_ANY, wxString::FromUTF8(
            symbol->reference + "  ·  " + symbol->library + ":" + symbol->name),
            wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        title->SetFont(title->GetFont().Bold().Larger());
        title->SetToolTip(title->GetLabelText());
        body->Add(title, 0, wxALL | wxEXPAND, gap);
        auto* fields = new wxListCtrl(page.get(), wxID_ANY, wxDefaultPosition, page->FromDIP(wxSize(340, 140)),
                                      wxLC_REPORT | wxLC_SINGLE_SEL | wxBORDER_THEME);
        fields->SetName("Applied block settings");
        fields->AppendColumn("Setting");
        fields->AppendColumn("Applied value");
        fields->AppendColumn("Symbol field");
        for (const auto& [key, value] : symbol->fields) {
            if (key.rfind("KB_", 0) != 0 && key != "Block ID")
                continue;
            const std::string label = key == "KB_VARIANT" ? "Implementation" :
                                      key == "KB_PROFILE" ? "Profile" :
                                      key == "KB_LAYOUT" ? "PCB layout" :
                                      key.rfind("KB_PARAM_", 0) == 0 ? key.substr(9) : key;
            const auto row = fields->InsertItem(fields->GetItemCount(), wxString::FromUTF8(label));
            auto text = wxString::FromUTF8(value);
            if (text.empty() && (key == "KB_VARIANT" || key == "KB_LAYOUT"))
                text = "Default";
            else if (text.empty() && key == "KB_PROFILE")
                text = "Custom";
            fields->SetItem(row, 1, text);
            fields->SetItem(row, 2, wxString::FromUTF8(key));
        }
        for (int col = 0; col < 3; ++col) {
            fields->SetColumnWidth(col, wxLIST_AUTOSIZE);
            fields->SetColumnWidth(col, std::max(fields->GetColumnWidth(col), page->FromDIP(col == 1 ? 250 : 155)));
        }
        fields->SetToolTip("Select a setting to inspect its complete value and symbol field.");
        auto* value = new wxTextCtrl(page.get(), wxID_ANY, wxEmptyString, wxDefaultPosition,
                                     wxDefaultSize, wxTE_READONLY);
        value->SetHint("Select a setting to copy its full value");
        fields->Bind(wxEVT_LIST_ITEM_SELECTED, [fields, value](wxListEvent& event) {
            value->ChangeValue(fields->GetItemText(event.GetIndex(), 1));
            value->ShowPosition(0);
        });
        body->Add(fields, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);
        body->Add(value, 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
        auto* prompt = new wxStaticText(page.get(), wxID_ANY,
            "These actions accept your edits and close Symbol Properties first.");
        body->Add(prompt, 0, wxALL, gap);
        auto* actions = new wxGridSizer(2, gap, gap);
        auto add = [&](const char* command, const char* text) {
            auto* button = new wxButton(page.get(), wxID_ANY, wxString::FromUTF8(text));
            actions->Add(button, 0, wxEXPAND);
            button->Bind(wxEVT_BUTTON, [this, target, command, dialog](wxCommandEvent&) {
                // Use KiCad's normal validation and accept path. A rejected
                // edit leaves the dialog open and must not run a command.
                auto* ok = dialog->FindWindow(wxID_OK);
                if (!ok || !ok->IsEnabled())
                    return;
                wxWeakRef<wxDialog> live(dialog);
                wxCommandEvent accept(wxEVT_BUTTON, wxID_OK);
                accept.SetEventObject(ok);
                ok->ProcessWindowEvent(accept);
                if (live && !live->IsShown() && live->GetReturnCode() == wxID_OK)
                    CallAfter([this, target, command] { open(target, command); });
            });
        };
        add("configure-instance", "Configure this instance…");
        add("open-implementation", "Open implementation");
        add("edit-symbol", "Edit facade in Symbol Editor…");
        add("show-source", "Show in block library");
        add("review", "Update from Project Library…");
        add("local-copy", "Manage Local Copy…");
        add("open-board", "Open PCB layout");
        add("apply-pcb-layout", "Apply PCB layout…");
        body->Add(actions, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        page->SetSizer(body);
        tabs->AddPage(page.get(), "KiCad Blocks");
        tabs->Layout();
    }

    int FilterEvent(wxEvent& event) override
    {
        if (event.GetEventType() == wxEVT_SHOW && static_cast<wxShowEvent&>(event).IsShown()) {
            if (auto* dialog = wxDynamicCast(event.GetEventObject(), wxDialog))
                attach(dialog);
        }
        return Event_Skip;
    }

  public:
    SymbolIntegration(const KUA_HostApi* api, kua::editor_frame_handle frame, Send callback)
        : host(api), editor(api, frame), send(std::move(callback))
    {
        wxEvtHandler::AddFilter(this);
        menus();
    }

    void menus()
    {
        for (int i = 0; i < 2; ++i) {
            auto& entry = entries[i];
            if (entry.menu && entry.menu->GetMenuBar() && entry.menu->FindItem(entry.id))
                continue;
            int32_t anchor{};
            const auto token = schematic_ui->library_preferences(editor.frame().value(), i, &anchor);
            if (!token)
                continue;
            auto* bar = wxDynamicCast(kua::borrowed_wx_window(host, token).get(), wxMenuBar);
            wxMenu* menu = nullptr;
            auto* item = bar ? bar->FindItem(anchor, &menu) : nullptr;
            if (!item || !menu)
                continue;
            entry.clear();
            size_t pos = 0;
            while (pos < menu->GetMenuItemCount() && menu->FindItemByPosition(pos) != item)
                ++pos;
            if (pos == menu->GetMenuItemCount())
                continue;
            auto* inserted = menu->Insert(pos + 1, wxID_ANY, wxString::FromUTF8("Manage KiCad Blocks Libraries…"),
                                          "Add, remove or choose a default block library");
            if (!inserted)
                continue;
            entry.menu = menu;
            entry.id = inserted->GetId();
            menu->Bind(wxEVT_MENU, &SymbolIntegration::manage, this, entry.id);
        }
    }

    void manage(wxCommandEvent&) { send("libraries", ""); }

    ~SymbolIntegration() override
    {
        wxEvtHandler::RemoveFilter(this);
        for (auto& entry : entries)
            entry.clear();
        if (book && page && !book->IsBeingDeleted()) {
            const int index = book->FindPage(page.get());
            if (index != wxNOT_FOUND)
                book->DeletePage(index);
        }
    }
};
} // namespace
