#pragma once

#include <wx/clipbrd.h>
#include <wx/dataobj.h>
#include <wx/scrolwin.h>
#include <wx/statline.h>

// Native, selectable values for both the catalog inspector and Symbol Properties.
namespace
{
class Facts final : public wxScrolledWindow
{
    const int gap;
    wxBoxSizer* body;
    wxString plain;
    std::vector<std::pair<wxStaticText*, wxString>> paragraphs;

    void wrap()
    {
        for (const auto& [label, text] : paragraphs) {
            label->SetLabelText(text);
            label->Wrap(std::max(FromDIP(120), GetClientSize().x - 5 * gap));
        }
    }

  public:
    explicit Facts(wxWindow* parent)
        : wxScrolledWindow(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxVSCROLL | wxTAB_TRAVERSAL),
          gap(FromDIP(6)), body(new wxBoxSizer(wxVERTICAL))
    {
        SetBackgroundColour(wxSystemSettings::GetColour(wxSYS_COLOUR_WINDOW));
        SetScrollRate(0, FromDIP(14));
        SetMinSize(FromDIP(wxSize(190, 110)));
        SetSizer(body);
        Bind(wxEVT_SIZE, [this](wxSizeEvent& event) {
            wrap();
            event.Skip();
        });
    }

    void clear()
    {
        paragraphs.clear();
        plain.clear();
        body->Clear(true);
    }

    void heading(const wxString& text, bool large = false)
    {
        if (!body->IsEmpty()) {
            body->AddSpacer(gap);
            body->Add(new wxStaticLine(this), 0, wxEXPAND | wxLEFT | wxRIGHT, gap * 2);
            plain += "\n";
        }
        auto* label = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        label->SetFont(large ? GetFont().Bold().Larger() : GetFont().Bold());
        label->SetLabelText(text);
        label->SetToolTip(text);
        body->Add(label, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, 2 * gap);
        body->AddSpacer(gap);
        plain += text + "\n";
    }

    void paragraph(const wxString& text)
    {
        auto* description = new wxStaticText(this, wxID_ANY, {});
        paragraphs.emplace_back(description, text);
        body->Add(description, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 2 * gap);
        plain += text + "\n";
    }

    void field(const wxString& name, const wxString& value, const wxString& key = {})
    {
        auto* row = new wxBoxSizer(wxHORIZONTAL);
        auto* label = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        label->SetLabelText(name);
        label->SetToolTip(key.empty() ? name : key);
        label->SetMinSize(wxSize(FromDIP(50), label->GetCharHeight() + gap));
        row->Add(label, 2, wxALIGN_CENTER_VERTICAL | wxRIGHT, gap);
        auto* data = new wxTextCtrl(this, wxID_ANY, value, wxDefaultPosition, wxDefaultSize,
                                    wxTE_READONLY | wxBORDER_NONE);
        data->SetName(key.empty() ? name : key);
        data->SetBackgroundColour(GetBackgroundColour());
        data->SetToolTip(key.empty() ? value : key + "\n" + value);
        data->SetMinSize(wxSize(FromDIP(60), data->GetCharHeight() + gap));
        data->ShowPosition(0);
        data->Bind(wxEVT_LEFT_DCLICK, [data](wxMouseEvent&) { data->SelectAll(); });
        row->Add(data, 3, wxALIGN_CENTER_VERTICAL);
        body->Add(row, 0, wxEXPAND | wxLEFT | wxRIGHT, 2 * gap);
        plain += name + "\t" + value + "\n";
    }

    void finish()
    {
        body->AddSpacer(2 * gap);
        wrap();
        Layout();
        FitInside();
        Scroll(0, 0);
    }

    void copy() const
    {
        wxClipboardLocker lock;
        if (!lock)
            return;
        wxTheClipboard->SetData(new wxTextDataObject(plain));
    }
};
} // namespace
