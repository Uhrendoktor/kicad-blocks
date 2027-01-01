#pragma once

// Dialogs stay parented to the invoking editor. Python sees only stable
// field keys and copied values, including the IDs behind choice labels.
#include <cmath>
#include <wx/checkbox.h>
#include <wx/gauge.h>
#include <wx/wrapsizer.h>
#include <wx/scrolwin.h>

namespace
{
// A row-independent command uses {-1}. Other commands list the rows
// where they apply, so the base schematic can never be removed or renamed.
using RowAction = std::tuple<std::string, std::string, std::vector<int>>;
using RowResult = std::pair<std::string, int>;

void fit_columns(wxListCtrl& list, const Strings& columns)
{
    if (list.GetColumnCount() != static_cast<int>(columns.size()))
        return;
    const int gap = list.FromDIP(10);
    int available = list.GetClientSize().x - gap;
    int total = 0;
    std::vector<int> widths, minima;
    // At narrow widths recover padding before resorting to horizontal scrolling.
    const int padding = available > 0 && available < static_cast<int>(columns.size()) * list.FromDIP(110)
                            ? list.FromDIP(18) : 3 * gap;
    for (size_t i = 0; i < columns.size(); ++i) {
        list.SetColumnWidth(i, wxLIST_AUTOSIZE);
        int heading = list.GetTextExtent(wxString::FromUTF8(columns[i])).GetWidth() + padding;
        minima.push_back(heading);
        widths.push_back(std::max(heading, list.GetColumnWidth(i) + gap));
        total += widths.back();
    }
    // Fit long descriptions and paths without squeezing short columns. Use
    // horizontal scrolling if even the headings cannot fit at this DPI.
    if (available > 0) {
        int flexible = 0;
        for (size_t i = 0; i < widths.size(); ++i)
            flexible += widths[i] - minima[i];
        if (total > available && flexible > 0) {
            double ratio = std::max(0.0, 1.0 - static_cast<double>(total - available) / flexible);
            total = 0;
            for (size_t i = 0; i < widths.size(); ++i) {
                widths[i] = minima[i] + static_cast<int>((widths[i] - minima[i]) * ratio);
                total += widths[i];
            }
        }
        widths.back() += std::max(0, available - total);
    }
    for (size_t i = 0; i < widths.size(); ++i)
        list.SetColumnWidth(i, widths[i]);
}

RowResult manage_rows(wxWindow* owner, const std::string& title, const Strings& columns,
                      const std::vector<Strings>& rows, const std::vector<RowAction>& actions, int initial)
{
    if (!owner || owner->IsBeingDeleted() || columns.empty())
        return {"", -1};
    RowResult result{"", -1};
    wxDialog dialog(owner, wxID_ANY, wxString::FromUTF8(title), wxDefaultPosition, wxDefaultSize,
                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
    dialog.SetName("kicad.blocks.manager");
    const int gap = dialog.FromDIP(8);
    auto* body = new wxBoxSizer(wxVERTICAL);
    auto* search = new wxSearchCtrl(&dialog, wxID_ANY);
    search->SetName("kicad.blocks.manager.search");
    search->SetDescriptiveText("Search all columns");
    search->SetToolTip("Ctrl+F to search. Press Down to browse matches.");
    search->ShowCancelButton(true);
    auto* filter = new wxBoxSizer(wxHORIZONTAL);
    filter->Add(search, 1, wxALIGN_CENTER_VERTICAL);
    auto* count = new wxStaticText(&dialog, wxID_ANY, "0 matches");
    filter->Add(count, 0, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
    body->Add(filter, 0, wxEXPAND | wxTOP | wxLEFT | wxRIGHT, gap);
    auto* list = new wxListCtrl(&dialog, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
    list->SetName("kicad.blocks.manager.rows");
    for (size_t i = 0; i < columns.size(); ++i)
        list->InsertColumn(i, wxString::FromUTF8(columns[i]));
    for (const auto& cells : rows)
        if (cells.size() != columns.size())
            throw std::invalid_argument("Invalid manager row");
    body->Add(list, 1, wxEXPAND | wxALL, gap);
    dialog.Bind(wxEVT_CHAR_HOOK, [search, list](wxKeyEvent& event) {
        if (event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'F') {
            search->SetFocus();
            search->SelectAll();
        } else if (event.GetKeyCode() == WXK_DOWN && search->HasFocus() && list->GetItemCount())
            list->SetFocus();
        else
            event.Skip();
    });
    auto* detail = new wxTextCtrl(&dialog, wxID_ANY, {}, wxDefaultPosition,
                                  dialog.FromDIP(wxSize(100, 76)), wxTE_READONLY | wxTE_MULTILINE | wxTE_BESTWRAP | wxTE_RICH2);
    detail->SetName("kicad.blocks.manager.detail");
    detail->SetMargins(dialog.FromDIP(8), dialog.FromDIP(6));
    body->Add(detail, 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
    auto* tools = new wxWrapSizer(wxHORIZONTAL);
    std::vector<wxButton*> buttons;
    auto selection = [list]() {
        long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        return index == wxNOT_FOUND ? -1 : static_cast<int>(list->GetItemData(index));
    };
    auto finish = [&](size_t i) {
        if (buttons[i]->IsEnabled()) {
            result = {std::get<0>(actions[i]), selection()};
            dialog.EndModal(wxID_OK);
        }
    };
    for (size_t i = 0; i < actions.size(); ++i) {
        auto* button = new wxButton(&dialog, wxID_ANY, wxString::FromUTF8(std::get<1>(actions[i])),
                                    wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
        const int width = button->GetTextExtent(button->GetLabelText()).x + dialog.FromDIP(22);
        button->SetMinSize(wxSize(std::max(dialog.FromDIP(65), width), dialog.FromDIP(32)));
        button->SetName("kicad.blocks.manager." + wxString::FromUTF8(std::get<0>(actions[i])));
        button->Bind(wxEVT_BUTTON, [&, i](wxCommandEvent&) { finish(i); });
        buttons.push_back(button);
        tools->Add(button, 0, wxALL, gap / 2);
    }
    body->Add(tools, 0, wxEXPAND | wxALL, gap / 2);
    body->Add(dialog.CreateSeparatedButtonSizer(wxCLOSE), 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
    dialog.FindWindow(wxID_CLOSE)->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { dialog.EndModal(wxID_CLOSE); });
    auto refresh = [&] {
        int selected = selection();
        for (size_t i = 0; i < actions.size(); ++i) {
            const auto& allowed = std::get<2>(actions[i]);
            buttons[i]->Enable(std::find(allowed.begin(), allowed.end(), -1) != allowed.end() ||
                               std::find(allowed.begin(), allowed.end(), selected) != allowed.end());
        }
        wxString description;
        if (selected == wxNOT_FOUND) {
            if (rows.empty())
                description = "No entries yet.";
            else if (!list->GetItemCount())
                description = "No matching rows. Clear the filter to show all entries.";
            else
                description = "Select a row to see its details.";
        } else if (actions.empty()) {
            description = wxString::FromUTF8(rows[selected].back());
        } else {
            description = wxString::FromUTF8(rows[selected].front());
            for (size_t i = 1; i < columns.size(); ++i) {
                const auto& cell = rows[selected][i];
                if (cell.empty())
                    continue;
                if (columns[i] == "Folder" || columns[i] == "Description" || cell.size() > 60)
                    description += "\n" + wxString::FromUTF8(cell);
                else
                    description += wxString::FromUTF8("   ·   " + columns[i] + " " + cell);
            }
        }
        detail->ChangeValue(description);
        if (selected != wxNOT_FOUND && !actions.empty()) {
            wxTextAttr style;
            style.SetFontWeight(wxFONTWEIGHT_BOLD);
            detail->SetStyle(0, wxString::FromUTF8(rows[selected].front()).size(), style);
        }
        detail->ShowPosition(0);
    };
    list->Bind(wxEVT_LIST_ITEM_SELECTED, [&](wxListEvent&) { refresh(); });
    list->Bind(wxEVT_LIST_ITEM_DESELECTED, [&](wxListEvent&) { refresh(); });
    list->Bind(wxEVT_LIST_ITEM_ACTIVATED, [&](wxListEvent&) {
        for (size_t i = 0; i < actions.size(); ++i) {
            const auto& key = std::get<0>(actions[i]);
            if (key == "open" || key == "edit" || key == "select") {
                finish(i);
                return;
            }
        }
    });
    dialog.SetSizer(body);
    dialog.SetMinSize(dialog.FromDIP(wxSize(490, 390)));
    dialog.SetSize(dialog.FromDIP(wxSize(780, 410)));
    list->Bind(wxEVT_SIZE, [list, columns](wxSizeEvent& event) {
        fit_columns(*list, columns);
        event.Skip();
    });
    auto populate = [&](int preferred) {
        const auto query = search->GetValue().Strip(wxString::both).Lower();
        list->Freeze();
        list->DeleteAllItems();
        long target = 0;
        for (size_t i = 0; i < rows.size(); ++i) {
            const auto& cells = rows[i];
            if (!query.empty() && std::none_of(cells.begin(), cells.end(), [&](const std::string& value) {
                    return wxString::FromUTF8(value).Lower().Contains(query);
                }))
                continue;
            const long index = list->InsertItem(list->GetItemCount(), wxString::FromUTF8(cells.front()));
            list->SetItemData(index, i);
            for (size_t j = 1; j < cells.size(); ++j)
                list->SetItem(index, j, wxString::FromUTF8(cells[j]));
            if (static_cast<int>(i) == preferred)
                target = index;
        }
        count->SetLabel(wxString::FromUTF8(std::to_string(list->GetItemCount()) + " of " + std::to_string(rows.size())));
        dialog.Layout();
        fit_columns(*list, columns);
        if (list->GetItemCount()) {
            list->SetItemState(target, wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED,
                               wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED);
            list->EnsureVisible(target);
        }
        list->Thaw();
        refresh();
    };
    search->Bind(wxEVT_TEXT, [&](wxCommandEvent&) { populate(selection()); });
    populate(initial);
    if (!rows.empty())
        list->SetFocus();
    else if (!buttons.empty())
        buttons.front()->SetFocus();
    dialog.CentreOnParent();
    dialog.ShowModal();
    return result;
}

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
    instructions->Wrap(dialog.FromDIP(411));
    contents->Add(instructions, 0, wxEXPAND | wxBOTTOM, gap * 2);
    instructions->Show(!intro.empty());
    auto* grid = new wxFlexGridSizer(2, gap, gap);
    grid->AddGrowableCol(1);
    std::map<std::string, std::function<std::string()>> read;
    wxBoxSizer* parameter = nullptr;
    const bool board = initial.count("layout") && initial.count("angle");
    auto* precision = board ? new wxFlexGridSizer(2, gap, gap) : nullptr;
    if (precision)
        precision->AddGrowableCol(1);
    for (const auto& [key, label, tip, options] : fields) {
        auto* name = new wxStaticText(scroll, wxID_ANY, wxEmptyString);
        name->SetLabelText(wxString::FromUTF8(label));
        name->Wrap(dialog.FromDIP(178));
        const bool position = board && (key == "x" || key == "y" || key == "angle");
        auto* target = position ? precision : grid;
        const bool compact = parameter && key == "type";
        if (!compact)
            target->Add(name, 0, wxALIGN_CENTER_VERTICAL);
        auto it = initial.find(key);
        const auto value = it == initial.end() ? std::string{} : it->second;
        wxWindow* control;
        if (options.empty()) {
            auto* text = new wxTextCtrl(scroll, wxID_ANY, wxString::FromUTF8(value));
            if (key.rfind("param-", 0) == 0)
                text->SetHint(wxString::FromUTF8(tip));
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
        if (key == "name" && fields.size() > 1 && std::get<0>(fields[1]) == "type") {
            parameter = new wxBoxSizer(wxHORIZONTAL);
            parameter->Add(control, 1, wxEXPAND);
            grid->Add(parameter, 1, wxEXPAND);
        } else if (compact) {
            parameter->Add(name, 0, wxALIGN_CENTER_VERTICAL | wxLEFT | wxRIGHT, gap);
            control->SetMinSize(dialog.FromDIP(wxSize(108, -1)));
            parameter->Add(control, 0, wxALIGN_CENTER_VERTICAL);
        } else {
            target->Add(control, 1, wxEXPAND);
        }
    }
    if (precision) {
        auto* transform = new wxBoxSizer(wxHORIZONTAL);
        auto* angle = wxDynamicCast(wxWindow::FindWindowByName("angle", scroll), wxTextCtrl);
        auto* rotate = new wxButton(scroll, wxID_ANY, wxString::FromUTF8("↶  Rotate 90°"));
        auto* direction = new wxStaticText(scroll, wxID_ANY, wxString::FromUTF8("→  0°"));
        auto* advanced = new wxCheckBox(scroll, wxID_ANY, "Exact coordinates");
        rotate->SetName("kicad.blocks.board.rotate");
        advanced->SetName("kicad.blocks.board.precision");
        transform->Add(rotate, 0, wxALIGN_CENTER_VERTICAL);
        transform->Add(direction, 0, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        transform->AddStretchSpacer();
        transform->Add(advanced, 0, wxALIGN_CENTER_VERTICAL);
        contents->Add(transform, 0, wxEXPAND | wxBOTTOM, gap);
        contents->Add(precision, 0, wxEXPAND | wxBOTTOM, gap);
        precision->ShowItems(false);
        advanced->Bind(wxEVT_CHECKBOX, [scroll, precision](wxCommandEvent& event) {
            precision->ShowItems(event.IsChecked());
            scroll->Layout();
            scroll->FitInside();
        });
        rotate->Bind(wxEVT_BUTTON, [angle](wxCommandEvent&) {
            double value = 0;
            if (angle->GetValue().ToDouble(&value))
                angle->SetValue(wxString::Format("%g", std::fmod(value + 90, 360)));
        });
        angle->Bind(wxEVT_TEXT, [angle, direction, scroll](wxCommandEvent&) {
            double value = 0;
            wxString label;
            if (angle->GetValue().ToDouble(&value)) {
                const char* arrow = value == 0 ? "→ " : value == 90 ? "↑ " :
                                    value == 180 ? "← " : value == 270 ? "↓ " : "";
                label = wxString::FromUTF8(arrow) + angle->GetValue() + wxString::FromUTF8("°");
            }
            direction->SetLabelText(label);
            scroll->Layout();
        });
    }
    contents->Add(grid, 0, wxEXPAND);
    scroll->SetSizer(contents);
    body->Add(scroll, 1, wxEXPAND | wxALL, gap * 2);
    auto* buttons = dialog.CreateSeparatedButtonSizer(wxOK | wxCANCEL);
    dialog.FindWindow(wxID_OK)->SetLabel(wxString::FromUTF8(accept));
    body->Add(buttons, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
    dialog.SetSizer(body);
    // Include the wrapped source and facade pins in the natural height.
    // Large pin sets can scroll, while the action row always stays in view.
    const int height = contents->CalcMin().y + buttons->CalcMin().y + 6 * gap;
    dialog.SetMinSize(dialog.FromDIP(wxSize(425, 235)));
    dialog.SetClientSize(dialog.FromDIP(570), std::clamp(height, dialog.FromDIP(240), dialog.FromDIP(560)));
    scroll->Bind(wxEVT_SIZE, [scroll, instructions, intro](wxSizeEvent& event) {
        instructions->SetLabelText(wxString::FromUTF8(intro));
        instructions->Wrap(std::max(scroll->FromDIP(260), scroll->GetClientSize().x - scroll->FromDIP(12)));
        scroll->Layout();
        scroll->FitInside();
        event.Skip();
    });
    if (!fields.empty()) {
        auto* first = wxWindow::FindWindowByName(wxString::FromUTF8(std::get<0>(fields.front())), scroll);
        if (first) {
            first->SetFocus();
            if (auto* entry = wxDynamicCast(first, wxTextCtrl))
                entry->SelectAll();
        }
    }
    dialog.CentreOnParent();
    if (dialog.ShowModal() != wxID_OK)
        return {};
    Values values;
    for (const auto& [key, get] : read)
        values[key] = get();
    return values;
}

// Show the complete change set without growing a message box past the screen.
bool review_changes(wxWindow* owner, const std::string& title, const std::string& intro,
                    const Strings& columns, const std::vector<Strings>& rows, const std::string& accept)
{
    if (!owner || owner->IsBeingDeleted() || columns.empty() || rows.empty())
        return false;
    wxDialog dialog(owner, wxID_ANY, wxString::FromUTF8(title), wxDefaultPosition,
                    owner->FromDIP(wxSize(690, 415)), wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
    const int gap = dialog.FromDIP(10);
    auto* body = new wxBoxSizer(wxVERTICAL);
    auto* label = new wxStaticText(&dialog, wxID_ANY, {});
    label->SetLabelText(wxString::FromUTF8(intro));
    label->Wrap(dialog.FromDIP(435));
    body->Add(label, 0, wxEXPAND | wxALL, gap);
    auto* changes = new wxListCtrl(&dialog, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                   wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
    changes->SetName("kicad.blocks.review");
    changes->Bind(wxEVT_SIZE, [changes, columns](wxSizeEvent& event) {
        fit_columns(*changes, columns);
        event.Skip();
    });
    for (size_t i = 0; i < columns.size(); ++i)
        changes->InsertColumn(i, wxString::FromUTF8(columns[i]));
    for (const auto& cells : rows) {
        if (cells.size() != columns.size())
            return false;
        long row = changes->InsertItem(changes->GetItemCount(), wxString::FromUTF8(cells.front()));
        for (size_t i = 1; i < cells.size(); ++i)
            changes->SetItem(row, i, wxString::FromUTF8(cells[i]));
    }
    fit_columns(*changes, columns);
    body->Add(changes, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);
    auto* detail = new wxTextCtrl(&dialog, wxID_ANY, {}, wxDefaultPosition, dialog.FromDIP(wxSize(-1, 62)),
                                  wxTE_READONLY | wxTE_MULTILINE | wxTE_BESTWRAP);
    detail->SetMargins(gap, gap / 2);
    body->Add(detail, 0, wxEXPAND | wxALL, gap);
    changes->Bind(wxEVT_LIST_ITEM_SELECTED, [columns, changes, detail](wxListEvent& event) {
        wxString value;
        for (size_t i = 0; i < columns.size(); ++i) {
            if (i)
                value += wxString::FromUTF8("   ·   ");
            value += wxString::FromUTF8(columns[i]) + " " + changes->GetItemText(event.GetIndex(), i);
        }
        detail->ChangeValue(value);
        detail->ShowPosition(0);
    });
    changes->SetItemState(0, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
    dialog.SetMinSize(dialog.FromDIP(wxSize(460, 315)));
    auto* buttons = dialog.CreateSeparatedButtonSizer(wxOK | wxCANCEL);
    dialog.FindWindow(wxID_OK)->SetLabel(wxString::FromUTF8(accept));
    dialog.FindWindow(wxID_CANCEL)->SetFocus();
    body->Add(buttons, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
    dialog.SetSizer(body);
    dialog.CentreOnParent();
    return dialog.ShowModal() == wxID_OK;
}

class Results final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxGauge> busy;
    wxWeakRef<wxTextCtrl> text;
    wxWeakRef<wxStaticText> heading;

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
            heading = new wxStaticText(window, wxID_ANY, "Block activity");
            heading->SetFont(heading->GetFont().Bold().Larger());
            body->Add(heading.get(), 0, wxEXPAND | wxALL, gap);
            body->Add(busy.get(), 0, wxEXPAND | wxLEFT | wxRIGHT, gap);
            text->SetMargins(gap, gap);
            body->Add(text.get(), 1, wxEXPAND | wxALL, gap);
            auto* close = new wxButton(window, wxID_CLOSE);
            close->Bind(wxEVT_BUTTON, [window](wxCommandEvent&) { window->Hide(); });
            body->Add(close, 0, wxALIGN_RIGHT | wxALL, gap);
            window->SetSizer(body);
            window->CentreOnParent();
        }
        if (!running)
            heading->SetLabel("Operation results");
        else if (!message.empty())
            heading->SetLabelText(wxString::FromUTF8(message));
        else if (!busy->IsShown())
            heading->SetLabel("In progress");
        busy->Show(running);
        if (running)
            busy->Pulse();
        if (!message.empty()) {
            if (!running)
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
