#pragma once

#include <wx/settings.h>

namespace
{
// The modal owns the draft. The model validates copied values, never wx controls.
// No callback or Python object survives the synchronous package_dialog call.
class DependencyDialog final : public wxDialog
{
    const py::object& model;
    const int gap;
    wxNotebook* book{};
    wxListCtrl* table{};
    wxStyledTextCtrl* code{};
    wxStaticText *package{}, *message{}, *source{};
    wxButton *edit{}, *remove{}, *identity{}, *add_source{}, *install{};
    wxCheckBox* update{};
    wxButton* locate{};
    int errorLine = 0;
    wxTimer debounce;
    std::vector<Values> rows;
    std::string name, version, problem;
    bool formatting = false;

    static wxString wxs(const std::string& value) { return wxString::FromUTF8(value); }
    static std::string utf(const wxString& value) { return value.ToStdString(wxConvUTF8); }
    std::string draft() const { return utf(code->GetText()); }

    static wxColour warning(wxWindow* owner)
    {
        return owner->GetBackgroundColour().GetLuminance() < 0.45 ? wxColour("#ffad94") : wxColour("#a33219");
    }

    long selection() const
    {
        return table->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
    }

    void show_selection()
    {
        long index = selection();
        bool valid = index >= 0 && static_cast<size_t>(index) < rows.size();
        edit->Enable(valid);
        remove->Enable(valid);
        wxString detail;
        if (valid) {
            auto& row = rows[index];
            detail = wxs(row["source"]);
            if (!row["ref"].empty())
                detail += wxs("   ·   " + row["selector"] + " " + row["ref"]);
        } else if (rows.empty()) {
            detail = "Link a local library or add a Git repository to get started.";
        }
        source->SetLabelText(detail);
        source->SetToolTip(detail);
        auto diagnostic = [](Values& row) {
            return row["error"].rfind(row["name"] + " ", 0) == 0 ? row["error"]
                : row["name"] + " — " + row["error"];
        };
        Values* invalid = valid && !rows[index]["error"].empty() ? &rows[index] : nullptr;
        if (!invalid && problem.empty())
            for (auto& row : rows)
                if (!row["error"].empty()) {
                    invalid = &row;
                    break;
                }
        const auto error = invalid ? diagnostic(*invalid) : problem;
        errorLine = error.empty() ? 0 :
            model.attr("problem_line")(draft(), problem, invalid ? invalid->at("name") : "").cast<int>();
        locate->Show(errorLine > 0);
        if (errorLine > 0)
            locate->SetLabel(wxString::Format("Show line %d", errorLine));
        install->Enable(error.empty());
        update->Enable(error.empty());
        update->Show(errorLine == 0);
        message->SetForegroundColour(error.empty() ? GetForegroundColour() : warning(this));
        message->SetLabelText(wxs(error));
        message->Show(!error.empty() && (book->GetSelection() != 1 || errorLine == 0));
        message->SetToolTip(message->GetLabelText());
        message->Wrap(std::max(FromDIP(450), GetClientSize().x - gap * 4));
        Layout();
    }

    void highlight()
    {
        if (book->GetSelection() != 1 || formatting)
            return;
        formatting = true;
        const int length = code->GetTextLength();
        const auto text = draft();
        using Runs = std::vector<std::tuple<int, int, int>>;
        code->StartStyling(0);
        int last = 0;
        for (auto [start, end, style] : model.attr("styles")(text).cast<Runs>()) {
            code->SetStyling(start - last, 0);
            code->SetStyling(end - start, style + 1);
            last = end;
        }
        code->SetStyling(length - last, 0);
        code->AnnotationClearAll();
        code->SetIndicatorCurrent(8);
        code->IndicatorClearRange(0, length);
        auto annotate = [&](int number, const std::string& error) {
            if (number < 1 || number > code->GetLineCount())
                return;
            int line = number - 1;
            int start = code->PositionFromLine(line);
            code->IndicatorFillRange(start, code->GetLineEndPosition(line) - start);
            auto annotation = wxs(error);
            const int limit = std::max(28, (code->GetClientSize().x - FromDIP(75)) /
                std::max(1, code->TextWidth(5, "M")));
            for (size_t pos = limit; pos < annotation.size(); pos += limit + 1) {
                auto split = annotation.rfind(' ', pos);
                if (split != wxString::npos && pos - split < static_cast<size_t>(limit / 2)) {
                    annotation[split] = '\n';
                    pos = split;
                } else
                    annotation.insert(pos, "\n");
            }
            code->AnnotationSetText(line, annotation);
            code->AnnotationSetStyle(line, 5);
        };
        if (!problem.empty())
            annotate(errorLine, problem);
        for (auto& row : rows)
            if (!row["error"].empty())
                annotate(model.attr("problem_line")(text, "", row["name"]).cast<int>(), row["error"]);
        formatting = false;
    }

    void refresh()
    {
        debounce.Stop();
        auto old = selection();
        using State = std::tuple<std::string, std::string, std::vector<Values>, std::string>;
        std::tie(name, version, rows, problem) = model.attr("inspect")(draft()).cast<State>();
        package->SetLabelText(name.empty() ? wxString("Unversioned library") :
                              wxs(name + "   ·   " + (version.empty() ? "Unversioned" : version)));
        for (auto* control : {identity, add_source})
            control->Enable(problem.empty());
        wxWindowUpdateLocker lock(table);
        table->DeleteAllItems();
        long target = std::max(0L, std::min(old, static_cast<long>(rows.size()) - 1));
        for (auto& row : rows) {
            long i = table->InsertItem(table->GetItemCount(), wxs(row["name"]));
            table->SetItem(i, 1, wxs(row["kind"]));
            table->SetItem(i, 2, wxs(row["version"].empty() ? "Any" : row["version"]));
            table->SetItem(i, 3, wxs(row["installed"].empty() ? "—" : row["installed"]));
            table->SetItem(i, 4, wxs(row["state"]));
            if (!row["error"].empty()) {
                table->SetItemTextColour(i, warning(table));
                target = i;
            }
        }
        if (!rows.empty())
            table->SetItemState(target, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        fit_columns(*table, {"Library", "Source", "Requires", "Installed", "Status"});
        show_selection();
        highlight();
    }

    std::string change(const std::string& action, const std::string& original, const Values& values)
    {
        auto [text, error] = model.attr("change")(draft(), action, original, values)
            .cast<std::pair<std::string, std::string>>();
        if (error.empty()) {
            code->SetText(wxs(text));
            refresh();
        }
        return error;
    }

    void fields(bool library, Values input)
    {
        const auto original = input["name"];
        wxDialog child(this, wxID_ANY, library ? "Library information" :
                       (original.empty() ? "Add Git dependency" : "Edit dependency"),
                       wxDefaultPosition, wxDefaultSize, wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        child.SetName("kicad.blocks.dependency.form");
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* grid = new wxFlexGridSizer(2, gap, gap);
        grid->AddGrowableCol(1);
        auto add = [&](const char* caption, wxWindow* field) {
            auto* label = new wxStaticText(&child, wxID_ANY, caption);
            grid->Add(label, 0, wxALIGN_CENTER_VERTICAL | wxALIGN_RIGHT);
            grid->Add(field, 1, wxEXPAND);
            return label;
        };
        auto* id = new wxTextCtrl(&child, wxID_ANY, wxs(library ? name : original));
        id->SetName("kicad.blocks.dependency.name");
        id->SetHint("Library name");
        add("Package name", id);
        auto* requirement = new wxComboBox(&child, wxID_ANY, wxs(library ? version : input["version"]));
        requirement->SetName("kicad.blocks.dependency.version");
        if (!library) {
            requirement->SetHint("Any compatible version");
            auto current = input["installed"];
            if (!current.empty() && current != "Unversioned") {
                requirement->Append(wxs(current));
                requirement->Append(wxs("=" + current));
                requirement->Append(wxs("~" + current));
            }
            requirement->Append("*");
        }
        add(library ? "Version" : "Required version", requirement);
        auto* kind = new wxChoice(&child, wxID_ANY);
        for (auto text : {"Git", "Folder", "Sibling"})
            kind->Append(text);
        if (!kind->SetStringSelection(wxs(input["kind"])))
            kind->SetSelection(0);
        auto* kind_label = add("Source", kind);
        auto* location = new wxTextCtrl(&child, wxID_ANY, wxs(input["source"]));
        location->SetName("kicad.blocks.dependency.location");
        auto* location_label = add("Repository", location);
        auto* selector = new wxChoice(&child, wxID_ANY);
        const Strings refs{"", "tag", "branch", "rev"};
        for (auto text : {"Default branch", "Tag", "Branch", "Commit"})
            selector->Append(text);
        selector->SetSelection(static_cast<int>(std::find(refs.begin(), refs.end(), input["selector"]) - refs.begin()));
        auto* selector_label = add("Git revision", selector);
        auto* revision = new wxTextCtrl(&child, wxID_ANY, wxs(input["ref"]));
        auto* revision_label = add("Reference", revision);
        body->Add(grid, 0, wxEXPAND | wxALL, gap * 2);
        auto* tip = new wxStaticText(&child, wxID_ANY, wxEmptyString);
        body->Add(tip, 0, wxLEFT | wxRIGHT | wxEXPAND, gap * 2);
        auto* issue = new wxStaticText(&child, wxID_ANY, wxEmptyString);
        issue->SetForegroundColour(warning(&child));
        issue->SetName("kicad.blocks.dependency.problem");
        issue->Hide();
        body->Add(issue, 1, wxLEFT | wxRIGHT | wxEXPAND, gap * 2);
        body->Add(child.CreateSeparatedButtonSizer(wxOK | wxCANCEL), 0, wxALL | wxEXPAND, gap);
        auto* ok = child.FindWindow(wxID_OK);
        ok->SetLabel(original.empty() && !library ? "Add dependency" : "Apply");
        child.SetSizer(body);
        child.SetClientSize(FromDIP(wxSize(510, 250)));
        auto fit = [&] {
            const int height = body->CalcMin().y;
            child.SetMinClientSize(wxSize(FromDIP(440), height));
            child.SetClientSize(child.GetClientSize().x, height);
            child.Layout();
        };
        auto adjust = [&] {
            bool remote = !library && kind->GetSelection() == 0;
            bool folder = !library && kind->GetSelection() == 1;
            kind->Show(!library);
            kind_label->Show(!library);
            location->Show(remote || folder);
            location_label->Show(remote || folder);
            location_label->SetLabel(remote ? "Repository URL" : "Folder");
            location->SetHint(remote ? "https://github.com/owner/library.git" : "../library");
            selector_label->Show(remote);
            selector->Show(remote);
            revision->Show(remote && selector->GetSelection() > 0);
            revision_label->Show(revision->IsShown());
            requirement->SetToolTip(library ? "Semantic version, e.g. 1.2.0" :
                "1.2 for compatible releases, =1.2.0 for an exact match");
            tip->Show(!library && !remote && !folder);
            tip->SetLabelText("Uses the adjacent folder with this package name.");
            tip->Wrap(child.GetClientSize().x - 4 * gap);
            issue->Hide();
            fit();
        };
        kind->Bind(wxEVT_CHOICE, [&](wxCommandEvent&) { adjust(); });
        selector->Bind(wxEVT_CHOICE, [&](wxCommandEvent&) { adjust(); });
        adjust();
        ok->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) {
            Values values{{"name", utf(id->GetValue())}, {"version", utf(requirement->GetValue())},
                          {"kind", utf(kind->GetStringSelection())}, {"source", utf(location->GetValue())},
                          {"selector", refs[selector->GetSelection()]}, {"ref", utf(revision->GetValue())}};
            auto error = change(library ? "package" : "edit", original, values);
            if (error.empty())
                child.EndModal(wxID_OK);
            else {
                issue->Show();
                issue->SetLabelText(wxs(error));
                issue->SetToolTip(wxs(error));
                issue->Wrap(child.GetClientSize().x - 4 * gap);
                fit();
            }
        });
        child.CentreOnParent();
        child.ShowModal();
    }

    void complete()
    {
        const auto before = code->GetTextRange(0, code->GetCurrentPos());
        auto [count, options] = model.attr("complete")(utf(before)).cast<std::pair<int, Strings>>();
        if (options.empty())
            return;
        wxString choices;
        for (const auto& text : options) {
            if (!choices.empty())
                choices += "\n";
            choices += wxs(text);
        }
        code->CallTipCancel();
        code->SetFocus();
        code->AutoCompShow(count, choices);
    }

    void setup_editor(wxPanel* parent, const std::string& manifest)
    {
        code = new wxStyledTextCtrl(parent);
        code->SetName("kicad.blocks.library-dependencies.manifest");
        const auto bg = wxSystemSettings::GetColour(wxSYS_COLOUR_WINDOW);
        const auto fg = wxSystemSettings::GetColour(wxSYS_COLOUR_WINDOWTEXT);
        const bool dark = bg.GetLuminance() < 0.45;
        code->StyleSetFont(wxSTC_STYLE_DEFAULT, wxFontInfo(GetFont().GetPointSize()).Family(wxFONTFAMILY_TELETYPE));
        code->StyleSetForeground(wxSTC_STYLE_DEFAULT, fg);
        code->StyleSetBackground(wxSTC_STYLE_DEFAULT, bg);
        code->StyleClearAll();
        code->SetCaretForeground(fg);
        code->SetSelBackground(true, wxSystemSettings::GetColour(wxSYS_COLOUR_HIGHLIGHT));
        code->SetSelForeground(true, wxSystemSettings::GetColour(wxSYS_COLOUR_HIGHLIGHTTEXT));
        code->StyleSetForeground(1, wxColour(dark ? "#c9abff" : "#6e389e"));
        code->StyleSetForeground(2, wxColour(dark ? "#8acbff" : "#105f9e"));
        code->StyleSetForeground(3, wxColour(dark ? "#9de1b5" : "#146646"));
        code->StyleSetForeground(4, wxColour(dark ? "#b6b8bf" : "#606678"));
        code->StyleSetForeground(5, warning(parent));
        code->StyleSetBackground(5, wxColour(dark ? "#482e2b" : "#ffece6"));
        code->StyleSetBackground(wxSTC_STYLE_LINENUMBER, bg);
        code->StyleSetForeground(wxSTC_STYLE_LINENUMBER, wxColour(dark ? "#aaaaaa" : "#666666"));
        code->SetMarginType(0, wxSTC_MARGIN_NUMBER);
        code->SetMarginWidth(0, code->TextWidth(wxSTC_STYLE_LINENUMBER, "9999 "));
        code->SetMarginWidth(1, 0);
        code->SetMarginLeft(gap);
        code->SetUseTabs(false);
        code->SetEOLMode(wxSTC_EOL_LF);
        code->SetScrollWidth(1);
        code->SetScrollWidthTracking(true);
        code->IndicatorSetStyle(8, wxSTC_INDIC_SQUIGGLE);
        code->IndicatorSetForeground(8, warning(parent));
        code->AnnotationSetVisible(wxSTC_ANNOTATION_STANDARD);
        code->AutoCompSetSeparator('\n');
        code->AutoCompSetOrder(wxSTC_ORDER_PERFORMSORT);
        code->AutoCompSetMaxHeight(7);
        code->AutoCompSetMaxWidth(64);
        code->SetMouseDwellTime(420);
        code->Bind(wxEVT_STC_DWELLSTART, [&](wxStyledTextEvent& e) {
            int pos = e.GetPosition();
            if (pos < 0 || code->AutoCompActive())
                return;
            auto key = code->GetTextRange(code->WordStartPosition(pos, true), code->WordEndPosition(pos, true));
            const auto context = code->GetTextRange(0, pos);
            auto help = model.attr("help_for")(utf(key), utf(context)).cast<std::string>();
            if (!help.empty())
                code->CallTipShow(pos, wxs(help));
        });
        code->Bind(wxEVT_STC_DWELLEND, [&](wxStyledTextEvent&) { code->CallTipCancel(); });
        code->Bind(wxEVT_STC_CHARADDED, [&](wxStyledTextEvent& e) {
            auto line = code->GetTextRange(code->PositionFromLine(code->GetCurrentLine()), code->GetCurrentPos());
            if (line.Contains("#") || line.Freq('"') % 2 || line.Freq(39) % 2)
                return;
            auto key = e.GetKey();
            if (key == '[' || key == '{' || key == ',' ||
                (key >= 'a' && key <= 'z'))
                complete();
        });
        code->Bind(wxEVT_STC_AUTOCOMP_COMPLETED, [&](wxStyledTextEvent& e) {
            if (e.GetText().EndsWith("\"\""))
                code->CharLeft();
        });
        code->SetText(wxs(manifest));
        code->EmptyUndoBuffer();
    }

  public:
    DependencyDialog(wxWindow* owner, const std::string& library, const std::string& manifest,
                     const std::string& summary, const py::object& editor)
        : wxDialog(owner, wxID_ANY, wxs("Library dependencies — " + library), wxDefaultPosition,
                   wxDefaultSize, wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER),
          model(editor), gap(FromDIP(10)), debounce(this)
    {
        SetName("kicad.blocks.library-dependencies");
        auto* body = new wxBoxSizer(wxVERTICAL);
        book = new wxNotebook(this, wxID_ANY);
        book->SetName("kicad.blocks.library-dependencies.tabs");
        auto* libraries = new wxPanel(book);
        auto* view = new wxBoxSizer(wxVERTICAL);
        auto* header = new wxBoxSizer(wxHORIZONTAL);
        package = new wxStaticText(libraries, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END);
        package->SetFont(package->GetFont().Bold().Larger());
        header->Add(package, 1, wxALIGN_CENTER_VERTICAL);
        identity = new wxButton(libraries, wxID_ANY, wxs("Edit library…"));
        identity->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { fields(true, {}); });
        header->Add(identity);
        view->Add(header, 0, wxEXPAND | wxALL, gap);
        table = new wxListCtrl(libraries, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                               wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
        table->SetName("kicad.blocks.library-dependencies.rows");
        table->Bind(wxEVT_SIZE, [list = table](wxSizeEvent& event) {
            fit_columns(*list, {"Library", "Source", "Requires", "Installed", "Status"});
            event.Skip();
        });
        for (auto column : {"Library", "Source", "Requires", "Installed", "Status"})
            table->AppendColumn(column);
        bind_row_tools(table);
        view->Add(table, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);
        source = new wxStaticText(libraries, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_MIDDLE);
        view->Add(source, 0, wxEXPAND | wxALL, gap);
        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        auto add = [&](const char* label, const char* key) {
            auto* b = new wxButton(libraries, wxID_ANY, wxs(label));
            b->SetName("kicad.blocks.library-dependencies." + wxs(key));
            tools->Add(b, 0, wxRIGHT, gap);
            return b;
        };
        auto* sources = new blocks_ui::ActionMenu(libraries, "kicad.blocks.library-dependencies.add", "Add",
            [this](const std::string& command, const std::string&) {
                if (command == "link")
                    EndModal(wxID_ADD);
                else
                    fields(false, {});
            });
        sources->add("link", "Link folder…");
        sources->add("git", "Add Git…");
        add_source = sources;
        tools->Add(sources, 0, wxRIGHT | wxALIGN_CENTER_VERTICAL, gap);
        edit = add("Edit…", "edit");
        remove = add("Remove", "remove");
        auto edit_row = [&] {
            auto index = selection();
            if (index >= 0 && static_cast<size_t>(index) < rows.size())
                fields(false, rows.at(index));
        };
        edit->Bind(wxEVT_BUTTON, [edit_row](wxCommandEvent&) { edit_row(); });
        remove->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) {
            auto index = selection();
            if (index < 0)
                return;
            auto key = rows.at(index)["name"];
            if (wxMessageBox(wxs("Remove " + key + " from this draft? Its files stay on disk."),
                             "Remove dependency", wxYES_NO | wxNO_DEFAULT | wxICON_QUESTION, this) == wxYES) {
                auto error = change("remove", key, {});
                if (!error.empty())
                    wxMessageBox(wxs(error), "Could not remove dependency", wxOK | wxICON_ERROR, this);
            }
        });
        table->Bind(wxEVT_LIST_ITEM_ACTIVATED, [edit_row](wxListEvent&) { edit_row(); });
        table->Bind(wxEVT_LIST_ITEM_SELECTED, [&](wxListEvent&) { show_selection(); });
        table->Bind(wxEVT_LIST_ITEM_DESELECTED, [&](wxListEvent&) { show_selection(); });
        view->Add(tools, 0, wxLEFT | wxRIGHT | wxBOTTOM | wxEXPAND, gap);
        libraries->SetSizer(view);
        book->AddPage(libraries, "Dependencies");
        auto* advanced = new wxPanel(book);
        auto* editor_body = new wxBoxSizer(wxVERTICAL);
        setup_editor(advanced, manifest);
        editor_body->Add(code, 1, wxALL | wxEXPAND, gap);
        advanced->SetSizer(editor_body);
        book->AddPage(advanced, "kicad-blocks.toml");
        auto* installed = new wxPanel(book);
        auto* graph = new wxBoxSizer(wxVERTICAL);
        auto [packages, notice] = model.attr("installed")().cast<std::pair<std::vector<Strings>, std::string>>();
        for (const auto& note : {summary, notice})
            if (!note.empty())
                graph->Add(new wxStaticText(installed, wxID_ANY, wxs(note)), 0, wxEXPAND | wxALL, gap);
        const Strings columns{"Library", "Version", "Commit", "Uses", "Source"};
        auto* list = new wxListCtrl(installed, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                    wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES);
        list->SetName("kicad.blocks.installed");
        for (const auto& column : columns)
            list->AppendColumn(wxs(column));
        for (const auto& values : packages) {
            long row = list->InsertItem(list->GetItemCount(), wxs(values.front()));
            for (size_t i = 1; i < columns.size(); ++i)
                list->SetItem(row, i, wxs(values[i]));
        }
        list->Bind(wxEVT_SIZE, [list, columns](wxSizeEvent& event) {
            fit_columns(*list, columns);
            event.Skip();
        });
        bind_row_tools(list);
        if (!packages.empty())
            list->SetItemState(0, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        graph->Add(list, 1, wxALL | wxEXPAND, gap);
        installed->SetSizer(graph);
        book->AddPage(installed, "Installed versions");
        body->Add(book, 1, wxEXPAND | wxALL, gap);
        message = new wxStaticText(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxST_NO_AUTORESIZE);
        message->SetName("kicad.blocks.library-dependencies.status");
        message->SetMinSize(wxSize(-1, GetCharHeight() * 2 + gap));
        body->Add(message, 0, wxLEFT | wxRIGHT | wxEXPAND, gap * 2);
        auto* buttons = new wxBoxSizer(wxHORIZONTAL);
        locate = new wxButton(this, wxID_ANY, "Show error");
        locate->SetName("kicad.blocks.library-dependencies.locate");
        locate->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) {
            book->SetSelection(1);
            if (errorLine <= 0 || errorLine > code->GetLineCount())
                return;
            auto at = code->PositionFromLine(errorLine - 1);
            if (at >= 0) {
                code->SetFocus();
                code->GotoPos(at);
            }
        });
        buttons->Add(locate, 0, wxLEFT, gap);
        update = new wxCheckBox(this, wxID_ANY, "Update Git versions");
        update->SetName("kicad.blocks.library-dependencies.update");
        update->SetToolTip("Check all Git sources again, including compatible locked versions");
        buttons->Add(update, 0, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        buttons->AddStretchSpacer();
        install = new wxButton(this, wxID_OK, "Save and install");
        update->Bind(wxEVT_CHECKBOX, [this](wxCommandEvent&) {
            install->SetLabel(update->GetValue() ? "Save and update" : "Save and install");
            Layout();
        });
        install->SetDefault();
        buttons->Add(install, 0, wxRIGHT, gap);
        buttons->Add(new wxButton(this, wxID_CANCEL));
        body->Add(buttons, 0, wxEXPAND | wxALL, gap);
        SetSizer(body);
        SetMinSize(FromDIP(wxSize(560, 405)));
        SetSize(FromDIP(wxSize(730, 445)));
        Bind(wxEVT_TIMER, [&](wxTimerEvent&) { refresh(); }, debounce.GetId());
        code->Bind(wxEVT_STC_CHANGE, [&](wxStyledTextEvent&) {
            if (!formatting) {
                install->Disable();
                update->Disable();
                locate->Hide();
                debounce.StartOnce(240);
            }
        });
        code->Bind(wxEVT_KEY_DOWN, [&](wxKeyEvent& event) {
            if (event.GetKeyCode() == WXK_SPACE && (event.ControlDown() || event.RawControlDown()))
                complete();
            else
                event.Skip();
        });
        book->Bind(wxEVT_NOTEBOOK_PAGE_CHANGED, [&](wxBookCtrlEvent& event) {
            refresh();
            event.Skip();
        });
        refresh();
        if (!problem.empty())
            book->SetSelection(1);
        else
            table->SetFocus();
        CentreOnParent();
    }

    std::pair<std::string, std::string> run()
    {
        int result = ShowModal();
        debounce.Stop();
        if (result != wxID_OK && result != wxID_ADD)
            return {};
        return {result == wxID_ADD ? "link" : (update->GetValue() ? "update" : "install"), draft()};
    }
};
} // namespace
