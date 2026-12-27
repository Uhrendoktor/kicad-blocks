// Exercise the packaged extension through KUA's production loader. Only the
// editor frame and copied schematic selection identities come from this standalone wx app.
// This host maps KUA's AUI calls to a frame sizer; live KiCad owns the real manager.
#include "python_bridge.hpp"
#include <wx/wx.h>
#include <wx/aui/aui.h>
#include <wx/panel.h>
#include <wx/srchctrl.h>
#include <algorithm>
#include <chrono>
#include <iostream>
#include <map>
#include <string>
#include <vector>

class TestApp : public wxApp
{
  public:
    bool OnInit() override { return true; }
};

wxIMPLEMENT_APP_NO_MAIN(TestApp);

namespace
{
constexpr uint64_t kEditorHandle = 101;
constexpr uint64_t kPanelHandle = 202;
constexpr uint64_t kManagerHandle = 303;
constexpr uint64_t kPropertiesPanelHandle = 404;
constexpr uint64_t kPropertiesGridHandle = 505;

wxFrame* frame;
wxAuiManager* dock_manager;
wxPanel* browser_panel;
bool properties_category{};
bool properties_configuration_category{};
std::map<std::string, std::string> properties_values;
std::map<std::string, bool> properties_read_only;

struct SelectionRecord
{
    std::string uuid;
    std::string item_class;
    std::string document_uuid;
    std::string sheet_path;
};

std::vector<SelectionRecord> selected_items{
    {"selected-block-symbol", "SCH_SYMBOL", "root-document-uuid", "/root"},
};
KUA_UiSelectionEventCallback selection_callback{};
void* selection_user_data{};
constexpr uint64_t kSelectionObserverToken = 606;
KUA_UiPropertyGridEventCallback properties_changed_callback{};
KUA_UiPropertyGridChangingCallback properties_changing_callback{};
void* properties_changed_user_data{};
void* properties_changing_user_data{};
constexpr uint64_t kPropertiesChangedBinding = 707;
constexpr uint64_t kPropertiesChangingBinding = 708;

void check(bool ok, const char* message)
{
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

int document(const std::string& value, char* out, uint32_t capacity)
{
    if (out && capacity > value.size())
        std::copy_n(value.c_str(), value.size() + 1, out);
    return static_cast<int>(value.size());
}

void* native_window(uint64_t token)
{
    if (token == kEditorHandle)
        return frame;
    if (token == kPanelHandle)
        return browser_panel;
    return nullptr;
}

uint64_t create_window(uint64_t parent, uint32_t kind, int32_t id, const char* text, int32_t style)
{
    if (parent != kEditorHandle || kind != KUA_UI_WINDOW_PANEL || browser_panel)
        return 0;

    browser_panel = new wxPanel(frame, id, wxDefaultPosition, wxDefaultSize, style);
    if (text)
        browser_panel->SetLabel(wxString::FromUTF8(text));
    browser_panel->SetName("kicad.blocks.library");
    return kPanelHandle;
}

int32_t destroy_window(uint64_t token)
{
    if (token != kPanelHandle || !browser_panel)
        return -1;
    auto* panel = browser_panel;
    browser_panel = nullptr;
    panel->Destroy();
    return 1;
}

int32_t selection_identity(uint64_t editor_handle, uint32_t index, char* item_uuid,
                           uint32_t item_uuid_capacity, char* item_class, uint32_t item_class_capacity,
                           char* document_uuid, uint32_t document_uuid_capacity, char* sheet_path,
                           uint32_t sheet_path_capacity)
{
    if (editor_handle != kEditorHandle || index >= selected_items.size())
        return -1;
    const auto& item = selected_items[index];
    document(item.uuid, item_uuid, item_uuid_capacity);
    document(item.item_class, item_class, item_class_capacity);
    document(item.document_uuid, document_uuid, document_uuid_capacity);
    document(item.sheet_path, sheet_path, sheet_path_capacity);
    return 1;
}

uint64_t observe_selection(uint64_t editor_handle, KUA_UiSelectionEventCallback callback, void* user_data)
{
    if (editor_handle != kEditorHandle || !callback || selection_callback)
        return 0;
    selection_callback = callback;
    selection_user_data = user_data;
    return kSelectionObserverToken;
}

int32_t unobserve_selection(uint64_t token)
{
    if (token != kSelectionObserverToken || !selection_callback)
        return -1;
    selection_callback = nullptr;
    selection_user_data = nullptr;
    return 1;
}

void notify_selection_changed()
{
    if (selection_callback) {
        selection_callback(kEditorHandle, KUA_UI_SELECTION_CHANGED, static_cast<int32_t>(selected_items.size()),
                           selection_user_data);
    }
}

int32_t builtin_field_value(uint64_t editor_handle, const char* document_uuid, const char* sheet_path,
                            const char* item_uuid, uint32_t field_kind, int32_t* field_found, char* buffer,
                            uint32_t capacity)
{
    if (editor_handle != kEditorHandle || !document_uuid || !sheet_path || !item_uuid || !field_found ||
        std::string(document_uuid) != "root-document-uuid" || std::string(sheet_path).empty())
        return -1;
    const auto item = std::find_if(selected_items.begin(), selected_items.end(),
                                   [&](const SelectionRecord& current) { return current.uuid == item_uuid; });
    if (item == selected_items.end() || item->item_class != "SCH_SYMBOL") {
        *field_found = 0;
        return 0;
    }

    std::string value;
    switch (field_kind) {
    case KUA_UI_DOCUMENT_FIELD_REFERENCE:
        value = "U1";
        break;
    case KUA_UI_DOCUMENT_FIELD_VALUE:
        value = "Microcontroller";
        break;
    case KUA_UI_DOCUMENT_FIELD_FOOTPRINT:
        value = "Package_SO:SOIC-8";
        break;
    case KUA_UI_DOCUMENT_FIELD_DATASHEET:
        value = "https://example.test/datasheet.pdf";
        break;
    case KUA_UI_DOCUMENT_FIELD_DESCRIPTION:
        value = "Functional block controller";
        break;
    default:
        return -1;
    }

    *field_found = 1;
    if (buffer) {
        if (capacity == 0)
            return -1;
        document(value, buffer, capacity);
    }
    return static_cast<int32_t>(value.size());
}


uint64_t properties_panel_for(uint64_t editor_handle)
{
    return editor_handle == kEditorHandle ? kPropertiesPanelHandle : 0;
}

uint64_t properties_grid_for(uint64_t panel_handle)
{
    return panel_handle == kPropertiesPanelHandle ? kPropertiesGridHandle : 0;
}

int32_t properties_append_category(uint64_t grid, const char* label, const char* name)
{
    if (grid != kPropertiesGridHandle || !label || !name)
        return -1;
    const std::string category(name);
    if (category == "kicad_blocks_selection" && !properties_category) {
        properties_category = true;
        return 1;
    }
    if (category == "kicad_blocks_configuration" && !properties_configuration_category) {
        properties_configuration_category = true;
        return 1;
    }
    return -1;
}

int32_t properties_append_string(uint64_t grid, const char* category, const char* label, const char* name,
                                 const char* value)
{
    if (grid != kPropertiesGridHandle || !category || !label || !name || !value)
        return -1;
    const std::string parent(category);
    const bool valid_parent =
        (parent == "kicad_blocks_selection" && properties_category) ||
        (parent == "kicad_blocks_configuration" && properties_configuration_category);
    if (!valid_parent)
        return -1;
    return properties_values.emplace(name, value).second ? 1 : -1;
}

int32_t properties_set_string(uint64_t grid, const char* name, const char* value)
{
    if (grid != kPropertiesGridHandle || !name || !value)
        return -1;
    const auto found = properties_values.find(name);
    if (found == properties_values.end())
        return -1;
    found->second = value;
    return 1;
}

int32_t properties_get_index(uint64_t grid, const char* name)
{
    if (grid != kPropertiesGridHandle || !name)
        return -1;
    if (properties_category && std::string(name) == "kicad_blocks_selection")
        return 0;
    if (properties_configuration_category && std::string(name) == "kicad_blocks_configuration")
        return 100;
    int32_t index = 1;
    for (const auto& [key, _value] : properties_values) {
        if (key == name)
            return index;
        ++index;
    }
    return -1;
}

int32_t properties_get_string(uint64_t grid, const char* name, char* buffer, uint32_t capacity)
{
    if (grid != kPropertiesGridHandle || !name || !buffer || capacity == 0)
        return -1;
    const auto found = properties_values.find(name);
    if (found == properties_values.end())
        return -1;
    if (document(found->second, buffer, capacity) >= static_cast<int>(capacity))
        return -1;
    return 1;
}

uint64_t properties_bind_event(uint64_t grid, uint32_t event_kind,
                               KUA_UiPropertyGridEventCallback callback, void* user_data)
{
    if (grid != kPropertiesGridHandle || event_kind != KUA_UI_PROPERTY_GRID_CHANGED ||
        !callback || properties_changed_callback)
        return 0;
    properties_changed_callback = callback;
    properties_changed_user_data = user_data;
    return kPropertiesChangedBinding;
}

uint64_t properties_bind_changing_event(uint64_t grid, KUA_UiPropertyGridChangingCallback callback,
                                        void* user_data)
{
    if (grid != kPropertiesGridHandle || !callback || properties_changing_callback)
        return 0;
    properties_changing_callback = callback;
    properties_changing_user_data = user_data;
    return kPropertiesChangingBinding;
}

int32_t properties_unbind_event(uint64_t binding)
{
    if (binding == kPropertiesChangedBinding && properties_changed_callback) {
        properties_changed_callback = nullptr;
        properties_changed_user_data = nullptr;
        return 1;
    }
    if (binding == kPropertiesChangingBinding && properties_changing_callback) {
        properties_changing_callback = nullptr;
        properties_changing_user_data = nullptr;
        return 1;
    }
    return -1;
}

int32_t properties_set_read_only(uint64_t grid, const char* name, int32_t read_only)
{
    if (grid != kPropertiesGridHandle || !name || properties_values.find(name) == properties_values.end())
        return -1;
    properties_read_only[name] = read_only != 0;
    return 1;
}

int32_t properties_delete(uint64_t grid, const char* name)
{
    if (grid != kPropertiesGridHandle || !name)
        return -1;
    const std::string property(name);
    if (property == "kicad_blocks_selection") {
        if (!properties_category)
            return 0;
        properties_category = false;
        for (auto it = properties_values.begin(); it != properties_values.end();) {
            if (it->first.rfind("kicad_blocks_selection_", 0) == 0 ||
                it->first.rfind("kicad_blocks_field_", 0) == 0) {
                properties_read_only.erase(it->first);
                it = properties_values.erase(it);
            } else {
                ++it;
            }
        }
        return 1;
    }
    if (property == "kicad_blocks_configuration") {
        if (!properties_configuration_category)
            return 0;
        properties_configuration_category = false;
        for (auto it = properties_values.begin(); it != properties_values.end();) {
            if (it->first.rfind("kicad_blocks_cfg_", 0) == 0) {
                properties_read_only.erase(it->first);
                it = properties_values.erase(it);
            } else {
                ++it;
            }
        }
        return 1;
    }
    const auto found = properties_values.find(property);
    if (found == properties_values.end())
        return 0;
    properties_read_only.erase(property);
    properties_values.erase(found);
    return 1;
}


uint64_t aui_manager_for(uint64_t window)
{
    return window == kEditorHandle ? kManagerHandle : 0;
}

int32_t aui_add_pane(uint64_t manager_handle, uint64_t window, const KUA_AuiPaneOptions* options)
{
    if (manager_handle != kManagerHandle || window != kPanelHandle || !dock_manager ||
        !browser_panel || !options || !options->name ||
        std::string(options->name) != "kicad_blocks.functional_block_library" ||
        options->direction != KUA_AUI_LEFT || (options->flags & KUA_AUI_DOCKABLE) == 0)
        return -1;
    if (dock_manager->GetPane(browser_panel).IsOk())
        return 0;

    // Exercise the real wxAuiManager contract instead of merely adding the
    // panel to a generic sizer. The same value options cross KUA's production
    // AUI adapter and are translated here into wxAuiPaneInfo.
    wxAuiPaneInfo pane;
    pane.Name(wxString::FromUTF8(options->name))
        .Caption(options->caption ? wxString::FromUTF8(options->caption) : wxString::FromUTF8(options->name))
        .Layer(options->layer)
        .Row(options->row)
        .Position(options->position)
        .Left()
        .BestSize(options->best_width, options->best_height)
        .MinSize(options->min_width, options->min_height)
        .CloseButton((options->flags & KUA_AUI_CLOSE_BUTTON) != 0)
        .PinButton((options->flags & KUA_AUI_PIN_BUTTON) != 0)
        .CaptionVisible((options->flags & KUA_AUI_CAPTION_VISIBLE) != 0)
        .PaneBorder((options->flags & KUA_AUI_PANE_BORDER) != 0)
        .Movable((options->flags & KUA_AUI_MOVABLE) != 0)
        .Resizable((options->flags & KUA_AUI_RESIZABLE) != 0)
        .Floatable((options->flags & KUA_AUI_FLOATABLE) != 0)
        .Dockable((options->flags & KUA_AUI_DOCKABLE) != 0)
        .TopDockable((options->flags & KUA_AUI_TOP_DOCKABLE) != 0)
        .BottomDockable((options->flags & KUA_AUI_BOTTOM_DOCKABLE) != 0)
        .LeftDockable((options->flags & KUA_AUI_LEFT_DOCKABLE) != 0)
        .RightDockable((options->flags & KUA_AUI_RIGHT_DOCKABLE) != 0);
    return dock_manager->AddPane(browser_panel, pane) ? 1 : 0;
}

int32_t aui_detach_pane(uint64_t manager_handle, uint64_t window)
{
    if (manager_handle != kManagerHandle || window != kPanelHandle || !dock_manager || !browser_panel)
        return -1;
    const auto& pane = dock_manager->GetPane(browser_panel);
    if (!pane.IsOk())
        return 0;
    return dock_manager->DetachPane(browser_panel) ? 1 : 0;
}

int32_t aui_show_pane(uint64_t manager_handle, uint64_t window, int32_t shown)
{
    if (manager_handle != kManagerHandle || window != kPanelHandle || !dock_manager || !browser_panel)
        return -1;
    auto& pane = dock_manager->GetPane(browser_panel);
    if (!pane.IsOk())
        return 0;
    pane.Show(shown != 0);
    return 1;
}

int32_t aui_update(uint64_t manager_handle)
{
    if (manager_handle != kManagerHandle || !dock_manager)
        return -1;
    dock_manager->Update();
    return 1;
}

void probe(const char* path)
{
    using namespace kua::proxy_internal;
    KUA_CoreApi core{};
    core.log = [](int level, const char* text) { check(level < 3, text); };
    KUA_WindowsApi windows{};
    windows.ui_window_get_native_window = native_window;
    windows.ui_window_create = create_window;
    windows.ui_window_destroy = destroy_window;
    KUA_EditorApi editor{};
    editor.ui_document_get_path = [](uint64_t, char* out, uint32_t n) {
        return document("/tmp/Power stage.kicad_sch", out, n);
    };
    editor.ui_document_get_identity = [](uint64_t, char* out, uint32_t n) {
        return document("project", out, n);
    };
    editor.ui_schematic_get_current_sheet_path = [](uint64_t, char* out, uint32_t n) {
        return document("/root", out, n);
    };
    editor.ui_selection_get_count = [](uint64_t) { return static_cast<int32_t>(selected_items.size()); };
    editor.ui_selection_get_item_identity = selection_identity;
    editor.ui_selection_observe = observe_selection;
    editor.ui_selection_unobserve = unobserve_selection;
    editor.ui_document_get_builtin_field_value = builtin_field_value;
    KUA_DockingApi docking{};
    docking.ui_aui_get_manager = aui_manager_for;
    docking.ui_aui_add_pane = aui_add_pane;
    docking.ui_aui_detach_pane = aui_detach_pane;
    docking.ui_aui_pane_show = aui_show_pane;
    docking.ui_aui_update = aui_update;
    KUA_PropertiesApi properties{};
    properties.ui_properties_get_panel = properties_panel_for;
    properties.ui_properties_get_grid = properties_grid_for;
    properties.ui_property_grid_append_category = properties_append_category;
    properties.ui_property_grid_append_string_in_category = properties_append_string;
    properties.ui_property_grid_set_string = properties_set_string;
    properties.ui_property_grid_get_property_index = properties_get_index;
    properties.ui_property_grid_set_read_only = properties_set_read_only;
    properties.ui_property_grid_delete = properties_delete;
    properties.ui_property_grid_get_string = properties_get_string;
    properties.ui_property_grid_bind_event = properties_bind_event;
    properties.ui_property_grid_bind_changing_event = properties_bind_changing_event;
    properties.ui_property_grid_unbind_event = properties_unbind_event;
    KUA_HostApi host{};
    host.abi_version = KUA_EXTENSION_ABI_V1;
    host.core = &core;
    host.windows = &windows;
    host.editor = &editor;
    host.docking = &docking;
    host.properties = &properties;
    host.editor_kind = KUA_EDITOR_SCHEMATIC;
    NativeModule module(path);
    auto getter = reinterpret_cast<KUA_GetExtensionApi>(module.symbol("KUA_GetExtension"));
    check(getter != nullptr, "Cannot load Blocks");
    auto* api = getter(KUA_EXTENSION_ABI_V1);
    check(api && api->initialize(&host), "Cannot initialize Blocks");
    PythonExtension plugin;
    check(plugin.attach(module, path, &host, api->extension_id) && plugin.instance, "Cannot attach Python");
    const KUA_EditorContext context{KUA_EDITOR_SCHEMATIC, kEditorHandle};
    auto* bar = frame->GetMenuBar();
    plugin.editor(plugin.instance, &context);
    check(bar->GetMenuCount() == 1, "Missing menu");
    check(properties_values["kicad_blocks_selection_count"] == "1", "Missing native Properties selection count");
    check(properties_values["kicad_blocks_selection_types"] == "SCH_SYMBOL × 1",
          "Native Properties selection type was not populated");
    check(properties_values["kicad_blocks_selection_ids"] == "selected-block-symbol",
          "Native Properties selected item identity was not populated");
    check(properties_values["kicad_blocks_selection_document"] == "root-document-uuid",
          "Native Properties document identity was not populated");
    check(properties_values["kicad_blocks_selection_sheet"] == "/root",
          "Native Properties sheet path was not populated");
    check(properties_values.size() == 10 && properties_read_only.size() == 10 &&
              std::all_of(properties_read_only.begin(), properties_read_only.end(),
                          [](const auto& item) { return item.second; }),
          "Native Properties rows were missing or not made read-only");
    check(properties_values["kicad_blocks_field_reference"] == "U1",
          "Native Properties did not copy the selected symbol reference");
    check(properties_values["kicad_blocks_field_value"] == "Microcontroller",
          "Native Properties did not copy the selected symbol value");
    check(properties_values["kicad_blocks_field_footprint"] == "Package_SO:SOIC-8",
          "Native Properties did not copy the selected symbol footprint");
    check(properties_values["kicad_blocks_field_datasheet"] == "https://example.test/datasheet.pdf",
          "Native Properties did not copy the selected symbol datasheet");
    check(properties_values["kicad_blocks_field_description"] == "Functional block controller",
          "Native Properties did not copy the selected symbol description");
    check(selection_callback != nullptr, "KUA did not subscribe to native selection changes");
    check(properties_changed_callback != nullptr && properties_changing_callback != nullptr,
          "Native Properties did not register change and pre-change callbacks");

    // The configuration snapshot must arrive asynchronously on the editor
    // event loop. The test worker writes a bounded result file; native code
    // polls its PID and routes the copied payload back to this interpreter.
    const auto configuration_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (!properties_configuration_category &&
           std::chrono::steady_clock::now() < configuration_deadline) {
        wxYield();
        wxMilliSleep(10);
    }
    check(properties_configuration_category, "Native Properties did not receive the worker configuration snapshot");
    std::size_t configuration_row_count = 0;
    bool saw_variant = false;
    bool saw_parameter = false;
    bool saw_block_name = false;
    bool saw_revision = false;
    std::string variant_property;
    std::string parameter_property;
    for (const auto& [name, value] : properties_values) {
        if (name.rfind("kicad_blocks_cfg_", 0) == 0) {
            ++configuration_row_count;
            saw_variant = saw_variant || value == "variant-default";
            saw_parameter = saw_parameter || value == "250";
            saw_block_name = saw_block_name || value == "Buck Converter";
            saw_revision = saw_revision || value == "aaaaaaaaaaaa";
            if (name.rfind("kicad_blocks_cfg_field_", 0) == 0) {
                if (value == "variant-default")
                    variant_property = name;
                if (value == "250")
                    parameter_property = name;
                check(!properties_read_only[name], "Declared instance field was unexpectedly read-only");
            } else {
                check(properties_read_only[name], "Instance metadata row was unexpectedly editable");
            }
        }
    }
    check(configuration_row_count == 4 && saw_variant && saw_parameter && saw_block_name && saw_revision,
          "Native Properties did not receive the copied Blocks fields and revision identity");
    check(!variant_property.empty() && !parameter_property.empty(),
          "Native Properties did not create both editable configuration fields");
    check(properties_changing_callback(kPropertiesGridHandle, variant_property.c_str(), "invalid",
                                       properties_changing_user_data) == 0,
          "Native PropertyGrid validator did not veto an invalid enum value");
    check(properties_changing_callback(kPropertiesGridHandle, variant_property.c_str(), "variant-high",
                                       properties_changing_user_data) == 1,
          "Native PropertyGrid validator did not accept a declared enum value");
    check(properties_changing_callback(kPropertiesGridHandle, parameter_property.c_str(), "not-an-integer",
                                       properties_changing_user_data) == 0,
          "Native PropertyGrid validator did not veto an invalid typed parameter");
    check(properties_changing_callback(kPropertiesGridHandle, parameter_property.c_str(), "300",
                                       properties_changing_user_data) == 1,
          "Native PropertyGrid validator did not accept a valid typed parameter");

    // A changed value is handed to the separate worker. The wx event loop stays
    // responsive while the worker returns the committed snapshot.
    properties_values[variant_property] = "variant-high";
    properties_changed_callback(kPropertiesGridHandle, KUA_UI_PROPERTY_GRID_CHANGED,
                                variant_property.c_str(), properties_changed_user_data);
    const auto write_success_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while ((properties_values[variant_property] != "variant-high" || properties_read_only[variant_property]) &&
           std::chrono::steady_clock::now() < write_success_deadline) {
        wxYield();
        wxMilliSleep(10);
    }
    check(properties_values[variant_property] == "variant-high" && !properties_read_only[variant_property],
          "Successful configuration worker result did not refresh the editable row");

    // A second accepted edit simulates an IPC rejection. The worker returns its
    // restored pre-write snapshot and the UI must restore the prior value.
    properties_values[variant_property] = "variant-default";
    properties_changed_callback(kPropertiesGridHandle, KUA_UI_PROPERTY_GRID_CHANGED,
                                variant_property.c_str(), properties_changed_user_data);
    const auto write_failure_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while ((properties_values[variant_property] != "variant-high" ||
            properties_values.find("kicad_blocks_cfg_status") == properties_values.end()) &&
           std::chrono::steady_clock::now() < write_failure_deadline) {
        wxYield();
        wxMilliSleep(10);
    }
    check(properties_values[variant_property] == "variant-high" && !properties_read_only[variant_property] &&
              properties_values["kicad_blocks_cfg_status"] == "Simulated KiCad update rejection",
          "Failed configuration write did not restore the previous snapshot and report its error");

    // A mixed document/sheet selection must update every row in place without
    // appending duplicate category or property entries.
    selected_items = {
        {"selected-block-symbol", "SCH_SYMBOL", "root-document-uuid", "/root"},
        {"selected-hierarchical-sheet", "SCH_SHEET", "other-document-uuid", ""},
    };
    notify_selection_changed();
    check(properties_values["kicad_blocks_selection_count"] == "2",
          "Native Properties did not refresh the multi-selection count");
    check(properties_values["kicad_blocks_selection_types"] == "SCH_SHEET × 1, SCH_SYMBOL × 1",
          "Native Properties did not summarize mixed item types");
    check(properties_values["kicad_blocks_selection_ids"] ==
              "selected-block-symbol, selected-hierarchical-sheet",
          "Native Properties did not refresh multi-selection identities");
    check(properties_values["kicad_blocks_selection_document"] == "Multiple documents",
          "Native Properties did not identify a multi-document selection");
    check(properties_values["kicad_blocks_selection_sheet"] == "Multiple sheets",
          "Native Properties did not identify a multi-sheet selection");
    check(properties_values["kicad_blocks_field_reference"] == "Multiple selection" &&
              properties_values["kicad_blocks_field_value"] == "Multiple selection" &&
              properties_values["kicad_blocks_field_footprint"] == "Multiple selection" &&
              properties_values["kicad_blocks_field_datasheet"] == "Multiple selection" &&
              properties_values["kicad_blocks_field_description"] == "Multiple selection",
          "Native Properties did not summarize built-in fields for a multi-selection");
    check(!properties_configuration_category &&
              std::none_of(properties_values.begin(), properties_values.end(),
                           [](const auto& row) { return row.first.rfind("kicad_blocks_cfg_", 0) == 0; }),
          "Multi-selection did not clear the single-instance configuration category");
    check(properties_values.size() == 10 && properties_read_only.size() == 10,
          "Refreshing a multi-selection appended duplicate PropertyGrid rows");

    // Empty selection must clear the summary while preserving all ten rows.
    selected_items.clear();
    notify_selection_changed();
    check(properties_values["kicad_blocks_selection_count"] == "0",
          "Native Properties did not refresh the empty-selection count");
    check(properties_values["kicad_blocks_selection_types"] == "None" &&
              properties_values["kicad_blocks_selection_ids"] == "None" &&
              properties_values["kicad_blocks_selection_document"] == "None" &&
              properties_values["kicad_blocks_selection_sheet"] == "None",
          "Native Properties did not clear the empty-selection summary");
    check(properties_values["kicad_blocks_field_reference"] == "None" &&
              properties_values["kicad_blocks_field_value"] == "None" &&
              properties_values["kicad_blocks_field_footprint"] == "None" &&
              properties_values["kicad_blocks_field_datasheet"] == "None" &&
              properties_values["kicad_blocks_field_description"] == "None",
          "Native Properties did not clear the empty-selection field summary");
    check(!properties_configuration_category,
          "Empty selection retained a stale Blocks instance configuration category");
    check(properties_values.size() == 10 && properties_read_only.size() == 10,
          "Refreshing an empty selection changed the PropertyGrid row count");

    // KUA represents a selected root-sheet item with an empty item path.
    // The active editor's canonical path is /root; the extension bridges only
    // this case and revalidates the normal worker identity.
    selected_items = {{"root-sheet-symbol", "SCH_SYMBOL", "root-document-uuid", ""}};
    notify_selection_changed();
    check(properties_values["kicad_blocks_selection_count"] == "1" &&
              properties_values["kicad_blocks_selection_ids"] == "root-sheet-symbol" &&
              properties_values["kicad_blocks_selection_sheet"] == "(root)",
          "Native Properties did not refresh a single root-sheet selection");
    check(properties_values["kicad_blocks_field_reference"] == "Unavailable" &&
              properties_values["kicad_blocks_field_value"] == "Unavailable" &&
              properties_values["kicad_blocks_field_footprint"] == "Unavailable",
          "Native Properties did not fail closed for an unavailable root-sheet field snapshot");
    const auto root_configuration_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while ((!properties_configuration_category ||
            properties_values.find("kicad_blocks_cfg_block") == properties_values.end()) &&
           std::chrono::steady_clock::now() < root_configuration_deadline) {
        wxYield();
        wxMilliSleep(10);
    }
    check(properties_configuration_category &&
              properties_values["kicad_blocks_cfg_block"] == "Buck Converter" &&
              properties_values["kicad_blocks_cfg_revision"] == "aaaaaaaaaaaa",
          "Root-sheet selection did not receive its asynchronous Blocks configuration snapshot");
    std::size_t root_configuration_rows = 0;
    for (const auto& [name, value] : properties_values) {
        if (name.rfind("kicad_blocks_cfg_", 0) != 0)
            continue;
        ++root_configuration_rows;
        if (name.rfind("kicad_blocks_cfg_field_", 0) == 0)
            check(!properties_read_only[name], "Root-sheet declared configuration field was unexpectedly read-only");
        else
            check(properties_read_only[name], "Root-sheet metadata row was unexpectedly editable");
    }
    check(root_configuration_rows == 4 && properties_values.size() == 14 && properties_read_only.size() == 14,
          "Root-sheet configuration rows or selection summary were duplicated");
    auto* menu = bar->GetMenu(0);
    int id = menu->FindItem("Browse and place blocks");
    check(id != wxNOT_FOUND, "Missing browser action");
    wxCommandEvent click(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(click);
    wxYield();
    auto* panel = wxWindow::FindWindowByName("kicad.blocks.library", frame);
    check(panel && panel == browser_panel && panel->IsShown(), "Missing docked browser panel");
    const auto& attached = dock_manager->GetPane(panel);
    check(attached.IsOk() && attached.IsDocked() && attached.IsShown() &&
              attached.dock_direction == wxAUI_DOCK_LEFT,
          "Browser panel was not attached as a visible left-docked AUI pane");
    check(dock_manager->GetAllPanes().GetCount() == 1, "AUI manager does not contain exactly one browser pane");

    check(aui_show_pane(kManagerHandle, kPanelHandle, 0) == 1, "AUI pane hide request failed");
    dock_manager->Update();
    check(!dock_manager->GetPane(panel).IsShown(), "Browser pane did not hide");
    wxCommandEvent restoreClick(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(restoreClick);
    wxYield();
    const auto& restored = dock_manager->GetPane(panel);
    check(browser_panel == panel && restored.IsOk() && restored.IsShown(),
          "Blocks menu did not restore the same hidden AUI pane");
    check(dock_manager->GetAllPanes().GetCount() == 1, "Restoring the browser created a duplicate AUI pane");

    const KUA_EditorContext symbol{KUA_EDITOR_SYMBOL_EDITOR, 303};
    plugin.editor(plugin.instance, &symbol);
    wxYield();
    check(bar->GetMenuCount() == 1 && bar->GetMenu(0) == menu, "Symbol Editor replaced the schematic menu");
    check(wxWindow::FindWindowByName("kicad.blocks.library", frame) == panel,
          "Symbol Editor closed the browser pane");

    wxListBox* records{};
    wxSearchCtrl* search{};
    for (auto* child : panel->GetChildren()) {
        if (auto* list = wxDynamicCast(child, wxListBox))
            records = list;
        if (auto* ctrl = wxDynamicCast(child, wxSearchCtrl))
            search = ctrl;
    }
    check(search && records && records->GetCount() == 2, "Library did not load");
    search->SetValue("signal");
    wxYield();
    check(records->GetCount() == 1 && records->GetString(0).StartsWith("Signal Driver"), "Search failed");
    search->SetValue("absent");
    auto* place = wxWindow::FindWindowByLabel("Place block", panel);
    check(records->IsEmpty() && place && !place->IsEnabled(), "Stale selection");
    search->Clear();
    wxYield();
    panel->Update();
    if (const char* output = std::getenv("BLOCKS_SCREENSHOT")) {
        wxClientDC dc(panel);
        wxBitmap image(dc.GetSize());
        wxMemoryDC memory(image);
        memory.Blit({}, dc.GetSize(), &dc, {});
        memory.SelectObject(wxNullBitmap);
        check(image.SaveFile(output, wxBITMAP_TYPE_PNG), "Screenshot failed");
    }
    check(place->IsEnabled(), "Clearing search did not restore placement");
    wxCommandEvent placeClick(wxEVT_BUTTON, place->GetId());
    place->GetEventHandler()->ProcessEvent(placeClick);
    plugin.editor(plugin.instance, nullptr);
    wxYield();
    check(selection_callback == nullptr, "Selection observer survived editor reset");
    check(properties_changed_callback == nullptr && properties_changing_callback == nullptr,
          "Native Properties event callbacks survived editor reset");
    check(properties_values.empty() && properties_read_only.empty() && !properties_category &&
              !properties_configuration_category,
          "KiCad Blocks Properties rows survived editor reset");
    check(bar->GetMenuCount() == 0, "Menu survived reset");
    check(dock_manager->GetAllPanes().GetCount() == 0, "AUI pane remained attached after editor reset");
    check(wxWindow::FindWindowByName("kicad.blocks.library", frame) == nullptr,
          "Browser panel survived reset");

    plugin.editor(plugin.instance, &context);
    const auto recreated_configuration_deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while ((!properties_configuration_category ||
            properties_values.find("kicad_blocks_cfg_block") == properties_values.end()) &&
           std::chrono::steady_clock::now() < recreated_configuration_deadline) {
        wxYield();
        wxMilliSleep(10);
    }
    check(selection_callback != nullptr, "Selection observer was not restored after editor reset");
    check(properties_changed_callback != nullptr && properties_changing_callback != nullptr,
          "Native Properties event callbacks were not restored after editor reset");
    check(properties_values.size() == 14 && properties_read_only.size() == 14 && properties_category &&
              properties_configuration_category &&
              properties_values["kicad_blocks_cfg_block"] == "Buck Converter" &&
              properties_values["kicad_blocks_cfg_revision"] == "aaaaaaaaaaaa",
          "KiCad Blocks root-sheet Properties rows were not recreated after editor reset");
    check(bar->GetMenuCount() == 1, "Menu was not recreated after editor reset");
    auto* recreated_menu = bar->GetMenu(0);
    const int recreated_id = recreated_menu->FindItem("Browse and place blocks");
    check(recreated_id != wxNOT_FOUND, "Recreated menu is missing the browser action");
    wxCommandEvent recreate_click(wxEVT_MENU, recreated_id);
    recreated_menu->GetEventHandler()->ProcessEvent(recreate_click);
    wxYield();
    auto* recreated_panel = wxWindow::FindWindowByName("kicad.blocks.library", frame);
    check(recreated_panel && recreated_panel == browser_panel && recreated_panel->IsShown(),
          "Recreated menu did not lazily create and show a new browser pane");
    check(dock_manager->GetAllPanes().GetCount() == 1,
          "Recreated browser did not create exactly one AUI pane");

    plugin.shutdown(plugin.instance);
    wxYield();
    check(selection_callback == nullptr, "Selection observer survived extension shutdown");
    check(properties_changed_callback == nullptr && properties_changing_callback == nullptr,
          "Native Properties event callbacks survived extension shutdown");
    check(properties_values.empty() && properties_read_only.empty() && !properties_category &&
              !properties_configuration_category,
          "KiCad Blocks Properties rows survived extension shutdown");
    check(bar->GetMenuCount() == 0, "Menu survived shutdown");
    check(dock_manager->GetAllPanes().GetCount() == 0, "AUI pane survived extension shutdown");
}

} // namespace

int main(int argc, char** argv)
{
    check(argc == 2 && wxEntryStart(argc, argv) && wxTheApp->CallOnInit(), "Cannot start wxWidgets");
    wxInitAllImageHandlers();
    frame = new wxFrame(nullptr, wxID_ANY, "Test editor");
    frame->SetMenuBar(new wxMenuBar);
    dock_manager = new wxAuiManager(frame);
    dock_manager->SetManagedWindow(frame);
    frame->Show();
    probe(argv[1]);
    dock_manager->UnInit();
    delete dock_manager;
    dock_manager = nullptr;
    frame->Destroy();
    wxTheApp->OnExit();
    wxEntryCleanup();
}
