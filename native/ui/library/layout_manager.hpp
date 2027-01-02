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
    wxWeakRef<blocks_ui::ActionMenu> assign;
    std::shared_ptr<std::string> implementation = std::make_shared<std::string>();
    std::function<void()> refresh_actions;
    Send send;

    explicit LayoutManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "PCB layouts",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.layout-manager");
        window->SetMinSize(parent->FromDIP(wxSize(575, 190)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
        // A report control can cache the width of all columns as its best size.
        // Let the sizer shrink the viewport and keep the footer within the dialog.
        rows->SetMinSize(window->FromDIP(wxSize(120, 80)));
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

        bind_row_tools(rows.get());
        auto* actions = new wxBoxSizer(wxHORIZONTAL);
        auto* add = new wxButton(window, wxID_ANY, wxString::FromUTF8("Add layout…"));
        add->SetName("kicad.blocks.layout-manager.add");
        add->Bind(wxEVT_BUTTON, [emit = send](wxCommandEvent&) { emit("manage-layout-add", ""); });
        actions->Add(add, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        auto dispatch = [emit = send, list = rows](const std::string& action, const std::string&) {
            if (auto* control = list.get()) {
                const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
                if (index != wxNOT_FOUND)
                    emit(action, std::to_string(index));
            }
        };
        auto* open = new wxButton(window, wxID_ANY, "Open PCB");
        open->SetName("kicad.blocks.layout-manager.open");
        open->Bind(wxEVT_BUTTON, [dispatch](wxCommandEvent&) { dispatch("manage-layout-open", ""); });
        rows->Bind(wxEVT_LIST_ITEM_ACTIVATED, [dispatch](wxListEvent&) { dispatch("manage-layout-open", ""); });
        actions->Add(open, 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        assign = new blocks_ui::ActionMenu(window, "kicad.blocks.layout-manager.assign", "Assign to",
            [dispatch, value = implementation](const std::string& name, const std::string&) {
                *value = name;
                dispatch("manage-layout-assign", "");
            });
        assign->SetToolTip("Choose the implementation that will use this layout");
        actions->Add(assign.get(), 0, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        auto* more = new blocks_ui::ActionMenu(window, "kicad.blocks.layout-manager.more", "More", dispatch);
        more->add("manage-layout-default", "Set default");
        more->add("manage-layout-remove", "Remove…");
        actions->Add(more, 0, wxALIGN_CENTER_VERTICAL);
        actions->AddStretchSpacer();
        auto* close = new wxButton(window, wxID_CLOSE);
        close->SetName("kicad.blocks.layout-manager.close");
        close->Bind(wxEVT_BUTTON, [window, emit = send](wxCommandEvent&) {
            window->Hide();
            emit("manage-layout-close", "");
        });
        actions->Add(close, 0, wxALIGN_CENTER_VERTICAL);
        body->Add(actions, 0, wxEXPAND | wxALL, gap);

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(705, 255)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("manage-layout-close", "");
            event.Veto();
        });

        refresh_actions = [list = rows, menu = assign, open = wxWeakRef<wxButton>(open),
                           more = wxWeakRef<blocks_ui::ActionMenu>(more)] {
            if (!list || !menu || !open || !more)
                return;
            const bool selected = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED) != wxNOT_FOUND;
            open->Enable(selected);
            more->Enable(selected);
            menu->Enable(selected && menu->items().GetMenuItemCount());
        };
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh = refresh_actions](wxListEvent&) { refresh(); });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh = refresh_actions](wxListEvent&) { refresh(); });
        refresh_actions();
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

    std::string implementation_value() const { return *implementation; }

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
        implementation->clear();
        if (assign) {
            assign->reset();
            for (const auto& name : implementations) {
                wxString label = wxString::FromUTF8(name);
                label.Replace("&", "&&");
                assign->add(name, label.ToStdString(wxConvUTF8));
            }
        }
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
