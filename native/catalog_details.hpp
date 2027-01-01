#pragma once

#include <wx/scrolwin.h>
#include <wx/statline.h>

namespace
{
using DetailGroup = std::pair<std::string, Choices>;
using CatalogInfo = std::tuple<std::string, std::string, std::vector<DetailGroup>>;

// Keep descriptions, labels and values distinct. In particular, never infer
// headings from the spelling or line wrapping of a user's block description.
class CatalogDetails final : public wxScrolledWindow
{
    CatalogInfo content;
    wxStaticText* description = nullptr;
    wxTextCtrl* context = nullptr;
    wxString selection;
    int wrapped = -1;
    const int gap;

    void show_all()
    {
        const auto& [title, intro, groups] = content;
        wxString full = wxString::FromUTF8(title + "\n" + intro);
        std::vector<std::pair<long, long>> headings{{0, static_cast<long>(wxString::FromUTF8(title).size())}};
        for (const auto& [section, entries] : groups) {
            auto start = static_cast<long>(full.size()) + 2;
            full += "\n\n" + wxString::FromUTF8(section);
            headings.emplace_back(start, full.size());
            for (const auto& [name, value] : entries)
                full += "\n" + wxString::FromUTF8(name + "   " + value);
        }
        full += "\n\n" + selection;
        wxDialog dialog(wxGetTopLevelParent(this), wxID_ANY, wxString::FromUTF8("Block details — " + title),
                        wxDefaultPosition, FromDIP(wxSize(625, 490)), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* text = new wxTextCtrl(&dialog, wxID_ANY, full, wxDefaultPosition, wxDefaultSize,
                                    wxTE_READONLY | wxTE_MULTILINE | wxTE_BESTWRAP | wxTE_RICH2);
        wxTextAttr bold;
        bold.SetFontWeight(wxFONTWEIGHT_BOLD);
        for (auto [start, end] : headings)
            text->SetStyle(start, end, bold);
        text->SetName("kicad.blocks.details.full");
        text->SetMargins(FromDIP(8), FromDIP(6));
        text->ShowPosition(0);
        body->Add(text, 1, wxALL | wxEXPAND, gap);
        body->Add(dialog.CreateSeparatedButtonSizer(wxCLOSE), 0, wxLEFT | wxRIGHT | wxBOTTOM | wxEXPAND, gap);
        dialog.FindWindow(wxID_CLOSE)->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { dialog.EndModal(wxID_CLOSE); });
        dialog.SetSizer(body);
        dialog.CentreOnParent();
        dialog.ShowModal();
    }

    void wrap()
    {
        const int width = GetClientSize().x - 2 * gap;
        if (!description || width < 50 || width == wrapped)
            return;
        wrapped = width;
        description->SetLabelText(wxString::FromUTF8(std::get<1>(content)));
        description->Wrap(width);
        Layout();
        FitInside();
    }

    wxStaticText* label(const std::string& value, bool bold = false)
    {
        auto* text = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        if (bold)
            text->SetFont(GetFont().Bold());
        text->SetLabelText(wxString::FromUTF8(value));
        text->SetToolTip(wxString::FromUTF8(value));
        return text;
    }

  public:
    explicit CatalogDetails(wxPanel* owner)
        : wxScrolledWindow(owner, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxVSCROLL | wxBORDER_NONE),
          gap(FromDIP(8))
    {
        SetName("kicad.blocks.details");
        SetMinSize(FromDIP(wxSize(120, 75)));
        SetScrollRate(0, FromDIP(12));
        SetSizer(new wxBoxSizer(wxVERTICAL));
        Bind(wxEVT_SIZE, [this](wxSizeEvent& event) { wrap(); event.Skip(); });
    }

    void selection_info(const std::string& value)
    {
        selection = wxString::FromUTF8(value);
        if (context && context->GetValue() != selection)
            context->ChangeValue(selection);
    }

    void render(const CatalogInfo& info)
    {
        if (content == info)
            return;
        content = info;
        description = nullptr;
        context = nullptr;
        wrapped = -1;
        auto* body = GetSizer();
        body->Clear(true);
        const auto& [title, intro, groups] = content;
        auto* heading = new wxBoxSizer(wxHORIZONTAL);
        heading->Add(label(groups.empty() ? title : "Block information", true), 1, wxALIGN_CENTER_VERTICAL);
        if (!groups.empty()) {
            auto* all = new wxButton(this, wxID_ANY, wxString::FromUTF8("Full details…"),
                                     wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
            all->SetMinSize(FromDIP(wxSize(98, 31)));
            all->SetName("kicad.blocks.details.open");
            all->SetToolTip("Read and copy full values, paths and KiCad selection IDs");
            all->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { show_all(); });
            heading->Add(all, 0, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        }
        body->Add(heading, 0, wxEXPAND | wxALL, gap);
        if (!intro.empty()) {
            description = new wxStaticText(this, wxID_ANY, {});
            body->Add(description, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        }
        for (const auto& [section, entries] : groups) {
            if (entries.empty())
                continue;
            body->Add(new wxStaticLine(this), 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
            body->Add(label(section, true), 0, wxEXPAND | wxALL, gap);
            auto* table = new wxFlexGridSizer(2, gap / 2, gap);
            table->AddGrowableCol(0, 1);
            table->AddGrowableCol(1, 1);
            for (const auto& [name, value] : entries) {
                table->Add(label(name), 0, wxEXPAND);
                table->Add(label(value), 0, wxEXPAND);
            }
            body->Add(table, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        }
        if (!groups.empty()) {
            // Identifiers remain available to copy, below the catalog data.
            context = new wxTextCtrl(this, wxID_ANY, selection, wxDefaultPosition,
                                     FromDIP(wxSize(100, 92)), wxTE_READONLY | wxTE_MULTILINE);
            context->SetName("kicad.blocks.selection");
            body->Add(context, 0, wxEXPAND | wxALL, gap);
        }
        wrap();
        Layout();
        FitInside();
        Scroll(0, 0);
    }
};
} // namespace
