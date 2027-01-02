/**
 * @file editor.cpp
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
 * @see native/bridge/extension.py
 * @see native/bridge/ipc_worker.py
 */

#include <kicad_unstable_api/aui_client.hpp>
#include <kicad_unstable_api/kua.hpp>
#include <kicad_unstable_api/native_editor.hpp>
#include <kicad_unstable_api/window_client.hpp>
#include <pybind11/stl.h>
#include <wx/treelist.h>
#include <wx/dataview.h>
#include <wx/stc/stc.h>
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

#include "common/facts.hpp"
#include "editor/symbol_page.hpp"
#include "editor/editor_menus.hpp"
#include "common/action_menu.hpp"
#include "editor/instance_panel.hpp"
#include "library/pin_placement.hpp"
#include "common/dialogs.hpp"
#include "library/catalog_details.hpp"
#include "library/preview.hpp"
#include "library/dependency_dialog.hpp"
#include "common/choices.hpp"
#include "library/navigator.hpp"
#include "library/browser.hpp"
#include "library/layout_manager.hpp"
#include "library/library_manager.hpp"

namespace
{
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
    void results(const Strings& labels, int index, const Strings& roots, const std::vector<int>& groups,
                 const Strings& descriptions, int scope)
    {
        if (browser && browser->alive())
            browser->navigator->results(labels, index, roots, groups, descriptions, scope);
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
        if (browser && browser->search) {
            browser->search->ChangeValue("");
            browser->library_filter->ChangeValue("");
        }
    }

    void render(const std::string& title, const std::vector<Field>& fields, const Values& values,
                const std::vector<DetailGroup>& info, const Choices& actions, const Strings& summary, bool editable)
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
                               const std::string& accept, const PinContext& pins)
    {
        return edit_form(frame.get(), title, intro, fields, initial, accept, pins);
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

    /** @brief All editor callbacks are synchronous and scoped to this modal dialog. */
    std::pair<std::string, std::string> package_dialog(
        const std::string& library, const std::string& manifest, const std::string& summary,
        const py::object& model)
    {
        if (!frame)
            return {};
        DependencyDialog dialog(frame.get(), library, manifest, summary, model);
        return dialog.run();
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
        .def("form", &Editor::form, py::arg("title"), py::arg("intro"), py::arg("fields"),
             py::arg("initial"), py::arg("accept"), py::arg("pins") = PinContext{})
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
