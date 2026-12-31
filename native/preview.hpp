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
    std::array<wxWeakRef<wxPanel>, 3> holders;
    std::array<wxWeakRef<wxStaticText>, 3> notices;
    wxWeakRef<wxButton> fit, minus, plus;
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

    void controls(bool enabled)
    {
        for (auto* button : {fit.get(), minus.get(), plus.get()}) {
            button->Show(enabled);
            button->Enable(enabled);
        }
    }

    void message(const wxString& text)
    {
        const int index = selector->GetSelection();
        auto* notice = notices.at(index).get();
        notice->SetLabelText(text);
        notice->Wrap(std::max(180, holders[index]->GetClientSize().x - 40));
        notice->Show();
        holders[index]->Layout();
        controls(false);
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
        const bool circuit = !identity.empty() && index == 1 && !assets[1].empty();
        const bool board = !identity.empty() && index == 2 && !assets[2].empty();
        circuitRow->ShowItems(circuit);
        boardRow->ShowItems(board);
        for (auto& page : pages)
            if (page.window)
                page.window->Hide();
        if (index < 0 || index >= 3 || identity.empty()) {
            summary->render(details);

            controls(false);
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
                return message("This KUA host has no preview API. Install the matching preview-enabled build.");
            auto created = client.create(parent, kind);
            if (created.status == kua::preview_create_status::unsupported)
                return message("This KiCad module has no GAL preview factory. Build the matching Eeschema and PCB Editor modules with the KUA preview overlay.");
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
            page.source = source;
            (void)page.widget->fit();
        }
        notices[index]->Hide();
        page.window->Show();
        holders[index]->Layout();
        controls(true);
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

    void choose(wxCommandEvent& event)
    {
        if (event.GetEventObject() == variants.get())
            selector->ChangeSelection(1);
        if (event.GetEventObject() == layouts.get())
            selector->ChangeSelection(2);
        show();
    }

    void camera(wxCommandEvent& event)
    {
        const int index = selector->GetSelection();
        if (index < 0 || index >= 3 || !pages[index].window || !pages[index].widget)
            return;
        auto& view = *pages[index].widget;
        if (event.GetEventObject() == fit.get()) {
            pages[index].autoFit = true;
            (void)view.fit();
        } else if (auto viewport = view.viewport()) {
            pages[index].autoFit = false;
            viewport->scale *= event.GetEventObject() == plus.get() ? 1.25 : 0.8;
            (void)view.set_viewport(*viewport);
        }
    }

  public:
    Preview(const KUA_HostApi* api, kua::editor_frame_handle frame, kua::window_handle token,
            wxPanel* owner, wxBoxSizer* body, CatalogDetails* info, int gap)
        : host(api), client(api, frame), parent(token), panel(owner), summary(info)
    {
        Bind(wxEVT_TIMER, &Preview::fit_visible, this, fitTimer.GetId());
        auto* toolbar = new wxBoxSizer(wxHORIZONTAL);
        title = new wxStaticText(owner, wxID_ANY, "Block", wxDefaultPosition, wxDefaultSize,
                                 wxST_ELLIPSIZE_END | wxST_NO_AUTORESIZE);
        title->SetFont(title->GetFont().Bold().Larger());
        title->SetMinSize(owner->FromDIP(wxSize(110, 28)));
        toolbar->Add(title.get(), 1, wxALIGN_CENTER_VERTICAL);
        auto button = [&](const char* label, const char* tip) {
            auto* b = new wxButton(owner, wxID_ANY, label, wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
            b->SetMinSize(owner->FromDIP(wxSize(36, -1)));
            b->SetToolTip(tip);
            b->SetName(tip);
            b->Bind(wxEVT_BUTTON, &Preview::camera, this);
            toolbar->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };
        minus = button("-", "Zoom out");
        plus = button("+", "Zoom in");
        fit = button("Fit", "Fit preview");
        controls(false);
        body->Add(toolbar, 0, wxEXPAND | wxBOTTOM, gap);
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

    void bind(wxChoice* variant, wxChoice* layout, wxBoxSizer* circuits, wxBoxSizer* boards)
    {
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
        if (selector)
            selector->Unbind(wxEVT_NOTEBOOK_PAGE_CHANGED, &Preview::changed, this);
        for (auto& page : pages)
            page.clear();
    }
};
} // namespace
