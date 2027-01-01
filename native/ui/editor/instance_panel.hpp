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
                combo->Append(wxString::FromUTF8("Unknown · " + value));
                combo->SetSelection(static_cast<int>(keys.size() - 1));
            } else {
                combo->ChangeValue(wxString::FromUTF8(value));
            }
        }
    };

    Send send;
    wxNotebook* book;
    wxScrolledWindow* form;
    wxTextCtrl* details;
    wxString reference;
    wxString information;
    blocks_ui::ActionMenu* commands;
    std::vector<std::pair<long, long>> sections;
    void show_information(const wxString& prefix = {})
    {
        const auto text = prefix + information;
        if (details->GetValue() == text)
            return;
        details->ChangeValue(text);
        wxTextAttr bold;
        bold.SetFontWeight(wxFONTWEIGHT_BOLD);
        for (auto [start, end] : sections)
            details->SetStyle(start + prefix.size(), end + prefix.size(), bold);
        details->ShowPosition(0);
    }
    Strings clean_actions;
    wxStaticText* status;
    wxButton* apply;
    wxButton* revert;
    std::map<std::string, Input> inputs;
    bool filling = false;
    bool writable = true;

    wxButton* button(wxWindow* owner, wxSizer* row, const std::string& caption, const std::string& action)
    {
        auto* b = new wxButton(owner, wxID_ANY, wxString::FromUTF8(caption), wxDefaultPosition,
                               wxDefaultSize, wxBU_EXACTFIT);
        b->SetMinSize(FromDIP(wxSize(65, 31)));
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
        book = new wxNotebook(this, wxID_ANY);
        form = page("Block");
        details = new wxTextCtrl(book, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                 wxTE_READONLY | wxTE_MULTILINE | wxTE_BESTWRAP | wxTE_RICH2);
        details->SetName("kicad.blocks.instance.source");
        details->SetMargins(FromDIP(6), FromDIP(4));
        book->AddPage(details, "Source and pins");
        body->Add(book, 1, wxEXPAND);
        status = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        body->Add(status, 0, wxEXPAND | wxALL, FromDIP(3));
        auto* footer = new wxWrapSizer(wxHORIZONTAL);
        commands = new blocks_ui::ActionMenu(this, "kicad.blocks.actions", "Actions", send);
        commands->SetToolTip("Open, refresh or update this instance");
        footer->Add(commands, 0, wxALIGN_CENTER_VERTICAL | wxALL, FromDIP(2));
        revert = button(this, footer, "Revert", "revert");
        apply = button(this, footer, "Apply", "apply");
        apply->SetToolTip("Write these settings to the selected block");
        revert->SetToolTip("Discard the unsaved changes for this instance");
        body->Add(footer, 0, wxEXPAND | wxALL, FromDIP(3));
        SetSizer(body);
        SetMinSize(FromDIP(wxSize(165, 220)));
    }

    void state(const std::string& message, bool dirty, bool busy)
    {
        status->SetLabelText(wxString::FromUTF8(message));
        status->SetToolTip(status->GetLabelText());
        status->Show(!message.empty());
        wxString label = dirty ? "Block *" : "Block";
        if (!reference.empty())
            label += " " + reference;
        book->SetPageText(0, label);
        show_information(message.empty() ? wxString{} : wxString::FromUTF8(message) + "\n\n");
        form->Enable(!busy && writable);
        apply->Enable(!busy && dirty && writable);
        revert->Enable(!busy && dirty);
        commands->Enable(!busy);
        for (const auto& action : clean_actions)
            commands->enable(action, !dirty && (action != "review" || writable));
        commands->enable("defaults", writable);
        Layout();
    }

    void render(const std::string& title, const std::vector<Field>& fields, const Values& values,
                const Strings& info, const Choices& actions, const Strings& summary, bool editable)
    {
        filling = true;
        writable = editable;
        book->SetToolTip(wxString::FromUTF8(title));
        inputs.clear();
        const int gap = FromDIP(5);
        auto* layout = form->GetSizer();
        layout->Clear(true);
        reference.clear();
        if (summary.size() == 3) {
            const auto separator = summary.front().find(" · ");
            if (separator <= 8)
                reference = wxString::FromUTF8(summary.front().substr(0, separator));
        }
        auto* grid = new wxFlexGridSizer(2, FromDIP(3), FromDIP(7));
        grid->AddGrowableCol(1);
        layout->Add(grid, 0, wxEXPAND | wxLEFT | wxRIGHT, FromDIP(7));
        for (const auto& [key, label, tip, options] : fields) {
            auto* name = new wxStaticText(form, wxID_ANY, {});
            name->SetLabelText(wxString::FromUTF8(label));
            name->Wrap(FromDIP(94));
            // A long identifier without spaces must not displace the input.
            if (name->GetBestSize().x > FromDIP(98)) {
                wxString wrapped, part;
                for (auto c : wxString::FromUTF8(label)) {
                    if (name->GetTextExtent(part + c).x > FromDIP(94)) {
                        wrapped += part + "\n";
                        part.clear();
                    }
                    part += c;
                }
                name->SetLabelText(wrapped + part);
            }
            name->SetToolTip(wxString::FromUTF8(label + "\n" + tip));
            grid->Add(name, 0, wxALIGN_CENTER_VERTICAL);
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
            control->SetMinSize(FromDIP(wxSize(75, -1)));
            grid->Add(control, 0, wxEXPAND);
        }
        if (fields.empty())
            layout->Add(new wxStaticText(form, wxID_ANY, "No configurable fields"), 0, wxALL, gap);
        commands->reset();
        commands->add("reread", "Refresh");
        clean_actions.clear();
        if (summary.size() == 3) {
            commands->add("open-implementation", "Open implementation");
            commands->add("review", "Update from project library…");
            clean_actions = {"open-implementation", "review"};
            if (!actions.empty())
                commands->separator();
            for (const auto& [key, label] : actions) {
                commands->add(key, label);
                clean_actions.push_back(key);
            }
        }
        information = wxString::FromUTF8(title);
        sections = {{0, static_cast<long>(information.size())}};
        for (const auto& line : info) {
            auto start = static_cast<long>(information.size());
            information += "\n" + wxString::FromUTF8(line);
            if (!line.empty() && line.front() == '\n')
                sections.emplace_back(start + 2, information.size());
        }
        show_information();
        form->Layout();
        form->FitInside();
        form->Scroll(0, 0);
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
            commands->SetFocus();
    }
};
} // namespace
