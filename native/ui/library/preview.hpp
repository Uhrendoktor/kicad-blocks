// One lazy set of editor-owned GAL views per browser. The independent camera
// and sheet chooser survive switching between the three kinds of preview.
#pragma once

#include <kicad_unstable_api/preview_client.hpp>
#include <array>
#include <optional>
#include <wx/timer.h>
#include <wx/weakref.h>

namespace
{
// (symbol library / project, symbol name / snapshot, validation error)
using Asset = std::tuple<std::string, std::string, std::string>;
using Assets = std::vector<Asset>;

class Preview final : public wxEvtHandler
{
    struct Page {
        wxWeakRef<wxWindow> window;
        std::optional<kua::preview_widget> widget;
        Asset source;
        bool autoFit = true;
        std::optional<kua::preview_viewport> beforeResize;

        void clear()
        {
            if (window) {
                window->Hide();
                if (auto* sizer = window->GetContainingSizer())
                    sizer->Detach(window.get());
            }
            window = nullptr;
            if (widget)
                (void)widget->destroy();
            widget.reset();
            autoFit = true;
            beforeResize.reset();
        }
    };
    const KUA_HostApi* host;
    kua::preview_client client;
    kua::window_handle parent;
    wxWeakRef<wxPanel> panel;
    wxWeakRef<CatalogDetails> summary;
    wxWeakRef<wxChoice> variants, layouts;
    wxWeakRef<wxNotebook> selector;
    wxWeakRef<wxStaticText> title;
    wxWeakRef<wxButton> full_details;
    std::array<wxWeakRef<wxPanel>, 3> holders;
    std::array<wxWeakRef<wxStaticText>, 3> notices;
    wxWeakRef<wxStaticText> navigation, description, library, ports;
    wxBoxSizer* facadeRow = nullptr;
    wxBoxSizer* circuitRow = nullptr;
    wxBoxSizer* boardRow = nullptr;
    std::array<Page, 3> pages;
    wxTimer fitTimer{this};
    std::array<Assets, 3> assets;
    std::string identity;
    CatalogInfo details;

    // GTK allocates the GAL surface after the notebook's page-change
    // event. Fit the realized drawing area, and preserve manual zoom.
    void fit_visible(wxTimerEvent&)
    {
        const int index = selector ? selector->GetSelection() : -1;
        if (index < 0 || index >= 3)
            return;
        auto& page = pages[index];
        if (page.autoFit && page.widget && page.window && page.window->IsShownOnScreen())
            (void)page.widget->fit();
    }

    void resized(wxSizeEvent& event)
    {
        event.Skip();
        fitTimer.StartOnce(120);
    }



    Page* current(wxObject* sender)
    {
        const int index = selector ? selector->GetSelection() : -1;
        if (index < 0 || index >= 3)
            return nullptr;
        auto& page = pages[index];
        auto* window = wxDynamicCast(sender, wxWindow);
        if (!page.widget || !page.window || !window ||
            (page.window.get() != window && !page.window->IsDescendant(window)))
            return nullptr;
        return &page;
    }

    // KiCad's WX_VIEW_CONTROLS already handles wheel, modifiers, touchpads
    // and drag preferences. Observe input without consuming it or applying a
    // second transform. A pending initial fit must never undo a gesture.
    void navigate(wxEvent& event)
    {
        event.Skip();
        if (event.GetEventType() == wxEVT_MOTION && !static_cast<wxMouseEvent&>(event).Dragging())
            return;
        if (auto* page = current(event.GetEventObject())) {
            page->autoFit = false;
            page->beforeResize.reset();
        }
    }

    void reset_camera(wxEvent& event)
    {
        auto* page = current(event.GetEventObject());
        if (!page || (event.GetEventType() == wxEVT_CHAR_HOOK &&
                      static_cast<wxKeyEvent&>(event).GetKeyCode() != WXK_HOME)) {
            event.Skip();
            return;
        }
        page->autoFit = true;
        page->beforeResize.reset();
        (void)page->widget->fit();
    }

    void watch_canvas(wxWindow* window)
    {
        if (wxDynamicCast(window, wxChoice))
            return; // the sheet selector uses its own wheel and key events
        window->Bind(wxEVT_MOUSEWHEEL, &Preview::navigate, this);
        window->Bind(wxEVT_MOTION, &Preview::navigate, this);
        window->Bind(wxEVT_MAGNIFY, &Preview::navigate, this);
        window->Bind(wxEVT_GESTURE_PAN, &Preview::navigate, this);
        window->Bind(wxEVT_GESTURE_ZOOM, &Preview::navigate, this);
        window->Bind(wxEVT_LEFT_DCLICK, &Preview::reset_camera, this);
        window->Bind(wxEVT_CHAR_HOOK, &Preview::reset_camera, this);
        for (auto* child : window->GetChildren())
            watch_canvas(child);
    }

    void canvas_resized(wxSizeEvent& event)
    {
        event.Skip();
        // KiCad's symbol and schematic preview widgets perform their own
        // fit in onSize. Restore a user-chosen view after that handler.
        for (auto& page : pages) {
            if (page.window.get() != event.GetEventObject() || !page.widget || page.autoFit || page.beforeResize)
                continue;
            page.beforeResize = page.widget->viewport();
            if (page.beforeResize)
                CallAfter([&page] {
                    if (page.window && page.widget && !page.autoFit && page.beforeResize)
                        (void)page.widget->set_viewport(*page.beforeResize);
                    page.beforeResize.reset();
                });
        }
    }

    void message(const wxString& text)
    {
        const int index = selector->GetSelection();
        if (auto* view = pages.at(index).window.get())
            view->Hide();
        auto* notice = notices.at(index).get();
        notice->SetLabelText(text);
        notice->Wrap(std::max(180, holders[index]->GetClientSize().x - 40));
        notice->Show();
        holders[index]->Layout();

        panel->Layout();
    }

    void show()
    {
        if (!panel || !selector || !summary)
            return;
        const int index = selector->GetSelection();
        if (identity.empty() && index != 3) {
            selector->ChangeSelection(3);
        }
        title->SetLabelText(wxString::FromUTF8(std::get<0>(details)));
        title->SetToolTip(wxString::FromUTF8(std::get<0>(details)));
        const auto& groups = std::get<2>(details);
        navigation->Show(!identity.empty());
        full_details->Show(!identity.empty());
        size_t pins = 0;
        wxString pin_names, origin;
        for (const auto& [section, entries] : groups) {
            if (section.rfind("Connections", 0) == 0) {
                pins = entries.size();
                for (const auto& entry : entries) {
                    if (!pin_names.empty())
                        pin_names += wxString::FromUTF8("   ·   ");
                    pin_names += wxString::FromUTF8(entry.first);
                }
            } else if (section == "Source") {
                for (const auto& [key, value] : entries) {
                    if (key == "Library")
                        origin = wxString::FromUTF8(value);
                    if (key == "Version")
                        origin += wxString::FromUTF8("   ·   v" + value);
                }
            }
        }
        auto display = [](wxStaticText* line, const wxString& value) {
            line->SetLabelText(value);
            line->SetToolTip(value);
            line->Show(!value.empty());
        };
        display(library.get(), origin);
        display(ports.get(), pin_names);
        auto count = [](size_t n, const char* noun) {
            return std::to_string(n) + " " + noun + (n == 1 ? "" : "s");
        };
        navigation->SetLabelText(wxString::FromUTF8(count(pins, "pin") + "   " +
            count(assets[1].size(), "schematic") + "   " + count(assets[2].size(), "layout")));
        const auto intro = wxString::FromUTF8(std::get<1>(details));
        description->SetLabelText(intro);
        description->SetToolTip(intro);
        description->Show(!intro.empty());
        const bool circuit = !identity.empty() && index == 1 && !assets[1].empty();
        const bool board = !identity.empty() && index == 2 && !assets[2].empty();
        facadeRow->ShowItems(!identity.empty() && index == 0);
        circuitRow->ShowItems(circuit);
        boardRow->ShowItems(board);
        for (auto& page : pages)
            if (page.window && (index < 0 || index >= 3 || &page != &pages[index]))
                page.window->Hide();
        if (index < 0 || index >= 3 || identity.empty()) {
            summary->render(details);
            panel->Layout();
            return;
        }

        int choice = index == 1 ? variants->GetSelection() : index == 2 ? layouts->GetSelection() : 0;
        if (choice < 0 || static_cast<size_t>(choice) >= assets[index].size())
            return message(index == 2 ? "No PCB layout is stored for this block." : "Choose an implementation.");
        const auto& source = assets[index][choice];
        const auto& [library, item, error] = source;
        if (!error.empty())
            return message(wxString::FromUTF8(error));

        auto& page = pages[index];
        if (!page.window || source != page.source) {
            page.clear();
            const auto kind = index == 0 ? kua::preview_kind::symbol
                            : index == 1 ? kua::preview_kind::schematic : kua::preview_kind::pcb_layout;
            if (!client.available())
                return message("This KUA host has no preview API. Install the matching KUA proxies.");
            auto created = client.create(parent, kind);
            if (created.status == kua::preview_create_status::unsupported)
                return message("GAL previews are unavailable. Install both matching KUA proxies for this KiCad version.");
            if (!created.widget)
                return message("KiCad could not create the preview. Refresh to retry.");
            page.widget.emplace(std::move(*created.widget));
            auto* child = kua::borrowed_wx_window(host, page.widget->window().value()).get();
            if (!child || child->GetParent() != panel.get()) {
                page.clear();
                return message("KUA did not return a child of this browser.");
            }
            page.window = child;
            child->SetName("kicad.blocks.preview.canvas");
            if (!child->Reparent(holders[index].get())) {
                page.clear();
                return message("KiCad could not attach the drawing to this page.");
            }
            notices[index]->Hide();
            holders[index]->GetSizer()->Add(child, 1, wxEXPAND);
            child->Show();
            panel->Layout();
            holders[index]->Layout();
            child->Layout();

            // Load at the final native client size so the first fit is meaningful.
            const auto result = index == 0 ? page.widget->load(kua::symbol_preview_source{library, item})
                               : index == 1 ? page.widget->load(kua::schematic_preview_source{library, item})
                                            : page.widget->load(kua::pcb_layout_preview_source{library, item});
            if (result != kua::preview_status::applied) {
                page.clear();
                return message("Cannot load this preview. Check the source and refresh.\n\n" +
                               wxString::FromUTF8(item));
            }
            watch_canvas(child);
            child->Bind(wxEVT_SIZE, &Preview::canvas_resized, this);
            page.source = source;
            (void)page.widget->fit();
        }
        notices[index]->Hide();
        page.window->Show();
        holders[index]->Layout();

        panel->Layout();
        (void)page.widget->refresh();
        if (page.autoFit)
            fitTimer.StartOnce(120);
    }

    void changed(wxBookCtrlEvent& event)
    {
        event.Skip();
        if (event.GetEventObject() == selector.get())
            show();
    }

    void inspect(wxCommandEvent&)
    {
        if (summary && !identity.empty())
            summary->show_all(details);
    }

    void choose(wxCommandEvent& event)
    {
        if (event.GetEventObject() == variants.get())
            selector->ChangeSelection(1);
        if (event.GetEventObject() == layouts.get())
            selector->ChangeSelection(2);
        show();
    }

  public:
    Preview(const KUA_HostApi* api, kua::editor_frame_handle frame, kua::window_handle token,
            wxPanel* owner, wxBoxSizer* left, wxBoxSizer* body, CatalogDetails* info, int gap)
        : host(api), client(api, frame), parent(token), panel(owner), summary(info)
    {
        Bind(wxEVT_TIMER, &Preview::fit_visible, this, fitTimer.GetId());
        left->Add(new wxStaticLine(owner), 0, wxEXPAND | wxTOP | wxBOTTOM, gap);
        auto line = [owner, left](const char* name, bool heading = false) {
            auto* text = new wxStaticText(owner, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                          wxST_ELLIPSIZE_END | wxST_NO_AUTORESIZE);
            text->SetName(name);
            if (heading)
                text->SetFont(text->GetFont().Bold().Larger());
            text->SetMinSize(wxSize(owner->FromDIP(90), text->GetCharHeight() + owner->FromDIP(5)));
            if (!heading)
                left->Add(text, 0, wxEXPAND | wxLEFT | wxRIGHT, owner->FromDIP(4));
            return text;
        };
        auto* heading = new wxBoxSizer(wxHORIZONTAL);
        title = line("kicad.blocks.title", true);
        heading->Add(title.get(), 1, wxALIGN_CENTER_VERTICAL);
        full_details = CatalogDetails::link(owner, wxString::FromUTF8("Full details…"));
        full_details->SetName("kicad.blocks.details.open");
        full_details->SetToolTip("Search and copy values, paths and selection IDs");
        full_details->Bind(wxEVT_BUTTON, &Preview::inspect, this);
        heading->Add(full_details.get(), 0, wxALIGN_CENTER_VERTICAL);
        left->Add(heading, 0, wxEXPAND | wxLEFT, owner->FromDIP(4));
        description = line("kicad.blocks.description");
        library = line("kicad.blocks.library-version");
        ports = line("kicad.blocks.ports");
        navigation = line("kicad.blocks.navigation");
        navigation->SetToolTip("Use your KiCad mouse settings to zoom and pan. Double-click or press Home to fit.");
        selector = new wxNotebook(owner, wxID_ANY);
        selector->SetName("kicad.blocks.preview");
        const char* labels[] = {"Facade", "Schematic", "PCB", "Details"};
        for (size_t i = 0; i < holders.size(); ++i) {
            holders[i] = new wxPanel(selector.get());
            holders[i]->Bind(wxEVT_SIZE, &Preview::resized, this);
            auto* layout = new wxBoxSizer(wxVERTICAL);
            notices[i] = new wxStaticText(holders[i].get(), wxID_ANY, "", wxDefaultPosition,
                                          wxDefaultSize, wxST_NO_AUTORESIZE);
            layout->Add(notices[i].get(), 1, wxEXPAND | wxALL, gap * 2);
            holders[i]->SetSizer(layout);
            selector->AddPage(holders[i].get(), labels[i]);
        }
        info->Reparent(selector.get());
        selector->AddPage(info, labels[3]);
        selector->ChangeSelection(client.available() ? 0 : 3);
        selector->Bind(wxEVT_NOTEBOOK_PAGE_CHANGED, &Preview::changed, this);
        selector->SetMinSize(owner->FromDIP(wxSize(330, 170)));
        body->Add(selector.get(), 1, wxEXPAND);
    }

    void bind(wxChoice* variant, wxChoice* layout, wxBoxSizer* facade, wxBoxSizer* circuits, wxBoxSizer* boards)
    {
        facadeRow = facade;
        facadeRow->ShowItems(false);
        circuitRow = circuits;
        boardRow = boards;
        circuitRow->ShowItems(false);
        boardRow->ShowItems(false);
        variants = variant;
        layouts = layout;
        variant->Bind(wxEVT_CHOICE, &Preview::choose, this);
        layout->Bind(wxEVT_CHOICE, &Preview::choose, this);
    }

    void update(const std::string& key, const Asset& symbol, const Assets& circuits,
                const Assets& boards, const CatalogInfo& text, bool refresh)
    {
        if (!panel)
            return;
        if (identity != key || refresh)
            for (auto& page : pages)
                page.clear();
        if (identity.empty() && !key.empty() && client.available())
            selector->ChangeSelection(0);
        identity = key;
        assets = {Assets{symbol}, circuits, boards};
        details = text;
        show();
    }

    ~Preview() override
    {
        fitTimer.Stop();
        if (full_details)
            full_details->Unbind(wxEVT_BUTTON, &Preview::inspect, this);
        if (selector)
            selector->Unbind(wxEVT_NOTEBOOK_PAGE_CHANGED, &Preview::changed, this);
        for (auto& page : pages)
            page.clear();
    }
};
} // namespace
