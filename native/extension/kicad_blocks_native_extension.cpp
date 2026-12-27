#include <kicad_unstable_api/plugin_metadata.h>
#include <kicad_unstable_api/kua.hpp>

#include "kicad_blocks/native_bridge_client.hpp"

#include <wx/button.h>
#include <wx/listctrl.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/stattext.h>
#include <wx/string.h>
#include <wx/window.h>
#include <wx/textctrl.h>
#include <wx/timer.h>
#include <wx/weakref.h>

#include <atomic>
#include <cstdint>
#include <future>
#include <exception>
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace
{

constexpr int kSearchCommandIdBase = 43000;
constexpr int kPollIntervalMs = 100;
constexpr std::size_t kMaxDocumentIdBytes = 128;
constexpr std::size_t kMaxProjectPathBytes = 4096;

const KUA_HostApi* g_host = nullptr;
std::unique_ptr<kicad_blocks::BridgeClient> g_bridge;
std::atomic<std::uint64_t> g_editor_sequence{0};

enum class PendingKind
{
    none,
    search,
    details
};

struct EditorPanelState
{
    std::uint64_t editor_window = 0;
    std::uint64_t panel_handle = 0;
    std::uint64_t manager = 0;
    std::uint64_t menu = 0;
    std::uint64_t menu_binding = 0;
    int menu_command_id = wxID_NONE;

    kicad_blocks::BridgeContext context;

    wxWeakRef<wxPanel> panel;
    wxWeakRef<wxTextCtrl> search;
    wxWeakRef<wxButton> search_button;
    wxWeakRef<wxListCtrl> results;
    wxWeakRef<wxTextCtrl> details;
    wxWeakRef<wxStaticText> status;

    wxTimer poll_timer;
    std::future<kicad_blocks::BridgeResponse> pending_request;
    PendingKind pending_kind = PendingKind::none;
    std::vector<kicad_blocks::BridgeCatalogItem> catalog_items;
};

std::vector<std::unique_ptr<EditorPanelState>> g_editor_states;

void log_message(int32_t level, const std::string& message)
{
    if (g_host && g_host->core && g_host->core->log)
        g_host->core->log(level, message.c_str());
}

std::string quote_json(std::string_view value)
{
    static constexpr char hex[] = "0123456789abcdef";
    std::string output;
    output.reserve(value.size() + 2);
    output.push_back('"');

    for (const unsigned char ch : value)
    {
        switch (ch)
        {
        case '"': output += "\\\""; break;
        case '\\': output += "\\\\"; break;
        case '\b': output += "\\b"; break;
        case '\f': output += "\\f"; break;
        case '\n': output += "\\n"; break;
        case '\r': output += "\\r"; break;
        case '\t': output += "\\t"; break;
        default:
            if (ch < 0x20)
            {
                output += "\\u00";
                output.push_back(hex[(ch >> 4) & 0x0f]);
                output.push_back(hex[ch & 0x0f]);
            }
            else
            {
                output.push_back(static_cast<char>(ch));
            }
        }
    }

    output.push_back('"');
    return output;
}

// Copy the host-owned stable document identity; never serialize a KUA handle.
std::string copy_document_identity(std::uint64_t editor_window)
{
    if (!g_host || !g_host->editor || !g_host->editor->ui_document_get_identity)
        return {};

    char identity[kMaxDocumentIdBytes]{};
    const int32_t result = g_host->editor->ui_document_get_identity(
        editor_window, identity, static_cast<uint32_t>(sizeof(identity)));
    if (result < 0)
        return {};
    return identity;
}

// The path is descriptive context only, not proof that the document is still active.
std::string copy_document_path(std::uint64_t editor_window)
{
    if (!g_host || !g_host->editor || !g_host->editor->ui_document_get_path)
        return {};

    char path[kMaxProjectPathBytes]{};
    const int32_t result = g_host->editor->ui_document_get_path(
        editor_window, path, static_cast<uint32_t>(sizeof(path)));
    if (result < 0)
        return {};
    return path;
}

// Refresh copied identity immediately before each asynchronous service request.
void update_context(EditorPanelState& state)
{
    state.context.document_id = copy_document_identity(state.editor_window);
    state.context.project_path = copy_document_path(state.editor_window);
}

void set_status(EditorPanelState& state, const wxString& value)
{
    if (wxStaticText* status = state.status.get())
        status->SetLabel(value);
}

void clear_results(EditorPanelState& state)
{
    state.catalog_items.clear();
    if (wxListCtrl* results = state.results.get())
        results->DeleteAllItems();
    if (wxTextCtrl* details = state.details.get())
        details->Clear();
}

// GUI-thread entry point: only copy context and enqueue work; never wait on the future.
void begin_search(EditorPanelState& state)
{
    if (!g_bridge)
    {
        set_status(state, "Native bridge is unavailable.");
        return;
    }

    if (state.pending_request.valid()
        && state.pending_request.wait_for(std::chrono::milliseconds(0)) != std::future_status::ready)
    {
        set_status(state, "A request is already in progress.");
        return;
    }

    wxTextCtrl* search = state.search.get();
    if (!search)
        return;

    const wxScopedCharBuffer utf8 = search->GetValue().ToUTF8();
    const std::string query = utf8.data() ? utf8.data() : "";

    update_context(state);
    const std::string params =
        "{\"query\":" + quote_json(query) + ",\"limit\":50,\"offset\":0}";

    state.pending_kind = PendingKind::search;
    state.pending_request = g_bridge->RequestAsync("catalog.search", params, state.context);
    state.poll_timer.Start(kPollIntervalMs);
    set_status(state, "Searching registered Blocks libraries…");
}

// The selected catalog identity is logical metadata; refresh the editor context first.
void begin_details(EditorPanelState& state, std::size_t index)
{
    if (!g_bridge || index >= state.catalog_items.size())
        return;

    if (state.pending_request.valid()
        && state.pending_request.wait_for(std::chrono::milliseconds(0)) != std::future_status::ready)
    {
        set_status(state, "A request is already in progress.");
        return;
    }

    update_context(state);
    const auto& item = state.catalog_items[index];
    const std::string params =
        "{\"block_id\":" + quote_json(item.block_id)
        + ",\"library_id\":" + quote_json(item.library_id) + "}";

    state.pending_kind = PendingKind::details;
    state.pending_request = g_bridge->RequestAsync("catalog.get", params, state.context);
    state.poll_timer.Start(kPollIntervalMs);
    set_status(state, "Loading block details…");
}

void show_catalog_results(
    EditorPanelState& state,
    const kicad_blocks::BridgeResponse& response)
{
    if (!response.ok)
    {
        clear_results(state);
        set_status(state, wxString("Search failed: ") + wxString::FromUTF8(response.error_message.c_str()));
        return;
    }

    std::vector<kicad_blocks::BridgeCatalogItem> items;
    if (!kicad_blocks::ParseCatalogSearchItems(response.result_json, items))
    {
        clear_results(state);
        set_status(state, "The Blocks service returned an invalid catalog response.");
        return;
    }

    state.catalog_items = std::move(items);
    wxListCtrl* results = state.results.get();
    if (!results)
        return;

    results->DeleteAllItems();
    for (std::size_t index = 0; index < state.catalog_items.size(); ++index)
    {
        const auto& item = state.catalog_items[index];
        const long row = results->InsertItem(
            static_cast<long>(index), wxString::FromUTF8(item.name.c_str()));
        results->SetItem(row, 1, wxString::FromUTF8(item.description.c_str()));
        results->SetItemData(row, static_cast<long>(index));
    }

    set_status(state, wxString::FromUTF8((std::to_string(state.catalog_items.size()) + " block(s) found.").c_str()));
    if (state.catalog_items.empty())
    {
        if (wxTextCtrl* details = state.details.get())
            details->SetValue("No matching functional blocks were found.");
    }
    else if (results->GetItemCount() > 0)
    {
        results->SetItemState(0, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        begin_details(state, 0);
    }
}

void poll_request(EditorPanelState& state)
{
    if (!state.pending_request.valid())
    {
        state.poll_timer.Stop();
        state.pending_kind = PendingKind::none;
        return;
    }

    if (state.pending_request.wait_for(std::chrono::milliseconds(0)) != std::future_status::ready)
        return;

    kicad_blocks::BridgeResponse response;
    try
    {
        response = state.pending_request.get();
    }
    catch (const std::exception& error)
    {
        state.pending_kind = PendingKind::none;
        state.poll_timer.Stop();
        set_status(state, wxString("Bridge request failed: ") + wxString::FromUTF8(error.what()));
        return;
    }

    const PendingKind completed_kind = state.pending_kind;
    state.pending_kind = PendingKind::none;
    state.poll_timer.Stop();

    if (completed_kind == PendingKind::search)
    {
        show_catalog_results(state, response);
    }
    else if (completed_kind == PendingKind::details)
    {
        if (wxTextCtrl* details = state.details.get())
        {
            if (response.ok)
                details->SetValue(wxString::FromUTF8(response.result_json.c_str()));
            else
                details->SetValue(wxString("Could not load block: ") + wxString::FromUTF8(response.error_message.c_str()));
        }
        set_status(state, response.ok ? "Block details loaded." : "Could not load block details.");
    }
}

void on_search(wxCommandEvent& event, EditorPanelState* state)
{
    if (state)
        begin_search(*state);
    event.Skip(false);
}

void on_enter_search(wxCommandEvent& event, EditorPanelState* state)
{
    if (state)
        begin_search(*state);
    event.Skip(false);
}

void on_select_result(wxListEvent& event, EditorPanelState* state)
{
    if (state)
        begin_details(*state, static_cast<std::size_t>(event.GetIndex()));
    event.Skip(false);
}

void on_poll_timer(wxTimerEvent& event, EditorPanelState* state)
{
    if (state)
        poll_request(*state);
    event.Skip(false);
}

void on_show_browser(void* user_data)
{
    auto* state = static_cast<EditorPanelState*>(user_data);
    if (!state || !g_host || !g_host->docking)
        return;

    (void) g_host->docking->ui_aui_pane_show(state->manager, state->panel_handle, 1);
    (void) g_host->docking->ui_aui_update(state->manager);
}

bool add_native_menu(EditorPanelState& state)
{
    if (!g_host || !g_host->menus)
        return false;

    const auto* menus = g_host->menus;
    if (!menus->ui_menu_bar_get || !menus->ui_menu_create || !menus->ui_menu_append
        || !menus->ui_menu_bar_append || !menus->ui_menu_bind)
        return false;

    const uint64_t menu_bar = menus->ui_menu_bar_get(state.editor_window);
    if (!menu_bar)
        return false;

    state.menu = menus->ui_menu_create(state.editor_window);
    if (!state.menu)
        return false;

    const std::string label = "Open Functional Block Library";
    if (menus->ui_menu_append(
            state.menu, state.menu_command_id, label.c_str(),
            "Show the native KiCad Blocks library browser", KUA_UI_MENU_NORMAL) != 1)
        return false;

    if (menus->ui_menu_bar_append(menu_bar, state.menu, "KiCad Blocks") != 1)
        return false;

    state.menu_binding = menus->ui_menu_bind(
        state.editor_window, state.menu_command_id, &on_show_browser, &state);
    return state.menu_binding != 0;
}

bool create_native_panel(const KUA_EditorContext* context)
{
    if (!g_host || !context || !context->editor_window || !g_host->windows || !g_host->docking)
        return false;

    auto native_parent = kua::borrowed_wx_window(g_host, context->editor_window);
    wxWindow* parent = native_parent.get();
    if (!parent)
        return false;

    auto state = std::make_unique<EditorPanelState>();
    state->editor_window = context->editor_window;
    const auto sequence = ++g_editor_sequence;
    state->context.editor_id = "editor-" + std::to_string(sequence);
    state->context.editor_kind = "schematic";
    update_context(*state);

    auto* panel = new wxPanel(parent, wxID_ANY);
    panel->SetMinSize(wxSize(280, 240));
    state->panel = panel;

    auto* root = new wxBoxSizer(wxVERTICAL);
    auto* search_row = new wxBoxSizer(wxHORIZONTAL);
    auto* search = new wxTextCtrl(panel, wxID_ANY, wxEmptyString, wxDefaultPosition,
                                  wxDefaultSize, wxTE_PROCESS_ENTER);
    auto* search_button = new wxButton(panel, wxID_ANY, "Search");
    search_row->Add(search, 1, wxEXPAND | wxRIGHT, 6);
    search_row->Add(search_button, 0, wxEXPAND);
    root->Add(search_row, 0, wxEXPAND | wxALL, 8);

    auto* results = new wxListCtrl(panel, wxID_ANY, wxDefaultPosition, wxDefaultSize,
                                   wxLC_REPORT | wxLC_SINGLE_SEL | wxLC_HRULES | wxLC_VRULES);
    results->AppendColumn("Functional block", wxLIST_FORMAT_LEFT, 170);
    results->AppendColumn("Description", wxLIST_FORMAT_LEFT, 260);
    root->Add(results, 1, wxEXPAND | wxLEFT | wxRIGHT, 8);

    auto* details_label = new wxStaticText(panel, wxID_ANY, "Selected block");
    root->Add(details_label, 0, wxLEFT | wxRIGHT | wxTOP, 8);
    auto* details = new wxTextCtrl(panel, wxID_ANY, wxEmptyString, wxDefaultPosition,
                                   wxSize(-1, 150), wxTE_MULTILINE | wxTE_READONLY | wxTE_DONTWRAP);
    root->Add(details, 0, wxEXPAND | wxALL, 8);
    auto* status = new wxStaticText(panel, wxID_ANY, "Connects to the Blocks Python service.");
    root->Add(status, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, 8);

    panel->SetSizer(root);
    state->search = search;
    state->search_button = search_button;
    state->results = results;
    state->details = details;
    state->status = status;

    const auto* windows = g_host->windows;
    const auto* docking = g_host->docking;
    if (!windows->ui_window_get_handle || !docking->ui_aui_get_manager
        || !docking->ui_aui_add_pane || !docking->ui_aui_update
        || !docking->ui_aui_pane_show)
    {
        panel->Destroy();
        return false;
    }

    state->panel_handle = windows->ui_window_get_handle(panel);
    state->manager = docking->ui_aui_get_manager(state->editor_window);
    if (!state->panel_handle || !state->manager)
    {
        panel->Destroy();
        return false;
    }

    KUA_AuiPaneOptions pane{};
    pane.name = "kicad-blocks-functional-library";
    pane.caption = "Functional Block Library";
    pane.direction = KUA_AUI_LEFT;
    pane.layer = 0;
    pane.row = 0;
    pane.position = 0;
    pane.best_width = 420;
    pane.best_height = 600;
    pane.min_width = 280;
    pane.min_height = 240;
    pane.flags = KUA_AUI_CAPTION_VISIBLE | KUA_AUI_CLOSE_BUTTON
               | KUA_AUI_MOVABLE | KUA_AUI_RESIZABLE
               | KUA_AUI_FLOATABLE | KUA_AUI_DOCKABLE;

    if (docking->ui_aui_add_pane(state->manager, state->panel_handle, &pane) != 1
        || docking->ui_aui_update(state->manager) != 1)
    {
        panel->Destroy();
        return false;
    }

    const uint64_t command = static_cast<uint64_t>(sequence);
    state->menu_command_id = kSearchCommandIdBase + static_cast<int>(command % 10000);
    (void) add_native_menu(*state);

    EditorPanelState* raw_state = state.get();
    search_button->Bind(wxEVT_BUTTON, [raw_state](wxCommandEvent& event) {
        on_search(event, raw_state);
    });
    search->Bind(wxEVT_TEXT_ENTER, [raw_state](wxCommandEvent& event) {
        on_enter_search(event, raw_state);
    });
    results->Bind(wxEVT_LIST_ITEM_SELECTED, [raw_state](wxListEvent& event) {
        on_select_result(event, raw_state);
    });
    state->poll_timer.SetOwner(panel);
    panel->Bind(wxEVT_TIMER, [raw_state](wxTimerEvent& event) {
        on_poll_timer(event, raw_state);
    }, state->poll_timer.GetId());
    panel->Bind(wxEVT_DESTROY, [raw_state](wxWindowDestroyEvent& event) {
        raw_state->poll_timer.Stop();
        event.Skip();
    });

    g_editor_states.push_back(std::move(state));
    set_status(*raw_state, g_bridge && g_bridge->IsConnected()
        ? "Connected. Search registered Blocks libraries."
        : "Waiting for the Blocks service. Search will reconnect automatically.");
    return true;
}

int32_t initialize(const KUA_HostApi* host)
{
    if (!host || host->abi_version != KUA_EXTENSION_ABI_V1
        || !host->windows || !host->docking || !host->menus || !host->editor)
        return 0;

    g_host = host;
    try
    {
        g_bridge = std::make_unique<kicad_blocks::BridgeClient>(
            kicad_blocks::BridgeClientOptions{},
            [](const kicad_blocks::BridgeEvent&) {
                // Future service notifications are delivered on the worker;
                // native UI updates will be posted through KUA's GUI queue.
            });
        if (!g_bridge->Start())
        {
            g_bridge.reset();
            g_host = nullptr;
            return 0;
        }
    }
    catch (...)
    {
        g_bridge.reset();
        g_host = nullptr;
        return 0;
    }

    return 1;
}

void on_editor_window_created(const KUA_EditorContext* context)
{
    if (!context || context->editor_kind != KUA_EDITOR_SCHEMATIC)
        return;

    if (!create_native_panel(context))
        log_message(2, "Could not create the native KiCad Blocks browser panel.");
}

void on_editor_reset(uint32_t editor_kind)
{
    if (editor_kind != KUA_EDITOR_SCHEMATIC)
        return;

    for (const auto& state : g_editor_states)
    {
        if (state->context.editor_kind == "schematic")
        {
            update_context(*state);
            clear_results(*state);
            set_status(*state, "Schematic changed. Search again to refresh the library.");
        }
    }
}

void shutdown_extension()
{
    if (g_bridge)
    {
        g_bridge->Stop();
        g_bridge.reset();
    }

    for (const auto& state : g_editor_states)
    {
        state->poll_timer.Stop();
        if (wxPanel* panel = state->panel.get())
        {
            panel->Unbind(wxEVT_TIMER);
            panel->Unbind(wxEVT_DESTROY);
        }
        if (wxButton* button = state->search_button.get())
            button->Unbind(wxEVT_BUTTON);
        if (wxTextCtrl* search = state->search.get())
            search->Unbind(wxEVT_TEXT_ENTER);
        if (wxListCtrl* results = state->results.get())
            results->Unbind(wxEVT_LIST_ITEM_SELECTED);
    }

    g_editor_states.clear();
    g_host = nullptr;
}

} // namespace

KUA_DEFINE_PLUGIN_WITH_INIT(initialize, on_editor_window_created, on_editor_reset, shutdown_extension);
