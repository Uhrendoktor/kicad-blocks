#pragma once

namespace
{
/**
 * @brief Non-owning collection of controls hosted by one KUA-created wxPanel.
 *
 * @details KUA owns and tracks the panel through an opaque window handle.
 * This wrapper and its weak references do not own the panel or child controls.
 * Closing the AUI pane hides it; the editor reset path detaches and destroys it.
 */
struct Browser final : public wxEvtHandler
{
    Send dispatch;
    wxWeakRef<wxPanel> panel;
    wxWeakRef<wxSearchCtrl> search;
    struct BlockRow final : public wxClientData {
        explicit BlockRow(int row) : index(row) {}
        int index;
    };
    wxWeakRef<wxTreeListCtrl> records;
    bool updating = false;
    wxWeakRef<wxStaticText> result_count;
    wxWeakRef<CatalogDetails> summary;
    wxWeakRef<wxChoice> variants;
    wxWeakRef<wxChoice> layouts;
    wxWeakRef<wxButton> edit_facade;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> board;
    wxWeakRef<blocks_ui::ActionMenu> manage;
    wxWeakRef<wxButton> place;

    std::unique_ptr<Preview> preview;
    std::string selected_key;

    Browser(wxPanel* parent, const Send& send, const KUA_HostApi* host,
            kua::editor_frame_handle frame, kua::window_handle token) : dispatch(send), panel(parent)
    {
        const auto gap = parent->FromDIP(7);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* columns = new wxBoxSizer(wxHORIZONTAL);
        auto* left = new wxBoxSizer(wxVERTICAL);
        auto* right = new wxBoxSizer(wxVERTICAL);
        left->SetMinSize(parent->FromDIP(wxSize(215, -1)));
        right->SetMinSize(parent->FromDIP(wxSize(355, -1)));
        columns->Add(left, 2, wxEXPAND | wxRIGHT, gap);
        columns->Add(right, 3, wxEXPAND);
        body->Add(columns, 1, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, gap);
        auto row = [&] {
            auto* s = new wxBoxSizer(wxHORIZONTAL);
            body->Add(s, 0, wxEXPAND | wxALL, gap);
            return s;
        };
        auto button = [&](wxSizer* s, const char* text, const char* tip, auto click) {
            auto* b = new wxButton(parent, wxID_ANY, wxString::FromUTF8(text), wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
            b->SetToolTip(tip);
            b->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            s->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };

        search = new wxSearchCtrl(parent, wxID_ANY);
        search->SetName("kicad.blocks.search");
        search->SetDescriptiveText("Find blocks");
        search->ShowCancelButton(true);
        search->SetToolTip("Find a block, pin or parameter (Ctrl+F). Down moves to the results.");
        search->SetHelpText("Search blocks by name, pin or parameter. Press Down to browse results.");
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& e) {
            send("search", e.GetString().ToStdString(wxConvUTF8));
        });
        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        left->Add(tools, 0, wxEXPAND | wxBOTTOM, gap);
        tools->Add(search.get(), 1, wxALIGN_CENTER_VERTICAL);
        const auto icon = wxArtProvider::GetBitmap(wxART_REFRESH, wxART_BUTTON, parent->FromDIP(wxSize(16, 16)));
        wxButton* refresh = icon.IsOk()
            ? new wxBitmapButton(parent, wxID_ANY, icon, wxDefaultPosition, parent->FromDIP(wxSize(34, 34)))
            : new wxButton(parent, wxID_ANY, "Refresh", wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
        refresh->SetName("Refresh libraries");
        refresh->SetToolTip("Reload all registered libraries");
        refresh->Bind(wxEVT_BUTTON, [send](wxCommandEvent&) { send("refresh", ""); });
        tools->Add(refresh, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);

        result_count = new wxStaticText(parent, wxID_ANY, "0 blocks");
        result_count->SetName("kicad.blocks.result-count");
        tools->Add(result_count.get(), 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
        records = new wxTreeListCtrl(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxTL_SINGLE);
        records->SetName("kicad.blocks.records");
        records->AppendColumn("Library / Block", parent->FromDIP(159));
        records->AppendColumn("Description", parent->FromDIP(130));
        auto* view = records->GetDataView();
        view->SetRowHeight(view->GetTextExtent("pdI").y + parent->FromDIP(6));
        view->Bind(wxEVT_SIZE, [view](wxSizeEvent& event) {
            if (view->GetColumnCount() == 2) {
                auto* description = view->GetColumn(1);
                const bool compact = event.GetSize().x < view->FromDIP(310);
                if (description->IsHidden() != compact)
                    description->SetHidden(compact);
            }
            event.Skip();
        });
        records->SetToolTip("Enter or double-click to place");
        records->Bind(wxEVT_TREELIST_SELECTION_CHANGED, &Browser::on_selection, this);
        records->Bind(wxEVT_TREELIST_ITEM_ACTIVATED, &Browser::on_activate, this);
        parent->Bind(wxEVT_CHAR_HOOK, [filter = search, list = records](wxKeyEvent& event) {
            if (filter && event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'F') {
                filter->SetFocus();
                filter->SelectAll();
            } else if (filter && list && list->GetFirstItem().IsOk() && event.GetKeyCode() == WXK_DOWN &&
                       !event.HasAnyModifiers() && filter->HasFocus()) {
                list->GetDataView()->SetFocus();
            } else {
                event.Skip();
            }
        });
        records->SetMinSize(parent->FromDIP(wxSize(120, 55)));
        left->Add(records.get(), 1, wxEXPAND);
        summary = new CatalogDetails(parent);
        preview = std::make_unique<Preview>(host, frame, token, parent, right, summary.get(), gap);

        auto* assets = new wxBoxSizer(wxHORIZONTAL);
        assets->AddStretchSpacer();
        edit_facade = button(assets, "Edit facade", "Open the project symbol in KiCad's Symbol Editor", [send] {
            send("edit-facade", "");
        });
        edit_facade->SetName("kicad.blocks.edit-facade");
        edit_facade->SetMinSize(parent->FromDIP(wxSize(124, 31)));
        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        auto* facade = assets;
        assets = new wxBoxSizer(wxHORIZONTAL);
        variants = new wxChoice(parent, wxID_ANY);
        variants->SetName("kicad.blocks.variant");
        variants->SetMinSize(parent->FromDIP(wxSize(95, -1)));
        variants->SetToolTip("Circuit implementation to preview and open");
        assets->Add(variants.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> implementation_choice = variants;
        open = button(assets, "Open schematic", "Open the selected implementation", [implementation_choice, send] {
            auto* choice = implementation_choice.get();
            if (!choice)
                return;
            send("preview-implementation", std::to_string(choice->GetSelection()));
        });
        open->SetMinSize(parent->FromDIP(wxSize(132, 31)));
        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        auto* circuits = assets;
        assets = new wxBoxSizer(wxHORIZONTAL);
        layouts = new wxChoice(parent, wxID_ANY);
        layouts->SetName("kicad.blocks.layout");
        layouts->SetMinSize(parent->FromDIP(wxSize(95, -1)));
        layouts->SetToolTip("Stored PCB layout to preview and open");
        assets->Add(layouts.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> layout_choice = layouts;
        board = button(assets, "Open PCB", "Open the selected stored layout", [layout_choice, send] {
            if (auto* choice = layout_choice.get())
                send("layout", std::to_string(choice->GetSelection()));
        });

        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        board->SetMinSize(parent->FromDIP(wxSize(100, 31)));
        preview->bind(variants.get(), layouts.get(), facade, circuits, assets);

        auto* actions = row();
        auto* libraries = button(actions, "Libraries…", "Manage folders, Git sources and dependencies", [send] {
            send("libraries", "");
        });
        libraries->SetName("kicad.blocks.libraries");
        libraries->SetMinSize(parent->FromDIP(wxSize(98, 34)));
        actions->AddSpacer(gap);
        manage = new blocks_ui::ActionMenu(parent, "kicad.blocks.manage", "Manage", send);
        manage->SetToolTip("Library folders, implementations, PCB layouts, profiles and publishing");
        manage->add("libraries", "Libraries…");
        manage->separator();
        manage->add("edit-facade", "Edit facade in Symbol Editor…");
        manage->add("edit-facade-pins", "Facade pin table…");
        manage->add("manage-implementations", "Implementations…");
        manage->add("manage-layouts", "PCB layouts…");
        manage->add("manage-parameters", "Parameters…");
        manage->add("manage-profiles", "Profiles…");
        manage->separator();
        manage->add("publish", "Publish…");
        actions->Add(manage.get(), 0, wxALIGN_CENTER_VERTICAL);
        auto* create = button(actions, "Create block…", "Create from the current sheet or selection", [send] { send("create-block", ""); });
        create->SetMinSize(wxSize(create->GetTextExtent(create->GetLabelText()).x + parent->FromDIP(32),
                                  parent->FromDIP(34)));
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));
        place->SetMinSize(parent->FromDIP(wxSize(112, 31)));

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(590, 420)));
        parent->Layout();
    }

    void on_selection(wxTreeListEvent&)
    {
        if (updating || !records || !records->GetSelection().IsOk())
            return;
        auto* data = static_cast<BlockRow*>(records->GetItemData(records->GetSelection()));
        dispatch("select", std::to_string(data ? data->index : -1));
    }

    void on_activate(wxTreeListEvent& event)
    {
        if (records && event.GetItem().IsOk() && event.GetItem() == records->GetSelection() &&
            records->GetItemData(event.GetItem()) && place && place->IsEnabled())
            dispatch("place", "");
        else
            event.Skip();
    }

    /** @brief Whether the KUA-owned panel still has a live native window. */
    bool alive() const noexcept { return panel.get() != nullptr; }

    /** @brief Copy the search field's current UTF-8 query for Python-side filtering. */
    std::string search_text() const
    {
        const auto* control = search.get();
        return control ? control->GetValue().ToStdString(wxConvUTF8) : std::string{};
    }

    /** @brief Put keyboard focus in the search control when the pane is shown. */
    void focus_search() const
    {
        if (auto* control = search.get())
            control->SetFocus();
    }

    /** @brief Replace the visible block rows and apply the Python-selected row index. */
    void results(const Strings& labels, int index, const Strings& roots, const std::vector<int>& groups,
                 const Strings& descriptions)
    {
        if (!records || labels.size() != groups.size())
            return;
        wxWindowUpdateLocker lock(records.get());
        updating = true;
        records->DeleteAllItems();
        const auto top = records->GetRootItem();
        std::vector<wxTreeListItem> folders;
        for (const auto& root : roots) {
            const auto folder = records->AppendItem(top, wxString::FromUTF8(root));
            folders.push_back(folder);
        }
        wxTreeListItem target;
        for (size_t i = 0; i < labels.size(); ++i) {
            if (groups[i] < 0 || static_cast<size_t>(groups[i]) >= folders.size())
                continue;
            const auto item = records->AppendItem(folders[groups[i]], wxString::FromUTF8(labels[i]), -1, -1,
                                                  new BlockRow(static_cast<int>(i)));
            if (i < descriptions.size())
                records->SetItemText(item, 1, wxString::FromUTF8(descriptions[i]));
            if (static_cast<int>(i) == index)
                target = item;
        }
        for (const auto& folder : folders)
            records->Expand(folder);
        if (target.IsOk()) {
            records->Select(target);
            records->EnsureVisible(target);
        } else {
            records->UnselectAll();
        }
        updating = false;
        if (auto* count = result_count.get()) {
            const char* suffix = labels.size() == 1 ? " block" : " blocks";
            count->SetLabel(wxString::FromUTF8(std::to_string(labels.size()) + suffix));
            count->GetParent()->Layout();
        }
    }

    /**
     * @brief Show copied details and update implementation/layout choices.
     *
     * @details The Python service supplies display strings only. Selection
     * actions are resolved against its own current record snapshot.
     */
    void details(const Strings& implementations, const Strings& boards,
                 bool has_block, bool can_manage_profiles)
    {
        auto replace = [&](wxChoice* control, const Strings& labels) {
            if (!control)
                return;
            const auto previous = control->GetStringSelection();
            fill(*control, labels);
            if (!selected_key.empty() && !previous.empty())
                control->SetStringSelection(previous);
        };
        replace(variants.get(), implementations);
        replace(layouts.get(), boards.empty() ? Strings{"No PCB layout"} : boards);

        const bool has_implementations = !implementations.empty();
        const bool has_boards = !boards.empty();
        if (auto* control = variants.get())
            control->Enable(has_implementations);
        if (auto* control = layouts.get())
            control->Enable(has_boards);
        if (auto* control = open.get())
            control->Enable(has_implementations);
        if (auto* control = board.get())
            control->Enable(has_boards);
        if (edit_facade)
            edit_facade->Enable(has_block);
        if (manage) {
            manage->enable("edit-facade-pins", has_block);
            manage->enable("edit-facade", has_block);
            manage->enable("manage-implementations", has_block);
            manage->enable("manage-layouts", has_block);
            manage->enable("manage-parameters", has_block);
            manage->enable("manage-profiles", has_block && can_manage_profiles);
            manage->enable("publish", has_implementations);
        }
        if (place)
            place->Enable(has_implementations);
    }
};
} // namespace
