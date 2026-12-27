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

#include <wx/artprov.h>
#include <wx/button.h>
#include <wx/choice.h>
#include <wx/dirdlg.h>
#include <wx/frame.h>
#include <wx/listbox.h>
#include <wx/menu.h>
#include <wx/msgdlg.h>
#include <wx/panel.h>
#include <wx/process.h>
#include <wx/timer.h>
#include <wx/sizer.h>
#include <wx/srchctrl.h>
#include <wx/textctrl.h>
#include <wx/weakref.h>

#include <array>
#include <cctype>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <limits>
#include <optional>
#include <functional>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <tuple>
#include <vector>

namespace py = pybind11;
using kua::embedded_python::native_editor;

namespace
{
using Strings = std::vector<std::string>;
using Command = std::tuple<std::string, std::string, std::string>;
using Send = std::function<void(const std::string&, const std::string&)>;
using PropertyValidate = std::function<bool(const std::string&, const std::string&)>;


struct WorkerResultJob
{
    long pid{};
    std::filesystem::path output_path;
    std::string request_id;
    bool cancel_on_close{true};
};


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
    (void)properties.remove(*grid, "kicad_blocks_configuration");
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
    PropertyValidate validate_property_change;
    const KUA_HostApi* host{};
    kua::editor_frame_handle editor_frame;
    std::optional<kua::property_grid_handle> properties_grid;
    std::optional<kua::property_grid_event_binding_token> properties_changed_binding;
    std::optional<kua::property_grid_event_binding_token> properties_changing_binding;
    kua::aui_manager_handle browser_manager;
    kua::window_handle browser_panel_handle;
    wxWeakRef<wxMenu> menu;
    std::unique_ptr<Browser> browser;
    wxTimer worker_timer;
    std::vector<WorkerResultJob> worker_jobs;

    static void property_grid_event(std::uint64_t grid_handle, std::uint32_t event_kind,
                                    const char* property_name, void* user_data) noexcept
    {
        auto* self = static_cast<Editor*>(user_data);
        if (!self || !property_name || event_kind != KUA_UI_PROPERTY_GRID_CHANGED ||
            std::string_view(property_name).rfind("kicad_blocks_cfg_field_", 0) != 0)
            return;

        try {
            kua::properties_client properties(self->host);
            if (!self->properties_grid || self->properties_grid->value() != grid_handle)
                return;
            std::array<char, 8193> value{};
            if (properties.get_string(*self->properties_grid, property_name, value.data(),
                                      static_cast<std::uint32_t>(value.size())) !=
                kua::property_operation_result::applied)
                return;
            // Lock the just-edited row until the asynchronous transaction returns.
            // Other rows are vetoed by the Python validator while a write is pending.
            (void)properties.set_read_only(*self->properties_grid, property_name, true);
            self->send("property-changed", std::string(property_name) + "\t" + value.data());
        } catch (const std::exception& exception) {
            if (self->host && self->host->core && self->host->core->log)
                self->host->core->log(2, exception.what());
        } catch (...) {
            if (self->host && self->host->core && self->host->core->log)
                self->host->core->log(2, "KiCad Blocks could not read the edited configuration value");
        }
    }

    static std::int32_t property_grid_changing(std::uint64_t grid_handle, const char* property_name,
                                               const char* proposed_value, void* user_data) noexcept
    {
        auto* self = static_cast<Editor*>(user_data);
        if (!self || !property_name || !proposed_value ||
            std::string_view(property_name).rfind("kicad_blocks_cfg_field_", 0) != 0 ||
            !self->properties_grid || self->properties_grid->value() != grid_handle ||
            !self->validate_property_change)
            return 0;

        try {
            return self->validate_property_change(property_name, proposed_value) ? 1 : 0;
        } catch (...) {
            return 0;
        }
    }

    void unbind_property_events() noexcept
    {
        if (!properties_grid)
            return;
        kua::properties_client properties(host);
        if (properties_changing_binding) {
            (void)properties.unbind_event(*properties_changing_binding);
            properties_changing_binding.reset();
        }
        if (properties_changed_binding) {
            (void)properties.unbind_event(*properties_changed_binding);
            properties_changed_binding.reset();
        }
        properties_grid.reset();
    }

    void ensure_property_events()
    {
        kua::properties_client properties(host);
        const auto panel = properties.panel_for(editor_frame);
        if (!panel)
            return;
        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return;
        if (properties_grid && properties_grid->value() == grid->value())
            return;

        unbind_property_events();
        const auto changed =
            properties.bind_event(*grid, KUA_UI_PROPERTY_GRID_CHANGED, property_grid_event, this);
        const auto changing = properties.bind_changing_event(*grid, property_grid_changing, this);
        if (!changed || !changing) {
            if (changed)
                (void)properties.unbind_event(*changed);
            if (changing)
                (void)properties.unbind_event(*changing);
            return;
        }
        properties_grid = *grid;
        properties_changed_binding = *changed;
        properties_changing_binding = *changing;
    }

    void poll_worker_results(wxTimerEvent&)
    {
        for (auto it = worker_jobs.begin(); it != worker_jobs.end();) {
            if (wxProcess::Exists(static_cast<int>(it->pid))) {
                ++it;
                continue;
            }

            std::string payload;
            std::error_code error;
            const auto size = std::filesystem::file_size(it->output_path, error);
            if (!error && size > 0 && size <= 64 * 1024) {
                std::ifstream input(it->output_path, std::ios::binary);
                if (input)
                    payload.assign(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
            }

            if (payload.empty() || payload.size() > 64 * 1024) {
                payload = "{\"request_id\":\"" + it->request_id +
                          "\",\"ok\":false,\"error\":\"Worker exited without a valid result file\"}";
            }

            std::filesystem::remove(it->output_path, error);
            std::filesystem::remove(it->output_path.string() + ".tmp", error);
            try {
                send("worker-result", payload);
            } catch (const std::exception& exception) {
                if (host && host->core && host->core->log)
                    host->core->log(2, exception.what());
            } catch (...) {
                if (host && host->core && host->core->log)
                    host->core->log(2, "KiCad Blocks could not deliver a worker result");
            }
            it = worker_jobs.erase(it);
        }

        if (worker_jobs.empty())
            worker_timer.Stop();
    }

    void cancel_worker_reads() noexcept
    {
        for (auto it = worker_jobs.begin(); it != worker_jobs.end();) {
            if (!it->cancel_on_close) {
                ++it;
                continue;
            }
            (void)wxProcess::Kill(static_cast<int>(it->pid), wxSIGTERM);
            std::error_code error;
            std::filesystem::remove(it->output_path, error);
            std::filesystem::remove(it->output_path.string() + ".tmp", error);
            it = worker_jobs.erase(it);
        }
        if (worker_jobs.empty())
            worker_timer.Stop();
    }

    void stop_worker_results() noexcept
    {
        worker_timer.Stop();
        for (const auto& job : worker_jobs) {
            if (!job.cancel_on_close)
                continue; // An accepted write must finish its KiCad commit even if the editor closes.
            (void)wxProcess::Kill(static_cast<int>(job.pid), wxSIGTERM);
            std::error_code error;
            std::filesystem::remove(job.output_path, error);
            std::filesystem::remove(job.output_path.string() + ".tmp", error);
        }
        worker_jobs.clear();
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
    Editor(const py::function& callback, const py::function& property_validator,
           const std::vector<Command>& commands)
        : send(native_editor::callback(callback))
    {
        auto interpreter = std::make_shared<py::subinterpreter>(py::subinterpreter::current());
        validate_property_change = [validator = property_validator, interpreter](const std::string& name,
                                                                                const std::string& value) {
            py::subinterpreter_scoped_activate activate(*interpreter);
            const py::object accepted = validator(name, value);
            return accepted.is(py::bool_(true));
        };

        const auto current = native_editor::current();
        host = current.host;
        editor_frame = current.frame;

        auto* window = kua::borrowed_wx_window(host, editor_frame.value()).get();
        frame = wxDynamicCast(window, wxFrame);
        if (!frame || !frame->GetMenuBar())
            throw std::runtime_error("KiCad Blocks requires an editor menu bar");

        worker_timer.SetOwner(frame.get(), wxID_ANY);
        frame->Bind(wxEVT_TIMER, &Editor::poll_worker_results, this, worker_timer.GetId());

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
        stop_worker_results();
        if (frame)
            frame->Unbind(wxEVT_TIMER, &Editor::poll_worker_results, this, worker_timer.GetId());
        unbind_property_events();
        clear_selection_properties(host, editor_frame);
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
        refresh_selection_properties(host, editor_frame);
        ensure_property_events();
    }

    /**
     * @brief Watch a packaged worker and deliver its bounded JSON result on the GUI thread.
     *
     * @details The worker writes a unique file in the user's temporary directory.
     * wxTimer checks the process without blocking the editor event loop. Only the
     * request identifier and copied JSON bytes cross back to the Python callback.
     */
    void watch_worker(long pid, const std::string& output_path, const std::string& request_id,
                      bool cancel_on_close = true)
    {
        if (!frame || pid <= 0 || pid > std::numeric_limits<int>::max() || request_id.size() != 32 ||
            !std::all_of(request_id.begin(), request_id.end(), [](unsigned char ch) {
                return std::isxdigit(ch) != 0;
            }))
            throw std::runtime_error("Invalid Blocks worker identity");

        const auto path = std::filesystem::u8path(output_path);
        std::error_code path_error;
        std::error_code temporary_error;
        const auto absolute = std::filesystem::absolute(path, path_error).lexically_normal();
        const auto temporary = std::filesystem::temp_directory_path(temporary_error).lexically_normal();
        const auto expected_filename = "kicad-blocks-instance-config-" + request_id + ".json";
        if (path_error || temporary_error || !absolute.is_absolute() || absolute.parent_path() != temporary ||
            absolute.filename().string() != expected_filename)
            throw std::runtime_error("Blocks worker result path is outside the expected temporary location");

        cancel_worker_reads();
        worker_jobs.push_back({pid, absolute, request_id, cancel_on_close});
        if (!worker_timer.IsRunning() && !worker_timer.Start(100)) {
            stop_worker_results();
            throw std::runtime_error("Cannot start the Blocks worker result watcher");
        }
    }

    /** @brief Replace the extension-owned custom instance-field snapshot. */
    void configuration_fields(
        const std::vector<std::tuple<std::string, std::string, std::string, bool>>& rows)
    {
        kua::properties_client properties(host);
        const auto panel = properties.panel_for(editor_frame);
        if (!panel)
            return;
        const auto grid = properties.grid_for(*panel);
        if (!grid)
            return;

        constexpr const char* category = "kicad_blocks_configuration";
        (void)properties.remove(*grid, category);
        if (rows.empty())
            return;
        if (properties.append_category(*grid, "KiCad Blocks · Instance Configuration", category) !=
            kua::property_operation_result::applied)
            throw std::runtime_error("KiCad could not create the Blocks configuration category");

        std::size_t count = 0;
        for (const auto& [name, label, value, read_only] : rows) {
            if (++count > 64 || name.rfind("kicad_blocks_cfg_", 0) != 0 || name.size() > 96 ||
                label.empty() || label.size() > 256 || value.size() > 8192)
                throw std::runtime_error("Blocks configuration snapshot contains an invalid PropertyGrid row");

            if (properties.append_string_in_category(*grid, category, label.c_str(), name.c_str(), value.c_str()) !=
                kua::property_operation_result::applied)
                throw std::runtime_error("KiCad could not add a Blocks configuration field");
            if (properties.set_read_only(*grid, name.c_str(), read_only) != kua::property_operation_result::applied)
                throw std::runtime_error("KiCad could not make a Blocks configuration field read-only");
        }
    }

    /** @brief Cancel the currently watched configuration worker, if any. */
    void cancel_workers() noexcept { cancel_worker_reads(); }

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
        .def(py::init<const py::function&, const py::function&, const std::vector<Command>&>())
        .def("show_browser", &Editor::show_browser)
        .def("selection", &Editor::selection)
        .def("watch_worker", &Editor::watch_worker, py::arg("pid"), py::arg("output_path"),
             py::arg("request_id"), py::arg("cancel_on_close") = true)
        .def("cancel_workers", &Editor::cancel_workers)
        .def("configuration_fields", &Editor::configuration_fields)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
