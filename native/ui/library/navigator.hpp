#pragma once

#include <wx/splitter.h>

namespace
{
// SYMBOL_VIEWER_FRAME uses separate filters and lists. The compact view
// follows LIB_TREE and uses the same block indices as the two-list view.
class LibraryNavigator final : public wxPanel
{
    struct BlockRow final : public wxClientData {
        explicit BlockRow(int row) : index(row) {}
        int index;
    };
    Send dispatch;
    wxSplitterWindow* split;
    wxPanel* library;
    wxPanel* blocks;
    wxListBox* roots;
    wxListBox* names;
    wxTreeListCtrl* tree;
    wxStaticText* count;
    wxChoice* mode;
    wxButton* options;
    bool updating = false;
    int sash = 0;

    void tree_tools()
    {
        wxMenu popup;
        popup.Append(1, "Expand All");
        popup.Append(2, "Collapse All");
        popup.AppendSeparator();
        popup.AppendCheckItem(3, "Show Description")->Check(!tree->GetDataView()->GetColumn(1)->IsHidden());
        const int id = options->GetPopupMenuSelectionFromUser(popup, 0, options->GetSize().y);
        if (id == 3) {
            auto* column = tree->GetDataView()->GetColumn(1);
            column->SetHidden(!column->IsHidden());
        } else if (id == 1 || id == 2) {
            for (auto item = tree->GetFirstItem(); item.IsOk(); item = tree->GetNextSibling(item)) {
                if (id == 1)
                    tree->Expand(item);
                else
                    tree->Collapse(item);
            }
        }
    }

    void change_view()
    {
        const bool grouped = mode->GetSelection() == 1;
        if (grouped && split->IsSplit()) {
            sash = split->GetSashPosition();
            split->Unsplit(library);
        } else if (!grouped && !split->IsSplit()) {
            library->Show();
            split->SplitVertically(library, blocks, sash);
        }
        names->Show(!grouped);
        tree->Show(grouped);
        options->Show(grouped);
        blocks->Layout();
        Layout();
        filter->ChangeValue("");
        dispatch("tree-view", "");
    }

  public:
    wxSearchCtrl* search;
    wxSearchCtrl* filter;

    LibraryNavigator(wxWindow* parent, const Send& send) : wxPanel(parent), dispatch(send)
    {
        const int gap = FromDIP(5);
        auto* body = new wxBoxSizer(wxVERTICAL);
        split = new wxSplitterWindow(this, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxSP_LIVE_UPDATE);
        split->SetMinimumPaneSize(FromDIP(90));
        split->SetSashGravity(0.45);
        library = new wxPanel(split);
        blocks = new wxPanel(split);
        auto* first = new wxBoxSizer(wxVERTICAL);
        auto* second = new wxBoxSizer(wxVERTICAL);
        auto make_filter = [this](wxPanel* owner, const char* name, const char* hint, const char* event) {
            auto* field = new wxSearchCtrl(owner, wxID_ANY);
            field->SetName(name);
            field->SetDescriptiveText(hint);
            field->ShowCancelButton(true);
            field->SetMinSize(wxSize(FromDIP(70), GetTextExtent("qb").y + FromDIP(14)));
            field->Bind(wxEVT_TEXT, [this, event](wxCommandEvent& e) {
                dispatch(event, e.GetString().ToStdString(wxConvUTF8));
            });
            return field;
        };
        filter = make_filter(library, "kicad.blocks.filter-libraries", "Filter libraries", "filter-libraries");
        search = make_filter(blocks, "kicad.blocks.search", "Filter blocks", "search");
        search->SetToolTip("Filter by name, description, pin or parameter (Ctrl+F)");
        filter->SetToolTip("Filter library names");
        first->Add(filter, 0, wxEXPAND | wxBOTTOM, gap);
        roots = new wxListBox(library, wxID_ANY, wxDefaultPosition, wxDefaultSize, 0, nullptr,
                              wxLB_SINGLE | wxLB_HSCROLL | wxBORDER_SIMPLE);
        roots->SetName("kicad.blocks.roots");
        roots->Bind(wxEVT_LISTBOX, [this](wxCommandEvent& e) {
            if (!updating && roots->IsShownOnScreen())
                dispatch("scope-library", std::to_string(e.GetSelection() - 1));
        });
        first->Add(roots, 1, wxEXPAND);
        library->SetSizer(first);
        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        tools->Add(search, 1, wxALIGN_CENTER_VERTICAL);
        options = new wxButton(blocks, wxID_ANY, wxString::FromUTF8("⋯"), wxDefaultPosition,
                               FromDIP(wxSize(34, 31)), wxBU_EXACTFIT);
        options->SetName("Tree options");
        options->SetToolTip("Expand or collapse libraries and choose columns");
        options->Bind(wxEVT_BUTTON, [this](wxCommandEvent&) { tree_tools(); });
        tools->Add(options, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
        options->Hide();
        second->Add(tools, 0, wxEXPAND | wxBOTTOM, gap);
        names = new wxListBox(blocks, wxID_ANY, wxDefaultPosition, wxDefaultSize, 0, nullptr,
                              wxLB_SINGLE | wxLB_HSCROLL | wxBORDER_SIMPLE);
        names->SetName("kicad.blocks.names");
        names->SetToolTip("Double-click or press Enter to place");
        names->Bind(wxEVT_LISTBOX, [this](wxCommandEvent& e) {
            if (!updating && names->IsShown())
                dispatch("select", std::to_string(e.GetSelection()));
        });
        names->Bind(wxEVT_LISTBOX_DCLICK, [this](wxCommandEvent& e) {
            if (e.GetSelection() != wxNOT_FOUND && e.GetSelection() == names->GetSelection())
                dispatch("place", "");
        });
        second->Add(names, 1, wxEXPAND);
        tree = new wxTreeListCtrl(blocks, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxTL_SINGLE);
        tree->SetName("kicad.blocks.records");
        tree->AppendColumn("Library / Block", FromDIP(176));
        tree->AppendColumn("Description", FromDIP(180));
        tree->GetDataView()->SetRowHeight(GetTextExtent("pdI").y + FromDIP(6));
        tree->SetToolTip("Double-click or press Enter to place");
        tree->Bind(wxEVT_TREELIST_SELECTION_CHANGED, [this](wxTreeListEvent&) {
            if (updating || !tree->IsShown() || !tree->GetSelection().IsOk())
                return;
            auto* row = static_cast<BlockRow*>(tree->GetItemData(tree->GetSelection()));
            dispatch("select", std::to_string(row ? row->index : -1));
        });
        tree->Bind(wxEVT_TREELIST_ITEM_ACTIVATED, [this](wxTreeListEvent& event) {
            if (event.GetItem().IsOk() && event.GetItem() == tree->GetSelection() &&
                tree->GetItemData(event.GetItem()))
                dispatch("place", "");
            else
                event.Skip();
        });
        second->Add(tree, 1, wxEXPAND);
        tree->Hide();
        blocks->SetSizer(second);
        split->SplitVertically(library, blocks);
        body->Add(split, 1, wxEXPAND);
        auto* footer = new wxBoxSizer(wxHORIZONTAL);
        mode = new wxChoice(this, wxID_ANY);
        mode->SetName("kicad.blocks.view");
        mode->SetToolTip("Library browser layout");
        mode->Append("Columns");
        mode->Append("Tree");
        mode->SetSelection(0);
        mode->Bind(wxEVT_CHOICE, [this](wxCommandEvent&) { change_view(); });
        footer->Add(mode, 0, wxALIGN_CENTER_VERTICAL);
        footer->AddStretchSpacer();
        count = new wxStaticText(this, wxID_ANY, "0 blocks");
        count->SetName("kicad.blocks.result-count");
        footer->Add(count, 0, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        body->Add(footer, 0, wxEXPAND | wxTOP, gap);
        SetSizer(body);
        SetMinSize(FromDIP(wxSize(205, 124)));
        Bind(wxEVT_CHAR_HOOK, [this](wxKeyEvent& event) {
            if (!event.HasAnyModifiers() && event.GetKeyCode() == WXK_DOWN && filter->HasFocus())
                roots->SetFocus();
            else if (!event.HasAnyModifiers() && event.GetKeyCode() == WXK_DOWN && search->HasFocus())
                (tree->IsShown() ? static_cast<wxWindow*>(tree->GetDataView()) : names)->SetFocus();
            else if (!event.HasAnyModifiers() && event.GetKeyCode() == WXK_RETURN && names->HasFocus() &&
                     names->GetSelection() != wxNOT_FOUND)
                dispatch("place", "");
            else
                event.Skip();
        });
    }

    void results(const Strings& labels, int index, const Strings& libraries, const std::vector<int>& groups,
                 const Strings& descriptions, int scope)
    {
        if (labels.size() != groups.size())
            return;
        wxWindowUpdateLocker lock(this);
        updating = true;
        roots->Clear();
        names->Clear();
        tree->DeleteAllItems();
        roots->Append("All libraries");
        std::vector<wxTreeListItem> folders;
        for (const auto& root : libraries) {
            roots->Append(wxString::FromUTF8(root));
            folders.push_back(tree->AppendItem(tree->GetRootItem(), wxString::FromUTF8(root)));
        }
        roots->SetSelection(scope + 1);
        wxTreeListItem target;
        for (size_t i = 0; i < labels.size(); ++i) {
            const auto group = groups[i];
            if (group < 0 || static_cast<size_t>(group) >= libraries.size())
                continue;
            const auto text = wxString::FromUTF8(labels[i]);
            names->Append(text);
            const auto item = tree->AppendItem(folders[group], text, -1, -1, new BlockRow(static_cast<int>(i)));
            if (i < descriptions.size())
                tree->SetItemText(item, 1, wxString::FromUTF8(descriptions[i]));
            if (static_cast<int>(i) == index)
                target = item;
        }
        for (const auto& folder : folders)
            tree->Expand(folder);
        if (target.IsOk()) {
            names->SetSelection(index);
            tree->Select(target);
            if (tree->IsShown())
                tree->EnsureVisible(target);
        }
        count->SetLabel(wxString::FromUTF8(std::to_string(labels.size()) +
                                           (labels.size() == 1 ? " block" : " blocks")));
        updating = false;
        Layout();
    }
};
} // namespace
