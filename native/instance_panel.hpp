// Included by the mixed extension. Only copied values enter this editor-owned
// child. Never reparent KiCad's grid, which relies on its direct panel parent.
#pragma once

#include <wx/combobox.h>
#include <wx/notebook.h>
#include <wx/scrolwin.h>
#include <wx/stattext.h>
#include <wx/wrapsizer.h>

namespace
{
using Values = std::map<std::string, std::string>;
using Choices = std::vector<std::pair<std::string, std::string>>;
// Field key, accessible label, hint and (stable value, display label) pairs.
using Field = std::tuple<std::string, std::string, std::string, Choices>;

class InstancePanel final : public wxPanel
{
    struct Input {
        wxTextCtrl* text{};
        wxComboBox* combo{};
        Strings keys;

        std::string read() const
        {
            if (text)
                return text->GetValue().ToStdString(wxConvUTF8);
            int i = combo->GetSelection();
            if (i != wxNOT_FOUND && combo->GetValue() == combo->GetString(i))
                return keys.at(i);
            return combo->GetValue().ToStdString(wxConvUTF8);
        }

        void set(const std::string& value)
        {
            if (text) {
                text->ChangeValue(wxString::FromUTF8(value));
                return;
            }
            for (size_t i = 0; i < keys.size(); ++i) {
                if (keys[i] == value) {
                    combo->SetSelection(static_cast<int>(i));
                    return;
                }
            }
            // An unknown saved selector must stay visible for repair.
            if (!combo->IsEditable()) {
                keys.push_back(value);
                combo->Append("Unknown · " + wxString::FromUTF8(value));
                combo->SetSelection(static_cast<int>(keys.size() - 1));
            } else {
                combo->ChangeValue(wxString::FromUTF8(value));
            }
        }
    };

    Send send;
    wxNotebook* book;
    wxScrolledWindow* form;
    wxScrolledWindow* details;
    wxStaticText* heading;
    wxStaticText* status;
    wxButton* apply;
    wxButton* revert;
    wxButton* open;
    wxButton* update;
    wxButton* refresh;
    std::map<std::string, Input> inputs;
    bool filling = false;
    bool writable = true;

    wxButton* button(wxWindow* owner, wxSizer* row, const std::string& caption, const std::string& action)
    {
        auto* b = new wxButton(owner, wxID_ANY, wxString::FromUTF8(caption), wxDefaultPosition,
                               wxDefaultSize, wxBU_EXACTFIT);
        b->SetName("kicad.blocks." + wxString::FromUTF8(action));
        b->Bind(wxEVT_BUTTON, [emit = send, action](wxCommandEvent&) { emit(action, ""); });
        row->Add(b, 0, wxALL, FromDIP(2));
        return b;
    }

    wxScrolledWindow* page(const char* label)
    {
        auto* p = new wxScrolledWindow(book, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                       wxVSCROLL | wxTAB_TRAVERSAL);
        p->SetScrollRate(0, FromDIP(12));
        p->SetSizer(new wxBoxSizer(wxVERTICAL));
        book->AddPage(p, label);
        return p;
    }

  public:
    InstancePanel(wxWindow* parent, Send emit) : wxPanel(parent), send(std::move(emit))
    {
        SetName("kicad.blocks.instance");
        auto* body = new wxBoxSizer(wxVERTICAL);
        heading = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        heading->SetFont(GetFont().Bold());
        body->Add(heading, 0, wxEXPAND | wxALL, FromDIP(4));
        auto* actions = new wxWrapSizer();
        open = button(this, actions, "Open implementation", "open-implementation");
        update = button(this, actions, "Update…", "review");
        update->SetToolTip("Review changes to this facade from the project catalog");
        body->Add(actions, 0, wxEXPAND);
        book = new wxNotebook(this, wxID_ANY);
        form = page("Block");
        details = page("Details");
        body->Add(book, 1, wxEXPAND);
        status = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        body->Add(status, 0, wxEXPAND | wxALL, FromDIP(3));
        auto* footer = new wxWrapSizer();
        refresh = button(this, footer, "Refresh", "reread");
        revert = button(this, footer, "Revert", "revert");
        apply = button(this, footer, "Apply", "apply");
        body->Add(footer, 0, wxEXPAND);
        SetSizer(body);
        SetMinSize(FromDIP(wxSize(165, 205)));
    }

    void state(const std::string& message, bool dirty, bool busy)
    {
        status->SetLabelText(wxString::FromUTF8(message));
        status->SetToolTip(status->GetLabelText());
        status->Show(!message.empty());
        form->Enable(!busy && writable);
        details->Enable(!busy && !dirty);
        apply->Enable(!busy && dirty && writable);
        revert->Enable(!busy && dirty);
        refresh->Enable(!busy);
        open->Enable(!busy && !dirty);
        update->Enable(!busy && !dirty && writable);
        Layout();
    }

    void render(const std::string& title, const std::vector<Field>& fields, const Values& values,
                const Strings& info, const Choices& actions, bool editable)
    {
        filling = true;
        writable = editable;
        heading->SetLabelText(wxString::FromUTF8(title));
        heading->SetToolTip(heading->GetLabelText());
        inputs.clear();
        const int gap = FromDIP(5);
        auto* layout = form->GetSizer();
        layout->Clear(true);
        details->GetSizer()->Clear(true);
        for (const auto& [key, label, tip, options] : fields) {
            auto* name = new wxStaticText(form, wxID_ANY, wxString::FromUTF8(label));
            layout->Add(name, 0, wxLEFT | wxTOP, gap);
            auto& field = inputs[key];
            wxWindow* control;
            auto changed = [this, id = key](wxCommandEvent&) {
                if (!filling)
                    send("draft", id);
            };
            if (options.empty()) {
                field.text = new wxTextCtrl(form, wxID_ANY);
                field.text->Bind(wxEVT_TEXT, changed);
                control = field.text;
            } else {
                bool expression = key == "KB_VARIANT";
                field.combo = new wxComboBox(form, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                            0, nullptr, expression ? wxCB_DROPDOWN : wxCB_READONLY);
                for (const auto& [value, display] : options) {
                    field.keys.push_back(value);
                    field.combo->Append(wxString::FromUTF8(display));
                }
                field.combo->Bind(expression ? wxEVT_TEXT : wxEVT_COMBOBOX, changed);
                control = field.combo;
            }
            control->SetName(wxString::FromUTF8(key));
            control->SetToolTip(wxString::FromUTF8(tip));
            field.set(values.at(key));
            layout->Add(control, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        }
        if (fields.empty())
            layout->Add(new wxStaticText(form, wxID_ANY, "No configurable fields"), 0, wxALL, gap);
        auto* more = details->GetSizer();
        auto* tools = new wxWrapSizer();
        for (const auto& [key, label] : actions)
            button(details, tools, label, key);
        more->Add(tools, 0, wxEXPAND);
        for (const auto& line : info) {
            auto* text = new wxStaticText(details, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
            text->SetLabelText(wxString::FromUTF8(line));
            text->SetToolTip(wxString::FromUTF8(line));
            more->Add(text, 0, wxEXPAND | wxALL, gap);
        }
        for (auto* p : {form, details}) {
            p->Layout();
            p->FitInside();
            p->Scroll(0, 0);
        }
        filling = false;
    }

    Values values() const
    {
        Values values;
        for (const auto& [key, input] : inputs)
            values.emplace(key, input.read());
        return values;
    }

    void set_values(const Values& values)
    {
        filling = true;
        for (const auto& [key, value] : values)
            if (auto it = inputs.find(key); it != inputs.end() && it->second.read() != value)
                it->second.set(value);
        filling = false;
    }

    void focus()
    {
        book->SetSelection(0);
        if (!form->GetChildren().empty())
            form->SetFocus();
        else
            open->SetFocus();
    }
};
} // namespace
