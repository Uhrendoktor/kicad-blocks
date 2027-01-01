// Included by the mixed extension. Only copied values enter this editor-owned
// child. Never reparent KiCad's grid, which relies on its direct panel parent.
#pragma once

#include <wx/combobox.h>
#include <wx/notebook.h>
#include <wx/propgrid/propgrid.h>
#include <wx/scrolwin.h>
#include <wx/stattext.h>
#include <wx/wrapsizer.h>

namespace
{
using Values = std::map<std::string, std::string>;
using Choices = std::vector<std::pair<std::string, std::string>>;
using DetailGroup = std::pair<std::string, Choices>;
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
    wxPropertyGrid* details;
    wxString reference;
    blocks_ui::ActionMenu* commands;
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
        details = new wxPropertyGrid(book, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                     wxPG_DEFAULT_STYLE | wxPG_SPLITTER_AUTO_CENTER | wxPG_TOOLTIPS);
        details->SetName("kicad.blocks.instance.source");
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
                const std::vector<DetailGroup>& info, const Choices& actions, const Strings& summary, bool editable)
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
        wxWindowUpdateLocker lock(details);
        details->Clear();
        int id = 0;
        for (const auto& [section, entries] : info) {
            const auto group = section == "Block" ? title : section;
            auto* category = details->Append(new wxPropertyCategory(wxString::FromUTF8(group),
                                                                     wxString::Format("section%d", ++id)));
            for (const auto& [name, value] : entries) {
                auto* prop = details->AppendIn(category, new wxStringProperty(
                    wxString::FromUTF8(name), wxString::Format("field%d", ++id), wxString::FromUTF8(value)));
                details->SetPropertyReadOnly(prop);
            }
            if (section == "Source" || section == "Defaults" || section == "Descriptions" ||
                section.rfind("Profile ", 0) == 0)
                details->Collapse(category);
        }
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
