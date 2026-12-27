// Exercise the packaged extension through KUA's production loader. Only the
// editor frame and the empty selection come from this standalone wx app.
// This host maps KUA's AUI calls to a frame sizer; live KiCad owns the real manager.
#include "python_bridge.hpp"
#include <wx/wx.h>
#include <wx/panel.h>
#include <wx/sizer.h>
#include <wx/srchctrl.h>
#include <algorithm>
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
wxPanel* browser_panel;
int pane_add_count;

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

uint64_t aui_manager_for(uint64_t window)
{
    return window == kEditorHandle ? kManagerHandle : 0;
}

int32_t aui_add_pane(uint64_t manager, uint64_t window, const KUA_AuiPaneOptions* options)
{
    if (manager != kManagerHandle || window != kPanelHandle || !browser_panel || !options ||
        !options->name || std::string(options->name) != "kicad_blocks.functional_block_library" ||
        options->direction != KUA_AUI_LEFT || (options->flags & KUA_AUI_DOCKABLE) == 0)
        return -1;
    if (pane_add_count != 0)
        return -1;
    frame->GetSizer()->Add(browser_panel, 1, wxEXPAND);
    ++pane_add_count;
    return 1;
}

int32_t aui_detach_pane(uint64_t manager, uint64_t window)
{
    if (manager != kManagerHandle || window != kPanelHandle || !browser_panel)
        return -1;
    if (!frame->GetSizer()->Detach(browser_panel))
        return 0;
    --pane_add_count;
    return 1;
}

int32_t aui_show_pane(uint64_t manager, uint64_t window, int32_t shown)
{
    if (manager != kManagerHandle || window != kPanelHandle || !browser_panel)
        return -1;
    browser_panel->Show(shown != 0);
    return 1;
}

int32_t aui_update(uint64_t manager)
{
    if (manager != kManagerHandle)
        return -1;
    frame->Layout();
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
    KUA_HostApi host{};
    host.abi_version = KUA_EXTENSION_ABI_V1;
    host.core = &core;
    host.windows = &windows;
    host.editor = &editor;
    host.docking = &docking;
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
    auto* menu = bar->GetMenu(0);
    int id = menu->FindItem("Browse and place blocks");
    check(id != wxNOT_FOUND, "Missing browser action");
    wxCommandEvent click(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(click);
    wxYield();
    auto* panel = wxWindow::FindWindowByName("kicad.blocks.library", frame);
    check(panel && panel == browser_panel && panel->IsShown(), "Missing dockable browser panel");
    check(frame->GetSizer()->GetItem(panel) != nullptr, "Browser panel was not attached to the editor layout");
    check(pane_add_count == 1, "Browser pane was not added exactly once");

    check(aui_show_pane(kManagerHandle, kPanelHandle, 0) == 1 && !panel->IsShown(),
          "Browser pane did not hide");
    wxCommandEvent restoreClick(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(restoreClick);
    wxYield();
    check(browser_panel == panel && panel->IsShown(), "Blocks menu did not restore the same hidden browser pane");
    check(pane_add_count == 1, "Restoring the browser created a duplicate AUI pane");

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
    check(bar->GetMenuCount() == 0, "Menu survived reset");
    check(frame->GetSizer()->GetItem(panel) == nullptr, "Browser pane remained attached after reset");
    check(wxWindow::FindWindowByName("kicad.blocks.library", frame) == nullptr,
          "Browser panel survived reset");

    plugin.editor(plugin.instance, &context);
    check(bar->GetMenuCount() == 1, "Reopen failed");
    plugin.shutdown(plugin.instance);
    check(bar->GetMenuCount() == 0, "Menu survived shutdown");
    wxYield();
}

} // namespace

int main(int argc, char** argv)
{
    check(argc == 2 && wxEntryStart(argc, argv) && wxTheApp->CallOnInit(), "Cannot start wxWidgets");
    wxInitAllImageHandlers();
    frame = new wxFrame(nullptr, wxID_ANY, "Test editor");
    pane_add_count = 0;
    frame->SetMenuBar(new wxMenuBar);
    frame->SetSizer(new wxBoxSizer(wxVERTICAL));
    frame->Show();
    probe(argv[1]);
    frame->Destroy();
    wxTheApp->OnExit();
    wxEntryCleanup();
}
