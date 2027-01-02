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
        auto* header = new wxBoxSizer(wxHORIZONTAL);
        auto* title = new wxStaticText(page.get(), wxID_ANY, {}, wxDefaultPosition,
                                       wxDefaultSize, wxST_ELLIPSIZE_MIDDLE);
        // The generated symbol name ends in the block ID. Show that ID in Source only.
        auto display = wxString::FromUTF8(symbol->name);
        for (const auto& [key, value] : symbol->fields) {
            if (key == "Block ID" && value.size() >= 8 && display.length() > 9 &&
                display.EndsWith("_" + wxString::FromUTF8(value.substr(0, 8)))) {
                display.RemoveLast(9);
                display.Replace("_", " ");
                break;
            }
        }
        title->SetLabelText(wxString::FromUTF8(symbol->reference + "  ·  ") + display);
        title->SetFont(title->GetFont().Bold().Larger());
        title->SetToolTip(title->GetLabelText());
        header->Add(title, 1, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        body->Add(header, 0, wxEXPAND | wxALL, gap);
        auto* columns = new wxBoxSizer(wxHORIZONTAL);
        auto* fields = new Facts(page.get());
        fields->SetName("Applied block settings");
        columns->Add(fields, 1, wxEXPAND | wxRIGHT, gap * 2);
        fields->heading("Configuration");
        for (const auto& [key, value] : symbol->fields) {
            if (key == "KB_VARIANT" || key == "KB_PROFILE" || key == "KB_LAYOUT") {
                const bool profile = key == "KB_PROFILE";
                const auto label = profile ? "Profile" : key == "KB_LAYOUT" ? "PCB layout" : "Implementation";
                const auto text = value.empty() ? (profile ? "Custom" : "Default") : value;
                fields->field(label, wxString::FromUTF8(text), wxString::FromUTF8(key));
            }
        }
        bool parameters = false;
        for (const auto& [key, value] : symbol->fields) {
            if (key.rfind("KB_PARAM_", 0) != 0)
                continue;
            if (!parameters)
                fields->heading("Parameters");
            parameters = true;
            fields->field(wxString::FromUTF8(key.substr(9)), wxString::FromUTF8(value), wxString::FromUTF8(key));
        }
        fields->heading("Source");
        fields->field("Symbol", wxString::FromUTF8(symbol->library + ":" + symbol->name));
        for (const auto& [key, value] : symbol->fields) {
            if ((key == "Block ID" || key.rfind("KB_", 0) == 0) && key != "KB_VARIANT" &&
                key != "KB_PROFILE" && key != "KB_LAYOUT" && key.rfind("KB_PARAM_", 0) != 0)
                fields->field(wxString::FromUTF8(key), wxString::FromUTF8(value));
        }
        fields->finish();

        auto* tasks = new wxScrolledWindow(page.get(), wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                           wxVSCROLL | wxBORDER_NONE | wxTAB_TRAVERSAL);
        tasks->SetScrollRate(0, gap);
        auto* actions = new wxBoxSizer(wxVERTICAL);
        tasks->SetSizer(actions);
        auto section = [&](const char* name) {
            auto* label = new wxStaticText(tasks, wxID_ANY, name);
            label->SetFont(label->GetFont().Bold());
            actions->Add(label, 0, wxEXPAND | wxTOP | wxBOTTOM, gap / 2);
        };
        auto add = [&](const char* command, const char* text, bool primary = false) {
            auto* button = new wxButton(primary ? page.get() : static_cast<wxWindow*>(tasks), wxID_ANY,
                                        wxString::FromUTF8(text), wxDefaultPosition, wxDefaultSize,
                                        primary ? 0 : wxBU_LEFT | wxBORDER_NONE);
            button->SetName("kicad.blocks.symbol." + wxString::FromUTF8(command));
            button->SetToolTip("Apply the dialog edits and close Symbol Properties first");
            if (primary)
                header->Add(button, 0, wxALIGN_CENTER_VERTICAL);
            else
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
        add("configure-instance", "Configure instance…", true);
        section("Schematic");
        add("open-implementation", "Open implementation");
        add("edit-symbol", "Edit facade in Symbol Editor…");
        actions->Add(new wxStaticLine(tasks), 0, wxEXPAND | wxTOP, gap);
        section("PCB");
        add("open-board", "Open PCB layout");
        add("apply-pcb-layout", "Apply PCB layout…");
        actions->Add(new wxStaticLine(tasks), 0, wxEXPAND | wxTOP, gap);
        section("Library");
        add("show-source", "Show in block library");
        add("review", "Update from Project Library…");
        add("local-copy", "Manage Local Copy…");
        tasks->SetMinSize(wxSize(actions->CalcMin().x + 2 * gap, page->FromDIP(120)));
        columns->Add(tasks, 0, wxEXPAND);
        body->Add(columns, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);
        auto* prompt = new wxStaticText(page.get(), wxID_ANY, "Block actions apply edits and close this dialog.");
        body->Add(prompt, 0, wxALL, gap);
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
