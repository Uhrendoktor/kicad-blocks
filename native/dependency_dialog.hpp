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
    wxTextCtrl* code{};
    wxStaticText *package{}, *message{}, *source{};
    wxButton *edit{}, *remove{}, *identity{}, *link{}, *git{}, *install{}, *update{};
    wxButton* locate{};
    int errorLine = 0;
    wxTimer debounce;
    std::vector<Values> rows;
    std::string name, version, problem;
    bool formatting = false;

    static wxString wxs(const std::string& value) { return wxString::FromUTF8(value); }
    static std::string utf(const wxString& value) { return value.ToStdString(wxConvUTF8); }
    std::string draft() const { return utf(code->GetValue()); }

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
        message->SetForegroundColour(error.empty() ? GetForegroundColour() : warning(this));
        message->SetLabelText(error.empty()
            ? wxString("Install keeps compatible versions. Update checks all Git sources.")
            : wxs(error));
        message->SetToolTip(message->GetLabelText());
        message->Wrap(std::max(FromDIP(450), GetClientSize().x - gap * 4));
        Layout();
    }

    void highlight()
    {
        if (book->GetSelection() != 1 || formatting || code->GetLastPosition() > 50000)
            return;
        formatting = true;
        wxWindowUpdateLocker lock(code);
        const bool dark = code->GetBackgroundColour().GetLuminance() < 0.45;
        const wxColour colors[] = {wxColour(dark ? "#c9abff" : "#6e389e"), wxColour(dark ? "#8acbff" : "#105f9e"),
                                   wxColour(dark ? "#9de1b5" : "#146646"), wxColour(dark ? "#b6b8bf" : "#606678")};
        wxTextAttr plain(code->GetForegroundColour());
        plain.SetFontUnderlined(false);
        code->SetStyle(0, code->GetLastPosition(), plain);
        using Runs = std::vector<std::tuple<long, long, int>>;
        for (auto [start, end, style] : model.attr("styles")(draft()).cast<Runs>())
            code->SetStyle(start, end, wxTextAttr(colors[style]));
        if (errorLine > 0 && errorLine <= code->GetNumberOfLines()) {
            const auto start = code->XYToPosition(0, errorLine - 1);
            wxTextAttr issue(warning(code));
            issue.SetFontUnderlined(true);
            if (start >= 0)
                code->SetStyle(start, start + code->GetLineLength(errorLine - 1), issue);
        }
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
        for (auto* control : {identity, git, link})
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
            code->ChangeValue(wxs(text));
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
            grid->Add(label, 0, wxALIGN_CENTER_VERTICAL);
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
        body->Add(issue, 1, wxALL | wxEXPAND, gap * 2);
        body->Add(child.CreateSeparatedButtonSizer(wxOK | wxCANCEL), 0, wxALL | wxEXPAND, gap);
        auto* ok = child.FindWindow(wxID_OK);
        ok->SetLabel(original.empty() && !library ? "Add dependency" : "Apply");
        child.SetSizer(body);
        child.SetMinSize(FromDIP(wxSize(475, 355)));
        child.SetSize(FromDIP(wxSize(550, library || input["kind"] == "Folder" ? 355 : 465)));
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
            tip->SetLabelText(library ? "Use a semantic version such as 1.2.0." :
                (!remote && !folder ? "Sibling uses the folder named after the package beside this library." :
                "Use 1.2 for compatible releases, =1.2.0 to pin one release, or leave blank for any version."));
            tip->Wrap(child.GetClientSize().x - 4 * gap);
            if (remote && child.GetSize().y < FromDIP(460))
                child.SetSize(child.GetSize().x, FromDIP(465));
            child.Layout();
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
                issue->SetLabelText(wxs(error));
                issue->SetToolTip(wxs(error));
                issue->Wrap(child.GetClientSize().x - 4 * gap);
                child.Layout();
            }
        });
        child.CentreOnParent();
        child.ShowModal();
    }

    void complete()
    {
        auto end = code->GetInsertionPoint();
        auto [count, options] = model.attr("complete")(utf(code->GetRange(0, end))).cast<std::pair<int, Strings>>();
        if (options.empty()) {
            if (install->IsEnabled())
                message->SetLabelText("No matching keys here. Try a new line in [dependencies] or type a package name.");
            else
                wxBell();
            return;
        }
        wxMenu menu;
        for (const auto& text : options)
            menu.Append(wxID_ANY, wxs(text));
        auto point = code->PositionToCoords(end);
        if (point != wxDefaultPosition)
            point.y += code->GetCharHeight();
        auto chosen = code->GetPopupMenuSelectionFromUser(menu, point);
        if (chosen == wxID_NONE)
            return;
        auto text = menu.FindItem(chosen)->GetItemLabelText();
        code->Replace(end - count, end, text);
        auto pos = text.find("\"\"");
        code->SetInsertionPoint(end - count + (pos == wxString::npos ? text.size() : pos + 1));
        code->SetFocus();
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
        link = add("Link folder…", "link");
        git = add("Add Git…", "git");
        edit = add("Edit…", "edit");
        remove = add("Remove", "remove");
        link->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { EndModal(wxID_ADD); });
        git->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { fields(false, {}); });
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
        code = new wxTextCtrl(advanced, wxID_ANY, wxs(manifest), wxDefaultPosition, wxDefaultSize,
                              wxTE_MULTILINE | wxTE_DONTWRAP | wxTE_RICH2);
        code->SetName("kicad.blocks.library-dependencies.manifest");
        code->SetFont(wxFontInfo(GetFont().GetPointSize()).Family(wxFONTFAMILY_TELETYPE));
        code->SetMargins(gap, gap);
        editor_body->Add(code, 1, wxALL | wxEXPAND, gap);
        auto* suggest = new wxButton(advanced, wxID_ANY, "Suggest keys and examples  (Ctrl+Space)");
        suggest->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { complete(); });
        editor_body->Add(suggest, 0, wxLEFT | wxBOTTOM, gap);
        advanced->SetSizer(editor_body);
        book->AddPage(advanced, "kicad-blocks.toml");
        auto* tree = new wxTextCtrl(book, wxID_ANY, wxs(summary), wxDefaultPosition, wxDefaultSize,
                                    wxTE_MULTILINE | wxTE_READONLY | wxTE_BESTWRAP);
        tree->SetMargins(gap, gap);
        book->AddPage(tree, "Installed versions");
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
            if (errorLine <= 0 || errorLine > code->GetNumberOfLines())
                return;
            auto at = code->XYToPosition(0, errorLine - 1);
            if (at >= 0) {
                code->SetFocus();
                code->SetInsertionPoint(at);
                code->ShowPosition(at);
            }
        });
        buttons->Add(locate, 0, wxLEFT, gap);
        buttons->AddStretchSpacer();
        update = new wxButton(this, wxID_APPLY, "Save and update");
        update->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) { EndModal(wxID_APPLY); });
        buttons->Add(update, 0, wxRIGHT, gap);
        install = new wxButton(this, wxID_OK, "Save and install");
        install->SetDefault();
        buttons->Add(install, 0, wxRIGHT, gap);
        buttons->Add(new wxButton(this, wxID_CANCEL));
        body->Add(buttons, 0, wxEXPAND | wxALL, gap);
        SetSizer(body);
        SetMinSize(FromDIP(wxSize(560, 405)));
        SetSize(FromDIP(wxSize(780, 510)));
        Bind(wxEVT_TIMER, [&](wxTimerEvent&) { refresh(); }, debounce.GetId());
        code->Bind(wxEVT_TEXT, [&](wxCommandEvent&) {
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
        if (result != wxID_OK && result != wxID_APPLY && result != wxID_ADD)
            return {};
        return {result == wxID_ADD ? "link" : (result == wxID_OK ? "install" : "update"), draft()};
    }
};
} // namespace
