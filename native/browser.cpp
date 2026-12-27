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

#include <kicad_unstable_api/properties_client.hpp>
#include <wx/choicdlg.h>
#include <wx/filedlg.h>
#include <wx/filename.h>
#include <wx/timer.h>
#include <wx/artprov.h>
#include <wx/button.h>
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
using Strings = std::vector<std::string>;
using Command = std::tuple<std::string, std::string, std::string>;
using LayoutRow = std::tuple<std::string, std::string, std::string, bool>;
using LibraryRow = std::tuple<std::string, std::string, std::string, std::string, bool, bool>;
using LibraryRows = std::vector<LibraryRow>;
using Send = std::function<void(const std::string&, const std::string&)>;

} // namespace

#include "instance_panel.hpp"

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
struct Browser final
{
    wxWeakRef<wxPanel> panel;
    wxWeakRef<wxSearchCtrl> search;
    wxWeakRef<wxListBox> records;
    wxWeakRef<wxTextCtrl> summary;
    wxWeakRef<wxChoice> variants;
    wxWeakRef<wxChoice> layouts;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> board;
    wxWeakRef<wxButton> manage;
    wxWeakRef<wxButton> layout_manage;
    wxWeakRef<wxButton> publish;
    wxWeakRef<wxButton> place;

    explicit Browser(wxPanel* parent, const Send& send) : panel(parent)
    {
        const auto gap = parent->FromDIP(8);
        auto* body = new wxBoxSizer(wxVERTICAL);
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
        search->SetDescriptiveText("Search blocks, pins and parameters");
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& e) {
            send("search", e.GetString().ToStdString(wxConvUTF8));
        });
        body->Add(search.get(), 0, wxEXPAND | wxALL, gap);
        auto* tools = row();
        auto* libraries = button(tools, "Libraries…", "Add, create, change, unregister or choose the default library", [send] {
            send("libraries", "");
        });
        libraries->SetName("kicad.blocks.manage-libraries");
        tools->AddStretchSpacer();
        button(tools, "Refresh", "Reload all registered libraries", [send] { send("refresh", ""); });

        records = new wxListBox(parent, wxID_ANY);
        records->Bind(wxEVT_LISTBOX, [send](wxCommandEvent& e) {
            send("select", std::to_string(e.GetSelection()));
        });
        records->SetMinSize(parent->FromDIP(wxSize(120, 55)));
        body->Add(records.get(), 2, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        summary = new wxTextCtrl(parent, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                 wxTE_MULTILINE | wxTE_READONLY);
        summary->SetMargins(gap, gap);
        summary->SetMinSize(parent->FromDIP(wxSize(120, 66)));
        body->Add(summary.get(), 3, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto* assets = row();
        variants = new wxChoice(parent, wxID_ANY);
        variants->SetToolTip("Circuit implementation to open");
        assets->Add(variants.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> implementation_choice = variants;
        open = button(assets, "Open schematic", "Open the selected implementation", [implementation_choice, send] {
            auto* choice = implementation_choice.get();
            if (!choice)
                return;
            send("implementation",
                 choice->GetSelection() == 0 ? "" : choice->GetStringSelection().ToStdString(wxConvUTF8));
        });
        assets = row();
        layouts = new wxChoice(parent, wxID_ANY);
        layouts->SetToolTip("Stored PCB layout to open");
        assets->Add(layouts.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> layout_choice = layouts;
        board = button(assets, "Open PCB", "Open the selected stored layout", [layout_choice, send] {
            if (auto* choice = layout_choice.get())
                send("layout", std::to_string(choice->GetSelection()));
        });

        auto* management = row();
        manage = button(management, "Implementations…",
                        "Add, rename, choose the default, or remove implementation variants", [send] {
                            send("manage-implementations", "");
                        });
        manage->SetName("kicad.blocks.manage-implementations");
        layout_manage = button(management, "PCB layouts…",
                               "Add, remove and assign stored PCB layouts", [send] {
                                   send("manage-layouts", "");
                               });
        layout_manage->SetName("kicad.blocks.manage-layouts");

        auto* actions = row();
        publish = button(actions, "Publish…", "Publish changes and refresh compatible instances", [send] {
            send("publish", "");
        });
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(300, 420)));
        parent->Layout();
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
    void results(const Strings& labels, int index)
    {
        if (auto* control = records.get())
            fill(*control, labels, index);
    }

    /**
     * @brief Show copied details and update implementation/layout choices.
     *
     * @details The Python service supplies display strings only. Selection
     * actions are resolved against its own current record snapshot.
     */
    void details(const std::string& text, const Strings& implementations, const Strings& boards)
    {
        if (auto* control = summary.get())
            control->ChangeValue(wxString::FromUTF8(text));
        if (auto* control = variants.get())
            fill(*control, implementations);
        if (auto* control = layouts.get())
            fill(*control, boards.empty() ? Strings{"No PCB layout"} : boards);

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
        if (auto* control = manage.get())
            control->Enable(has_implementations);
        if (auto* control = layout_manage.get())
            control->Enable(has_implementations);
        if (auto* control = place.get())
            control->Enable(has_implementations);
        if (auto* control = publish.get())
            control->Enable(has_implementations);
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
        assignment->Add(implementation.get(), 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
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
        auto refresh_action_states = [rows_for_actions, implementation_for_actions,
                                      remove_for_actions, default_for_actions, assign_for_actions] {
            auto* list = rows_for_actions.get();
            auto* choice = implementation_for_actions.get();
            const bool has_selection = list &&
                list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED) != wxNOT_FOUND;
            const bool can_assign = has_selection && choice && choice->GetSelection() != wxNOT_FOUND;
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
 * @brief Quote one UTF-8 path as a JSON string for a two-path Python command.
 *
 * @details Paths stay as copied values across the native/Python boundary. JSON
 * escaping avoids delimiter assumptions for valid filesystem names.
 */
std::string json_quoted(const std::string& value)
{
    static constexpr char hex[] = "0123456789abcdef";
    std::string result{"\""};
    for (const unsigned char character : value) {
        switch (character) {
        case '"': result += "\\\""; break;
        case '\\': result += "\\\\"; break;
        case '\b': result += "\\b"; break;
        case '\f': result += "\\f"; break;
        case '\n': result += "\\n"; break;
        case '\r': result += "\\r"; break;
        case '\t': result += "\\t"; break;
        default:
            if (character < 0x20) {
                result += "\\u00";
                result += hex[(character >> 4) & 0x0f];
                result += hex[character & 0x0f];
            } else {
                result += static_cast<char>(character);
            }
            break;
        }
    }
    result += '"';
    return result;
}

/** @brief Modeless native manager for registered functional-block library roots. */
struct LibraryManagerDialog final
{
    wxWeakRef<wxDialog> dialog;
    wxWeakRef<wxListCtrl> rows;
    wxWeakRef<wxStaticText> status;
    wxWeakRef<wxButton> change;
    wxWeakRef<wxButton> unregister;
    wxWeakRef<wxButton> make_default;
    Send send;

    explicit LibraryManagerDialog(wxWindow* parent, const Send& callback) : send(callback)
    {
        const auto gap = parent->FromDIP(8);
        auto* window = new wxDialog(parent, wxID_ANY, "Manage Libraries",
                                    wxDefaultPosition, wxDefaultSize,
                                    wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER);
        dialog = window;
        window->SetName("kicad.blocks.library-manager");
        window->SetMinSize(parent->FromDIP(wxSize(760, 360)));

        auto* body = new wxBoxSizer(wxVERTICAL);
        auto* heading = new wxStaticText(
            window, wxID_ANY,
            "Registered block libraries. Unregistering never deletes files."
        );
        body->Add(heading, 0, wxEXPAND | wxALL, gap);

        rows = new wxListCtrl(window, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                              wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
        rows->SetName("kicad.blocks.library-manager.rows");
        rows->InsertColumn(0, "Library", wxLIST_FORMAT_LEFT, window->FromDIP(170));
        rows->InsertColumn(1, "Blocks", wxLIST_FORMAT_RIGHT, window->FromDIP(75));
        rows->InsertColumn(2, "Use", wxLIST_FORMAT_LEFT, window->FromDIP(150));
        rows->InsertColumn(3, "Registered folder", wxLIST_FORMAT_LEFT, window->FromDIP(420));
        body->Add(rows.get(), 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto make_button = [&](wxSizer* target, const char* label, const char* name, auto click) {
            auto* control = new wxButton(window, wxID_ANY, wxString::FromUTF8(label));
            control->SetName(name);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return control;
        };

        auto* create_actions = new wxBoxSizer(wxHORIZONTAL);
        make_button(create_actions, "Add library…", "kicad.blocks.library-manager.add", [emit = send, window] {
            wxDirDialog folder(window, "Choose an existing block-library folder", {},
                               wxDD_DEFAULT_STYLE | wxDD_DIR_MUST_EXIST);
            if (folder.ShowModal() == wxID_OK)
                emit("manage-library-add", folder.GetPath().ToStdString(wxConvUTF8));
        });
        make_button(create_actions, "Create library…", "kicad.blocks.library-manager.create", [emit = send, window] {
            wxDirDialog parent_folder(window, "Choose where to create the new library", {},
                                      wxDD_DEFAULT_STYLE | wxDD_DIR_MUST_EXIST);
            if (parent_folder.ShowModal() != wxID_OK)
                return;

            wxTextEntryDialog name_dialog(window, "Name for the new library folder:",
                                          "Create block library");
            if (name_dialog.ShowModal() != wxID_OK)
                return;

            wxString name = name_dialog.GetValue();
            name.Trim(true).Trim(false);
            if (name.empty() || name == "." || name == ".." ||
                name.Find('/') != wxNOT_FOUND || name.Find('\\') != wxNOT_FOUND) {
                wxMessageBox("Enter one folder name without a path.", "Create block library",
                             wxOK | wxICON_ERROR, window);
                return;
            }

            wxFileName target(parent_folder.GetPath(), name);
            emit("manage-library-create", target.GetFullPath().ToStdString(wxConvUTF8));
        });
        body->Add(create_actions, 0, wxEXPAND | wxALL, gap);

        auto* selected_actions = new wxBoxSizer(wxHORIZONTAL);
        const wxWeakRef<wxListCtrl> list_for_change = rows;
        change = make_button(selected_actions, "Change folder…", "kicad.blocks.library-manager.change",
                             [emit = send, list_for_change, window] {
            auto* list = list_for_change.get();
            if (!list)
                return;
            const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index == wxNOT_FOUND)
                return;

            const std::string old_path = list->GetItemText(index, 3).ToStdString(wxConvUTF8);
            wxFileName old_folder(wxString::FromUTF8(old_path));
            wxDirDialog replacement(window, "Choose the replacement registered folder",
                                    old_folder.GetPath(), wxDD_DEFAULT_STYLE | wxDD_DIR_MUST_EXIST);
            if (replacement.ShowModal() != wxID_OK)
                return;

            const std::string new_path = replacement.GetPath().ToStdString(wxConvUTF8);
            if (new_path != old_path)
                emit("manage-library-change", "[" + json_quoted(old_path) + "," + json_quoted(new_path) + "]");
        });

        const wxWeakRef<wxListCtrl> list_for_remove = rows;
        unregister = make_button(selected_actions, "Unregister", "kicad.blocks.library-manager.unregister",
                                 [emit = send, list_for_remove, window] {
            auto* list = list_for_remove.get();
            if (!list)
                return;
            const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index == wxNOT_FOUND)
                return;
            const std::string path = list->GetItemText(index, 3).ToStdString(wxConvUTF8);
            wxString prompt = "Unregister ";
            prompt += wxString::FromUTF8(path);
            prompt += "? Its files remain on disk, but its blocks will no longer appear in this browser.";
            if (wxMessageBox(prompt, "Unregister library", wxYES_NO | wxNO_DEFAULT | wxICON_QUESTION,
                             window) == wxYES)
                emit("manage-library-unregister", path);
        });

        const wxWeakRef<wxListCtrl> list_for_default = rows;
        make_default = make_button(selected_actions, "Set default", "kicad.blocks.library-manager.default",
                                   [emit = send, list_for_default] {
            auto* list = list_for_default.get();
            if (!list)
                return;
            const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
            if (index != wxNOT_FOUND)
                emit("manage-library-default", list->GetItemText(index, 3).ToStdString(wxConvUTF8));
        });

        selected_actions->AddStretchSpacer();
        const wxWeakRef<wxDialog> dialog_for_close = window;
        make_button(selected_actions, "Close", "kicad.blocks.library-manager.close",
                    [emit = send, dialog_for_close] {
            if (auto* control = dialog_for_close.get())
                control->Hide();
            emit("manage-library-close", "");
        });
        body->Add(selected_actions, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        status = new wxStaticText(window, wxID_ANY, "0 registered libraries");
        status->SetName("kicad.blocks.library-manager.status");
        body->Add(status.get(), 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);

        const wxWeakRef<wxListCtrl> list_for_events = rows;
        auto refresh_action_states = [list_for_events,
                                      change_control = change,
                                      unregister_control = unregister,
                                      default_control = make_default] {
            auto* list = list_for_events.get();
            const long index = list ? list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED) : wxNOT_FOUND;
            const bool has_selection = list && index != wxNOT_FOUND;
            const long flags = has_selection ? list->GetItemData(index) : 0L;
            const bool locked = (flags & 1L) != 0;
            const bool can_set_default = (flags & 2L) != 0;
            const bool has_other_roots = list && list->GetItemCount() > 1;
            const bool already_default = has_selection &&
                list->GetItemText(index, 2).ToStdString(wxConvUTF8) == "Default";

            if (auto* control = change_control.get())
                control->Enable(has_selection && !locked);
            if (auto* control = unregister_control.get())
                control->Enable(has_selection && !locked && has_other_roots);
            if (auto* control = default_control.get())
                control->Enable(has_selection && !locked && can_set_default && !already_default);
        };
        rows->Bind(wxEVT_LIST_ITEM_SELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });
        rows->Bind(wxEVT_LIST_ITEM_DESELECTED, [refresh_action_states](wxListEvent&) {
            refresh_action_states();
        });

        window->SetSizer(body);
        window->SetSize(parent->FromDIP(wxSize(960, 470)));
        window->CentreOnParent();
        const wxWeakRef<wxDialog> dialog_for_window_close = window;
        window->Bind(wxEVT_CLOSE_WINDOW, [emit = send, dialog_for_window_close](wxCloseEvent& event) {
            if (auto* control = dialog_for_window_close.get())
                control->Hide();
            emit("manage-library-close", "");
            event.Veto();
        });
    }

    ~LibraryManagerDialog() { destroy(); }

    bool alive() const noexcept { return dialog.get() != nullptr; }

    void update(const LibraryRows& values, const std::string& selected_path = {})
    {
        auto* list = rows.get();
        if (!list)
            return;
        list->DeleteAllItems();
        long selected = wxNOT_FOUND;
        for (size_t index = 0; index < values.size(); ++index) {
            const auto& row = values[index];
            const long item = list->InsertItem(static_cast<long>(index), wxString::FromUTF8(std::get<1>(row)));
            list->SetItem(item, 1, wxString::FromUTF8(std::get<2>(row)));
            list->SetItem(item, 2, wxString::FromUTF8(std::get<3>(row)));
            list->SetItem(item, 3, wxString::FromUTF8(std::get<0>(row)));
            const long flags = (std::get<4>(row) ? 1L : 0L) | (std::get<5>(row) ? 2L : 0L);
            list->SetItemData(item, flags);
            if (!selected_path.empty() && std::get<0>(row) == selected_path) {
                selected = item;
            } else if (selected_path.empty() && std::get<3>(row) == "Environment override") {
                selected = item;
            } else if (selected_path.empty() && selected == wxNOT_FOUND && std::get<3>(row) == "Default") {
                selected = item;
            }
        }
        if (selected != wxNOT_FOUND)
            list->SetItemState(selected, wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED,
                               wxLIST_STATE_SELECTED | wxLIST_STATE_FOCUSED);
        if (auto* control = status.get())
            control->SetLabel(std::to_string(values.size()) + " registered libraries");

        const long index = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        const bool has_selection = index != wxNOT_FOUND;
        const long flags = has_selection ? list->GetItemData(index) : 0L;
        const bool locked = (flags & 1L) != 0;
        const bool can_set_default = (flags & 2L) != 0;
        const bool has_other_roots = list->GetItemCount() > 1;
        const bool already_default = has_selection &&
            list->GetItemText(index, 2).ToStdString(wxConvUTF8) == "Default";
        if (auto* control = change.get())
            control->Enable(has_selection && !locked);
        if (auto* control = unregister.get())
            control->Enable(has_selection && !locked && has_other_roots);
        if (auto* control = make_default.get())
            control->Enable(has_selection && !locked && can_set_default && !already_default);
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

/**
 * @brief Read one copied built-in field through KUA's document snapshot API.
 *
 * @details Uses the documented length-query/read sequence. Only bounded UTF-8
 * values cross the C ABI; the active document, sheet and item identity are
 * revalidated by KUA on each call. Custom user fields are deliberately not
 * read through KiCad internals.
 */
std::string read_builtin_field_value(const KUA_HostApi* host, kua::editor_frame_handle frame,
                                     const kua::item_identity& item, std::uint32_t field_kind)
{
    if (!host || !host->editor || !host->editor->ui_document_get_builtin_field_value)
        return "Unavailable";

    const auto& scope = item.item.scope;
    if (scope.document_uuid.empty() || item.item.uuid.empty())
        return "Unavailable";

    std::int32_t found = 0;
    const auto read = host->editor->ui_document_get_builtin_field_value;
    const std::int32_t required =
        read(frame.value(), scope.document_uuid.c_str(), scope.sheet_path.c_str(), item.item.uuid.c_str(),
             field_kind, &found, nullptr, 0);
    if (required < 0 || (found != 0 && found != 1))
        return "Unavailable";
    if (found == 0)
        return "Not set";
    constexpr std::int32_t maximum_field_bytes = 8192;
    if (required > maximum_field_bytes)
        return "Value too long";

    std::vector<char> buffer(static_cast<std::size_t>(required) + 1, '\0');
    std::int32_t confirmed_found = 0;
    const std::int32_t copied =
        read(frame.value(), scope.document_uuid.c_str(), scope.sheet_path.c_str(), item.item.uuid.c_str(),
             field_kind, &confirmed_found, buffer.data(), static_cast<std::uint32_t>(buffer.size()));
    if (copied != required || confirmed_found != 1)
        return "Unavailable";
    if (required == 0)
        return "(empty)";
    return std::string(buffer.data(), static_cast<std::size_t>(required));
}

/**
 * @brief Refresh a read-only selection summary in KiCad's persistent Properties panel.
 *
 * The selection is copied through KUA's editor client. No KiCad model pointer,
 * selection index, or wxWidgets object crosses the extension boundary.
 */
void refresh_selection_properties(const KUA_HostApi* host, kua::editor_frame_handle frame)
{
    try {
        kua::properties_client properties(host);
        const auto panel = properties.panel_for(frame);
        if (!panel)
            return;
        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return;

        constexpr const char* category_name = "kicad_blocks_selection";
        if (!properties.property_index(*grid, category_name))
            (void)properties.append_category(*grid, "KiCad Blocks · Selection", category_name);

        const auto set_read_only = [&](const char* name, const char* label, const std::string& value) {
            if (properties.property_index(*grid, name)) {
                (void)properties.set_string(*grid, name, value.c_str());
                (void)properties.set_read_only(*grid, name, true);
            } else if (properties.append_string_in_category(*grid, category_name, label, name, value.c_str()) ==
                       kua::property_operation_result::applied) {
                (void)properties.set_read_only(*grid, name, true);
            }
        };

        const auto selection = kua::editor_client(host, frame).selection();
        std::string count = "Unavailable";
        std::string types = "Selection unavailable";
        std::string ids = "Selection unavailable";
        std::string document = "Selection unavailable";
        std::string sheet = "Selection unavailable";
        std::string reference = "Selection unavailable";
        std::string value = "Selection unavailable";
        std::string footprint = "Selection unavailable";
        std::string datasheet = "Selection unavailable";
        std::string description = "Selection unavailable";

        if (selection) {
            count = std::to_string(selection->size());
            types = selection->empty() ? "None" : "";
            ids = selection->empty() ? "None" : "";
            document = selection->empty() ? "None" : "";
            sheet = selection->empty() ? "None" : "";

            std::map<std::string, std::size_t> type_counts;
            std::vector<std::string> item_ids;
            item_ids.reserve(selection->size());
            std::string first_document;
            std::string first_sheet;
            bool first_item = true;
            bool multiple_documents = false;
            bool multiple_sheets = false;
            for (const auto& item : *selection) {
                ++type_counts[item.class_name.empty() ? "Unknown" : item.class_name];
                if (item_ids.size() < 8)
                    item_ids.push_back(item.item.uuid);
                if (first_item) {
                    first_document = item.item.scope.document_uuid;
                    first_sheet = item.item.scope.sheet_path;
                    first_item = false;
                } else {
                    multiple_documents = multiple_documents || first_document != item.item.scope.document_uuid;
                    multiple_sheets = multiple_sheets || first_sheet != item.item.scope.sheet_path;
                }
            }

            if (selection->empty()) {
                reference = value = footprint = datasheet = description = "None";
            } else if (selection->size() != 1) {
                reference = value = footprint = datasheet = description = "Multiple selection";
            } else {
                const auto& item = selection->front();
                if (item.class_name == "SCH_SYMBOL" || item.class_name == "FOOTPRINT") {
                    reference = read_builtin_field_value(host, frame, item, KUA_UI_DOCUMENT_FIELD_REFERENCE);
                    value = read_builtin_field_value(host, frame, item, KUA_UI_DOCUMENT_FIELD_VALUE);
                    footprint = item.class_name == "SCH_SYMBOL"
                                    ? read_builtin_field_value(host, frame, item, KUA_UI_DOCUMENT_FIELD_FOOTPRINT)
                                    : "Not applicable";
                    datasheet = read_builtin_field_value(host, frame, item, KUA_UI_DOCUMENT_FIELD_DATASHEET);
                    description = read_builtin_field_value(host, frame, item, KUA_UI_DOCUMENT_FIELD_DESCRIPTION);
                } else {
                    reference = value = footprint = datasheet = description = "Not applicable";
                }
            }

            if (!selection->empty()) {
                for (const auto& [name, number] : type_counts) {
                    if (!types.empty())
                        types += ", ";
                    types += name + " × " + std::to_string(number);
                }
                for (const auto& item_id : item_ids) {
                    if (!ids.empty())
                        ids += ", ";
                    ids += item_id;
                }
                if (selection->size() > item_ids.size())
                    ids += ", …";
                document = multiple_documents ? "Multiple documents" : first_document;
                sheet = multiple_sheets ? "Multiple sheets" : (first_sheet.empty() ? "(root)" : first_sheet);
            }
        }

        set_read_only("kicad_blocks_selection_count", "Selected items", count);
        set_read_only("kicad_blocks_selection_types", "Item types", types);
        set_read_only("kicad_blocks_selection_ids", "Item UUIDs", ids);
        set_read_only("kicad_blocks_selection_document", "Document UUID", document);
        set_read_only("kicad_blocks_selection_sheet", "Sheet path", sheet);
        set_read_only("kicad_blocks_field_reference", "Reference", reference);
        set_read_only("kicad_blocks_field_value", "Value", value);
        set_read_only("kicad_blocks_field_footprint", "Footprint", footprint);
        set_read_only("kicad_blocks_field_datasheet", "Datasheet", datasheet);
        set_read_only("kicad_blocks_field_description", "Description", description);
    } catch (const std::exception& error) {
        if (host && host->core && host->core->log)
            host->core->log(2, error.what());
    } catch (...) {
        if (host && host->core && host->core->log)
            host->core->log(2, "KiCad Blocks could not refresh its native Properties summary");
    }
}

/**
 * @brief Remove only the Properties rows owned by the Blocks selection summary.
 *
 * @details The Properties panel belongs to KiCad and outlives the extension
 * pane. Remove the extension's unique rows/category before editor reset or
 * shutdown so a stale selection snapshot is not left visible in the host UI.
 */
void clear_selection_properties(const KUA_HostApi* host, kua::editor_frame_handle frame) noexcept
{
    kua::properties_client properties(host);
    const auto panel = properties.panel_for(frame);
    if (!panel)
        return;
    const auto grid = properties.grid_for(*panel);
    if (!grid)
        return;

    constexpr const char* rows[] = {
        "kicad_blocks_selection_count",
        "kicad_blocks_selection_types",
        "kicad_blocks_selection_ids",
        "kicad_blocks_selection_document",
        "kicad_blocks_selection_sheet",
        "kicad_blocks_field_reference",
        "kicad_blocks_field_value",
        "kicad_blocks_field_footprint",
        "kicad_blocks_field_datasheet",
        "kicad_blocks_field_description",
    };
    for (const char* name : rows)
        (void)properties.remove(*grid, name);
    (void)properties.remove(*grid, "kicad_blocks_selection");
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
    wxWeakRef<InstancePanel> block;
    kua::window_handle properties;
    wxWeakRef<wxFrame> frame;
    std::map<std::string, wxMenuItem*> items;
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

        const auto preferred = owner->FromDIP(wxSize(460, 560));
        const auto minimum = owner->FromDIP(wxSize(300, 420));
        KUA_AuiPaneOptions options{};
        options.name = "kicad_blocks.functional_block_library";
        options.caption = "Functional Block Library";
        options.direction = KUA_AUI_LEFT;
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

        auto cleanup = [&] {
            detach_and_destroy_panel(docking, windows, *manager, *panel_handle);
        };
        if (docking.update(*manager) != kua::aui_operation_result::applied) {
            cleanup();
            throw std::runtime_error("KiCad could not apply the Blocks browser docking layout");
        }

        try {
            browser = std::make_unique<Browser>(panel, send);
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
        auto owned = std::make_unique<wxMenu>();
        for (const auto& [action, label, tip] : commands) {
            auto* item = owned->Append(wxID_ANY, wxString::FromUTF8(label), wxString::FromUTF8(tip));
            items.emplace(action, item);
            owned->Bind(
                wxEVT_MENU, [emit = send, command = action](wxCommandEvent&) { emit(command, ""); }, item->GetId());
        }
        if (!frame->GetMenuBar()->Append(owned.get(), "&Blocks"))
            throw std::runtime_error("Cannot attach Blocks menu");
        menu = owned.release();
    }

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
        clear_selection_properties(host, editor_frame);
        if (block) {
            auto* parent = block->GetParent();
            if (parent && parent->GetSizer())
                parent->GetSizer()->Detach(block.get());
            block->Hide();
            block->Destroy();
            block = nullptr;
            if (parent && !parent->IsBeingDeleted())
                parent->Layout();
        }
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
        items.clear();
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

        browser->focus_search();
        return browser->search_text();
    }

    /** @brief Show the selected block's modeless native PCB layout manager. */
    void show_layout_manager()
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!layout_manager || !layout_manager->alive())
            layout_manager = std::make_unique<LayoutManagerDialog>(frame.get(), send);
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

    /** @brief Enable native menu actions based on the copied current selection summary. */
    void selection(int count, int symbols, bool sheet)
    {
        if (!frame)
            return;
        for (const auto& [key, item] : items) {
            if (key == "create-block")
                // Component selections can become blocks when their named labels are included.
                item->Enable(count == 0 || sheet || symbols > 0);
            else if (key == "apply-multiple-pcb-layouts")
                item->Enable(count >= 2 && symbols == count);
            else if (key == "open-implementation" || key == "configure-instance" || key == "make-local-copy" ||
                     key == "synchronize-local-copy" || key == "apply-pcb-layout")
                item->Enable(count == 1 && symbols == 1);
        }
        refresh_selection_properties(host, editor_frame);
    }

    /** @brief Replace visible rows with the Python service's filtered result snapshot. */
    void results(const Strings& labels, int index)
    {
        if (browser)
            browser->results(labels, index);
    }

    /** @brief Replace the detail text and available implementation/layout choices. */
    void details(const std::string& text, const Strings& implementations, const Strings& layouts)
    {
        if (browser)
            browser->details(text, implementations, layouts);
    }

    // Only the child is ours. KiCad keeps the panel, its own grid and the
    // AUI pane. Explicit Configure can reveal a hidden pane, selection cannot.
    bool attach()
    {
        if (block)
            return true;
        const auto token = kua::properties_client(host).panel_for(editor_frame);
        if (!frame || !token)
            return false;
        auto* panel = kua::borrowed_wx_window(host, token->value()).get();
        if (!panel || !panel->GetSizer())
            return false;
        properties = *token;
        block = new InstancePanel(panel, send);
        block->Hide();
        panel->GetSizer()->Add(block.get(), 1, wxEXPAND);
        return true;
    }

    void visible(bool show, bool focus)
    {
        if (!block)
            return;
        block->Show(show);
        auto* parent = block->GetParent();
        parent->Layout();
        if (show && focus) {
            const kua::aui_client docking(host);
            if (auto manager = docking.manager_for(editor_frame)) {
                (void)docking.show_pane(*manager, properties, true);
                (void)docking.update(*manager);
            }
            block->focus();
        }
    }

    void schedule(int ms) { timer.StartOnce(ms); }

    void clear_search()
    {
        if (browser && browser->search)
            browser->search->ChangeValue("");
    }

    void render(const std::string& title, const std::vector<Field>& fields, const Values& values,
                const Strings& info, const Choices& actions, bool editable)
    {
        if (block)
            block->render(title, fields, values, info, actions, editable);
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

    /** @brief Show the modeless native manager for all registered library roots. */
    void show_library_manager(const LibraryRows& values)
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!library_manager || !library_manager->alive())
            library_manager = std::make_unique<LibraryManagerDialog>(frame.get(), send);
        library_manager->update(values);
        library_manager->show();
    }

    /** @brief Replace the library-root table while preserving the selected folder. */
    void library_manager_rows(const LibraryRows& values, const std::string& selected_path)
    {
        if (library_manager)
            library_manager->update(values, selected_path);
    }

    /** @brief Hide the native library-root manager without unregistering anything. */
    void close_library_manager()
    {
        if (library_manager)
            library_manager->hide();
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
        .def("show_browser", &Editor::show_browser)
        .def("show_layout_manager", &Editor::show_layout_manager)
        .def("layout_manager_rows", &Editor::layout_manager_rows)
        .def("layout_manager_implementation", &Editor::layout_manager_implementation)
        .def("close_layout_manager", &Editor::close_layout_manager)
        .def("clear_search", &Editor::clear_search)
        .def("attach", &Editor::attach)
        .def("visible", &Editor::visible)
        .def("schedule", &Editor::schedule)
        .def("render", &Editor::render)
        .def("state", &Editor::state)
        .def("values", &Editor::values)
        .def("set_values", &Editor::set_values)
        .def("show_library_manager", &Editor::show_library_manager)
        .def("library_manager_rows", &Editor::library_manager_rows)
        .def("close_library_manager", &Editor::close_library_manager)
        .def("confirm", &Editor::confirm)
        .def("output", &Editor::output)
        .def("prompt", &Editor::prompt)
        .def("file_dialog", &Editor::file_dialog)
        .def("choose", &Editor::choose)
        .def("selection", &Editor::selection)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
