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
    wxWeakRef<wxPanel> panel;
    wxWeakRef<wxSearchCtrl> search;
    wxWeakRef<wxSearchCtrl> library_filter;
    wxWeakRef<LibraryNavigator> navigator;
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
            kua::editor_frame_handle frame, kua::window_handle token) : panel(parent)
    {
        const auto gap = parent->FromDIP(7);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* columns = new wxBoxSizer(wxHORIZONTAL);
        auto* left = new wxBoxSizer(wxVERTICAL);
        auto* right = new wxBoxSizer(wxVERTICAL);
        left->SetMinSize(parent->FromDIP(wxSize(215, -1)));
        right->SetMinSize(parent->FromDIP(wxSize(355, -1)));
        columns->Add(left, 4, wxEXPAND | wxRIGHT, gap);
        columns->Add(right, 5, wxEXPAND);

        auto row = [&] {
            auto* s = new wxBoxSizer(wxHORIZONTAL);
            body->Add(s, 0, wxEXPAND | wxALL, gap);
            return s;
        };
        auto button = [&](wxSizer* s, const char* text, const char* tip, auto click) {
            auto* b = new wxButton(parent, wxID_ANY, wxString::FromUTF8(text), wxDefaultPosition, wxDefaultSize);
            b->SetToolTip(tip);
            b->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            s->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };

        navigator = new LibraryNavigator(parent, send);
        search = navigator->search;
        library_filter = navigator->filter;
        left->Add(navigator.get(), 1, wxEXPAND);
        parent->Bind(wxEVT_CHAR_HOOK, [filter = search](wxKeyEvent& event) {
            if (filter && event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'F') {
                filter->SetFocus();
                filter->SelectAll();
            } else {
                event.Skip();
            }
        });
        summary = new CatalogDetails(parent, send);
        preview = std::make_unique<Preview>(host, frame, token, parent, left, right, summary.get(), gap);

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
        libraries->SetBitmap(wxArtProvider::GetBitmap(wxART_FOLDER_OPEN, wxART_BUTTON));
        libraries->SetMinSize(parent->FromDIP(wxSize(121, 36)));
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
        manage->SetMinSize(parent->FromDIP(wxSize(96, 36)));
        actions->Add(manage.get(), 0, wxALIGN_CENTER_VERTICAL);
        auto* refresh = new wxBitmapButton(parent, wxID_ANY, wxArtProvider::GetBitmap(wxART_REFRESH, wxART_BUTTON),
                                            wxDefaultPosition, parent->FromDIP(wxSize(38, 36)));
        refresh->SetToolTip("Reload libraries");
        refresh->SetName("Refresh libraries");
        refresh->Bind(wxEVT_BUTTON, [send](wxCommandEvent&) { send("refresh", ""); });
        actions->Add(refresh, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
        actions->Add(new wxStaticLine(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxLI_VERTICAL),
                     0, wxEXPAND | wxLEFT | wxTOP | wxBOTTOM, gap);
        auto* create = button(actions, "Create block…", "Create from the current sheet or selection", [send] { send("create-block", ""); });
        create->SetName("kicad.blocks.create");
        create->SetBitmap(wxArtProvider::GetBitmap(wxART_NEW, wxART_BUTTON));
        create->SetBitmapMargins(parent->FromDIP(6), 0);
        create->SetMinSize(wxSize(create->GetTextExtent(create->GetLabelText()).x + parent->FromDIP(66),
                                  parent->FromDIP(36)));
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));
        place->SetMinSize(parent->FromDIP(wxSize(128, 36)));
        body->Add(new wxStaticLine(parent), 0, wxEXPAND);
        body->Add(columns, 1, wxEXPAND | wxALL, gap);

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(590, 420)));
        parent->Layout();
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
