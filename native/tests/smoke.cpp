// Exercise the packaged extension through KUA's production loader. Only the
// editor frame and empty selection are supplied by this standalone wx app.
// The smoke host uses a real wxAuiManager and wxPopupMenu for native UI behavior.
#include "python_bridge.hpp"
#include <wx/wx.h>
#include <wx/aui/aui.h>
#include <wx/panel.h>
#include <wx/srchctrl.h>
#include <wx/timer.h>
#include <wx/uiaction.h>
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <string>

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

wxFrame* frame;
wxAuiManager* dock_manager;
wxPanel* browser_panel;
wxPanel* canvas_panel;
KUA_UiCanvasInputCallback canvas_input_callback{};
std::int32_t canvas_event_callback_result{-2};
void* canvas_input_user_data{};
std::uint64_t canvas_subscription_count{};
std::uint64_t canvas_unsubscription_count{};
constexpr std::uint64_t kCanvasSubscription = 404;

void check(bool ok, const char* message)
{
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

class PopupDismissTimer final : public wxTimer
{
  public:
    bool start() { return StartOnce(150); }
    bool fired() const { return m_fired; }
    void stop() { Stop(); }

    void Notify() override
    {
        ++m_attempts;
        if (m_simulator.Char(WXK_ESCAPE))
            m_fired = true;
        if (m_attempts < 8)
            StartOnce(100);
    }

  private:
    wxUIActionSimulator m_simulator;
    int m_attempts{};
    bool m_fired{};
};

void on_canvas_right_up(wxMouseEvent& event)
{
    if (!canvas_panel || !canvas_input_callback) {
        event.Skip();
        return;
    }

    const wxPoint canvas_position = event.GetPosition();
    const wxPoint screen_position = canvas_panel->ClientToScreen(canvas_position);
    KUA_UiCanvasInputEvent snapshot{};
    snapshot.event_kind = KUA_UI_CANVAS_RIGHT_UP;
    snapshot.screen_x = screen_position.x;
    snapshot.screen_y = screen_position.y;
    snapshot.canvas_x = canvas_position.x;
    snapshot.canvas_y = canvas_position.y;
    canvas_event_callback_result = canvas_input_callback(kEditorHandle, &snapshot, canvas_input_user_data);
    if (canvas_event_callback_result != 1)
        event.Skip();
}

std::uint64_t subscribe_canvas_input(std::uint64_t editor_frame, KUA_UiCanvasInputCallback callback, void* user_data)
{
    if (editor_frame != kEditorHandle || !callback || !user_data || canvas_input_callback)
        return 0;
    canvas_input_callback = callback;
    canvas_input_user_data = user_data;
    ++canvas_subscription_count;
    return kCanvasSubscription;
}

std::int32_t unsubscribe_canvas_input(std::uint64_t token)
{
    if (token != kCanvasSubscription || !canvas_input_callback)
        return -1;
    canvas_input_callback = nullptr;
    canvas_input_user_data = nullptr;
    ++canvas_unsubscription_count;
    return 1;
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
    editor.ui_selection_get_count = [](uint64_t) { return 0; };
    editor.ui_selection_observe = [](uint64_t, KUA_UiSelectionEventCallback, void*) { return uint64_t{1}; };
    editor.ui_selection_unobserve = [](uint64_t) { return 1; };
    KUA_DockingApi docking{};
    docking.ui_aui_get_manager = aui_manager_for;
    docking.ui_aui_add_pane = aui_add_pane;
    docking.ui_aui_detach_pane = aui_detach_pane;
    docking.ui_aui_pane_show = aui_show_pane;
    docking.ui_aui_update = aui_update;
    KUA_GraphicsApi graphics{};
    graphics.ui_canvas_input_subscribe = subscribe_canvas_input;
    graphics.ui_canvas_input_unsubscribe = unsubscribe_canvas_input;
    KUA_HostApi host{};
    host.abi_version = KUA_EXTENSION_ABI_V1;
    host.core = &core;
    host.windows = &windows;
    host.editor = &editor;
    host.docking = &docking;
    host.graphics = &graphics;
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
    check(canvas_subscription_count == 1 && canvas_input_callback,
          "Blocks did not subscribe to native canvas input");
    KUA_UiCanvasInputEvent unhandled_event{};
    unhandled_event.event_kind = KUA_UI_CANVAS_RIGHT_DOWN;
    check(canvas_input_callback(kEditorHandle, &unhandled_event, canvas_input_user_data) == 0,
          "Blocks consumed a canvas event that should pass through");

    // Exercise the real wxPopupMenu nested event loop through the KUA callback,
    // embedded Python hook and pybind11 Editor binding. Escape dismisses the
    // popup without dispatching a document-changing command.
    // Route a real wx mouse event through the child window's event table. The
    // test event handler creates the same short-lived KUA input snapshot that
    // the native canvas host supplies, then calls the packaged Python hook.
    canvas_event_callback_result = -2;
    PopupDismissTimer popup_dismissal;
    check(popup_dismissal.start(), "Could not schedule native popup dismissal");
    wxMouseEvent popup_event(wxEVT_RIGHT_UP);
    popup_event.SetEventObject(canvas_panel);
    popup_event.SetPosition(wxPoint(160, 120));
    canvas_panel->ProcessWindowEvent(popup_event);
    popup_dismissal.stop();
    check(canvas_event_callback_result == 1,
          "Blocks did not consume the wx right-up event after opening its popup");
    check(popup_dismissal.fired(), "The native Blocks wxPopupMenu was not opened and dismissed");

    check(bar->GetMenuCount() == 1, "Missing menu");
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
    check(canvas_unsubscription_count == 1 && !canvas_input_callback,
          "Canvas input subscription survived editor reset");
    check(bar->GetMenuCount() == 0, "Menu survived reset");
    check(dock_manager->GetAllPanes().GetCount() == 0, "AUI pane remained attached after editor reset");
    check(wxWindow::FindWindowByName("kicad.blocks.library", frame) == nullptr,
          "Browser panel survived reset");

    plugin.editor(plugin.instance, &context);
    wxYield();
    check(canvas_subscription_count == 2 && canvas_input_callback,
          "Canvas input subscription was not recreated after editor reset");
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
    check(canvas_unsubscription_count == 2 && !canvas_input_callback,
          "Canvas input subscription survived extension shutdown");
    check(bar->GetMenuCount() == 0, "Menu survived shutdown");
    check(dock_manager->GetAllPanes().GetCount() == 0, "AUI pane survived extension shutdown");
}

} // namespace

int main(int argc, char** argv)
{
    check(argc == 2 && wxEntryStart(argc, argv) && wxTheApp->CallOnInit(), "Cannot start wxWidgets");
    wxInitAllImageHandlers();
    frame = new wxFrame(nullptr, wxID_ANY, "Test editor");
    frame->SetSize(wxSize(900, 600));
    frame->SetMenuBar(new wxMenuBar);
    canvas_panel = new wxPanel(frame, wxID_ANY);
    canvas_panel->SetSize(frame->GetClientSize());
    canvas_panel->Bind(wxEVT_RIGHT_UP, on_canvas_right_up);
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
