// Exercise the packaged extension through KUA's production loader. Only the
// editor frame and the empty selection come from this standalone wx app.
#include "python_bridge.hpp"
#include <wx/wx.h>
#include <wx/srchctrl.h>
#include <iostream>

class TestApp : public wxApp
{
  public:
    bool OnInit() override { return true; }
};

wxIMPLEMENT_APP_NO_MAIN(TestApp);

namespace
{
wxFrame* frame;

void check(bool ok, const char* message)
{
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

void probe(const char* path)
{
    using namespace kua::proxy_internal;
    KUA_CoreApi core{};
    core.log = [](int level, const char* text) { check(level < 3, text); };
    KUA_WindowsApi windows{};
    windows.ui_window_get_native_window = [](uint64_t) -> void* { return frame; };
    KUA_EditorApi editor{};
    editor.ui_selection_get_count = [](uint64_t) { return 0; };
    editor.ui_selection_observe = [](uint64_t, KUA_UiSelectionEventCallback, void*) { return uint64_t{1}; };
    editor.ui_selection_unobserve = [](uint64_t) { return 1; };
    KUA_HostApi host{};
    host.abi_version = KUA_EXTENSION_ABI_V1;
    host.core = &core;
    host.windows = &windows;
    host.editor = &editor;
    host.editor_kind = KUA_EDITOR_SCHEMATIC;
    NativeModule module(path);
    auto getter = reinterpret_cast<KUA_GetExtensionApi>(module.symbol("KUA_GetExtension"));
    check(getter != nullptr, "Cannot load Blocks");
    auto* api = getter(KUA_EXTENSION_ABI_V1);
    check(api && api->initialize(&host), "Cannot initialize Blocks");
    PythonExtension plugin;
    check(plugin.attach(module, path, &host, api->extension_id) && plugin.instance, "Cannot attach Python");
    const KUA_EditorContext context{KUA_EDITOR_SCHEMATIC, 101};
    auto* bar = frame->GetMenuBar();
    plugin.editor(plugin.instance, &context);
    check(bar->GetMenuCount() == 1, "Missing menu");
    auto* menu = bar->GetMenu(0);
    int id = menu->FindItem("Browse and place blocks");
    check(id != wxNOT_FOUND, "Missing browser action");
    wxCommandEvent click(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(click);
    wxYield();
    auto* dialog = wxWindow::FindWindowByLabel("Functional Block Library");
    check(dialog && dialog->IsShown(), "Missing browser");
    wxListBox* records{};
    wxSearchCtrl* search{};
    for (auto* child : dialog->GetChildren()) {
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
    check(records->IsEmpty() && !dialog->FindWindowByLabel("Place block", dialog)->IsEnabled(), "Stale selection");
    search->Clear();
    wxYield();
    dialog->Update();
    if (const char* output = std::getenv("BLOCKS_SCREENSHOT")) {
        wxClientDC dc(dialog);
        wxBitmap image(dc.GetSize());
        wxMemoryDC memory(image);
        memory.Blit({}, dc.GetSize(), &dc, {});
        memory.SelectObject(wxNullBitmap);
        check(image.SaveFile(output, wxBITMAP_TYPE_PNG), "Screenshot failed");
    }
    plugin.editor(plugin.instance, nullptr);
    wxYield();
    check(bar->GetMenuCount() == 0, "Menu survived reset");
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
    frame->SetMenuBar(new wxMenuBar);
    frame->Show();
    probe(argv[1]);
    frame->Destroy();
    wxTheApp->OnExit();
    wxEntryCleanup();
}
