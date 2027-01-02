// Test-only KUA extension for a disposable editor running in a private Xvfb.
// Exercise the same menu, dock and choice handlers a person uses. No test
// renderer is used. The CI reader drives the mouse inside a private Xvfb.
#include <kicad_unstable_api/kua.hpp>
#include <kicad_unstable_api/editor_client.hpp>
#include <kicad_unstable_api/properties_client.hpp>

#include <wx/wx.h>
#include <wx/filename.h>
#include <wx/file.h>
#include <wx/eventfilter.h>
#include <wx/grid.h>
#include <wx/notebook.h>
#include <wx/modalhook.h>
#include <wx/listctrl.h>
#include <wx/dynlib.h>
#include <kicad_unstable_api/schematic_tools.h>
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
const KUA_SchematicToolsV1* tools{};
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

// The Symbol Properties dialog runs a nested loop. Inspect the actual tab
// while the editor is disabled and let the display reader grab it before
// cancelling through the dialog's own button.
class SymbolCapture final : public wxTimer
{
    const wxString folder = wxString::FromUTF8(output) + "/";
    int stage = 0;
    bool requested = false;

    wxGrid* assignmentGrid(wxWindow* root)
    {
        if (auto* grid = wxDynamicCast(root, wxGrid))
            return grid;
        for (auto* child : root->GetChildren())
            if (auto* grid = assignmentGrid(child))
                return grid;
        return nullptr;
    }

  public:
    bool captured = false;
    bool commands = false;
    bool editors = true;

    void Notify() override
    {
        auto* page = wxWindow::FindWindowByName("kicad.blocks.symbol-page");
        auto* book = page ? wxDynamicCast(page->GetParent(), wxNotebook) : nullptr;
        auto* dialog = book ? wxDynamicCast(wxGetTopLevelParent(book), wxDialog) : nullptr;
        if (!dialog || !dialog->IsShown()) {
            StartOnce(100);
            return;
        }
        constexpr std::array<const char*, 3> paths{"pin-functions", "pin-map", "symbol"};
        const auto prefix = folder + wxString::FromUTF8(paths[stage]);
        auto* slot = stage == 2 ? nullptr : wxWindow::FindWindowByName(
            stage ? "kua.pin-map" : "kua.pin-functions", book);
        auto* target = slot ? slot->GetParent() : page;
        if (stage < 2 && !slot) {
            log("Missing native pin editor slot");
            return;
        }
        if (book->GetCurrentPage() != target) {
            book->SetSelection(book->FindPage(target));
            dialog->CentreOnScreen();
            dialog->Raise();
            StartOnce(600);
            return;
        }
        auto* grid = slot ? assignmentGrid(target) : nullptr;
        if (!requested) {
            commands = wxWindow::FindWindowByLabel(wxString::FromUTF8("Update from Project Library…"), page)
                    && wxWindow::FindWindowByLabel(wxString::FromUTF8("Manage Local Copy…"), page);
            for (const char* group : {"Schematic", "PCB", "Library"}) {
                auto* heading = wxWindow::FindWindowByLabel(group, page);
                if (!heading || (stage == 2 && heading->GetClientSize().x < heading->GetTextExtent(group).x)) {
                    log("Missing or clipped Symbol Properties heading");
                    return;
                }
            }
            auto* values = wxWindow::FindWindowByName("Applied block settings", page);
            auto* parameter = wxDynamicCast(wxWindow::FindWindowByName("KB_PARAM_BIAS", page), wxStaticText);
            auto* configure = wxWindow::FindWindowByName("kicad.blocks.symbol.configure-instance", page);
            commands = commands && configure && parameter && parameter->GetLabelText() == "2.5" &&
                       wxWindow::FindWindowByName("Block ID", page);
            wxFile request(prefix + ".tmp", wxFile::write);
            if (!values || !commands || !bounds(request, dialog, "properties"))
                return;
            if (slot) {
                if (stage == 1 && grid) {
                    for (auto* child : grid->GetParent()->GetChildren()) {
                        if (child->GetToolTipText() == "Add pin map") {
                            auto rect = child->GetScreenRect();
                            request.Write(wxString::Format("add-map %d %d %d %d\n", rect.x, rect.y, rect.width, rect.height));
                            break;
                        }
                    }
                }
                auto* drawing = wxWindow::FindWindowByName(
                    stage ? "kua.pin-map.canvas" : "kua.pin-functions.canvas", slot);
                if (!bounds(request, drawing, "pins")) {
                    log("Missing native symbol canvas");
                    return;
                }
            }
            request.Close();
            requested = wxRenameFile(prefix + ".tmp", prefix + ".txt");
        }
        if (!wxFileExists(prefix + ".done")) {
            StartOnce(100);
            return;
        }
        if (stage < 2) {
            const bool editing = grid && grid->IsCellEditControlEnabled();
            const int row = grid ? grid->GetGridCursorRow() : -1;
            const int col = grid ? grid->GetGridCursorCol() : -1;
            const bool match = row >= 0 && col == (stage ? 3 : 2) && grid->GetCellValue(row, stage ? 1 : 0) == "4";
            editors &= editing && match;
            std::fprintf(stderr, "[blocks-live] %s row=%d col=%d pin4=%d editing=%d\n",
                         paths[stage], row, col, match, editing);
            if (editing)
                grid->DisableCellEditControl();
            ++stage;
            requested = false;
            StartOnce(80);
            return;
        }
        if (auto* cancel = dialog->FindWindow(wxID_CANCEL)) {
            wxCommandEvent click(wxEVT_BUTTON, wxID_CANCEL);
            click.SetEventObject(cancel);
            captured = cancel->ProcessWindowEvent(click);
        }
    }
};

// Do not publish from the running editor. The Python side checks the saved
// file, then publishes to a disposable library after Eeschema has closed.
class DeferPublication final : public wxModalDialogHook
{
  public:
    int Enter(wxDialog* dialog) override
    {
        if (dialog->GetTitle() == "KiCad Blocks") {
            std::fprintf(stderr, "[blocks-live] Blocks prompt: %s\n", dialog->GetLabel().ToUTF8().data());
            return wxID_NO;
        }
        return wxID_NONE;
    }
};

class Driver final : public wxTimer, public wxEventFilter
{
    wxWeakRef<wxFrame> frame;
    wxWeakRef<wxWindow> symbolPlayer;
    DeferPublication defer;
    uint64_t symbolToken = 0;
    bool closing = false;
    kua::editor_client editor;
    int view = -4;
    bool foreground = false;
    int attempts = 0;
    bool ok = true;
    bool waiting = false;
    bool popup = false;

    int FilterEvent(wxEvent& event) override
    {
        // A dirty KiCad menu can discard its initial item list on open.
        // Check the final contents on dismissal, after the screenshot.
        if (view != -3 || event.GetEventType() != wxEVT_MENU_CLOSE)
            return Event_Skip;
        auto* menu = static_cast<wxMenuEvent&>(event).GetMenu();
        if (menu && !menu->GetParent() && !menu->IsAttached() && menu->GetWindow() == frame.get()) {
            popup = menu->FindItem(wxString::FromUTF8("Configure Block…")) != wxNOT_FOUND &&
                    menu->FindItem("Edit Block Implementation") != wxNOT_FOUND &&
                    menu->FindItem("Edit Block Facade in Symbol Editor") != wxNOT_FOUND &&
                    menu->FindItem(wxString::FromUTF8("Update Block from Project Library…")) != wxNOT_FOUND;
            if (popup)
                log("Single-symbol popup contains Configure, Edit Facade, Edit Implementation and Update");
            else {
                std::fprintf(stderr, "[blocks-live] Popup has %zu items, selection %d\n",
                             menu->GetMenuItemCount(), int(editor.selection_count().value_or(0)));
                for (auto* item : menu->GetMenuItems())
                    std::fprintf(stderr, "  %d %s\n", item->GetId(), item->GetItemLabelText().ToUTF8().data());
            }
        }
        return Event_Skip;
    }

    // KiCad's GTK menu titles can contain accelerator markup and invisible
    // direction marks. Find the item first, then check its actual parent.
    wxMenuItem* command(const char* title, const char* label)
    {
        auto* bar = frame->GetMenuBar();
        for (size_t i = 0; bar && i < bar->GetMenuCount(); ++i) {
            auto* section = bar->GetMenu(i);
            for (auto* item : section->GetMenuItems()) {
                if (item->GetItemLabelText() != wxString::FromUTF8(label))
                    continue;
                auto caption = bar->GetMenuLabelText(i);
                wxString letters;
                for (auto c : caption)
                    if (c >= 'A' && c <= 'z')
                        letters += c;
                if (letters.CmpNoCase(wxString::FromUTF8(title)) == 0)
                    return item;
                std::fprintf(stderr, "[blocks-live] Unexpected owner of %s is %s at %zu\n",
                             label, caption.ToUTF8().data(), i);
            }
        }
        return nullptr;
    }

    // Exercise the negotiated host table. Only the disposable build has
    // this extra test helper to drive KiCad tool events and move a real pin.
    bool exercise_tools()
    {
        const auto scope = editor.active_scope();
        const auto token = editor.frame().value();
        auto* library = std::getenv("BLOCKS_LIVE_LIBRARY");
        auto* name = std::getenv("BLOCKS_LIVE_NAME");
        auto* file = std::getenv("BLOCKS_LIVE_CATALOG");
        auto* path = std::getenv("BLOCKS_LIVE_KIFACE");
        if (!tools || !scope || !library || !name || !file || !path) {
            log("Missing native tools or fixture identity");
            return false;
        }
        wxDynamicLibrary module(wxString::FromUTF8(path), wxDL_VERBATIM | wxDL_NOW);
        using Step = int32_t (*)(wxWindow*, int32_t);
        auto step = module.IsLoaded() ? reinterpret_cast<Step>(module.GetSymbol("KUA_TestToolStep")) : nullptr;
        if (!step || step(frame.get(), 0) != 1) {
            log("Expected one real schematic symbol before placement");
            return false;
        }
        const auto* root = scope->document_uuid.c_str();
        const auto* sheet = scope->sheet_path.c_str();
        bool preferences = false;
        auto* bar = frame->GetMenuBar();
        for (size_t i = 0; bar && i < bar->GetMenuCount(); ++i) {
            if (bar->GetMenu(i)->FindItem(wxString::FromUTF8("Manage KiCad Blocks Libraries…")) != wxNOT_FOUND)
                preferences = true;
        }
        log(preferences ? "Library preferences installed" : "Missing library preferences");
        bool commands = true;
        for (auto [title, label] : std::initializer_list<std::pair<const char*, const char*>>{
                {"Place", "Functional Block…"}, {"View", "Functional Block Library"}, {"Edit", "Configure Block…"},
                {"Tools", "Edit Block Facade in Symbol Editor"}, {"Tools", "Edit Block Implementation"}, {"Tools", "Update Block from Project Library…"},
                {"Tools", "Create Block from Selection or Sheet…"}, {"Tools", "Generate Block BOM…"},
                {"Inspect", "Run Block ERC…"}}) {
            auto* item = command(title, label);
            const auto id = item ? item->GetId() : wxNOT_FOUND;
            const bool enabled = item && item->IsEnabled();
            std::fprintf(stderr, "[blocks-live] %s > %s id=%d enabled=%d\n", title, label, id, enabled);
            commands &= enabled;
        }
        SymbolCapture capture;
        capture.StartOnce(300);
        const int page = step(frame.get(), 5);
        capture.Stop();
        if (!capture.captured)
            log("No Symbol Properties capture");
        std::fprintf(stderr, "[blocks-live] Symbol Properties page=%d commands=%d\n", page, capture.commands);
        // The native schematic canvas uses 100 nm internal units.
        constexpr double iuPerMm = 1e4;
        const int miss = tools->select_symbol_at(token, root, sheet, 5 * iuPerMm, 5 * iuPerMm);
        const int hit = tools->select_symbol_at(token, root, sheet, 148.59 * iuPerMm, 101.6 * iuPerMm);
        std::fprintf(stderr, "[blocks-live] Eeschema pick miss=%d hit=%d\n", miss, hit);
        const bool picked = miss == 0 && hit == 1 &&
                            tools->select_symbol_at(token, "stale", sheet, 0, 0) == -1;
        const auto place = [&] { return tools->place_symbol(token, root, sheet, library, name, file); };
        bool placed = false;
        if (!tools->place_symbol(token, "stale", sheet, library, name, file) &&
            !tools->place_symbol(token, root, sheet, library, name, "/wrong.kicad_sym") && place()) {
            const bool busy = place() == 0;
            const int cancelled = step(frame.get(), 1);
            log("Cancelled native placement");
            if (place()) {
                const int committed = step(frame.get(), 2);
                const int undone = step(frame.get(), 3);
                std::fprintf(stderr, "[blocks-live] placement busy=%d cancel=%d commit=%d undo=%d\n",
                             busy, cancelled, committed, undone);
                placed = busy && cancelled == 1 && committed == 2 && undone == 1;
            }
        }
        if (!placed)
            log("Interactive placement contract failed");
        auto* panel = wxWindow::FindWindowByName("kicad.blocks.library");
        auto* tabs = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.preview", panel), wxNotebook);
        auto* button = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.edit-facade", panel), wxButton);
        if (!tabs || !button)
            return false;
        tabs->SetSelection(0);
        if (!button->IsShownOnScreen() || !button->IsEnabled())
            return false;
        defer.Register();
        wxCommandEvent click(wxEVT_BUTTON, button->GetId());
        click.SetEventObject(button);
        if (!button->ProcessWindowEvent(click)) {
            log("Edit facade button was not handled");
            return false;
        }
        // Get the KIWAY player without loading any library item. The exact
        // symbol query below can only succeed if the production button
        // already loaded the fixture. GTK menu captions contain direction
        // marks and cannot reliably identify the Symbol Editor.
        const auto player = editor.open_symbol_editor();
        if (!player) {
            log("No Symbol Editor player");
            return false;
        }
        auto* window = kua::borrowed_wx_window(host, player->value()).get();
        if (!window || !window->IsShown())
            return false;
        symbolPlayer = window;
        symbolToken = player->value();
        window->SetSize(20, 20, 1500, 940);
        window->Raise();
        auto action = [&](int op) { return tools->symbol_editor(player->value(), library, name, file, op); };
        const int before = action(KUA_SYMBOL_QUERY);
        const int edit = before == 1 ? step(window, 4) : -1;
        const int dirty = action(KUA_SYMBOL_QUERY);
        const int wrong = tools->symbol_editor(player->value(), library, "wrong", file, KUA_SYMBOL_SAVE_LIBRARY);
        std::fprintf(stderr, "[blocks-live] Symbol Editor before=%d edit=%d dirty=%d wrong=%d\n",
                     before, edit, dirty, wrong);
        return preferences && commands && capture.commands && capture.editors && page == 1 && capture.captured &&
               picked && placed && before == 1 && edit == 1 && dirty == 2 && wrong == 0;
    }

    void capture_symbol_editor()
    {
        const auto prefix = wxString::FromUTF8(output) + "/symbol-editor";
        if (!waiting && symbolPlayer) {
            symbolPlayer->Raise();
            wxFile request(prefix + ".tmp", wxFile::write);
            if (!bounds(request, symbolPlayer.get(), "window"))
                ok = false;
            request.Close();
            wxRenameFile(prefix + ".tmp", prefix + ".txt");
            waiting = true;
        }
        if (!wxFileExists(prefix + ".done") && ++attempts < 80) {
            StartOnce(100);
            return;
        }
        auto action = [&](int op) {
            return tools->symbol_editor(symbolToken, std::getenv("BLOCKS_LIVE_LIBRARY"),
                                        std::getenv("BLOCKS_LIVE_NAME"), std::getenv("BLOCKS_LIVE_CATALOG"), op);
        };
        const int saved = action(KUA_SYMBOL_QUERY) == 2 ? action(KUA_SYMBOL_SAVE_LIBRARY) : -1;
        std::fprintf(stderr, "[blocks-live] Symbol Editor saved=%d\n", saved);
        if (!wxFileExists(prefix + ".done") || saved != 1 || action(KUA_SYMBOL_QUERY) != 1 ||
            !symbolPlayer || !symbolPlayer->Close())
            ok = false;
        closing = true;
        attempts = 0;
        StartOnce(800);
    }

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
        wxEvtHandler::AddFilter(this);
        StartOnce(200);
    }

    ~Driver() override { wxEvtHandler::RemoveFilter(this); }

    void Notify() override
    {
        if (!frame || frame->IsBeingDeleted())
            return;
        if (closing) {
            // wx queues top-level destruction. Give KiCad a chance to drain
            // the Symbol Editor's callbacks before closing its owner.
            if (symbolPlayer && (symbolPlayer->IsBeingDeleted() || symbolPlayer->IsShown())) {
                if (++attempts < 50) {
                    StartOnce(100);
                    return;
                }
                log("Symbol Editor did not close");
                ok = false;
            }
            log(ok ? "PASS" : "FAIL");
            frame->Close();
            return;
        }
        if (symbolToken) {
            capture_symbol_editor();
            return;
        }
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
            auto* placement = command("Place", "Functional Block…");
            auto* menu = placement ? placement->GetMenu() : nullptr;
            int id = placement ? placement->GetId() : wxNOT_FOUND;
            if (bar && attempts >= 12 && !placement) {
                if (attempts == 12) {
                    log("Missing Place action, continuing with the browser for diagnostics");
                    for (size_t m = 0; m < bar->GetMenuCount(); ++m) {
                        auto* section = bar->GetMenu(m);
                        std::fprintf(stderr, "[blocks-live] Menu %zu %s\n", m,
                                     bar->GetMenuLabelText(m).ToUTF8().data());
                        for (auto* item : section->GetMenuItems())
                            std::fprintf(stderr, "  %d %s\n", item->GetId(), item->GetItemLabelText().ToUTF8().data());
                    }
                }
                const auto fallback = bar->FindMenu("Blocks");
                menu = fallback == wxNOT_FOUND ? nullptr : bar->GetMenu(fallback);
                id = menu ? menu->FindItem("Browse and place blocks") : wxNOT_FOUND;
            }
            if (!frame->IsShownOnScreen() || !frame->IsEnabled() || id == wxNOT_FOUND) {
                if (++attempts < 180) {
                    StartOnce(250);
                    return;
                }
                log("No enabled Eeschema frame with Place > Functional Block");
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
            if (view == -4 || view == -2) {
                if (view == -4)
                    frame->SetSize(20, 20, 1540, 960);
                frame->Raise();
                const char* uuid = std::getenv("BLOCKS_LIVE_ITEM");
                const auto scope = editor.active_scope();
                if (uuid && scope) {
                    const kua::item_ref item{*scope, uuid};
                    // A right click can replace the selection with the field
                    // under the cursor. Restore X1 for the Properties checks.
                    if (view == -2)
                        (void)editor.clear_selection(*scope);
                    if (editor.set_selected(item, true) != kua::editor_result::applied ||
                        editor.focus(item, 0.22) != kua::editor_result::applied) {
                        log("Could not select or focus the generated placement");
                        ok = false;
                    }
                } else {
                    log("No active schematic identity");
                    ok = false;
                }
                // Finish any queued frame activation and Properties layout
                // before opening the floating browser from the menu.
                ++view;
                StartOnce(1200);
                return;
            }
            if (view == -3) {
                // Capture the editor's own context menu before opening the
                // floating library. The reader dismisses it without a command.
                if (!waiting) {
                    wxFile request(dir + "context.tmp", wxFile::write);
                    bounds(request, frame.get(), "editor");
                    request.Close();
                    wxRenameFile(dir + "context.tmp", dir + "context.txt");
                    waiting = true;
                    attempts = 1;
                }
                if (!wxFileExists(dir + "context.done") && attempts++ < 100) {
                    StartOnce(100);
                    return;
                }
                waiting = false;
                if (!popup) {
                    log("Missing native symbol popup commands");
                    ok = false;
                }
                ++view;
                StartOnce(350);
                return;
            }
            // Focusing the selected occurrence brings Eeschema forward.
            // Put the floating window on top before reading back any tab.
            log("Opening the production library browser");
            wxCommandEvent open(wxEVT_MENU, id);
            menu->GetEventHandler()->ProcessEvent(open);
            if (auto* library = wxWindow::FindWindowByName("kicad.blocks.library")) {
                auto* top = wxGetTopLevelParent(library);
                if (top != frame.get()) {
                    top->Move(500, 140);
                    top->Raise();
                }
            }
            view = 0;
            StartOnce(1600);
            return;
        }

        auto* panel = wxWindow::FindWindowByName("kicad.blocks.library");
        auto* book = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.preview", panel), wxNotebook);
        if (!foreground && panel && book) {
            // On a display without a window manager the owner's deferred
            // activation can cover the first page even when it is mapped.
            auto* top = wxGetTopLevelParent(panel);
            if (top == frame.get()) {
                log("Library browser did not float");
                ok = false;
            } else {
                top->Raise();
                book->SetFocus();
            }
            foreground = true;
            StartOnce(500);
            return;
        }
        auto* canvas = book && book->GetCurrentPage() ?
            wxWindow::FindWindowByName("kicad.blocks.preview.canvas", book->GetCurrentPage()) : nullptr;
        const auto prefix = dir + wxString::FromUTF8(names.at(view));
        if (!waiting) {
            auto* choice = book;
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
            ok = panel && exercise_tools() && ok;
            closing = !symbolToken;
            attempts = 0;
            StartOnce(1300);
            return;
        }
        if (book)
            book->SetSelection(view);
        else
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


extern "C" KUA_EXTENSION_EXPORT void KUA_BindSchematicToolsV1(
    const KUA_HostApi* apiHost, const KUA_SchematicToolsV1* apiTools)
{
    if (apiHost == host)
        tools = apiTools;
}
