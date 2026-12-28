// Test-only KUA extension for a disposable editor running in a private Xvfb.
// Exercise the same menu, dock and choice handlers a person uses. No test
// renderer, UI automation framework or synthetic OS input is involved.
#include <kicad_unstable_api/kua.hpp>

#include <wx/wx.h>
#include <wx/dcscreen.h>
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

bool capture(wxWindow* window, const wxString& file, bool checkDrawing = false)
{
    if (!window || !window->IsShownOnScreen())
        return false;
    const auto rect = window->GetScreenRect();
    if (rect.width < 80 || rect.height < 60)
        return false;
    wxScreenDC screen;
    wxBitmap image(rect.GetSize());
    wxMemoryDC memory(image);
    const bool copied = memory.Blit({}, rect.GetSize(), &screen, rect.GetPosition());
    memory.SelectObject(wxNullBitmap);
    if (!copied || !image.SaveFile(file, wxBITMAP_TYPE_PNG))
        return false;
    if (!checkDrawing)
        return true;

    // Reject a flat center even if the sheet picker or window chrome painted.
    // The exported crops still need inspection for the actual model contents.
    const auto pixels = image.ConvertToImage();
    if (!pixels.IsOk())
        return false;
    int light = 0, dark = 765;
    for (int y = pixels.GetHeight() / 4; y < 3 * pixels.GetHeight() / 4; ++y) {
        for (int x = pixels.GetWidth() / 6; x < 5 * pixels.GetWidth() / 6; ++x) {
            const int sample = pixels.GetRed(x, y) + pixels.GetGreen(x, y) + pixels.GetBlue(x, y);
            light = std::max(light, sample);
            dark = std::min(dark, sample);
        }
    }
    return light - dark > 45;
}

class Driver final : public wxTimer
{
    wxWeakRef<wxFrame> frame;
    int view = -1;
    int attempts = 0;
    bool ok = true;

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
    explicit Driver(wxFrame* editor) : frame(editor) { StartOnce(200); }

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
                capture(frame.get(), dir + "startup-failed.png");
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
        const bool dock = capture(panel, prefix + "-dock.png");
        const bool editor = capture(frame.get(), prefix + "-editor.png");
        const bool drawing = capture(canvas, prefix + "-canvas.png", true);
        log(names.at(view));
        if (!dock || !editor || !drawing) {
            log("Missing or flat preview, inspect the editor image");
            ok = false;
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
            driver = std::make_unique<Driver>(frame);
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
