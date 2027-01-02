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
        wxDialog dialog(wxGetTopLevelParent(this), wxID_ANY, wxString::FromUTF8("Block details — " + title),
                        wxDefaultPosition, wxDefaultSize, wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* search = new wxSearchCtrl(&dialog, wxID_ANY);
        search->SetName("kicad.blocks.details.search");
        search->SetDescriptiveText("Search pins, settings, files and IDs");
        search->ShowCancelButton(true);
        body->Add(search, 0, wxEXPAND | wxALL, gap);
        auto* content_row = new wxBoxSizer(wxHORIZONTAL);
        auto* sections = new wxListBox(&dialog, wxID_ANY);
        sections->SetName("kicad.blocks.details.sections");
        sections->SetMinSize(FromDIP(wxSize(148, 120)));
        auto* facts = new Facts(&dialog);
        facts->SetName("kicad.blocks.details.values");
        content_row->Add(sections, 0, wxEXPAND | wxRIGHT, gap);
        content_row->Add(facts, 1, wxEXPAND);
        body->Add(content_row, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);
        auto* footer = new wxBoxSizer(wxHORIZONTAL);
        auto* copy = new wxButton(&dialog, wxID_COPY, "Copy section");
        copy->Bind(wxEVT_BUTTON, [facts](wxCommandEvent&) { facts->copy(); });
        footer->Add(copy);
        footer->AddStretchSpacer();
        auto* close = new wxButton(&dialog, wxID_CLOSE);
        close->Bind(wxEVT_BUTTON, [&dialog](wxCommandEvent&) { dialog.EndModal(wxID_CLOSE); });
        footer->Add(close);
        body->Add(footer, 0, wxEXPAND | wxALL, gap);
        dialog.SetSizer(body);
        dialog.SetMinSize(FromDIP(wxSize(490, 300)));
        dialog.SetClientSize(FromDIP(wxSize(700, 435)));

        // Pair related facts by their source order. The stable raw identifiers
        // stay searchable, even when the displayed parameter label is friendly.
        std::vector<DetailGroup> pages;
        auto lookup = [&](const std::string& section) -> const Choices& {
            static const Choices empty;
            for (const auto& entry : groups)
                if (entry.first == section)
                    return entry.second;
            return empty;
        };
        const auto& numbers = lookup("Pin numbers");
        const auto& types = lookup("Parameter types");
        for (const auto& [section, entries] : groups) {
            if (section == "Pin numbers" || section == "Parameter types")
                continue;
            auto& page = pages.emplace_back(section, entries);
            if (section.rfind("Connections", 0) == 0) {
                for (size_t i = 0; i < entries.size() && i < numbers.size(); ++i)
                    page.second[i].first = numbers[i].first + "   " + entries[i].first;
            } else if (section == "Parameter defaults") {
                page.first = "Parameters";
            }
        }
        const auto lines = wxSplit(selection, '\n', 0);
        Choices selected;
        for (size_t i = 1; i < lines.size(); ++i) {
            const auto& line = lines[i];
            if (line.empty())
                continue;
            const auto split = line.Find(": ");
            selected.emplace_back(split == wxNOT_FOUND ? "Selection" : line.Left(split).ToStdString(wxConvUTF8),
                                  (split == wxNOT_FOUND ? line : line.Mid(split + 2)).ToStdString(wxConvUTF8));
        }
        if (!selected.empty())
            pages.emplace_back("KiCad selection", std::move(selected));
        sections->Append("Overview");
        for (const auto& [section, entries] : pages)
            sections->Append(wxString::FromUTF8(section));
        sections->SetSelection(0);
        auto render = [&] {
            const wxString query = search->GetValue().Strip(wxString::both).Lower();
            const auto matches = [&](const std::string& text) {
                return wxString::FromUTF8(text).Lower().Contains(query);
            };
            const int index = sections->GetSelection();
            const bool filtering = !query.empty();
            sections->Enable(!filtering);
            copy->SetLabel(filtering ? "Copy matches" : "Copy section");
            wxWindowUpdateLocker lock(facts);
            facts->clear();
            bool found = false;
            if (filtering ? matches(title) || matches(intro) : index == 0) {
                facts->heading(wxString::FromUTF8(title), true);
                if (!intro.empty())
                    facts->paragraph(wxString::FromUTF8(intro));
                found = true;
            }
            for (size_t i = 0; i < pages.size(); ++i) {
                const auto& [section, entries] = pages[i];
                const bool overview = index == 0 && section != "Source" && section != "KiCad selection";
                if (!filtering && !overview && index != static_cast<int>(i + 1))
                    continue;
                bool first = true;
                for (size_t j = 0; j < entries.size(); ++j) {
                    const auto& [key, value] = entries[j];
                    const bool param = section == "Parameters" && j < types.size();
                    if (filtering && !matches(section) && !matches(key) && !matches(value) &&
                        !(param && (matches(types[j].first) || matches(types[j].second))))
                        continue;
                    if (first)
                        facts->heading(wxString::FromUTF8(section));
                    first = false;
                    found = true;
                    if (param) {
                        const auto& [identifier, description] = types[j];
                        facts->field(wxString::FromUTF8(key + " (" + description.substr(0, description.find(" · ")) + ")"),
                                     wxString::FromUTF8(value), wxString::FromUTF8(identifier));
                        const auto split = description.find(" · ");
                        if (split != std::string::npos)
                            facts->paragraph(wxString::FromUTF8(description.substr(split + std::string(" · ").size())));
                    } else {
                        facts->field(wxString::FromUTF8(key), wxString::FromUTF8(value));
                    }
                }
            }
            copy->Enable(found);
            if (!found)
                facts->heading("No matches");
            facts->finish();
            dialog.Layout();
        };
        search->Bind(wxEVT_TEXT, [&](wxCommandEvent&) { render(); });
        sections->Bind(wxEVT_LISTBOX, [&](wxCommandEvent&) { render(); });
        dialog.Bind(wxEVT_CHAR_HOOK, [search](wxKeyEvent& event) {
            if (event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'F') {
                search->SetFocus();
                search->SelectAll();
            } else {
                event.Skip();
            }
        });
        render();
        dialog.CentreOnParent();
        dialog.ShowModal();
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
