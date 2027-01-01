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
    wxString selection;
    const int gap;

    void show_all()
    {
        const auto& [title, intro, groups] = content;
        std::vector<Strings> rows;
        if (!intro.empty())
            rows.push_back({"Block", "Description", intro});
        for (const auto& [section, entries] : groups)
            for (const auto& [key, value] : entries)
                rows.push_back({section, key, value});
        const auto lines = wxSplit(selection, '\n', 0);
        for (size_t i = 1; i < lines.size(); ++i) {
            const auto& line = lines[i];
            if (line.empty())
                continue;
            const auto split = line.Find(": ");
            rows.push_back({lines[0].ToStdString(wxConvUTF8),
                            split == wxNOT_FOUND ? "Selection" : line.Left(split).ToStdString(wxConvUTF8),
                            (split == wxNOT_FOUND ? line : line.Mid(split + 2)).ToStdString(wxConvUTF8)});
        }
        manage_rows(wxGetTopLevelParent(this), "Block details — " + title,
                    {"Section", "Field", "Value"}, rows, {}, 0);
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

    }

    void selection_info(const std::string& value)
    {
        selection = wxString::FromUTF8(value);
    }

    void render(const CatalogInfo& info)
    {
        if (content == info)
            return;
        content = info;
        auto* body = GetSizer();
        body->Clear(true);
        const auto& groups = std::get<2>(content);
        if (!groups.empty()) {
            auto* all = new wxButton(this, wxID_ANY, wxString::FromUTF8("Full details…"),
                                     wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
            all->SetMinSize(FromDIP(wxSize(98, 31)));
            all->SetName("kicad.blocks.details.open");
            all->SetToolTip("Read and copy full values, paths and KiCad selection IDs");
            all->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { show_all(); });
            body->Add(all, 0, wxALIGN_RIGHT | wxALL, gap);
        }
        for (const auto& [section, entries] : groups) {
            if (entries.empty())
                continue;
            body->Add(new wxStaticLine(this), 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
            body->Add(label(section, true), 0, wxEXPAND | wxALL, gap);
            for (const auto& [name, value] : entries) {
                auto* row = new wxBoxSizer(wxHORIZONTAL);
                row->Add(label(name), 2, wxEXPAND | wxRIGHT, gap);
                row->Add(label(value), 3, wxEXPAND);
                body->Add(row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
            }
        }
        Layout();
        FitInside();
        Scroll(0, 0);
    }
};
} // namespace
