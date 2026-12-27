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
#include <kicad_unstable_api/properties_client.hpp>
#include <kicad_unstable_api/window_client.hpp>
#include <pybind11/stl.h>

#include <wx/app.h>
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
#include <wx/srchctrl.h>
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
#include <utility>
#include <vector>

namespace py = pybind11;
using kua::embedded_python::native_editor;

namespace
{
using Strings = std::vector<std::string>;
using PropertyRows = std::vector<std::pair<std::string, std::string>>;
using Command = std::tuple<std::string, std::string, std::string>;
using Send = std::function<void(const std::string&, const std::string&)>;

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
    wxWeakRef<wxButton> publish;
    wxWeakRef<wxButton> place;
    wxWeakRef<wxButton> configure;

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
            auto* b = new wxButton(parent, wxID_ANY, text);
            b->SetToolTip(tip);
            b->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            s->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };

        auto* tools = row();
        search = new wxSearchCtrl(parent, wxID_ANY);
        search->SetDescriptiveText("Search blocks, pins, parameters and layouts");
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& e) {
            send("search", e.GetString().ToStdString(wxConvUTF8));
        });
        tools->Add(search.get(), 1, wxALIGN_CENTER_VERTICAL);
        button(tools, "Add library", "Register a folder of functional blocks", [parent, send] {
            wxDirDialog dialog(parent, "Add block library", {}, wxDD_DIR_MUST_EXIST);
            if (dialog.ShowModal() == wxID_OK)
                send("add-library", dialog.GetPath().ToStdString(wxConvUTF8));
        });
        button(tools, "Refresh", "Reload all registered libraries", [send] {
            send("refresh", "");
        });

        auto* center = new wxBoxSizer(wxHORIZONTAL);
        records = new wxListBox(parent, wxID_ANY);
        records->Bind(wxEVT_LISTBOX, [send](wxCommandEvent& e) {
            send("select", std::to_string(e.GetSelection()));
        });
        summary = new wxTextCtrl(parent, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize,
                                 wxTE_MULTILINE | wxTE_READONLY);
        summary->SetMargins(gap, gap);
        center->Add(records.get(), 2, wxEXPAND | wxRIGHT, gap);
        center->Add(summary.get(), 3, wxEXPAND);
        body->Add(center, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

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
        layouts = new wxChoice(parent, wxID_ANY);
        layouts->SetToolTip("Stored PCB layout to open");
        assets->Add(layouts.get(), 1, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        const wxWeakRef<wxChoice> layout_choice = layouts;
        board = button(assets, "Open PCB", "Open the selected stored layout", [layout_choice, send] {
            if (auto* choice = layout_choice.get())
                send("layout", std::to_string(choice->GetSelection()));
        });

        auto* actions = row();
        manage = button(actions, "Preview and manage",
                        "Preview this block and edit implementations, profiles and PCB layouts", [send] {
                            send("manage-block", "");
                        });
        publish = button(actions, "Publish", "Publish changes and refresh compatible instances", [send] {
            send("publish", "");
        });
        configure = button(actions, "Configure instance",
                           "Edit the selected block's profile, variant, parameters and PCB layout", [send] {
                               send("configure-instance", "");
                           });
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema", [send] {
            send("place", "");
        });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));

        parent->SetSizer(body);
        parent->SetMinSize(parent->FromDIP(wxSize(300, 240)));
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
        if (auto* control = place.get())
            control->Enable(has_implementations);
        if (auto* control = publish.get())
            control->Enable(has_implementations);
    }

    /** @brief Enable configuration only for exactly one selected schematic symbol. */
    void selection(int count, int symbols) const
    {
        if (auto* control = configure.get())
            control->Enable(count == 1 && symbols == 1);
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
class Editor final
{
    wxWeakRef<wxFrame> frame;
    std::map<std::string, wxMenuItem*> items;
    Send send;
    const KUA_HostApi* host{};
    kua::editor_frame_handle editor_frame;
    kua::aui_manager_handle browser_manager;
    kua::window_handle browser_panel_handle;
    wxWeakRef<wxMenu> menu;
    std::unique_ptr<Browser> browser;
    std::vector<kua::property_grid_event_binding_token> property_grid_bindings;
    int selection_count{};
    int selected_symbol_count{};

    static constexpr const char* kInstancePropertiesCategory = "KBlocks_Instance_Properties";

    /**
     * @brief Defer relevant native Properties changes to the owning Python editor callback.
     * @details The event's property name is copied before the callback returns.
     * The queued closure retains only the KUA-safe Python callback wrapper, not
     * an Editor pointer or a native wx/KiCad object.
     */
    static void property_grid_event(std::uint64_t, std::uint32_t event_kind, const char* property_name,
                                    void* user_data) noexcept
    {
        auto* self = static_cast<Editor*>(user_data);
        if (!self || !self->send)
            return;

        const bool page_changed = event_kind == KUA_UI_PROPERTY_GRID_PAGE_CHANGED;
        if (!page_changed && event_kind != KUA_UI_PROPERTY_GRID_CHANGED)
            return;

        const std::string name = property_name ? property_name : "";
        const bool relevant = page_changed || name == "Block ID" || name == "Value" || name == "Reference" ||
                              name == "KB_PROFILE" || name == "KB_VARIANT" || name == "KB_LAYOUT" ||
                              name.rfind("KB_PARAM_", 0) == 0;
        if (!relevant || !wxTheApp)
            return;

        auto emit = self->send;
        wxTheApp->CallAfter([emit = std::move(emit), name] {
            emit("properties-changed", name);
        });
    }

    /** @brief Observe symbol-field and page changes so the copied Blocks summary stays current. */
    void bind_property_grid_refresh()
    {
        if (!host || host->editor_kind != KUA_EDITOR_SCHEMATIC)
            return;

        kua::properties_client properties(host);
        const auto panel = properties.panel_for(editor_frame);
        if (!panel)
            return;
        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return;

        const auto changed = properties.bind_event(*grid, KUA_UI_PROPERTY_GRID_CHANGED,
                                                    &Editor::property_grid_event, this);
        if (changed)
            property_grid_bindings.push_back(*changed);

        const auto page_changed = properties.bind_event(*grid, KUA_UI_PROPERTY_GRID_PAGE_CHANGED,
                                                         &Editor::property_grid_event, this);
        if (page_changed)
            property_grid_bindings.push_back(*page_changed);
    }

    /** @brief Unbind the PropertyGrid observer before editor-scoped callback state is released. */
    void unbind_property_grid_refresh() noexcept
    {
        if (property_grid_bindings.empty() || !host)
            return;
        const kua::properties_client properties(host);
        for (const auto binding : property_grid_bindings)
            (void)properties.unbind_event(binding);
        property_grid_bindings.clear();
    }

    /**
     * @brief Remove only the KBlocks-owned category from the selected item's Properties grid.
     *
     * @details The Properties panel and grid remain KiCad-owned. The category
     * is identified by a stable private row name; no other extension rows or
     * selected-symbol fields are modified.
     */
    bool clear_instance_properties()
    {
        if (!host || !editor_frame)
            return false;

        kua::properties_client properties(host);
        const auto panel = properties.panel_for(editor_frame);
        if (!panel)
            return false;

        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return false;

        if (!properties.property_index(*grid, kInstancePropertiesCategory))
            return true;

        return properties.remove(*grid, kInstancePropertiesCategory) ==
               kua::property_operation_result::applied;
    }

    /**
     * @brief Replace the KBlocks-owned, read-only instance summary in KiCad's Properties panel.
     *
     * @param block_name Manifest display name for the selected functional block.
     * @param rows Copied labels and values; no Python or KiCad item references cross this call.
     * @return True when the category is synchronized or absent; false if KUA cannot apply it.
     * @details Every row is created through the KUA PropertyGrid client and
     * marked read-only. The existing Configure Instance IPC workflow remains
     * the only write path for KB_* fields.
     */
    bool instance_properties(const std::string& block_name, const PropertyRows& rows)
    {
        if (rows.empty() || block_name.empty())
            return clear_instance_properties();

        if (!host || !editor_frame)
            return false;

        kua::properties_client properties(host);
        const auto panel = properties.panel_for(editor_frame);
        if (!panel)
            return false;

        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return false;

        if (properties.property_index(*grid, kInstancePropertiesCategory) &&
            properties.remove(*grid, kInstancePropertiesCategory) !=
                kua::property_operation_result::applied)
            return false;

        const std::string category_label = "KiCad Blocks — " + block_name;
        if (properties.append_category(*grid, category_label.c_str(), kInstancePropertiesCategory) !=
            kua::property_operation_result::applied)
            return false;

        constexpr std::size_t kMaximumRows = 64;
        const std::size_t count = std::min(rows.size(), kMaximumRows);
        for (std::size_t index = 0; index < count; ++index) {
            const std::string property_name = "KBlocks_Instance_Field_" + std::to_string(index);
            const auto& [label, value] = rows[index];
            if (properties.append_string_in_category(*grid, kInstancePropertiesCategory, label.c_str(),
                                                     property_name.c_str(), value.c_str()) !=
                    kua::property_operation_result::applied ||
                properties.set_read_only(*grid, property_name.c_str(), true) !=
                    kua::property_operation_result::applied) {
                (void)properties.remove(*grid, kInstancePropertiesCategory);
                return false;
            }
        }

        if (rows.size() > kMaximumRows) {
            const std::string omitted_name = "KBlocks_Instance_Field_Omitted";
            const std::string omitted_value = std::to_string(rows.size() - kMaximumRows) + " additional fields";
            if (properties.append_string_in_category(*grid, kInstancePropertiesCategory, "Additional fields",
                                                     omitted_name.c_str(), omitted_value.c_str()) !=
                    kua::property_operation_result::applied ||
                properties.set_read_only(*grid, omitted_name.c_str(), true) !=
                    kua::property_operation_result::applied) {
                (void)properties.remove(*grid, kInstancePropertiesCategory);
                return false;
            }
        }

        return true;
    }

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
        const auto minimum = owner->FromDIP(wxSize(300, 240));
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
            browser->selection(selection_count, selected_symbol_count);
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

        bind_property_grid_refresh();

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
        unbind_property_grid_refresh();
        (void)clear_instance_properties();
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
        selection_count = count;
        selected_symbol_count = symbols;
        if (browser)
            browser->selection(count, symbols);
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

    /**
     * @brief Replace the read-only, selection-scoped KBlocks Properties category.
     * @details Python supplies copied labels and values; this method re-resolves
     * the editor-owned PropertyGrid and retains no native property references.
     */
    bool show_instance_properties(const std::string& block_name, const PropertyRows& rows)
    {
        return instance_properties(block_name, rows);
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
        .def("selection", &Editor::selection)
        .def("instance_properties", &Editor::show_instance_properties)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
