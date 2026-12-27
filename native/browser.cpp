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
#include <wx/timer.h>
#include <wx/artprov.h>
#include <wx/button.h>
#include <wx/choice.h>
#include <wx/dirdlg.h>
#include <wx/frame.h>
#include <wx/listbox.h>
#include <wx/menu.h>
#include <wx/msgdlg.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/stattext.h>
#include <wx/font.h>
#include <wx/srchctrl.h>
#include <wx/scrolwin.h>
#include <wx/settings.h>
#include <wx/textctrl.h>
#include <wx/weakref.h>

#include <algorithm>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <tuple>
#include <vector>

namespace py = pybind11;
using kua::embedded_python::native_editor;

namespace
{
using Strings = std::vector<std::string>;
using Command = std::tuple<std::string, std::string, std::string>;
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
    wxWeakRef<wxScrolledWindow> summary_view;
    wxWeakRef<wxStaticText> summary;
    wxWeakRef<wxStaticText> result_count;
    wxWeakRef<wxChoice> variants;
    wxWeakRef<wxChoice> layouts;
    wxWeakRef<wxButton> open;
    wxWeakRef<wxButton> board;
    wxWeakRef<wxButton> manage;
    wxWeakRef<wxButton> publish;
    wxWeakRef<wxButton> place;

    explicit Browser(wxPanel* parent, const Send& send) : panel(parent)
    {
        const auto inset = parent->FromDIP(12);
        const auto section_gap = parent->FromDIP(10);
        const auto control_gap = parent->FromDIP(8);
        auto* body = new wxBoxSizer(wxVERTICAL);

        auto heading = [&](wxSizer* target, const char* text, const char* name) {
            auto* label = new wxStaticText(parent, wxID_ANY, wxString::FromUTF8(text));
            label->SetName(name);
            auto font = label->GetFont();
            font.SetWeight(wxFONTWEIGHT_BOLD);
            font.SetPointSize(font.GetPointSize() + 1);
            label->SetFont(font);
            target->Add(label, 0, wxLEFT | wxRIGHT | wxTOP, inset);
            return label;
        };

        auto button = [&](wxSizer* target, const char* text, const char* tip, auto click) {
            auto* control = new wxButton(parent, wxID_ANY, wxString::FromUTF8(text));
            control->SetToolTip(tip);
            control->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            target->Add(control, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, control_gap);
            return control;
        };

        search = new wxSearchCtrl(parent, wxID_ANY);
        search->SetName("kicad.blocks.search");
        search->SetDescriptiveText("Search blocks, pins and parameters");
        search->SetMinSize(parent->FromDIP(wxSize(-1, 34)));
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& event) {
            send("search", event.GetString().ToStdString(wxConvUTF8));
        });
        body->AddSpacer(inset);
        body->Add(search.get(), 0, wxEXPAND | wxLEFT | wxRIGHT, inset);

        auto* tools = new wxBoxSizer(wxHORIZONTAL);
        button(tools, "Libraries…", "Add, remove or change the default library", [send] {
            send("libraries", "");
        });
        tools->AddStretchSpacer();
        button(tools, "Refresh", "Reload all registered libraries", [send] { send("refresh", ""); });
        body->Add(tools, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, section_gap);

        auto* collection = new wxBoxSizer(wxHORIZONTAL);
        heading(collection, "Blocks", "kicad.blocks.section.blocks");
        result_count = new wxStaticText(parent, wxID_ANY, "0 blocks");
        result_count->SetName("kicad.blocks.result-count");
        result_count->SetForegroundColour(wxSystemSettings::GetColour(wxSYS_COLOUR_GRAYTEXT));
        collection->Add(result_count.get(), 0, wxALIGN_CENTER_VERTICAL | wxLEFT, control_gap);
        collection->AddStretchSpacer();
        body->Add(collection, 0, wxEXPAND, 0);

        records = new wxListBox(parent, wxID_ANY);
        records->SetName("kicad.blocks.records");
        records->Bind(wxEVT_LISTBOX, [send](wxCommandEvent& event) {
            send("select", std::to_string(event.GetSelection()));
        });
        records->SetMinSize(parent->FromDIP(wxSize(120, 116)));
        body->Add(records.get(), 2, wxEXPAND | wxLEFT | wxRIGHT, inset);

        auto* overview_heading = new wxBoxSizer(wxHORIZONTAL);
        heading(overview_heading, "Overview", "kicad.blocks.section.overview");
        body->Add(overview_heading, 0, wxEXPAND, 0);

        summary_view = new wxScrolledWindow(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                             wxVSCROLL | wxBORDER_NONE);
        summary_view->SetName("kicad.blocks.overview-scroll");
        summary_view->SetBackgroundColour(parent->GetBackgroundColour());
        summary_view->SetScrollRate(0, parent->FromDIP(12));
        summary = new wxStaticText(summary_view.get(), wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                   wxST_NO_AUTORESIZE);
        summary->SetName("kicad.blocks.overview");
        auto* overview_sizer = new wxBoxSizer(wxVERTICAL);
        overview_sizer->Add(summary.get(), 0, wxEXPAND | wxLEFT | wxRIGHT, inset);
        summary_view->SetSizer(overview_sizer);
        summary_view->SetMinSize(parent->FromDIP(wxSize(120, 76)));
        body->Add(summary_view.get(), 1, wxEXPAND | wxLEFT | wxRIGHT, 0);
        const wxWeakRef<wxStaticText> overview = summary;
        const wxWeakRef<wxScrolledWindow> overview_view = summary_view;
        summary_view->Bind(wxEVT_SIZE, [overview, overview_view, inset](wxSizeEvent& event) {
            if (auto* control = overview.get()) {
                if (auto* view = overview_view.get()) {
                    control->Wrap(std::max(80, view->GetClientSize().GetWidth() - 2 * inset));
                    view->FitInside();
                }
            }
            event.Skip();
        });

        heading(body, "Implementation", "kicad.blocks.section.implementation");
        auto* implementation_row = new wxBoxSizer(wxHORIZONTAL);
        variants = new wxChoice(parent, wxID_ANY);
        variants->SetName("kicad.blocks.implementation");
        variants->SetToolTip("Circuit implementation to open");
        implementation_row->Add(variants.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> implementation_choice = variants;
        open = button(implementation_row, "Open schematic", "Open the selected implementation",
                       [implementation_choice, send] {
            auto* choice = implementation_choice.get();
            if (!choice)
                return;
            send("implementation",
                 choice->GetSelection() == 0 ? "" : choice->GetStringSelection().ToStdString(wxConvUTF8));
        });
        body->Add(implementation_row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, control_gap);

        heading(body, "PCB layout", "kicad.blocks.section.pcb-layout");
        auto* layout_row = new wxBoxSizer(wxHORIZONTAL);
        layouts = new wxChoice(parent, wxID_ANY);
        layouts->SetName("kicad.blocks.pcb-layout");
        layouts->SetToolTip("Stored PCB layout to open");
        layout_row->Add(layouts.get(), 1, wxALIGN_CENTER_VERTICAL);
        const wxWeakRef<wxChoice> layout_choice = layouts;
        board = button(layout_row, "Open PCB", "Open the selected stored layout", [layout_choice, send] {
            if (auto* choice = layout_choice.get())
                send("layout", std::to_string(choice->GetSelection()));
        });
        body->Add(layout_row, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, control_gap);

        auto* actions = new wxBoxSizer(wxHORIZONTAL);
        manage = button(actions, "Edit…",
                        "Open the separate manager to edit implementations, profiles and PCB layouts", [send] {
                            send("manage-block", "");
                        });
        publish = button(actions, "Publish…", "Publish changes and refresh compatible instances", [send] {
            send("publish", "");
        });
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));
        body->Add(actions, 0, wxEXPAND | wxLEFT | wxRIGHT | wxTOP, section_gap);
        body->AddSpacer(inset);

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(360, 480)));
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
        if (auto* count = result_count.get()) {
            const auto suffix = labels.size() == 1 ? " block" : " blocks";
            count->SetLabel(wxString::FromUTF8(std::to_string(labels.size()) + suffix));
        }
    }

    /**
     * @brief Show copied details and update implementation/layout choices.
     *
     * @details The Python service supplies display strings only. Selection
     * actions are resolved against its own current record snapshot.
     */
    void details(const std::string& text, const Strings& implementations, const Strings& boards)
    {
        if (auto* control = summary.get()) {
            control->SetLabel(wxString::FromUTF8(text));
            if (auto* view = summary_view.get()) {
                control->Wrap(std::max(80, view->GetClientSize().GetWidth() - 2 * view->FromDIP(12)));
                view->FitInside();
                view->Scroll(0, 0);
            }
        }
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
        if (auto* control = place.get())
            control->Enable(has_implementations);
        if (auto* control = publish.get())
            control->Enable(has_implementations);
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

        const auto preferred = owner->FromDIP(wxSize(560, 660));
        const auto minimum = owner->FromDIP(wxSize(360, 480));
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

    void libraries(const Strings& paths)
    {
        wxMenu popup;
        popup.Append(wxID_ADD, "Add library...");
        popup.Append(wxID_PREFERENCES, "Set default...");
        popup.Append(wxID_REMOVE, "Remove library...")->Enable(paths.size() > 1);
        int action = frame->GetPopupMenuSelectionFromUser(popup);
        if (action == wxID_ADD) {
            wxDirDialog directory(frame.get(), "Add block library");
            if (directory.ShowModal() == wxID_OK)
                send("add-library", directory.GetPath().ToStdString(wxConvUTF8));
        } else if (action == wxID_PREFERENCES || action == wxID_REMOVE) {
            bool remove = action == wxID_REMOVE;
            wxArrayString choices;
            for (const auto& path : paths)
                choices.Add(wxString::FromUTF8(path));
            wxSingleChoiceDialog dialog(frame.get(), remove ? "Unregister this folder without deleting its files"
                                                          : "Choose the default folder for new blocks",
                                        remove ? "Remove library" : "Set default library", choices);
            if (dialog.ShowModal() == wxID_OK)
                send(remove ? "remove-library" : "default-library", paths.at(dialog.GetSelection()));
        }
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
        .def("clear_search", &Editor::clear_search)
        .def("attach", &Editor::attach)
        .def("visible", &Editor::visible)
        .def("schedule", &Editor::schedule)
        .def("render", &Editor::render)
        .def("state", &Editor::state)
        .def("values", &Editor::values)
        .def("set_values", &Editor::set_values)
        .def("libraries", &Editor::libraries)
        .def("confirm", &Editor::confirm)
        .def("output", &Editor::output)
        .def("selection", &Editor::selection)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
