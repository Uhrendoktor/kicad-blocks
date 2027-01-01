#pragma once

#include <wx/clipbrd.h>
#include <wx/dataobj.h>

namespace
{
// Keep long cells available without printing a second copy of every column.
class FieldStrip final : public wxPanel
{
    wxChoice* field;
    wxStaticText* value;
    wxButton* copy;
    Strings cells;

    void display()
    {
        const int index = field->GetSelection();
        wxString text;
        if (index >= 0 && static_cast<size_t>(index) < cells.size())
            text = wxString::FromUTF8(cells[index]);
        value->SetLabelText(text);
        value->SetToolTip(text);
        copy->Enable(!text.empty());
        field->Enable(!cells.empty());
        Layout();
    }

  public:
    FieldStrip(wxWindow* parent, const Strings& columns, int selected = 0) : wxPanel(parent)
    {
        auto* body = new wxBoxSizer(wxHORIZONTAL);
        const int gap = FromDIP(7);
        field = new wxChoice(this, wxID_ANY);
        for (const auto& column : columns)
            field->Append(wxString::FromUTF8(column));
        field->SetSelection(selected);
        field->SetToolTip("Choose a column to inspect or copy");
        field->Bind(wxEVT_CHOICE, [this](wxCommandEvent&) { display(); });
        body->Add(field, 0, wxALIGN_CENTER_VERTICAL);
        value = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                 wxST_ELLIPSIZE_MIDDLE | wxST_NO_AUTORESIZE);
        value->SetName("kicad.blocks.manager.detail");
        value->SetMinSize(wxSize(FromDIP(50), GetCharHeight() + gap));
        body->Add(value, 1, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, gap);
        copy = new wxButton(this, wxID_COPY);
        copy->SetToolTip("Copy the full cell value");
        copy->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
            wxClipboardLocker lock;
            if (!lock || cells.empty())
                return;
            wxTheClipboard->SetData(new wxTextDataObject(wxString::FromUTF8(cells.at(field->GetSelection()))));
        });
        body->Add(copy, 0, wxALIGN_CENTER_VERTICAL);
        SetSizer(body);
        display();
    }

    void select(const Strings& row)
    {
        cells = row;
        display();
    }
};
} // namespace
