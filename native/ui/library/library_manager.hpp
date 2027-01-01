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
    wxWeakRef<wxButton> change;
    wxWeakRef<wxButton> unregister;
    wxWeakRef<wxButton> dependencies;
    wxWeakRef<wxButton> make_default;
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
        window->SetMinSize(parent->FromDIP(wxSize(680, 320)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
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

        auto* path = new wxTextCtrl(window, wxID_ANY, wxEmptyString, wxDefaultPosition,
                                    wxDefaultSize, wxTE_READONLY);
        path->SetName("kicad.blocks.library-manager.path");
        path->SetHint("Select a library to copy its folder path");
        body->Add(path, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, gap);

        auto make_button = [&](wxSizer* target, const char* label, const char* name, auto click) {
            auto* control = new wxButton(window, wxID_ANY, wxString::FromUTF8(label));
            control->SetName(name);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return control;
        };

        auto* add_actions = new wxBoxSizer(wxHORIZONTAL);
        make_button(add_actions, "Add library…", "kicad.blocks.library-manager.add",
                    [emit = send] { emit("library-add", ""); });
        make_button(add_actions, "Create library…", "kicad.blocks.library-manager.create",
                    [emit = send] { emit("library-create", ""); });
        make_button(add_actions, "Add from Git…", "kicad.blocks.library-manager.git",
                    [emit = send] { emit("library-git", ""); });
        const wxWeakRef<wxListCtrl> library_rows = rows;
        dependencies = make_button(add_actions, "Dependencies…", "kicad.blocks.library-manager.dependencies",
                                   [emit = send, library_rows] {
            auto* control = library_rows.get();
            if (!control)
                return;
            const auto index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-dependencies", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        dependencies->SetToolTip("Edit local and Git dependencies or check required versions");
        body->Add(add_actions, 0, wxEXPAND | wxALL, gap);

        auto* selected_actions = new wxBoxSizer(wxHORIZONTAL);
        const wxWeakRef<wxListCtrl> rows_for_change = rows;
        change = make_button(selected_actions, "Change folder",
                             "kicad.blocks.library-manager.change",
                             [emit = send, rows_for_change] {
            auto* control = rows_for_change.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-change", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        const wxWeakRef<wxListCtrl> rows_for_remove = rows;
        unregister = make_button(selected_actions, "Unregister",
                                 "kicad.blocks.library-manager.unregister",
                                 [emit = send, rows_for_remove] {
            auto* control = rows_for_remove.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-remove", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        unregister->SetToolTip("Remove the library from this list and keep its files");
        const wxWeakRef<wxListCtrl> rows_for_default = rows;
        make_default = make_button(selected_actions, "Set default",
                                   "kicad.blocks.library-manager.default",
                                   [emit = send, rows_for_default] {
            auto* control = rows_for_default.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-default", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        const wxWeakRef<wxDialog> dialog_for_close = window;
        selected_actions->AddStretchSpacer();
        make_button(selected_actions, "Close", "kicad.blocks.library-manager.close",
                    [emit = send, dialog_for_close] {
            if (auto* control = dialog_for_close.get())
                control->Hide();
            emit("library-close", "");
        });
        body->Add(selected_actions, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(880, 425)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("library-close", "");
            event.Veto();
        });

        const wxWeakRef<wxListCtrl> rows_for_actions = rows;
        const wxWeakRef<wxButton> change_for_actions = change;
        const wxWeakRef<wxButton> unregister_for_actions = unregister;
        const wxWeakRef<wxButton> default_for_actions = make_default;
        const auto row_permissions = permissions;
        const auto deps_button = dependencies;
        refresh_action_states = [row_permissions, rows_for_actions, change_for_actions, deps_button,
                                  unregister_for_actions, default_for_actions, folder = wxWeakRef<wxTextCtrl>(path)] {
            auto* control = rows_for_actions.get();
            const long index = control
                ? control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED)
                : wxNOT_FOUND;
            const bool valid = index != wxNOT_FOUND && index >= 0 &&
                               static_cast<size_t>(index) < row_permissions->size();
            const auto flags = valid ? (*row_permissions)[static_cast<size_t>(index)]
                                     : std::tuple<bool, bool, bool>{false, false, false};
            if (auto* value = folder.get()) {
                value->ChangeValue(valid ? control->GetItemText(index, 4) : wxString{});
                value->ShowPosition(0);
            }
            if (auto* button = deps_button.get())
                button->Enable(valid);
            if (auto* button = change_for_actions.get())
                button->Enable(std::get<0>(flags));
            if (auto* button = unregister_for_actions.get())
                button->Enable(std::get<1>(flags));
            if (auto* button = default_for_actions.get())
                button->Enable(std::get<2>(flags));
        };
        rows->Bind(wxEVT_LIST_ITEM_ACTIVATED, [emit = send, library_rows](wxListEvent& event) {
            if (auto* control = library_rows.get())
                emit("library-dependencies", control->GetItemText(event.GetIndex(), 4).ToStdString(wxConvUTF8));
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
