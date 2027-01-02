#pragma once

namespace
{
/**
 * @brief Modeless native manager for registered block-library roots.
 *
 * @details Python owns settings persistence and the existing repository rules.
 * The dialog displays copied rows and sends stable absolute folder paths back
 * to the per-editor Python service; row indexes are never used as identity.
 */
struct LibraryManagerDialog final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxListCtrl> rows;
    std::shared_ptr<std::vector<std::tuple<bool, bool, bool>>> permissions =
        std::make_shared<std::vector<std::tuple<bool, bool, bool>>>();
    std::function<void()> refresh_action_states;
    Send send;

    explicit LibraryManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "Block libraries",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.library-manager");
        window->SetMinSize(parent->FromDIP(wxSize(575, 190)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
        // A report control can cache the width of all columns as its best size.
        // Let the sizer shrink the viewport and keep the footer within the dialog.
        rows->SetMinSize(window->FromDIP(wxSize(120, 80)));
        rows->SetToolTip("Double-click a library to manage its dependencies.");
        rows->SetName("kicad.blocks.library-manager.rows");
        rows->Bind(wxEVT_SIZE, [list = rows](wxSizeEvent& event) {
            if (list)
                fit_columns(*list.get(), {"Library", "Version", "Blocks", "Use", "Registered folder"});
            event.Skip();
        });
        rows->InsertColumn(0, "Library", wxLIST_FORMAT_LEFT, window->FromDIP(170));
        rows->InsertColumn(1, "Version", wxLIST_FORMAT_LEFT, window->FromDIP(90));
        rows->InsertColumn(2, "Blocks", wxLIST_FORMAT_RIGHT, window->FromDIP(70));
        rows->InsertColumn(3, "Use", wxLIST_FORMAT_LEFT, window->FromDIP(145));
        rows->InsertColumn(4, "Registered folder", wxLIST_FORMAT_LEFT, window->FromDIP(390));
        body->Add(rows.get(), 1, wxEXPAND | wxTOP | wxLEFT | wxRIGHT, gap);

        bind_row_tools(rows.get());
        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        auto* add = new blocks_ui::ActionMenu(window, "kicad.blocks.library-manager.add", "Add library", send);
        add->add("library-add", "Existing folder…");
        add->add("library-git", "Add from Git…");
        add->separator();
        add->add("library-create", "Create library…");
        tools->Add(add, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);

        auto dispatch = [emit = send, list = rows](const std::string& action, const std::string&) {
            if (auto* control = list.get()) {
                const auto index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
                if (index != wxNOT_FOUND)
                    emit(action, control->GetItemText(index, 4).ToStdString(wxConvUTF8));
            }
        };
        auto* deps = new wxButton(window, wxID_ANY, wxString::FromUTF8("Dependencies…"));
        deps->SetName("kicad.blocks.library-manager.dependencies");
        deps->SetToolTip("Edit local and Git dependencies or check required versions");
        deps->Bind(wxEVT_BUTTON, [dispatch](wxCommandEvent&) { dispatch("library-dependencies", ""); });
        tools->Add(deps, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        auto* more = new blocks_ui::ActionMenu(window, "kicad.blocks.library-manager.more", "More", dispatch);
        more->add("library-default", "Set default");
        more->add("library-change", "Change folder…");
        more->separator();
        more->add("library-remove", "Unregister…");
        tools->Add(more, 0, wxALIGN_CENTER_VERTICAL);
        tools->AddStretchSpacer();
        auto* close = new wxButton(window, wxID_CLOSE);
        close->SetName("kicad.blocks.library-manager.close");
        close->Bind(wxEVT_BUTTON, [window, emit = send](wxCommandEvent&) {
            window->Hide();
            emit("library-close", "");
        });
        tools->Add(close, 0, wxALIGN_CENTER_VERTICAL);
        body->Add(tools, 0, wxEXPAND | wxALL, gap);
        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(820, 260)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("library-close", "");
            event.Veto();
        });

        refresh_action_states = [list = rows, flags = permissions, deps = wxWeakRef<wxButton>(deps),
                                 more = wxWeakRef<blocks_ui::ActionMenu>(more)] {
            if (!list || !deps || !more)
                return;
            const auto index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            const bool valid = index >= 0 && static_cast<size_t>(index) < flags->size();
            deps->Enable(valid);
            const auto [change, remove, set] = valid ? flags->at(index) : std::make_tuple(false, false, false);
            more->enable("library-change", change);
            more->enable("library-remove", remove);
            more->enable("library-default", set);
            more->Enable(change || remove || set);
        };
        rows->Bind(wxEVT_LIST_ITEM_ACTIVATED, [dispatch](wxListEvent&) {
            dispatch("library-dependencies", "");
        });
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh = refresh_action_states](wxListEvent&) {
            refresh();
        });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh = refresh_action_states](wxListEvent&) {
            refresh();
        });
        refresh_action_states();
    }

    ~LibraryManagerDialog() { destroy(); }

    bool alive() const noexcept { return dialog.get() != nullptr; }

    std::string selected_path() const
    {
        const auto* control = rows.get();
        if (!control)
            return {};
        const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        return index == wxNOT_FOUND
                   ? std::string{}
                   : control->GetItemText(index, 4).ToStdString(wxConvUTF8);
    }

    void update(const std::vector<LibraryRow>& values, const std::string& selected)
    {
        auto* control = rows.get();
        if (!control)
            return;
        control->DeleteAllItems();
        permissions->clear();
        permissions->reserve(values.size());
        for (size_t index = 0; index < values.size(); ++index) {
            const auto& row = values[index];
            const long item = control->InsertItem(
                static_cast<long>(index), wxString::FromUTF8(std::get<0>(row))
            );
            control->SetItem(item, 1, wxString::FromUTF8(std::get<1>(row)));
            control->SetItem(item, 2, wxString::FromUTF8(std::get<2>(row)));
            control->SetItem(item, 3, wxString::FromUTF8(std::get<3>(row)));
            control->SetItem(item, 4, wxString::FromUTF8(std::get<4>(row)));
            permissions->emplace_back(std::get<5>(row), std::get<6>(row), std::get<7>(row));
            if (std::get<4>(row) == selected)
                control->SetItemState(item, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        }
        fit_columns(*control, {"Library", "Version", "Blocks", "Use", "Registered folder"});
        if (refresh_action_states)
            refresh_action_states();
    }

    void show()
    {
        if (auto* control = dialog.get()) {
            control->Show();
            control->Raise();
        }
    }

    void hide()
    {
        if (auto* control = dialog.get())
            control->Hide();
    }

    void destroy()
    {
        if (auto* control = dialog.get()) {
            dialog = nullptr;
            control->Destroy();
        }
    }
};
} // namespace
