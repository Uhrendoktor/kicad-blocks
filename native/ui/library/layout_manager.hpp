#pragma once

namespace
{
/**
 * @brief Modeless native manager for one block's stored PCB layouts.
 *
 * @details Python owns the validated manifest transaction. This dialog owns
 * only copied display strings and stable row indexes; every button routes a
 * fresh command to the editor-scoped Python service, which re-resolves the
 * selected block and its revision before writing.
 */
struct LayoutManagerDialog final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxListCtrl> rows;
    wxWeakRef<wxChoice> implementation;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> remove;
    wxWeakRef<wxButton> make_default;
    wxWeakRef<wxButton> assign;
    Send send;

    explicit LayoutManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "PCB layouts",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.layout-manager");
        window->SetMinSize(parent->FromDIP(wxSize(640, 300)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
        rows->SetToolTip("Double-click a layout to open it in PCB Editor.");
        rows->SetName("kicad.blocks.layout-manager.rows");
        rows->Bind(wxEVT_SIZE, [list = rows](wxSizeEvent& event) {
            if (list)
                fit_columns(*list.get(), {"Layout", "Available to", "PCB file"});
            event.Skip();
        });
        rows->InsertColumn(0, "Layout", wxLIST_FORMAT_LEFT, window->FromDIP(190));
        rows->InsertColumn(1, "Available to", wxLIST_FORMAT_LEFT, window->FromDIP(220));
        rows->InsertColumn(2, "PCB file", wxLIST_FORMAT_LEFT, window->FromDIP(330));
        body->Add(rows.get(), 1, wxEXPAND | wxTOP | wxLEFT | wxRIGHT, gap);

        auto make_button = [&](wxSizer* target, const char* label, const char* name, auto click) {
            auto* control = new wxButton(window, wxID_ANY, wxString::FromUTF8(label));
            control->SetName(name);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return control;
        };

        auto* actions = new wxBoxSizer(wxHORIZONTAL);
        make_button(actions, "Add layout…", "kicad.blocks.layout-manager.add", [emit = send] {
            emit("manage-layout-add", "");
        });
        auto open_selected = [emit = send, list = rows] {
            if (auto* control = list.get()) {
                const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
                if (index != wxNOT_FOUND)
                    emit("manage-layout-open", std::to_string(index));
            }
        };
        open = make_button(actions, "Open PCB", "kicad.blocks.layout-manager.open", open_selected);
        rows->Bind(wxEVT_LIST_ITEM_ACTIVATED, [open_selected](wxListEvent&) { open_selected(); });
        const wxWeakRef<wxListCtrl> rows_for_remove = rows;
        remove = make_button(actions, "Remove", "kicad.blocks.layout-manager.remove",
                             [emit = send, rows_for_remove] {
            auto* control = rows_for_remove.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-remove", std::to_string(index));
        });
        const wxWeakRef<wxListCtrl> rows_for_default = rows;
        make_default = make_button(actions, "Set default", "kicad.blocks.layout-manager.default",
                                   [emit = send, rows_for_default] {
            auto* control = rows_for_default.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-default", std::to_string(index));
        });
        body->Add(actions, 0, wxEXPAND | wxALL, gap);

        auto* assignment = new wxBoxSizer(wxHORIZONTAL);
        assignment->Add(new wxStaticText(window, wxID_ANY, "Assign to implementation"),
                        0, wxALIGN_CENTER_VERTICAL);
        implementation = new wxChoice(window, wxID_ANY);
        implementation->SetName("kicad.blocks.layout-manager.implementation");
        implementation->SetMinSize(window->FromDIP(wxSize(110, -1)));
        assignment->Add(implementation.get(), 1, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
        const wxWeakRef<wxListCtrl> rows_for_assign = rows;
        const wxWeakRef<wxChoice> implementation_for_assign = implementation;
        assign = make_button(assignment, "Assign", "kicad.blocks.layout-manager.assign",
                             [emit = send, rows_for_assign, implementation_for_assign] {
            auto* list = rows_for_assign.get();
            auto* choice = implementation_for_assign.get();
            if (!list || !choice || choice->GetSelection() == wxNOT_FOUND)
                return;
            const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-assign", std::to_string(index));
        });
        body->Add(assignment, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        auto* footer = new wxBoxSizer(wxHORIZONTAL);
        footer->AddStretchSpacer();
        const wxWeakRef<wxDialog> dialog_for_close = window;
        make_button(footer, "Close", "kicad.blocks.layout-manager.close",
                    [emit = send, dialog_for_close] {
            if (auto* control = dialog_for_close.get())
                control->Hide();
            emit("manage-layout-close", "");
        });
        body->Add(footer, 0, wxEXPAND | wxALL, gap);

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(780, 430)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("manage-layout-close", "");
            event.Veto();
        });

        const wxWeakRef<wxListCtrl> rows_for_actions = rows;
        const wxWeakRef<wxChoice> implementation_for_actions = implementation;
        const wxWeakRef<wxButton> remove_for_actions = remove;
        const wxWeakRef<wxButton> default_for_actions = make_default;
        const wxWeakRef<wxButton> assign_for_actions = assign;
        auto refresh_action_states = [rows_for_actions, implementation_for_actions, open_button = open,
                                      remove_for_actions, default_for_actions, assign_for_actions] {
            auto* list = rows_for_actions.get();
            auto* choice = implementation_for_actions.get();
            const bool has_selection = list &&
                list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED) != wxNOT_FOUND;
            const bool can_assign = has_selection && choice && choice->GetSelection() != wxNOT_FOUND;
            if (auto* control = open_button.get())
                control->Enable(has_selection);
            if (auto* control = remove_for_actions.get())
                control->Enable(has_selection);
            if (auto* control = default_for_actions.get())
                control->Enable(has_selection);
            if (auto* control = assign_for_actions.get())
                control->Enable(can_assign);
        };
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });
        implementation->Bind(wxEVT_CHOICE, [refresh_action_states](wxCommandEvent&) {
            refresh_action_states();
        });
        refresh_action_states();
    }

    ~LayoutManagerDialog() { destroy(); }

    bool alive() const noexcept { return dialog.get() != nullptr; }

    int selected_index() const
    {
        const auto* control = rows.get();
        if (!control)
            return -1;
        const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        return index == wxNOT_FOUND ? -1 : static_cast<int>(index);
    }

    std::string implementation_value() const
    {
        const auto* control = implementation.get();
        if (!control || control->GetSelection() == wxNOT_FOUND)
            return {};
        return control->GetStringSelection().ToStdString(wxConvUTF8);
    }

    void refresh_actions()
    {
        const bool selected = selected_index() >= 0;
        if (auto* control = open.get())
            control->Enable(selected);
        if (auto* control = remove.get())
            control->Enable(selected);
        if (auto* control = make_default.get())
            control->Enable(selected);
        if (auto* control = assign.get())
            control->Enable(selected && !implementation_value().empty());
    }

    void update(const std::vector<LayoutRow>& values, const Strings& implementations,
                int selected = -1)
    {
        auto* list = rows.get();
        if (!list)
            return;
        list->DeleteAllItems();
        for (size_t index = 0; index < values.size(); ++index) {
            const auto& row = values[index];
            auto name = std::get<0>(row);
            if (std::get<3>(row))
                name += " (default)";
            const long item = list->InsertItem(
                static_cast<long>(index), wxString::FromUTF8(name)
            );
            list->SetItem(item, 1, wxString::FromUTF8(std::get<1>(row)));
            list->SetItem(item, 2, wxString::FromUTF8(std::get<2>(row)));
        }
        fit_columns(*list, {"Layout", "Available to", "PCB file"});
        if (auto* control = implementation.get())
            fill(*control, implementations, implementations.empty() ? -1 : 0);
        if (selected >= 0 && selected < static_cast<int>(values.size()))
            list->SetItemState(selected, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        refresh_actions();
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
