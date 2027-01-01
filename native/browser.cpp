/**
 * @file browser.cpp
 * @brief Native wxWidgets menu and dockable browser for the embedded Blocks plugin.
 *
 * The C++ binding owns the editor menu and a KUA-tracked panel attached to the
 * editor's existing wxAuiManager. It exposes copied strings and command events
 * to the per-editor Python interpreter; block records and application logic
 * remain Python-owned. The one-shot IPC worker is a separate process because
 * the editor must remain free to service its own IPC requests.
 *
 * All entry points below run synchronously on the owning KiCad GUI thread.
 * The panel is detached before its KUA window handle is destroyed.
 *
 * @see native/extension.py
 * @see native/ipc_worker.py
 */

#include <kicad_unstable_api/aui_client.hpp>
#include <kicad_unstable_api/kua.hpp>
#include <kicad_unstable_api/native_editor.hpp>
#include <kicad_unstable_api/window_client.hpp>
#include <pybind11/stl.h>
#include <wx/treectrl.h>
#include <wx/notebook.h>
#include <wx/imaglist.h>
#include <wx/display.h>
#include <wx/wupdlock.h>
#include <wx/eventfilter.h>

#include <kicad_unstable_api/properties_client.hpp>
#include <kicad_unstable_api/properties_slot.hpp>
#include <kicad_unstable_api/editor_client.hpp>
#include <kicad_unstable_api/schematic_tools.h>
#include <wx/choicdlg.h>
#include <wx/filedlg.h>
#include <wx/filename.h>
#include <wx/timer.h>
#include <wx/artprov.h>
#include <wx/button.h>
#include <wx/bmpbuttn.h>
#include <wx/choice.h>
#include <wx/dirdlg.h>
#include <wx/frame.h>
#include <wx/listbox.h>
#include <wx/dialog.h>
#include <wx/listctrl.h>
#include <wx/stattext.h>
#include <wx/menu.h>
#include <wx/msgdlg.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/srchctrl.h>
#include <wx/textctrl.h>
#include <wx/textdlg.h>
#include <wx/weakref.h>

#include <algorithm>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace py = pybind11;
using kua::embedded_python::native_editor;

namespace
{
// Only the Eeschema proxy binds this optional table. PCB Editor may
// load the same DSO in the same process, with a different host.
const KUA_HostApi* schematic_host{};
const KUA_SchematicToolsV1* schematic_tools{};
const KUA_SchematicUiV1* schematic_ui{};
using Strings = std::vector<std::string>;
using Command = std::tuple<std::string, std::string, std::string>;
using LayoutRow = std::tuple<std::string, std::string, std::string, bool>;
using LibraryRow = std::tuple<std::string, std::string, std::string, std::string, std::string, bool, bool, bool>;
using Send = std::function<void(const std::string&, const std::string&)>;

} // namespace

extern "C" KUA_EXTENSION_EXPORT void KUA_BindSchematicToolsV1(
    const KUA_HostApi* host, const KUA_SchematicToolsV1* tools)
{
    if (host && host->editor_kind == KUA_EDITOR_SCHEMATIC && tools &&
        tools->place_symbol && tools->select_symbol_at && tools->symbol_editor) {
        schematic_host = host;
        schematic_tools = tools;
    }
}

extern "C" KUA_EXTENSION_EXPORT void KUA_BindSchematicUiV1(
    const KUA_HostApi* host, const KUA_SchematicUiV1* ui)
{
    if (host == schematic_host)
        schematic_ui = ui;
}

#include "symbol_page.hpp"
#include "editor_menus.hpp"
#include "action_menu.hpp"
#include "instance_panel.hpp"
#include "catalog_details.hpp"
#include "preview.hpp"
#include "dialogs.hpp"

namespace
{
/**
 * @brief Replace a native list or choice's entries and apply a valid selection.
 *
 * @details wxNOT_FOUND explicitly clears the selection. A stale index from a
 * previously displayed result set is never passed through to wxWidgets.
 */
void fill(wxItemContainer& list, const Strings& labels, int selected = 0)
{
    wxArrayString items;
    for (const auto& label : labels)
        items.Add(wxString::FromUTF8(label));
    list.Set(items);

    if (selected >= 0 && selected < static_cast<int>(items.size()))
        list.SetSelection(selected);
    else
        list.SetSelection(wxNOT_FOUND);
}

/**
 * @brief Non-owning collection of controls hosted by one KUA-created wxPanel.
 *
 * @details KUA owns and tracks the panel through an opaque window handle.
 * This wrapper and its weak references do not own the panel or child controls.
 * Closing the AUI pane hides it; the editor reset path detaches and destroys it.
 */
struct Browser final : public wxEvtHandler
{
    Send dispatch;
    wxWeakRef<wxPanel> panel;
    wxWeakRef<wxSearchCtrl> search;
    struct BlockRow final : public wxTreeItemData {
        explicit BlockRow(int row) : index(row) {}
        int index;
    };
    wxWeakRef<wxTreeCtrl> records;
    bool updating = false;
    wxWeakRef<wxStaticText> result_count;
    wxWeakRef<CatalogDetails> summary;
    wxWeakRef<wxChoice> variants;
    wxWeakRef<wxChoice> layouts;
    wxWeakRef<wxButton> edit_facade;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> board;
    wxWeakRef<blocks_ui::ActionMenu> manage;
    wxWeakRef<wxButton> place;

    std::unique_ptr<Preview> preview;
    std::string selected_key;

    Browser(wxPanel* parent, const Send& send, const KUA_HostApi* host,
            kua::editor_frame_handle frame, kua::window_handle token) : dispatch(send), panel(parent)
    {
        const auto gap = parent->FromDIP(7);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* columns = new wxBoxSizer(wxHORIZONTAL);
        auto* left = new wxBoxSizer(wxVERTICAL);
        auto* right = new wxBoxSizer(wxVERTICAL);
        left->SetMinSize(parent->FromDIP(wxSize(190, -1)));
        right->SetMinSize(parent->FromDIP(wxSize(355, -1)));
        columns->Add(left, 1, wxEXPAND | wxRIGHT, gap);
        columns->Add(right, 2, wxEXPAND);
        body->Add(columns, 1, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, gap);
        auto row = [&] {
            auto* s = new wxBoxSizer(wxHORIZONTAL);
            body->Add(s, 0, wxEXPAND | wxALL, gap);
            return s;
        };
        auto button = [&](wxSizer* s, const char* text, const char* tip, auto click) {
            auto* b = new wxButton(parent, wxID_ANY, wxString::FromUTF8(text), wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
            b->SetToolTip(tip);
            b->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            s->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };

        search = new wxSearchCtrl(parent, wxID_ANY);
        search->SetName("kicad.blocks.search");
        search->SetDescriptiveText("Search blocks or pins");
        search->SetToolTip("Find a block, pin or parameter (Ctrl+F). Down moves to the results.");
        search->SetHelpText("Search blocks by name, pin or parameter. Press Down to browse results.");
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& e) {
            send("search", e.GetString().ToStdString(wxConvUTF8));
        });
        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        left->Add(tools, 0, wxEXPAND | wxBOTTOM, gap);
        tools->Add(search.get(), 1, wxALIGN_CENTER_VERTICAL);
        const auto icon = wxArtProvider::GetBitmap(wxART_REFRESH, wxART_BUTTON, parent->FromDIP(wxSize(16, 16)));
        wxButton* refresh = icon.IsOk()
            ? new wxBitmapButton(parent, wxID_ANY, icon, wxDefaultPosition, parent->FromDIP(wxSize(34, 34)))
            : new wxButton(parent, wxID_ANY, "Refresh", wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT);
        refresh->SetName("Refresh libraries");
        refresh->SetToolTip("Reload all registered libraries");
        refresh->Bind(wxEVT_BUTTON, [send](wxCommandEvent&) { send("refresh", ""); });
        tools->Add(refresh, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);

        auto* collection = new wxBoxSizer(wxHORIZONTAL);
        auto* heading = new wxStaticText(parent, wxID_ANY, "Libraries");
        heading->SetName("kicad.blocks.section.blocks");
        heading->SetFont(heading->GetFont().Bold());
        collection->Add(heading, 0, wxALIGN_CENTER_VERTICAL);
        collection->AddStretchSpacer();
        result_count = new wxStaticText(parent, wxID_ANY, "0 blocks");
        result_count->SetName("kicad.blocks.result-count");
        collection->Add(result_count.get(), 0, wxALIGN_CENTER_VERTICAL);
        left->Add(collection, 0, wxEXPAND | wxBOTTOM, gap);
        records = new wxTreeCtrl(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                 wxTR_HIDE_ROOT | wxTR_HAS_BUTTONS | wxTR_LINES_AT_ROOT |
                                 wxTR_SINGLE | wxBORDER_THEME);
        records->SetName("kicad.blocks.records");
        auto* images = new wxImageList(16, 16, true);
        for (auto art : {wxART_FOLDER, wxART_FOLDER_OPEN, wxART_NORMAL_FILE})
            images->Add(wxArtProvider::GetBitmap(art, wxART_OTHER, wxSize(16, 16)));
        records->AssignImageList(images);
        records->SetToolTip("Expand a library to browse blocks. Press Enter or double-click to place.");
        records->Bind(wxEVT_TREE_SEL_CHANGED, &Browser::on_selection, this);
        records->Bind(wxEVT_TREE_ITEM_ACTIVATED, &Browser::on_activate, this);
        parent->Bind(wxEVT_CHAR_HOOK, [filter = search, list = records](wxKeyEvent& event) {
            if (filter && event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'F') {
                filter->SetFocus();
                filter->SelectAll();
            } else if (filter && list && list->GetCount() && event.GetKeyCode() == WXK_DOWN &&
                       !event.HasAnyModifiers() && filter->HasFocus()) {
                list->SetFocus();
            } else {
                event.Skip();
            }
        });
        records->SetMinSize(parent->FromDIP(wxSize(120, 55)));
        left->Add(records.get(), 1, wxEXPAND);
        summary = new CatalogDetails(parent);
        preview = std::make_unique<Preview>(host, frame, token, parent, right, summary.get(), gap);

        auto* assets = new wxBoxSizer(wxHORIZONTAL);
        auto* hint = new wxStaticText(parent, wxID_ANY, "Draw shapes and move pins in Symbol Editor",
                                      wxDefaultPosition, wxDefaultSize, wxST_ELLIPSIZE_END | wxST_NO_AUTORESIZE);
        hint->SetMinSize(parent->FromDIP(wxSize(80, -1)));
        hint->SetToolTip(hint->GetLabelText());
        hint->SetFont(hint->GetFont().Smaller());
        assets->Add(hint, 1, wxALIGN_CENTER_VERTICAL);
        edit_facade = button(assets, "Edit facade", "Open the project symbol in KiCad's Symbol Editor", [send] {
            send("edit-facade", "");
        });
        edit_facade->SetName("kicad.blocks.edit-facade");
        edit_facade->SetMinSize(parent->FromDIP(wxSize(124, 31)));
        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        auto* facade = assets;
        assets = new wxBoxSizer(wxHORIZONTAL);
        variants = new wxChoice(parent, wxID_ANY);
        variants->SetName("kicad.blocks.variant");
        variants->SetMinSize(parent->FromDIP(wxSize(95, -1)));
        variants->SetToolTip("Circuit implementation to preview and open");
        assets->Add(variants.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> implementation_choice = variants;
        open = button(assets, "Open schematic", "Open the selected implementation", [implementation_choice, send] {
            auto* choice = implementation_choice.get();
            if (!choice)
                return;
            send("preview-implementation", std::to_string(choice->GetSelection()));
        });
        open->SetMinSize(parent->FromDIP(wxSize(132, 31)));
        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        auto* circuits = assets;
        assets = new wxBoxSizer(wxHORIZONTAL);
        layouts = new wxChoice(parent, wxID_ANY);
        layouts->SetName("kicad.blocks.layout");
        layouts->SetMinSize(parent->FromDIP(wxSize(95, -1)));
        layouts->SetToolTip("Stored PCB layout to preview and open");
        assets->Add(layouts.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> layout_choice = layouts;
        board = button(assets, "Open PCB", "Open the selected stored layout", [layout_choice, send] {
            if (auto* choice = layout_choice.get())
                send("layout", std::to_string(choice->GetSelection()));
        });

        right->Add(assets, 0, wxEXPAND | wxTOP, gap);
        board->SetMinSize(parent->FromDIP(wxSize(100, 31)));
        preview->bind(variants.get(), layouts.get(), facade, circuits, assets);

        auto* actions = row();
        manage = new blocks_ui::ActionMenu(parent, "kicad.blocks.manage", "Manage", send);
        manage->SetToolTip("Library folders, implementations, PCB layouts, profiles and publishing");
        manage->add("libraries", "Libraries…");
        manage->separator();
        manage->add("edit-facade", "Edit facade in Symbol Editor…");
        manage->add("edit-facade-pins", "Facade pin table…");
        manage->add("manage-implementations", "Implementations…");
        manage->add("manage-layouts", "PCB layouts…");
        manage->add("manage-parameters", "Parameters…");
        manage->add("manage-profiles", "Profiles…");
        manage->separator();
        manage->add("publish", "Publish…");
        actions->Add(manage.get(), 0, wxALIGN_CENTER_VERTICAL);
        button(actions, "Create block…", "Create from the current sheet or selection", [send] { send("create-block", ""); });
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));
        place->SetMinSize(parent->FromDIP(wxSize(112, 31)));

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(590, 420)));
        parent->Layout();
    }

    void on_selection(wxTreeEvent& event)
    {
        if (updating || !records || !event.GetItem().IsOk() || event.GetItem() != records->GetSelection())
            return;
        auto* data = static_cast<BlockRow*>(records->GetItemData(event.GetItem()));
        dispatch("select", std::to_string(data ? data->index : -1));
    }

    void on_activate(wxTreeEvent& event)
    {
        if (records && event.GetItem().IsOk() && event.GetItem() == records->GetSelection() &&
            records->GetItemData(event.GetItem()) && place && place->IsEnabled())
            dispatch("place", "");
        else
            event.Skip();
    }

    /** @brief Whether the KUA-owned panel still has a live native window. */
    bool alive() const noexcept { return panel.get() != nullptr; }

    /** @brief Copy the search field's current UTF-8 query for Python-side filtering. */
    std::string search_text() const
    {
        const auto* control = search.get();
        return control ? control->GetValue().ToStdString(wxConvUTF8) : std::string{};
    }

    /** @brief Put keyboard focus in the search control when the pane is shown. */
    void focus_search() const
    {
        if (auto* control = search.get())
            control->SetFocus();
    }

    /** @brief Replace the visible block rows and apply the Python-selected row index. */
    void results(const Strings& labels, int index, const Strings& roots, const std::vector<int>& groups)
    {
        if (!records || labels.size() != groups.size())
            return;
        wxWindowUpdateLocker lock(records.get());
        updating = true;
        records->DeleteAllItems();
        const auto top = records->AddRoot("Libraries");
        std::vector<wxTreeItemId> folders;
        for (const auto& root : roots) {
            const auto folder = records->AppendItem(top, wxString::FromUTF8(root), 0);
            records->SetItemBold(folder);
            records->SetItemImage(folder, 1, wxTreeItemIcon_Expanded);
            folders.push_back(folder);
        }
        wxTreeItemId target;
        for (size_t i = 0; i < labels.size(); ++i) {
            if (groups[i] < 0 || static_cast<size_t>(groups[i]) >= folders.size())
                continue;
            const auto item = records->AppendItem(folders[groups[i]], wxString::FromUTF8(labels[i]), 2, -1,
                                                  new BlockRow(static_cast<int>(i)));
            if (static_cast<int>(i) == index)
                target = item;
        }
        for (const auto& folder : folders)
            records->Expand(folder);
        if (target.IsOk()) {
            records->SelectItem(target);
            records->EnsureVisible(target);
        } else {
            records->UnselectAll();
        }
        updating = false;
        if (auto* count = result_count.get()) {
            const char* suffix = labels.size() == 1 ? " block" : " blocks";
            count->SetLabel(wxString::FromUTF8(std::to_string(labels.size()) + suffix));
            count->GetParent()->Layout();
        }
    }

    /**
     * @brief Show copied details and update implementation/layout choices.
     *
     * @details The Python service supplies display strings only. Selection
     * actions are resolved against its own current record snapshot.
     */
    void details(const Strings& implementations, const Strings& boards,
                 bool has_block, bool can_manage_profiles)
    {
        auto replace = [&](wxChoice* control, const Strings& labels) {
            if (!control)
                return;
            const auto previous = control->GetStringSelection();
            fill(*control, labels);
            if (!selected_key.empty() && !previous.empty())
                control->SetStringSelection(previous);
        };
        replace(variants.get(), implementations);
        replace(layouts.get(), boards.empty() ? Strings{"No PCB layout"} : boards);

        const bool has_implementations = !implementations.empty();
        const bool has_boards = !boards.empty();
        if (auto* control = variants.get())
            control->Enable(has_implementations);
        if (auto* control = layouts.get())
            control->Enable(has_boards);
        if (auto* control = open.get())
            control->Enable(has_implementations);
        if (auto* control = board.get())
            control->Enable(has_boards);
        if (edit_facade)
            edit_facade->Enable(has_block);
        if (manage) {
            manage->enable("edit-facade-pins", has_block);
            manage->enable("edit-facade", has_block);
            manage->enable("manage-implementations", has_block);
            manage->enable("manage-layouts", has_block);
            manage->enable("manage-parameters", has_block);
            manage->enable("manage-profiles", has_block && can_manage_profiles);
            manage->enable("publish", has_implementations);
        }
        if (place)
            place->Enable(has_implementations);
    }
};

/**
 * @brief Modeless native manager for one block's stored PCB layouts.
 *
 * @details Python owns the validated manifest transaction. This dialog owns
 * only copied display strings and stable row indexes; every button routes a
 * fresh command to the editor-scoped Python service, which re-resolves the
 * selected block and its revision before writing.
 */
struct LayoutManagerDialog final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxListCtrl> rows;
    wxWeakRef<wxChoice> implementation;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> remove;
    wxWeakRef<wxButton> make_default;
    wxWeakRef<wxButton> assign;
    Send send;

    explicit LayoutManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "PCB layouts",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.layout-manager");
        window->SetMinSize(parent->FromDIP(wxSize(640, 300)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* heading = new wxStaticText(
            window, wxID_ANY,
            "Manage the stored PCB boards and the implementations that can use them."
        );
        body->Add(heading, 0, wxEXPAND | wxALL, gap);

        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
        rows->SetName("kicad.blocks.layout-manager.rows");
        rows->InsertColumn(0, "Layout", wxLIST_FORMAT_LEFT, window->FromDIP(190));
        rows->InsertColumn(1, "Available to", wxLIST_FORMAT_LEFT, window->FromDIP(220));
        rows->InsertColumn(2, "PCB file", wxLIST_FORMAT_LEFT, window->FromDIP(330));
        body->Add(rows.get(), 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto make_button = [&](wxSizer* target, const char* label, const char* name, auto click) {
            auto* control = new wxButton(window, wxID_ANY, wxString::FromUTF8(label));
            control->SetName(name);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return control;
        };

        auto* actions = new wxBoxSizer(wxHORIZONTAL);
        make_button(actions, "Add layout…", "kicad.blocks.layout-manager.add", [emit = send] {
            emit("manage-layout-add", "");
        });
        auto open_selected = [emit = send, list = rows] {
            if (auto* control = list.get()) {
                const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
                if (index != wxNOT_FOUND)
                    emit("manage-layout-open", std::to_string(index));
            }
        };
        open = make_button(actions, "Open PCB", "kicad.blocks.layout-manager.open", open_selected);
        rows->Bind(wxEVT_LIST_ITEM_ACTIVATED, [open_selected](wxListEvent&) { open_selected(); });
        const wxWeakRef<wxListCtrl> rows_for_remove = rows;
        remove = make_button(actions, "Remove", "kicad.blocks.layout-manager.remove",
                             [emit = send, rows_for_remove] {
            auto* control = rows_for_remove.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-remove", std::to_string(index));
        });
        const wxWeakRef<wxListCtrl> rows_for_default = rows;
        make_default = make_button(actions, "Set default", "kicad.blocks.layout-manager.default",
                                   [emit = send, rows_for_default] {
            auto* control = rows_for_default.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-default", std::to_string(index));
        });
        body->Add(actions, 0, wxEXPAND | wxALL, gap);

        auto* assignment = new wxBoxSizer(wxHORIZONTAL);
        assignment->Add(new wxStaticText(window, wxID_ANY, "Make selected layout available to"),
                        0, wxALIGN_CENTER_VERTICAL);
        implementation = new wxChoice(window, wxID_ANY);
        implementation->SetName("kicad.blocks.layout-manager.implementation");
        implementation->SetMinSize(window->FromDIP(wxSize(110, -1)));
        assignment->Add(implementation.get(), 1, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
        const wxWeakRef<wxListCtrl> rows_for_assign = rows;
        const wxWeakRef<wxChoice> implementation_for_assign = implementation;
        assign = make_button(assignment, "Assign", "kicad.blocks.layout-manager.assign",
                             [emit = send, rows_for_assign, implementation_for_assign] {
            auto* list = rows_for_assign.get();
            auto* choice = implementation_for_assign.get();
            if (!list || !choice || choice->GetSelection() == wxNOT_FOUND)
                return;
            const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-layout-assign", std::to_string(index));
        });
        body->Add(assignment, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        auto* footer = new wxBoxSizer(wxHORIZONTAL);
        footer->AddStretchSpacer();
        const wxWeakRef<wxDialog> dialog_for_close = window;
        make_button(footer, "Close", "kicad.blocks.layout-manager.close",
                    [emit = send, dialog_for_close] {
            if (auto* control = dialog_for_close.get())
                control->Hide();
            emit("manage-layout-close", "");
        });
        body->Add(footer, 0, wxEXPAND | wxALL, gap);

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(780, 430)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("manage-layout-close", "");
            event.Veto();
        });

        const wxWeakRef<wxListCtrl> rows_for_actions = rows;
        const wxWeakRef<wxChoice> implementation_for_actions = implementation;
        const wxWeakRef<wxButton> remove_for_actions = remove;
        const wxWeakRef<wxButton> default_for_actions = make_default;
        const wxWeakRef<wxButton> assign_for_actions = assign;
        auto refresh_action_states = [rows_for_actions, implementation_for_actions, open_button = open,
                                      remove_for_actions, default_for_actions, assign_for_actions] {
            auto* list = rows_for_actions.get();
            auto* choice = implementation_for_actions.get();
            const bool has_selection = list &&
                list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED) != wxNOT_FOUND;
            const bool can_assign = has_selection && choice && choice->GetSelection() != wxNOT_FOUND;
            if (auto* control = open_button.get())
                control->Enable(has_selection);
            if (auto* control = remove_for_actions.get())
                control->Enable(has_selection);
            if (auto* control = default_for_actions.get())
                control->Enable(has_selection);
            if (auto* control = assign_for_actions.get())
                control->Enable(can_assign);
        };
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });
        implementation->Bind(wxEVT_CHOICE, [refresh_action_states](wxCommandEvent&) {
            refresh_action_states();
        });
        refresh_action_states();
    }

    ~LayoutManagerDialog() { destroy(); }

    bool alive() const noexcept { return dialog.get() != nullptr; }

    int selected_index() const
    {
        const auto* control = rows.get();
        if (!control)
            return -1;
        const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        return index == wxNOT_FOUND ? -1 : static_cast<int>(index);
    }

    std::string implementation_value() const
    {
        const auto* control = implementation.get();
        if (!control || control->GetSelection() == wxNOT_FOUND)
            return {};
        return control->GetStringSelection().ToStdString(wxConvUTF8);
    }

    void refresh_actions()
    {
        const bool selected = selected_index() >= 0;
        if (auto* control = open.get())
            control->Enable(selected);
        if (auto* control = remove.get())
            control->Enable(selected);
        if (auto* control = make_default.get())
            control->Enable(selected);
        if (auto* control = assign.get())
            control->Enable(selected && !implementation_value().empty());
    }

    void update(const std::vector<LayoutRow>& values, const Strings& implementations,
                int selected = -1)
    {
        auto* list = rows.get();
        if (!list)
            return;
        list->DeleteAllItems();
        for (size_t index = 0; index < values.size(); ++index) {
            const auto& row = values[index];
            auto name = std::get<0>(row);
            if (std::get<3>(row))
                name += " (default)";
            const long item = list->InsertItem(
                static_cast<long>(index), wxString::FromUTF8(name)
            );
            list->SetItem(item, 1, wxString::FromUTF8(std::get<1>(row)));
            list->SetItem(item, 2, wxString::FromUTF8(std::get<2>(row)));
        }
        fit_columns(*list, {"Layout", "Available to", "PCB file"});
        if (auto* control = implementation.get())
            fill(*control, implementations, implementations.empty() ? -1 : 0);
        if (selected >= 0 && selected < static_cast<int>(values.size()))
            list->SetItemState(selected, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        refresh_actions();
    }

    void show()
    {
        if (auto* control = dialog.get()) {
            control->Show();
            control->Raise();
        }
    }

    void hide()
    {
        if (auto* control = dialog.get())
            control->Hide();
    }

    void destroy()
    {
        if (auto* control = dialog.get()) {
            dialog = nullptr;
            control->Destroy();
        }
    }
};

/**
 * @brief Modeless native manager for registered block-library roots.
 *
 * @details Python owns settings persistence and the existing repository rules.
 * The dialog displays copied rows and sends stable absolute folder paths back
 * to the per-editor Python service; row indexes are never used as identity.
 */
struct LibraryManagerDialog final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxListCtrl> rows;
    wxWeakRef<wxButton> change;
    wxWeakRef<wxButton> unregister;
    wxWeakRef<wxButton> dependencies;
    wxWeakRef<wxButton> make_default;
    std::shared_ptr<std::vector<std::tuple<bool, bool, bool>>> permissions =
        std::make_shared<std::vector<std::tuple<bool, bool, bool>>>();
    std::function<void()> refresh_action_states;
    Send send;

    explicit LibraryManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "Block libraries",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.library-manager");
        window->SetMinSize(parent->FromDIP(wxSize(680, 320)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* heading = new wxStaticText(
            window, wxID_ANY,
            "Register shared block folders. Unregistering a folder never deletes its files."
        );
        body->Add(heading, 0, wxEXPAND | wxALL, gap);

        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
        rows->SetName("kicad.blocks.library-manager.rows");
        rows->InsertColumn(0, "Library", wxLIST_FORMAT_LEFT, window->FromDIP(170));
        rows->InsertColumn(1, "Version", wxLIST_FORMAT_LEFT, window->FromDIP(90));
        rows->InsertColumn(2, "Blocks", wxLIST_FORMAT_RIGHT, window->FromDIP(70));
        rows->InsertColumn(3, "Use", wxLIST_FORMAT_LEFT, window->FromDIP(145));
        rows->InsertColumn(4, "Registered folder", wxLIST_FORMAT_LEFT, window->FromDIP(390));
        body->Add(rows.get(), 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto make_button = [&](wxSizer* target, const char* label, const char* name, auto click) {
            auto* control = new wxButton(window, wxID_ANY, wxString::FromUTF8(label));
            control->SetName(name);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return control;
        };

        auto* add_actions = new wxBoxSizer(wxHORIZONTAL);
        make_button(add_actions, "Add library…", "kicad.blocks.library-manager.add",
                    [emit = send] { emit("library-add", ""); });
        make_button(add_actions, "Create library…", "kicad.blocks.library-manager.create",
                    [emit = send] { emit("library-create", ""); });
        make_button(add_actions, "Add from Git…", "kicad.blocks.library-manager.git",
                    [emit = send] { emit("library-git", ""); });
        const wxWeakRef<wxListCtrl> library_rows = rows;
        dependencies = make_button(add_actions, "Dependencies…", "kicad.blocks.library-manager.dependencies",
                                   [emit = send, library_rows] {
            auto* control = library_rows.get();
            if (!control)
                return;
            const auto index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-dependencies", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        body->Add(add_actions, 0, wxEXPAND | wxALL, gap);

        auto* selected_actions = new wxBoxSizer(wxHORIZONTAL);
        const wxWeakRef<wxListCtrl> rows_for_change = rows;
        change = make_button(selected_actions, "Change folder",
                             "kicad.blocks.library-manager.change",
                             [emit = send, rows_for_change] {
            auto* control = rows_for_change.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-change", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        const wxWeakRef<wxListCtrl> rows_for_remove = rows;
        unregister = make_button(selected_actions, "Unregister",
                                 "kicad.blocks.library-manager.unregister",
                                 [emit = send, rows_for_remove] {
            auto* control = rows_for_remove.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-remove", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        const wxWeakRef<wxListCtrl> rows_for_default = rows;
        make_default = make_button(selected_actions, "Set default",
                                   "kicad.blocks.library-manager.default",
                                   [emit = send, rows_for_default] {
            auto* control = rows_for_default.get();
            if (!control)
                return;
            const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("library-default", control->GetItemText(index, 4).ToStdString(wxConvUTF8));
        });
        const wxWeakRef<wxDialog> dialog_for_close = window;
        selected_actions->AddStretchSpacer();
        make_button(selected_actions, "Close", "kicad.blocks.library-manager.close",
                    [emit = send, dialog_for_close] {
            if (auto* control = dialog_for_close.get())
                control->Hide();
            emit("library-close", "");
        });
        body->Add(selected_actions, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(880, 500)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("library-close", "");
            event.Veto();
        });

        const wxWeakRef<wxListCtrl> rows_for_actions = rows;
        const wxWeakRef<wxButton> change_for_actions = change;
        const wxWeakRef<wxButton> unregister_for_actions = unregister;
        const wxWeakRef<wxButton> default_for_actions = make_default;
        const auto row_permissions = permissions;
        const auto deps_button = dependencies;
        refresh_action_states = [row_permissions, rows_for_actions, change_for_actions, deps_button,
                                  unregister_for_actions, default_for_actions] {
            auto* control = rows_for_actions.get();
            const long index = control
                ? control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED)
                : wxNOT_FOUND;
            const bool valid = index != wxNOT_FOUND && index >= 0 &&
                               static_cast<size_t>(index) < row_permissions->size();
            const auto flags = valid ? (*row_permissions)[static_cast<size_t>(index)]
                                     : std::tuple<bool, bool, bool>{false, false, false};
            if (auto* button = deps_button.get())
                button->Enable(valid);
            if (auto* button = change_for_actions.get())
                button->Enable(std::get<0>(flags));
            if (auto* button = unregister_for_actions.get())
                button->Enable(std::get<1>(flags));
            if (auto* button = default_for_actions.get())
                button->Enable(std::get<2>(flags));
        };
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh = refresh_action_states](wxListEvent&) {
            refresh();
        });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh = refresh_action_states](wxListEvent&) {
            refresh();
        });
        refresh_action_states();
    }

    ~LibraryManagerDialog() { destroy(); }

    bool alive() const noexcept { return dialog.get() != nullptr; }

    std::string selected_path() const
    {
        const auto* control = rows.get();
        if (!control)
            return {};
        const long index = control->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        return index == wxNOT_FOUND
                   ? std::string{}
                   : control->GetItemText(index, 4).ToStdString(wxConvUTF8);
    }

    void update(const std::vector<LibraryRow>& values, const std::string& selected)
    {
        auto* control = rows.get();
        if (!control)
            return;
        control->DeleteAllItems();
        permissions->clear();
        permissions->reserve(values.size());
        for (size_t index = 0; index < values.size(); ++index) {
            const auto& row = values[index];
            const long item = control->InsertItem(
                static_cast<long>(index), wxString::FromUTF8(std::get<0>(row))
            );
            control->SetItem(item, 1, wxString::FromUTF8(std::get<1>(row)));
            control->SetItem(item, 2, wxString::FromUTF8(std::get<2>(row)));
            control->SetItem(item, 3, wxString::FromUTF8(std::get<3>(row)));
            control->SetItem(item, 4, wxString::FromUTF8(std::get<4>(row)));
            permissions->emplace_back(std::get<5>(row), std::get<6>(row), std::get<7>(row));
            if (std::get<4>(row) == selected)
                control->SetItemState(item, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        }
        fit_columns(*control, {"Library", "Version", "Blocks", "Use", "Registered folder"});
        if (refresh_action_states)
            refresh_action_states();
    }

    void show()
    {
        if (auto* control = dialog.get()) {
            control->Show();
            control->Raise();
        }
    }

    void hide()
    {
        if (auto* control = dialog.get())
            control->Hide();
    }

    void destroy()
    {
        if (auto* control = dialog.get()) {
            dialog = nullptr;
            control->Destroy();
        }
    }
};

/**
 * @brief Check whether a live AUI manager still contains a window pane.
 *
 * @details Pane indices are transient. Enumerate the current manager snapshot
 * and compare opaque KUA window handles rather than retaining a pane index.
 */
bool aui_contains_window(const kua::aui_client& docking, kua::aui_manager_handle manager,
                         kua::window_handle window)
{
    const auto count = docking.pane_count(manager);
    if (!count)
        return false;
    for (std::uint32_t index = 0; index < *count; ++index) {
        const auto pane = docking.pane_window(manager, index);
        if (pane && *pane == window)
            return true;
    }
    return false;
}

/**
 * @brief Detach a panel before destroying its KUA-tracked native window.
 *
 * @details If a failed detach still leaves the window in a live AUI manager,
 * keep the child alive rather than leave the manager with a dangling pointer.
 * The editor frame remains the final owner and will reclaim its child tree.
 */
void detach_and_destroy_panel(const kua::aui_client& docking, const kua::window_client& windows,
                              kua::aui_manager_handle manager, kua::window_handle window)
{
    const auto detached = docking.detach_pane(manager, window);
    if (detached == kua::aui_operation_result::applied)
        (void)docking.update(manager);
    else if (detached == kua::aui_operation_result::error && aui_contains_window(docking, manager, window))
        return;

    (void)windows.destroy(window);
}

// Keep KiCad's grid and all its built-in fields intact. Only install these
// rows after the same typed instance snapshot has populated the staged form.
constexpr const char* category = "kicad_blocks_selection";
constexpr std::array<const char*, 3> block_rows{
    "kicad_blocks_instance", "kicad_blocks_revision", "kicad_blocks_implementation"};

void clear_selection_properties(const KUA_HostApi* host, kua::editor_frame_handle frame) noexcept
{
    const kua::properties_client properties(host);
    const auto panel = properties.panel_for(frame);
    if (!panel)
        return;
    const auto grid = properties.grid_for(*panel);
    if (!grid || !properties.property_index(*grid, category))
        return;
    for (const char* name : block_rows)
        (void)properties.remove(*grid, name);
    (void)properties.remove(*grid, category);
}

void show_selection_properties(const KUA_HostApi* host, kua::editor_frame_handle frame,
                               const Strings& summary)
{
    clear_selection_properties(host, frame);
    if (summary.size() != block_rows.size())
        return;
    const kua::properties_client properties(host);
    const auto panel = properties.panel_for(frame);
    if (!panel)
        return;
    const auto grid = properties.grid_for(*panel);
    if (!grid || properties.append_category(*grid, "KiCad Blocks", category) !=
                     kua::property_operation_result::applied)
        return;
    const char* labels[] = {"Instance", "Source", "Implementation"};
    for (size_t i = 0; i < block_rows.size(); ++i) {
        const auto* name = block_rows[i];
        if (properties.append_string_in_category(*grid, category, labels[i], name, summary[i].c_str()) !=
                kua::property_operation_result::applied ||
            properties.set_read_only(*grid, name, true) != kua::property_operation_result::applied) {
            clear_selection_properties(host, frame);
            return;
        }
    }
}

/**
 * @brief Own one editor's Blocks menu and dockable Functional Block Library pane.
 *
 * @details The editor frame, AUI manager and panel are host-owned resources.
 * This class stores only weak wx references and opaque KUA handles. The
 * browser pane has a stable AUI name so KiCad can retain its docking state.
 * Python callbacks are resolved by module/name into the owning subinterpreter.
 */
class Editor final : public wxEvtHandler
{
    wxTimer timer{this};
    std::unique_ptr<SymbolIntegration> integration;
    std::unique_ptr<EditorMenus> locations;
    std::unique_ptr<Results> activity = std::make_unique<Results>();
    kua::properties_slot<InstancePanel> block;
    wxWeakRef<wxFrame> frame;
    wxWeakRef<wxWindow> symbol_editor;
    wxWeakRef<wxMenu> symbol_menu;
    uint64_t symbol_token{};
    std::vector<Command> menu_commands;
    std::map<std::string, int> command_ids;
    int selection_count = 0;
    int symbol_count = 0;
    bool sheet_selected = false;
    Send send;
    const KUA_HostApi* host{};
    kua::editor_frame_handle editor_frame;
    kua::aui_manager_handle browser_manager;
    kua::window_handle browser_panel_handle;
    wxWeakRef<wxMenu> menu;
    std::unique_ptr<Browser> browser;
    std::unique_ptr<LayoutManagerDialog> layout_manager;
    std::unique_ptr<LibraryManagerDialog> library_manager;

    /**
     * @brief Create, register and attach the native panel to the current editor's AUI manager.
     * @details The panel remains host-tracked while docked or hidden. The editor's existing manager owns only its
     * docking relationship; KUA's window registry remains responsible for native window lifetime.
     */
    void create_browser()
    {
        auto* owner = frame.get();
        if (!owner || !host)
            throw std::runtime_error("The editor closed");

        kua::window_client windows(host);
        kua::aui_client docking(host);
        const auto manager = docking.manager_for(editor_frame);
        if (!manager)
            throw std::runtime_error("The editor does not expose a native AUI docking manager");

        const auto panel_handle =
            windows.create(editor_frame, KUA_UI_WINDOW_PANEL, wxID_ANY, "Functional Block Library", wxTAB_TRAVERSAL);
        if (!panel_handle)
            throw std::runtime_error("KUA could not create the Blocks browser panel");

        auto* panel = wxDynamicCast(kua::borrowed_wx_window(host, panel_handle->value()).get(), wxPanel);
        if (!panel) {
            (void)windows.destroy(*panel_handle);
            throw std::runtime_error("KUA could not resolve the Blocks browser panel");
        }

        panel->SetName("kicad.blocks.library");
        panel->SetLabel("Functional Block Library");

        const auto minimum = owner->FromDIP(wxSize(590, 420));
        auto preferred = owner->FromDIP(wxSize(1000, 675));
        const int display = wxDisplay::GetFromWindow(owner);
        const auto area = wxDisplay(display == wxNOT_FOUND ? 0u : static_cast<unsigned>(display)).GetClientArea();
        preferred.x = std::max(minimum.x, std::min(preferred.x, area.width - 32));
        preferred.y = std::max(minimum.y, std::min(preferred.y, area.height - 70));
        KUA_AuiPaneOptions options{};
        options.name = "kicad_blocks.functional_block_library";
        options.caption = "Functional Block Library";
        options.direction = KUA_AUI_FLOATING;
        options.layer = 0;
        options.row = 0;
        options.position = 0;
        options.best_width = preferred.GetWidth();
        options.best_height = preferred.GetHeight();
        options.min_width = minimum.GetWidth();
        options.min_height = minimum.GetHeight();
        options.flags = KUA_AUI_CLOSE_BUTTON | KUA_AUI_PIN_BUTTON | KUA_AUI_CAPTION_VISIBLE |
                        KUA_AUI_PANE_BORDER | KUA_AUI_MOVABLE | KUA_AUI_RESIZABLE | KUA_AUI_FLOATABLE |
                        KUA_AUI_DOCKABLE | KUA_AUI_TOP_DOCKABLE | KUA_AUI_BOTTOM_DOCKABLE |
                        KUA_AUI_LEFT_DOCKABLE | KUA_AUI_RIGHT_DOCKABLE;

        if (docking.add_pane(*manager, *panel_handle, options) != kua::aui_operation_result::applied) {
            (void)windows.destroy(*panel_handle);
            throw std::runtime_error("KiCad rejected the Blocks browser AUI pane");
        }

        (void)docking.set_floating_geometry(*manager, *panel_handle,
            area.x + (area.width - preferred.x) / 2, area.y + (area.height - preferred.y) / 2,
            preferred.x, preferred.y);
        auto cleanup = [&] {
            detach_and_destroy_panel(docking, windows, *manager, *panel_handle);
        };
        if (docking.update(*manager) != kua::aui_operation_result::applied) {
            cleanup();
            throw std::runtime_error("KiCad could not apply the Blocks browser docking layout");
        }

        try {
            browser = std::make_unique<Browser>(panel, send, host, editor_frame, *panel_handle);
            if (docking.update(*manager) != kua::aui_operation_result::applied)
                throw std::runtime_error("KiCad could not lay out the Blocks browser controls");
        } catch (...) {
            browser.reset();
            cleanup();
            throw;
        }

        browser_manager = *manager;
        browser_panel_handle = *panel_handle;
    }

  public:
    /**
     * @brief Construct the Blocks menu for the current editor.
     *
     * @param callback Module-level Python command handler executed in this editor's subinterpreter.
     * @param commands UTF-8 action identifiers, labels and accessible help text.
     * @details Must be called from the owning editor's GUI thread during on_editor_created.
     */
    Editor(const py::function& callback, const std::vector<Command>& commands)
        : send(native_editor::callback(callback))
    {
        const auto current = native_editor::current();
        host = current.host;
        editor_frame = current.frame;

        auto* window = kua::borrowed_wx_window(host, editor_frame.value()).get();
        frame = wxDynamicCast(window, wxFrame);
        if (!frame || !frame->GetMenuBar())
            throw std::runtime_error("KiCad Blocks requires an editor menu bar");

        Bind(wxEVT_TIMER, [this](wxTimerEvent&) { send("tick", ""); });
        menu_commands = commands;
        if (host == schematic_host && schematic_ui)
            integration = std::make_unique<SymbolIntegration>(host, editor_frame, send);
        if (!ensure_menu())
            throw std::runtime_error("Cannot attach Blocks menu");
        locations = std::make_unique<EditorMenus>(frame.get(), host, editor_frame, send);
        frame->Bind(wxEVT_IDLE, &Editor::on_idle, this);
    }

  private:
    bool enabled(const std::string& action) const
    {
        if (action == "create-block")
            return selection_count == 0 || sheet_selected || symbol_count > 0;
        if (action == "apply-multiple-pcb-layouts")
            return selection_count >= 2 && symbol_count == selection_count;
        if (action == "open-implementation" || action == "configure-instance" || action == "make-local-copy" ||
            action == "synchronize-local-copy" || action == "apply-pcb-layout")
            return selection_count == 1 && symbol_count == 1;
        return true;
    }

    // KiCad rebuilds its menu bar after CreateKiWindow and on settings changes.
    // Wait until idle so we never mutate a menu in the middle of a host rebuild.
    void on_idle(wxIdleEvent& event)
    {
        event.Skip();
        if (frame && !frame->IsBeingDeleted()) {
            ensure_menu();
            locations->install();
            ensure_symbol_menu();
            if (integration)
                integration->menus();
        }
    }

    void ensure_symbol_menu()
    {
        if (!has_schematic_tools() || !symbol_editor_open())
            return;
        auto* player = wxDynamicCast(symbol_editor.get(), wxFrame);
        auto* bar = player ? player->GetMenuBar() : nullptr;
        if (!bar || (symbol_menu && symbol_menu->GetMenuBar() == bar) || bar->FindMenu("Blocks") != wxNOT_FOUND)
            return;
        auto group = std::make_unique<wxMenu>();
        auto add = [&](const char* command, const char* label, const char* help) {
            const int id = group->Append(wxID_ANY, wxString::FromUTF8(label), wxString::FromUTF8(help))->GetId();
            group->Bind(wxEVT_MENU, [emit = send, command](wxCommandEvent&) { emit(command, ""); }, id);
        };
        add("save-project-symbol", "Save project library and review facade…",
            "Save all edits in this project library, then review the active block for publication");
        add("revert-project-symbol", "Revert project facade…", "Discard unsaved edits to this block symbol");
        if (bar->Append(group.get(), "&Blocks"))
            symbol_menu = group.release();
    }

    void remove_symbol_menu()
    {
        auto* bar = symbol_menu ? symbol_menu->GetMenuBar() : nullptr;
        for (size_t i = 0; bar && i < bar->GetMenuCount(); ++i) {
            if (bar->GetMenu(i) == symbol_menu.get()) {
                delete bar->Remove(i);
                break;
            }
        }
        symbol_menu = nullptr;
    }

    bool ensure_menu()
    {
        auto* bar = frame->GetMenuBar();
        if (!bar)
            return false;
        if (menu && menu->GetMenuBar() == bar)
            return true;
        auto owned = std::make_unique<wxMenu>();
        // Keep the four everyday schematic actions directly accessible. The
        // PCB editor only registers a single action and needs no submenus.
        const std::map<std::string, std::string> sections = {
            {"edit-facade-pins", "Library tools"}, {"publish-block", "Library tools"},
            {"validate-libraries", "Library tools"}, {"libraries", "Library tools"},
            {"library-symbol", "Library tools"}, {"library-implementations", "Library tools"},
            {"library-layouts", "Library tools"}, {"library-parameters", "Library tools"},
            {"library-profiles", "Library tools"},
            {"make-local-copy", "Local copy"}, {"synchronize-local-copy", "Local copy"},
            {"recursive-bom", "Reports"}, {"recursive-erc", "Reports"},
            {"apply-pcb-layout", "PCB layouts"}, {"apply-multiple-pcb-layouts", "PCB layouts"},
        };
        std::map<std::string, wxMenu*> groups;
        command_ids.clear();
        for (const auto& [action, label, tip] : menu_commands) {
            wxMenu* target = owned.get();
            if (const auto group = sections.find(action); group != sections.end()) {
                auto& submenu = groups[group->second];
                if (!submenu) {
                    if (groups.size() == 1 && owned->GetMenuItemCount())
                        owned->AppendSeparator();
                    submenu = new wxMenu();
                    owned->AppendSubMenu(submenu, wxString::FromUTF8(group->second));
                }
                target = submenu;
            }
            auto* item = target->Append(wxID_ANY, wxString::FromUTF8(label), wxString::FromUTF8(tip));
            command_ids.emplace(action, item->GetId());
            item->Enable(enabled(action));
            target->Bind(
                wxEVT_MENU, [emit = send, command = action](wxCommandEvent&) { emit(command, ""); }, item->GetId());
        }
        if (!bar->Append(owned.get(), "&Blocks"))
            return false;
        menu = owned.release();
        return true;
    }

  public:
    /** @brief Detach and destroy this editor's native pane, then remove its Blocks menu. */
    ~Editor() { close(); }

    /**
     * @brief Release editor-owned resources without destroying the KiCad frame.
     *
     * @details The AUI pane must be detached and the manager updated before
     * KUA destroys the tracked panel. If the editor has already been revoked,
     * the host safely rejects stale tokens and owns final child-tree cleanup.
     */
    void close()
    {
        timer.Stop();
        locations.reset();
        integration.reset();
        remove_symbol_menu();
        symbol_editor = nullptr;
        if (frame)
            frame->Unbind(wxEVT_IDLE, &Editor::on_idle, this);
        activity.reset();
        clear_selection_properties(host, editor_frame);
        block.reset();
        library_manager.reset();
        layout_manager.reset();
        browser.reset();
        if (browser_panel_handle) {
            const kua::aui_client docking(host);
            const kua::window_client windows(host);
            if (browser_manager)
                detach_and_destroy_panel(docking, windows, browser_manager, browser_panel_handle);
            else
                (void)windows.destroy(browser_panel_handle);
        }
        browser_panel_handle = {};
        browser_manager = {};

        auto* bar = frame ? frame->GetMenuBar() : nullptr;
        if (bar && menu) {
            for (size_t i = 0; i < bar->GetMenuCount(); ++i) {
                if (bar->GetMenu(i) == menu.get()) {
                    delete bar->Remove(i);
                    break;
                }
            }
        }
        menu = nullptr;
        frame = nullptr;
    }

    /**
     * @brief Show or recreate the editor's dockable browser and return its search query.
     *
     * @return The current UTF-8 search string used by Python to filter library records.
     * @details The AUI pane is reused when hidden and recreated only after its native window is gone.
     */
    std::string show_browser()
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!browser || !browser->alive()) {
            browser.reset();
            browser_panel_handle = {};
            browser_manager = {};
            create_browser();
        }

        kua::aui_client docking(host);
        if (docking.show_pane(browser_manager, browser_panel_handle, true) != kua::aui_operation_result::applied ||
            docking.update(browser_manager) != kua::aui_operation_result::applied)
            throw std::runtime_error("KiCad could not show the Blocks browser pane");

        if (auto* top = wxGetTopLevelParent(browser->panel.get()))
            top->Raise();
        browser->focus_search();
        return browser->search_text();
    }

    /** @brief Show the selected block's modeless native PCB layout manager. */
    void show_layout_manager(const std::string& block_name)
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!layout_manager || !layout_manager->alive())
            layout_manager = std::make_unique<LayoutManagerDialog>(frame.get(), send);
        layout_manager->dialog->SetTitle(wxString::FromUTF8("PCB layouts — " + block_name));
        layout_manager->show();
    }

    /** @brief Replace the layout manager with a copied manifest snapshot. */
    void layout_manager_rows(const std::vector<LayoutRow>& rows, const Strings& implementations,
                             int selected)
    {
        if (layout_manager)
            layout_manager->update(rows, implementations, selected);
    }

    /** @brief Return the selected implementation label from the native chooser. */
    std::string layout_manager_implementation() const
    {
        return layout_manager ? layout_manager->implementation_value() : std::string{};
    }

    /** @brief Hide the modeless dialog without changing its owning editor. */
    void close_layout_manager()
    {
        if (layout_manager)
            layout_manager->hide();
    }

    /** @brief Show the editor-owned native library-root manager. */
    void show_library_manager()
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!library_manager || !library_manager->alive())
            library_manager = std::make_unique<LibraryManagerDialog>(frame.get(), send);
        library_manager->show();
    }

    /** @brief Replace the library manager with copied registered-folder rows. */
    void library_manager_rows(const std::vector<LibraryRow>& rows, const std::string& selected)
    {
        if (library_manager)
            library_manager->update(rows, selected);
    }

    /** @brief Return the selected absolute folder path from the native table. */
    std::string library_manager_selection() const
    {
        return library_manager ? library_manager->selected_path() : std::string{};
    }

    /** @brief Hide the modeless library manager without destroying its editor owner. */
    void close_library_manager()
    {
        if (library_manager)
            library_manager->hide();
    }

    /** @brief Enable native menu actions based on the copied current selection summary. */
    void selection(int count, int symbols, bool sheet)
    {
        selection_count = count;
        symbol_count = symbols;
        sheet_selected = sheet;
        if (locations)
            locations->selection(count, symbols, sheet);
        if (!menu)
            return;
        for (const auto& [action, id] : command_ids)
            if (auto* item = menu->FindItem(id))
                item->Enable(enabled(action));
    }

    /**
     * @brief Show a Blocks context menu at the screen position of a native canvas event.
     *
     * @details Uses the same command identifiers and enablement state as the editor
     * menu. The menu and its command bindings are scoped to this native popup; no
     * wxWidgets object or pointer crosses the Python boundary.
     */
    bool popup_context_menu(const std::vector<Command>& commands, std::int32_t screen_x, std::int32_t screen_y)
    {
        auto* owner = frame.get();
        if (!owner || commands.empty())
            return false;

        wxMenu popup;
        for (const auto& [action, label, tip] : commands) {
            auto* entry = popup.Append(wxID_ANY, wxString::FromUTF8(label), wxString::FromUTF8(tip));
            if (!entry)
                continue;

            entry->Enable(enabled(action));

            popup.Bind(
                wxEVT_MENU, [emit = send, command = action](wxCommandEvent&) { emit(command, ""); }, entry->GetId());
        }

        if (popup.GetMenuItemCount() == 0)
            return false;

        const auto client_position = owner->ScreenToClient(wxPoint(screen_x, screen_y));
        (void)owner->PopupMenu(&popup, client_position);
        return true;
    }

    /** @brief Replace visible rows with the Python service's filtered result snapshot. */
    void results(const Strings& labels, int index, const Strings& roots, const std::vector<int>& groups)
    {
        if (browser)
            browser->results(labels, index, roots, groups);
    }

    /** @brief Replace the detail text and available implementation/layout choices. */
    void details(const std::string& text, const Strings& implementations, const Strings& layouts,
                 bool has_block, bool can_manage_profiles)
    {
        if (browser && browser->alive()) {
            browser->summary->selection_info(text);
            browser->details(implementations, layouts, has_block, can_manage_profiles);
        }
    }

    void previews(const std::string& key, const Asset& symbol, const Assets& circuits,
                  const Assets& boards, const CatalogInfo& text, bool reload)
    {
        if (browser && browser->alive()) {
            if (key != browser->selected_key) {
                if (browser->variants->GetCount())
                    browser->variants->SetSelection(0);
                if (browser->layouts->GetCount())
                    browser->layouts->SetSelection(0);
            }
            browser->selected_key = key;
            browser->preview->update(key, symbol, circuits, boards, text, reload);
        }
    }

    // Only the child is ours. KiCad keeps the panel, its own grid and the
    // AUI pane. Explicit Configure can reveal a hidden pane, selection cannot.
    bool attach() { return frame && block.attach(host, editor_frame, send); }

    bool edit_symbol(const std::string& library, const std::string& name, const std::string& catalog)
    {
        if (!frame)
            return false;
        const auto token = kua::editor_client(host, editor_frame).open_library_symbol(library, name, catalog);
        if (!token)
            return false;
        auto* window = kua::borrowed_wx_window(host, token->value()).get();
        if (window != symbol_editor.get())
            remove_symbol_menu();
        symbol_editor = window;
        symbol_token = token->value();
        ensure_symbol_menu();
        return symbol_editor.get() != nullptr;
    }

    bool has_schematic_tools() const
    {
        return frame && host == schematic_host && schematic_tools;
    }

    std::string document_uuid() const
    {
        return kua::editor_client(host, editor_frame).document_uuid().value_or("");
    }

    bool place_symbol(const std::string& root, const std::string& sheet, const std::string& library,
                      const std::string& name, const std::string& catalog)
    {
        if (!has_schematic_tools() || schematic_tools->place_symbol(
                editor_frame.value(), root.c_str(), sheet.c_str(), library.c_str(), name.c_str(), catalog.c_str()) != 1)
            return false;
        if (browser && browser->alive() && wxGetTopLevelParent(browser->panel.get()) != frame.get()) {
            const kua::aui_client docking(host);
            (void)docking.show_pane(browser_manager, browser_panel_handle, false);
            (void)docking.update(browser_manager);
            frame->Raise();
        }
        return true;
    }

    int select_symbol_at(double x, double y)
    {
        if (!has_schematic_tools())
            return -1;
        const auto scope = kua::editor_client(host, editor_frame).active_scope();
        return scope ? schematic_tools->select_symbol_at(editor_frame.value(), scope->document_uuid.c_str(),
                                                         scope->sheet_path.c_str(), x, y) : -1;
    }

    int symbol_action(const std::string& library, const std::string& name, const std::string& catalog,
                      const std::string& command)
    {
        if (!has_schematic_tools() || !symbol_editor_open())
            return 0;
        const int op = command == "save" ? KUA_SYMBOL_SAVE_LIBRARY :
                       command == "revert" ? KUA_SYMBOL_REVERT : KUA_SYMBOL_QUERY;
        return schematic_tools->symbol_editor(symbol_token, library.c_str(), name.c_str(), catalog.c_str(), op);
    }

    bool symbol_editor_open() const
    {
        return symbol_editor && !symbol_editor->IsBeingDeleted();
    }

    void visible(bool show, bool focus)
    {
        if (!block)
            return;
        if (!show)
            clear_selection_properties(host, editor_frame);
        block->Show(show);
        auto* parent = block->GetParent();
        parent->Layout();
        if (show && focus) {
            const kua::aui_client docking(host);
            if (auto manager = docking.manager_for(editor_frame)) {
                (void)docking.show_pane(*manager, block.panel(), true);
                (void)docking.update(*manager);
            }
            block->focus();
        }
    }

    // A native grid rebuild can discard the category without a selection
    // notification. Leave the live form (including focus and draft) untouched.
    bool restore_summary(const Strings& summary)
    {
        if (!block.refresh(host, editor_frame))
            return false;
        const kua::properties_client client(host);
        const auto grid = client.grid_for(block.panel());
        if (grid && !client.property_index(*grid, category))
            show_selection_properties(host, editor_frame, summary);
        return true;
    }

    void schedule(int ms) { timer.StartOnce(ms); }

    void clear_search()
    {
        if (browser && browser->search)
            browser->search->ChangeValue("");
    }

    void render(const std::string& title, const std::vector<Field>& fields, const Values& values,
                const Strings& info, const Choices& actions, const Strings& summary, bool editable)
    {
        if (block) {
            show_selection_properties(host, editor_frame, summary);
            block->render(title, fields, values, info, actions, summary, editable);
        }
    }

    void state(const std::string& text, bool dirty, bool busy)
    {
        if (block)
            block->state(text, dirty, busy);
    }

    Values values() const { return block ? block->values() : Values{}; }
    void set_values(const Values& values)
    {
        if (block)
            block->set_values(values);
    }


    RowResult manage(const std::string& title, const Strings& columns, const std::vector<Strings>& rows,
                     const std::vector<RowAction>& actions, int selected)
    {
        return manage_rows(frame.get(), title, columns, rows, actions, selected);
    }

    std::optional<Values> form(const std::string& title, const std::string& intro,
                               const std::vector<Field>& fields, const Values& initial,
                               const std::string& accept)
    {
        return edit_form(frame.get(), title, intro, fields, initial, accept);
    }

    bool review(const std::string& title, const std::string& intro, const Strings& columns,
                const std::vector<Strings>& rows, const std::string& accept)
    {
        return review_changes(frame.get(), title, intro, columns, rows, accept);
    }

    void report(const std::string& text, bool running)
    {
        if (activity)
            activity->update(frame.get(), text, running);
    }

    std::string save_board(const std::string& path)
    {
        if (!frame)
            return {};
        wxFileName file(wxString::FromUTF8(path));
        wxFileDialog save(frame.get(), "Save merged PCB copy", file.GetPath(), file.GetFullName(),
                          "KiCad PCB (*.kicad_pcb)|*.kicad_pcb", wxFD_SAVE);
        return save.ShowModal() == wxID_OK ? save.GetPath().ToStdString(wxConvUTF8) : "";
    }

    bool confirm(const std::string& prompt)
    {
        return wxMessageBox(wxString::FromUTF8(prompt), "KiCad Blocks",
                            wxYES_NO | wxNO_DEFAULT | wxICON_QUESTION, frame.get()) == wxYES;
    }

    std::string output(bool bom)
    {
        if (bom) {
            wxFileDialog save(frame.get(), "Export recursive BOM", {}, "blocks.csv",
                              "CSV files (*.csv)|*.csv", wxFD_SAVE | wxFD_OVERWRITE_PROMPT);
            return save.ShowModal() == wxID_OK ? save.GetPath().ToStdString(wxConvUTF8) : "";
        }
        wxDirDialog directory(frame.get(), "Select the folder for recursive ERC reports");
        return directory.ShowModal() == wxID_OK ? directory.GetPath().ToStdString(wxConvUTF8) : "";
    }

    /** @brief Choose an existing directory in a native dialog owned by this editor. */
    std::string directory_dialog(const std::string& title, const std::string& initial)
    {
        if (!frame)
            return {};
        wxDirDialog dialog(
            frame.get(), wxString::FromUTF8(title), wxString::FromUTF8(initial),
            wxDD_DEFAULT_STYLE | wxDD_NEW_DIR_BUTTON
        );
        return dialog.ShowModal() == wxID_OK
                   ? dialog.GetPath().ToStdString(wxConvUTF8)
                   : std::string{};
    }

    /** @brief Ask for one short value using a parented native wxWidgets dialog. */
    std::pair<bool, std::string> prompt(
        const std::string& title, const std::string& message, const std::string& initial
    )
    {
        if (!frame)
            return {false, {}};
        wxTextEntryDialog dialog(
            frame.get(), wxString::FromUTF8(message), wxString::FromUTF8(title),
            wxString::FromUTF8(initial)
        );
        if (dialog.ShowModal() != wxID_OK)
            return {false, {}};
        return {true, dialog.GetValue().ToStdString(wxConvUTF8)};
    }

    /** @brief Select an existing file in a native dialog owned by this editor. */
    std::string file_dialog(
        const std::string& title, const std::string& wildcard, const std::string& initial
    )
    {
        if (!frame)
            return {};
        wxString directory;
        wxString filename;
        if (!initial.empty()) {
            const wxFileName path(wxString::FromUTF8(initial));
            if (path.IsOk()) {
                directory = path.GetPath();
                filename = path.GetFullName();
            }
        }
        wxFileDialog dialog(
            frame.get(), wxString::FromUTF8(title), directory, filename,
            wxString::FromUTF8(wildcard), wxFD_OPEN | wxFD_FILE_MUST_EXIST
        );
        return dialog.ShowModal() == wxID_OK
                   ? dialog.GetPath().ToStdString(wxConvUTF8)
                   : std::string{};
    }

    /** @brief Edit a library manifest and inspect pinned Git revisions before a worker fetches them. */
    std::pair<std::string, std::string> package_dialog(
        const std::string& library, const std::string& manifest, const std::string& summary)
    {
        if (!frame)
            return {};
        wxDialog dialog(frame.get(), wxID_ANY, "Library dependencies — " + wxString::FromUTF8(library),
                        wxDefaultPosition, wxDefaultSize, wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog.SetName("kicad.blocks.library-dependencies");
        const auto gap = dialog.FromDIP(10);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto add_label = [&](const wxString& title) {
            body->Add(new wxStaticText(&dialog, wxID_ANY, title), 0, wxLEFT | wxRIGHT | wxTOP, gap);
        };
        add_label("kicad-blocks.toml");
        auto* edit = new wxTextCtrl(&dialog, wxID_ANY, wxString::FromUTF8(manifest), wxDefaultPosition,
                                    wxDefaultSize, wxTE_MULTILINE | wxTE_DONTWRAP);
        edit->SetName("kicad.blocks.library-dependencies.manifest");
        edit->SetFont(wxFontInfo(edit->GetFont().GetPointSize()).Family(wxFONTFAMILY_TELETYPE));
        body->Add(edit, 3, wxEXPAND | wxALL, gap);
        add_label("Requirements and installed versions");
        auto* tree = new wxTextCtrl(&dialog, wxID_ANY, wxString::FromUTF8(summary), wxDefaultPosition,
                                    wxDefaultSize, wxTE_MULTILINE | wxTE_READONLY | wxTE_DONTWRAP);
        body->Add(tree, 2, wxEXPAND | wxALL, gap);
        add_label("Local folders stay linked. Install uses locked commits. Update checks Git.");
        auto* buttons = new wxBoxSizer(wxHORIZONTAL);
        auto* link = new wxButton(&dialog, wxID_ANY, wxString::FromUTF8("Link folder…"));
        link->SetName("kicad.blocks.library-dependencies.link");
        link->SetToolTip("Add a local library path to the manifest for review before saving.");
        link->Bind(wxEVT_BUTTON, [&dialog](wxCommandEvent&) { dialog.EndModal(wxID_ADD); });
        buttons->Add(link, 0, wxRIGHT, gap);
        buttons->AddStretchSpacer();
        auto* update = new wxButton(&dialog, wxID_APPLY, "Save and update");
        update->Bind(wxEVT_BUTTON, [&dialog](wxCommandEvent&) { dialog.EndModal(wxID_APPLY); });
        buttons->Add(update, 0, wxRIGHT, gap);
        auto* install = new wxButton(&dialog, wxID_OK, "Save and install");
        install->SetDefault();
        buttons->Add(install, 0, wxRIGHT, gap);
        buttons->Add(new wxButton(&dialog, wxID_CANCEL, "Cancel"));
        body->Add(buttons, 0, wxEXPAND | wxALL, gap);
        dialog.SetSizer(body);
        dialog.SetMinSize(dialog.FromDIP(wxSize(560, 400)));
        dialog.SetSize(dialog.FromDIP(wxSize(760, 550)));
        dialog.CentreOnParent();
        const int result = dialog.ShowModal();
        if (result != wxID_OK && result != wxID_APPLY && result != wxID_ADD)
            return {};
        const auto* action = result == wxID_ADD ? "link" : (result == wxID_OK ? "install" : "update");
        return {action, edit->GetValue().ToStdString(wxConvUTF8)};
    }

    /** @brief Display copied worker choices in an editor-owned native dialog. */
    int choose(const std::string& title, const std::string& prompt, const Strings& choices)
    {
        if (!frame || choices.empty())
            return -1;
        wxArrayString labels;
        for (const auto& choice : choices)
            labels.Add(wxString::FromUTF8(choice));
        wxSingleChoiceDialog dialog(frame.get(), wxString::FromUTF8(prompt),
                                    wxString::FromUTF8(title), labels);
        dialog.SetSelection(0);
        return dialog.ShowModal() == wxID_OK ? dialog.GetSelection() : -1;
    }

    /** @brief Show one native error message owned by the active editor frame. */
    void error(const std::string& text)
    {
        wxMessageBox(wxString::FromUTF8(text), "KiCad Blocks", wxOK | wxICON_ERROR, frame.get());
    }
};

} // namespace

/**
 * @brief Register the Blocks-specific native Editor type in the plugin's Python module.
 *
 * @param module Per-editor Python extension module owned by KUA.
 * @details This binding exposes no KiCad or wxWidgets pointers to Python.
 * Methods are synchronous GUI-thread calls made through the active KUA context.
 */
void kua_bind_plugin(py::module_& module)
{
    py::class_<Editor>(module, "Editor")
        .def(py::init<const py::function&, const std::vector<Command>&>())
        .def("has_schematic_tools", &Editor::has_schematic_tools)
        .def("document_uuid", &Editor::document_uuid)
        .def("place_symbol", &Editor::place_symbol)
        .def("select_symbol_at", &Editor::select_symbol_at)
        .def("symbol_action", &Editor::symbol_action)
        .def("edit_symbol", &Editor::edit_symbol)
        .def("symbol_editor_open", &Editor::symbol_editor_open)
        .def("show_browser", &Editor::show_browser)
        .def("show_layout_manager", &Editor::show_layout_manager)
        .def("layout_manager_rows", &Editor::layout_manager_rows)
        .def("layout_manager_implementation", &Editor::layout_manager_implementation)
        .def("close_layout_manager", &Editor::close_layout_manager)
        .def("show_library_manager", &Editor::show_library_manager)
        .def("package_dialog", &Editor::package_dialog)
        .def("library_manager_rows", &Editor::library_manager_rows)
        .def("library_manager_selection", &Editor::library_manager_selection)
        .def("close_library_manager", &Editor::close_library_manager)
        .def("clear_search", &Editor::clear_search)
        .def("attach", &Editor::attach)
        .def("visible", &Editor::visible)
        .def("schedule", &Editor::schedule)
        .def("render", &Editor::render)
        .def("restore_summary", &Editor::restore_summary)
        .def("state", &Editor::state)
        .def("values", &Editor::values)
        .def("set_values", &Editor::set_values)
        .def("manage", &Editor::manage)
        .def("form", &Editor::form)
        .def("review", &Editor::review)
        .def("report", &Editor::report)
        .def("save_board", &Editor::save_board)
        .def("confirm", &Editor::confirm)
        .def("output", &Editor::output)
        .def("prompt", &Editor::prompt)
        .def("directory_dialog", &Editor::directory_dialog)
        .def("file_dialog", &Editor::file_dialog)
        .def("choose", &Editor::choose)
        .def("selection", &Editor::selection)
        .def("popup_context_menu", &Editor::popup_context_menu)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("previews", &Editor::previews)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
