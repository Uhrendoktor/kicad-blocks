#pragma once

#include <wx/scrolwin.h>
#include <wx/statline.h>

namespace
{
using CatalogInfo = std::tuple<std::string, std::string, std::vector<DetailGroup>>;

// Keep descriptions, labels and values distinct. In particular, never infer
// headings from the spelling or line wrapping of a user's block description.
class CatalogDetails final : public wxScrolledWindow
{
    CatalogInfo content;
    wxString selection;
    const int gap;
    Send send;

    wxStaticText* label(const std::string& value, bool bold = false)
    {
        auto* text = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        if (bold)
            text->SetFont(GetFont().Bold());
        text->SetLabelText(wxString::FromUTF8(value));
        text->SetToolTip(wxString::FromUTF8(value));
        text->SetMinSize(wxSize(FromDIP(38), text->GetCharHeight() + FromDIP(2)));
        return text;
    }

  public:
    CatalogDetails(wxPanel* owner, const Send& dispatch)
        : wxScrolledWindow(owner, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxVSCROLL | wxBORDER_NONE),
          gap(FromDIP(7)), send(dispatch)
    {
        SetName("kicad.blocks.details");
        SetMinSize(FromDIP(wxSize(120, 75)));
        SetScrollRate(0, FromDIP(12));
        SetSizer(new wxBoxSizer(wxVERTICAL));

    }

    void show_all(const CatalogInfo& info)
    {
        const auto& [title, intro, groups] = info;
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

    void selection_info(const std::string& value)
    {
        selection = wxString::FromUTF8(value);
    }

    static wxButton* link(wxWindow* parent, const wxString& caption)
    {
        auto* button = new wxButton(parent, wxID_ANY, caption, wxDefaultPosition,
                                    wxDefaultSize, wxBU_EXACTFIT | wxBORDER_NONE);
        auto accent = wxSystemSettings::GetColour(wxSYS_COLOUR_HOTLIGHT);
        if (parent->GetBackgroundColour().GetLuminance() < 0.45 && accent.GetLuminance() < 0.65)
            accent = accent.ChangeLightness(145);
        else if (parent->GetBackgroundColour().GetLuminance() >= 0.45 && accent.GetLuminance() > 0.3)
            accent = accent.ChangeLightness(75);
        button->SetForegroundColour(accent);
        return button;
    }

    void render(const CatalogInfo& info)
    {
        if (content == info)
            return;
        content = info;
        auto* body = GetSizer();
        body->Clear(true);
        const auto& groups = std::get<2>(content);
        auto group = [&](const std::string& key) -> const Choices& {
            static const Choices empty;
            for (const auto& entry : groups)
                if (entry.first == key)
                    return entry.second;
            return empty;
        };
        auto heading = [&](const std::string& section, const char* text, const char* command) {
            auto* row = new wxBoxSizer(wxHORIZONTAL);
            row->Add(label(section, true), 1, wxALIGN_CENTER_VERTICAL);
            const auto caption = wxString::FromUTF8(text);
            auto* button = link(this, caption);
            button->SetMinSize(wxSize(button->GetTextExtent("Manage...").x + 3 * gap, FromDIP(26)));
            button->SetToolTip(wxString::FromUTF8(section) + " — " + caption);
            button->SetName("kicad.blocks.details." + wxString::FromUTF8(command));
            button->Bind(wxEVT_BUTTON, [dispatch = send, command](wxCommandEvent&) { dispatch(command, ""); });
            row->Add(button, 0, wxLEFT, gap);
            body->Add(row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, gap);
        };
        const auto& numbers = group("Pin numbers");
        const auto& types = group("Parameter types");
        for (const auto& [section, entries] : groups) {
            if (entries.empty())
                continue;
            const bool pins = section.rfind("Connections", 0) == 0;
            const bool parameters = section == "Parameter defaults";
            if (pins)
                heading(section, "Facade…", "edit-facade");
            else if (parameters)
                heading(section, "Edit…", "manage-parameters");
            else if (section == "Schematics")
                heading(section, "Manage…", "manage-implementations");
            else if (section == "PCB layouts")
                heading(section, "Manage…", "manage-layouts");
            else if (section.rfind("Profiles", 0) == 0)
                heading(section, "Edit…", "manage-profiles");
            else
                continue; // IDs, paths and validation metadata remain available in Full details.
            for (size_t i = 0; i < entries.size(); ++i) {
                const auto& [name, value] = entries[i];
                auto* row = new wxBoxSizer(wxHORIZONTAL);
                auto* key = new wxBoxSizer(wxHORIZONTAL);
                if (pins && i < numbers.size()) {
                    auto* number = label(numbers[i].first);
                    number->SetFont(GetFont().Bold());
                    key->Add(number, 0, wxALIGN_CENTER_VERTICAL);
                }
                key->Add(label(name), 1, wxALIGN_CENTER_VERTICAL);
                row->Add(key, 2, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
                row->Add(label(value), parameters ? 1 : 3, wxALIGN_CENTER_VERTICAL);
                if (parameters) {
                    auto* type = label(i < types.size() ? types[i].second : "");
                    row->Add(type, 2, wxALIGN_CENTER_VERTICAL);
                }
                body->Add(row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
            }
            body->Add(new wxStaticLine(this), 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
        }
        Layout();
        FitInside();
        Scroll(0, 0);
    }
};
} // namespace
