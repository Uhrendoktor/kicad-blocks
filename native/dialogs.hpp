#pragma once

// Dialogs stay parented to the invoking editor. Python sees only stable
// field keys and copied values, including the IDs behind choice labels.
#include <wx/gauge.h>
#include <wx/scrolwin.h>

namespace
{
std::optional<Values> edit_form(wxWindow* owner, const std::string& title, const std::string& intro,
                                const std::vector<Field>& fields, const Values& initial,
                                const std::string& accept)
{
    if (!owner || owner->IsBeingDeleted())
        return {};
    wxDialog dialog(owner, wxID_ANY, wxString::FromUTF8(title), wxDefaultPosition, wxDefaultSize,
                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
    const int gap = dialog.FromDIP(8);
    auto* body = new wxBoxSizer(wxVERTICAL);
    auto* scroll = new wxScrolledWindow(&dialog, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                        wxVSCROLL | wxTAB_TRAVERSAL);
    scroll->SetScrollRate(0, gap);
    auto* contents = new wxBoxSizer(wxVERTICAL);
    auto* instructions = new wxStaticText(scroll, wxID_ANY, wxEmptyString);
    instructions->SetLabelText(wxString::FromUTF8(intro));
    instructions->Wrap(dialog.FromDIP(480));
    contents->Add(instructions, 0, wxEXPAND | wxBOTTOM, gap);
    auto* grid = new wxFlexGridSizer(2, gap, gap);
    grid->AddGrowableCol(1);
    std::map<std::string, std::function<std::string()>> read;
    for (const auto& [key, label, tip, options] : fields) {
        auto* name = new wxStaticText(scroll, wxID_ANY, wxEmptyString);
        name->SetLabelText(wxString::FromUTF8(label));
        name->Wrap(dialog.FromDIP(178));
        grid->Add(name, 0, wxALIGN_CENTER_VERTICAL);
        auto it = initial.find(key);
        const auto value = it == initial.end() ? std::string{} : it->second;
        wxWindow* control;
        if (options.empty()) {
            auto* text = new wxTextCtrl(scroll, wxID_ANY, wxString::FromUTF8(value));
            read[key] = [text] { return text->GetValue().ToStdString(wxConvUTF8); };
            control = text;
        } else {
            auto* choice = new wxChoice(scroll, wxID_ANY);
            Strings keys;
            for (const auto& [id, caption] : options) {
                choice->Append(wxString::FromUTF8(caption));
                if (id == value)
                    choice->SetSelection(static_cast<int>(keys.size()));
                keys.push_back(id);
            }
            read[key] = [choice, keys] {
                const int index = choice->GetSelection();
                return index == wxNOT_FOUND ? std::string{} : keys.at(index);
            };
            control = choice;
        }
        control->SetMinSize(dialog.FromDIP(wxSize(140, -1)));
        control->SetName(wxString::FromUTF8(key));
        control->SetToolTip(wxString::FromUTF8(tip));
        grid->Add(control, 1, wxEXPAND);
    }
    contents->Add(grid, 0, wxEXPAND);
    scroll->SetSizer(contents);
    body->Add(scroll, 1, wxEXPAND | wxALL, gap * 2);
    auto* buttons = dialog.CreateSeparatedButtonSizer(wxOK | wxCANCEL);
    dialog.FindWindow(wxID_OK)->SetLabel(wxString::FromUTF8(accept));
    body->Add(buttons, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
    dialog.SetSizer(body);
    dialog.SetSize(dialog.FromDIP(wxSize(570, 460)));
    dialog.CentreOnParent();
    if (dialog.ShowModal() != wxID_OK)
        return {};
    Values values;
    for (const auto& [key, get] : read)
        values[key] = get();
    return values;
}

class Results final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxGauge> busy;
    wxWeakRef<wxTextCtrl> text;

  public:
    void update(wxWindow* owner, const std::string& message, bool running)
    {
        if (!owner || owner->IsBeingDeleted() || (!dialog && message.empty()))
            return;
        if (!dialog) {
            auto* window = new wxDialog(owner, wxID_ANY, "Blocks activity", wxDefaultPosition,
                                        owner->FromDIP(wxSize(520, 325)), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
            window->SetName("kicad.blocks.activity");
            dialog = window;
            auto* body = new wxBoxSizer(wxVERTICAL);
            busy = new wxGauge(window, wxID_ANY, 100);
            text = new wxTextCtrl(window, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                  wxTE_MULTILINE | wxTE_READONLY);
            const int gap = window->FromDIP(8);
            body->Add(busy.get(), 0, wxEXPAND | wxALL, gap);
            body->Add(text.get(), 1, wxEXPAND | wxALL, gap);
            auto* close = new wxButton(window, wxID_CLOSE);
            close->Bind(wxEVT_BUTTON, [window](wxCommandEvent&) { window->Hide(); });
            body->Add(close, 0, wxALIGN_RIGHT | wxALL, gap);
            window->SetSizer(body);
            window->CentreOnParent();
        }
        busy->Show(running);
        if (running)
            busy->Pulse();
        if (!message.empty()) {
            text->AppendText(wxString::FromUTF8(message) + "\n\n");
            dialog->Show();
        }
        dialog->Layout();
    }

    ~Results()
    {
        if (dialog && !dialog->IsBeingDeleted())
            dialog->Destroy();
    }
};
} // namespace
