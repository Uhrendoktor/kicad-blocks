// Test-only KUA extension for a disposable editor running in a private Xvfb.
// Exercise the same menu, dock and choice handlers a person uses. No test
// renderer, UI automation framework or synthetic OS input is involved.
#include <kicad_unstable_api/kua.hpp>
#include <kicad_unstable_api/editor_client.hpp>
#include <kicad_unstable_api/properties_client.hpp>

#include <wx/wx.h>
#include <wx/filename.h>
#include <wx/file.h>
#include <wx/weakref.h>
#include <wx/wizard.h>

#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <memory>

namespace
{
const KUA_HostApi* host{};
const char* output{};
constexpr std::array<const char*, 3> names{"facade", "schematic", "pcb"};

void log(const char* message)
{
    std::fprintf(stderr, "[blocks-live] %s\n", message);
    std::fflush(stderr);
}

// The parent test process reads the actual Xvfb screen independently.
// wxScreenDC can reuse the first Cairo image across page transitions on GTK.
bool bounds(wxFile& request, wxWindow* window, const char* area)
{
    if (!window || !window->IsShownOnScreen())
        return false;
    const auto rect = window->GetScreenRect();
    if (rect.width < 80 || rect.height < 60)
        return false;
    return request.Write(wxString::Format("%s %d %d %d %d\n", wxString::FromUTF8(area),
                                         rect.x, rect.y, rect.width, rect.height));
}

class Driver final : public wxTimer
{
    wxWeakRef<wxFrame> frame;
    kua::editor_client editor;
    int view = -1;
    int attempts = 0;
    bool ok = true;
    bool waiting = false;

    bool select(wxWindow* panel, const char* name, int index)
    {
        auto* choice = wxDynamicCast(wxWindow::FindWindowByName(name, panel), wxChoice);
        if (!choice || choice->GetCount() <= static_cast<unsigned>(index) || !choice->IsEnabled())
            return false;
        choice->SetSelection(index);
        wxCommandEvent changed(wxEVT_CHOICE, choice->GetId());
        changed.SetEventObject(choice);
        changed.SetInt(index);
        return choice->ProcessWindowEvent(changed);
    }

  public:
    Driver(wxFrame* owner, uint64_t token) : frame(owner), editor(host, kua::editor_frame_handle(token))
    {
        StartOnce(200);
    }

    void Notify() override
    {
        if (!frame || frame->IsBeingDeleted())
            return;
        // The first-run wizard can run a nested event loop on new CI profiles.
        for (auto* window : wxTopLevelWindows) {
            auto* wizard = wxDynamicCast(window, wxWizard);
            if (wizard && wizard->IsModal()) {
                wizard->EndModal(wxID_CANCEL);
                StartOnce(300);
                return;
            }
        }
        const auto dir = wxString::FromUTF8(output) + "/";
        if (view < 0) {
            wxMenuBar* bar = frame->GetMenuBar();
            const int index = bar ? bar->FindMenu("Blocks") : wxNOT_FOUND;
            wxMenu* menu = index != wxNOT_FOUND ? bar->GetMenu(index) : nullptr;
            const int id = menu ? menu->FindItem("Browse and place blocks") : wxNOT_FOUND;
            if (!frame->IsShownOnScreen() || !frame->IsEnabled() || id == wxNOT_FOUND) {
                if (++attempts < 180) {
                    StartOnce(250);
                    return;
                }
                log("No enabled Eeschema frame with the Blocks menu");
                wxFile request(dir + "startup-failed.txt", wxFile::write);
                bounds(request, frame.get(), "editor");
                request.Close();
                wxMilliSleep(300);
                frame->Close();
                return;
            }
            if (!attempts++) {
                StartOnce(1200);
                return;
            }
            frame->SetSize(20, 20, 1540, 960);
            frame->Raise();
            log("Opening the production library browser");
            wxCommandEvent open(wxEVT_MENU, id);
            menu->GetEventHandler()->ProcessEvent(open);
            const char* uuid = std::getenv("BLOCKS_LIVE_ITEM");
            const auto scope = editor.active_scope();
            if (uuid && scope) {
                const kua::item_ref item{*scope, uuid};
                if (editor.set_selected(item, true) != kua::editor_result::applied ||
                    editor.focus(item, 0.22) != kua::editor_result::applied) {
                    log("Could not select or focus the generated placement");
                    ok = false;
                }
            } else {
                log("No active schematic identity");
                ok = false;
            }
            view = 0;
            StartOnce(1600);
            return;
        }

        auto* panel = wxWindow::FindWindowByName("kicad.blocks.library", frame.get());
        wxWindow* canvas = nullptr;
        if (panel) {
            for (auto* child : panel->GetChildren()) {
                if (child->GetName() == "kicad.blocks.preview.canvas" && child->IsShownOnScreen())
                    canvas = child;
            }
        }
        const auto prefix = dir + wxString::FromUTF8(names.at(view));
        if (!waiting) {
            auto* choice = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.preview", panel), wxChoice);
            wxFile request(prefix + ".tmp", wxFile::write);
            const bool editorCaptured = bounds(request, frame.get(), "editor");
            const bool dock = bounds(request, panel, "dock");
            const bool drawing = bounds(request, canvas, "canvas");
            auto* form = wxWindow::FindWindowByName("kicad.blocks.instance", frame.get());
            const kua::properties_client properties(host);
            const auto nativePanel = properties.panel_for(editor.frame());
            const auto grid = nativePanel ? properties.grid_for(*nativePanel) : std::nullopt;
            // The Blocks category must follow KiCad's built-in fields. A
            // category at index 0 would pass even with "No objects selected".
            if (!grid || properties.property_index(*grid, "kicad_blocks_selection").value_or(0) == 0) {
                log("Native selection fields did not precede the Blocks category");
                ok = false;
            }
            if (!bounds(request, form, "properties")) {
                log("The selected block is missing from native Properties");
                ok = false;
            }
            if (!editorCaptured || !dock || !drawing || !choice || choice->GetSelection() != view) {
                log("Missing preview or incorrect active page");
                ok = false;
            }
            request.Close();
            if (!wxRenameFile(prefix + ".tmp", prefix + ".txt")) {
                log("Could not request live capture");
                frame->Close();
                return;
            }
            log(names.at(view));
            attempts = 0;
            waiting = true;
            StartOnce(100);
            return;
        }
        if (!wxFileExists(prefix + ".done")) {
            if (++attempts < 120) {
                StartOnce(100);
                return;
            }
            log("Screen capture timed out");
            frame->Close();
            return;
        }
        waiting = false;
        // Edit the actual selected occurrence. Revert rebuilds the form,
        // so resolve the field again on the next timer turn.
        auto* bias = wxDynamicCast(wxWindow::FindWindowByName("KB_PARAM_BIAS", frame.get()), wxTextCtrl);
        auto* apply = wxWindow::FindWindowByName("kicad.blocks.apply", frame.get());
        auto* revert = wxWindow::FindWindowByName("kicad.blocks.revert", frame.get());
        if (!bias || !apply || !revert || !bias->IsEnabled()) {
            log("No editable bias in Properties");
            ok = false;
        } else if (view == 0) {
            if (bias->GetValue() != "2.5" || apply->IsEnabled())
                ok = false;
            bias->SetValue("1.8");
        } else if (view == 1) {
            if (bias->GetValue() != "1.8" || !apply->IsEnabled() || !revert->IsEnabled())
                ok = false;
            wxCommandEvent click(wxEVT_BUTTON, revert->GetId());
            click.SetEventObject(revert);
            revert->ProcessWindowEvent(click);
        } else if (bias->GetValue() != "2.5" || apply->IsEnabled() || editor.modified().value_or(true)) {
            log("Revert did not restore the clean instance");
            ok = false;
        } else {
            log("Properties draft reverted on the selected facade");
        }
        ++view;
        if (!panel || view == static_cast<int>(names.size())) {
            log(ok && panel ? "PASS" : "FAIL");
            frame->Close();
            return;
        }
        if (!select(panel, "kicad.blocks.preview", view))
            ok = false;
        // The first named implementation contains KiCad's ECC83 circuit.
        if (view == 1 && !select(panel, "kicad.blocks.variant", 1))
            ok = false;
        panel->Layout();
        panel->Refresh();
        panel->Update();
        StartOnce(1600);
    }
};

std::unique_ptr<Driver> driver;

int32_t initialize(const KUA_HostApi* api)
{
    host = api;
    output = std::getenv("BLOCKS_LIVE_CAPTURE_DIR");
    return host && output && *output ? 1 : 0;
}

void created(const KUA_EditorContext* context)
{
    if (context && context->editor_kind == KUA_EDITOR_SCHEMATIC && !driver) {
        auto* window = kua::editor_window(host, context).get();
        if (auto* frame = wxDynamicCast(window, wxFrame))
            driver = std::make_unique<Driver>(frame, context->editor_window);
    }
}

void reset(uint32_t editor)
{
    if (editor == KUA_EDITOR_SCHEMATIC && driver)
        driver->Stop();
}

void shutdown_driver() { driver.reset(); }

const KUA_ExtensionApi api{KUA_EXTENSION_ABI_V1, "org.uhrendoktor.blocks.live-test", &initialize, &created,
                           &reset, &shutdown_driver};
} // namespace

extern "C" KUA_EXTENSION_EXPORT const KUA_ExtensionApi* KUA_GetExtension(uint32_t abi)
{
    return abi == KUA_EXTENSION_ABI_V1 ? &api : nullptr;
}
