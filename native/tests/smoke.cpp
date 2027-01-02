// Exercise the packaged extension through KUA's production loader. The frame,
// Properties parent and selection are test fixtures. The attached pane,
// notebook, event dispatch and worker handoff come from the packaged module.
#include "python_bridge.hpp"
#include <wx/wx.h>
#include <wx/aui/aui.h>
#include <wx/clipbrd.h>
#include <wx/dataobj.h>
#include <wx/panel.h>
#include <wx/propgrid/propgrid.h>
#include <wx/notebook.h>
#include <chrono>
#include <cstdlib>
#include <wx/srchctrl.h>
#include <wx/listctrl.h>
#include <wx/treelist.h>
#include <wx/stc/stc.h>
#include <wx/timer.h>
#include <wx/modalhook.h>
#include <wx/uiaction.h>
#include <algorithm>
#include "../ui/common/action_menu.hpp"
#include <cstdint>
#include <iostream>
#include <map>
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
wxPanel* properties_panel;
wxPropertyGrid* properties_grid{};
constexpr uint64_t kProperties = 404;
constexpr uint64_t kPropertiesGrid = 505;
bool properties_category{};
std::map<std::string, std::string> properties_values;
std::map<std::string, bool> properties_read_only;
KUA_UiSelectionEventCallback selection_callback{};
void* selection_data{};
bool selected{};

wxPanel* canvas_panel;
KUA_UiCanvasInputCallback canvas_input_callback{};
std::int32_t canvas_event_callback_result{-2};
void* canvas_input_user_data{};
std::uint64_t canvas_subscription_count{};
std::uint64_t canvas_unsubscription_count{};
constexpr std::uint64_t kCanvasSubscription = 606;

void check(bool ok, const char* message)
{
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

void capture_window(wxWindow* window, const wxString& suffix)
{
    const char* output = std::getenv("BLOCKS_SCREENSHOT");
    if (!output)
        return;
    wxString file = wxString::FromUTF8(output).BeforeLast('.') + suffix + ".png";
    window->Update();
    wxClientDC dc(window);
    wxBitmap image(dc.GetSize());
    wxMemoryDC memory(image);
    memory.Blit({}, dc.GetSize(), &dc, {});
    memory.SelectObject(wxNullBitmap);
    check(image.SaveFile(file, wxBITMAP_TYPE_PNG), "Screenshot failed");
}

// Exercise the real inline validation and accepted draft in the nested editor.
class DependencyEditProbe final : public wxTimer
{
  public:
    bool accepted = false;
    void Notify() override
    {
        auto* modal = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.dependency.form"), wxDialog);
        check(modal && modal->IsModal(), "No native dependency edit form");
        auto* version = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.dependency.version", modal), wxComboBox);
        auto* error = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.dependency.problem", modal), wxStaticText);
        auto* ok = modal->FindWindow(wxID_OK);
        check(version && version->GetValue() == "0.2.0" && error && ok, "Incomplete dependency edit form");
        auto apply = [&](const char* value) {
            version->SetValue(value);
            wxCommandEvent click(wxEVT_BUTTON, wxID_OK);
            click.SetEventObject(ok);
            ok->ProcessWindowEvent(click);
        };
        capture_window(modal, "-dependency-form");
        apply("2");
        check(modal->IsModal() && error->GetLabelText().Contains("does not satisfy"), "Accepted incompatible version");
        apply("~0.2.0");
        accepted = modal->GetReturnCode() == wxID_OK;
    }
};

// Inspect the actual modal dialog after GTK has laid out and painted it.
// Close through its button without simulating keyboard or pointer input.
class DialogCapture final : public wxTimer
{
  public:
    wxString suffix;
    bool resized = false;
    bool seen = false;
    void inspect(const wxString& name) {
        suffix = name;
        resized = false;
        seen = false;
        check(StartOnce(300), "Could not schedule dialog inspection");
    }

    void Notify() override
    {
        wxDialog* dialog = nullptr;
        for (auto* window : wxTopLevelWindows) {
            auto* candidate = wxDynamicCast(window, wxDialog);
            if (candidate && candidate->IsModal() && candidate->IsShown()) {
                dialog = candidate;
                break;
            }
        }
        auto* owner = suffix == "-details" ? wxGetTopLevelParent(browser_panel) : frame;
        check(dialog && owner && dialog->GetParent() == owner, "Dialog has the wrong owning window");
        if (std::getenv("BLOCKS_NARROW") && !resized && dialog->GetSize().x > dialog->FromDIP(605)) {
            resized = true;
            dialog->SetSize(dialog->FromDIP(595), dialog->GetSize().y);
            dialog->CentreOnParent();
            StartOnce(230);
            return;
        }
        auto find = [dialog](const char* name) { return wxWindow::FindWindowByName(name, dialog); };
        if (suffix == "-details") {
            auto* sections = wxDynamicCast(find("kicad.blocks.details.sections"), wxListBox);
            auto* search = wxDynamicCast(find("kicad.blocks.details.search"), wxSearchCtrl);
            check(search && sections && sections->FindString("KiCad selection") != wxNOT_FOUND &&
                      sections->FindString("Source") != wxNOT_FOUND, "Missing inspector sections");
            check(!find("kicad.blocks.manager.rows"), "Block details still opened a table");
            // Capture the fully painted overview before filtering rebuilds the controls.
            capture_window(dialog, suffix);
            search->SetValue("block id");
            check(find("Block ID") && !find("OUTPUT_VOLTAGE"), "Search did not reach source identifiers");
            search->SetValue("OUTPUT_VOLTAGE");
            check(find("OUTPUT_VOLTAGE"), "Raw parameter name cannot be searched");
            search->Clear();
            check(find("OUTPUT_VOLTAGE") && !find("Block ID"), "Failed to restore overview");
        } else if (suffix == "-dependencies" || suffix == "-toml" || suffix == "-diagnostic" ||
                   suffix == "-toml-error") {
            auto* tabs = wxDynamicCast(find("kicad.blocks.library-dependencies.tabs"), wxNotebook);
            auto* rows = wxDynamicCast(find("kicad.blocks.library-dependencies.rows"), wxListCtrl);
            auto* status = wxDynamicCast(find("kicad.blocks.library-dependencies.status"), wxStaticText);
            check(tabs && tabs->GetPageCount() == 3 && rows && status, "Missing dependency views");
            auto* text = wxDynamicCast(find("kicad.blocks.library-dependencies.manifest"), wxStyledTextCtrl);
            auto* sources = static_cast<blocks_ui::ActionMenu*>(find("kicad.blocks.library-dependencies.add"));
            auto* update = wxDynamicCast(find("kicad.blocks.library-dependencies.update"), wxCheckBox);
            check(update, "Missing Git update option");
            if (suffix == "-toml-error") {
                check(tabs->GetSelection() == 1 && text->GetCurrentPos() == text->PositionFromLine(6) &&
                      text->AnnotationGetText(6).Contains("does not satisfy"),
                      "Show line missed the invalid dependency");
                capture_window(dialog, suffix);
                seen = true;
                dialog->EndModal(wxID_CANCEL);
                return;
            }
            if (suffix == "-diagnostic") {
                check(!dialog->FindWindow(wxID_OK)->IsEnabled() && !update->IsEnabled() &&
                      status->GetLabelText().Contains("does not satisfy"), "No diagnostic for incompatible local version");
                capture_window(dialog, suffix);
                auto* locate = find("kicad.blocks.library-dependencies.locate");
                check(locate && locate->IsShown() && locate->GetLabel().Contains("7"), "Missing dependency location");
                wxCommandEvent click(wxEVT_BUTTON, locate->GetId());
                locate->ProcessWindowEvent(click);
                inspect("-toml-error");
                return;
            }
            check(sources && sources->IsEnabled() &&
                      sources->items().FindItem(wxString::FromUTF8("Link folder…")) != wxNOT_FOUND &&
                      sources->items().FindItem(wxString::FromUTF8("Add Git…")) != wxNOT_FOUND,
                  "Missing local or Git dependency action");
            check(text && !text->GetReadOnly() && text->GetText().Contains("[dependencies]") &&
                      text->GetText().Contains("[package]") && text->GetText().Contains("1.5.0") &&
                      text->GetText().Contains("v1.2.0") && text->GetText().Contains("0.2.0") &&
                      text->GetText().Contains("../support") &&
                      !update->GetValue() && dialog->FindWindow(wxID_OK),
                  "Missing path or Git dependency controls");
            check(rows->GetItemCount() == 2 && rows->GetItemText(0, 0) == "signals" &&
                  rows->GetItemText(0, 2) == "1.2" && rows->GetItemText(0, 3) == "1.2.0" &&
                  rows->GetItemText(1, 4) == "Local", "Missing version or source in dependency table");
            capture_window(dialog, suffix);
            if (suffix == "-dependencies") {
                for (bool enabled : {true, false}) {
                    update->SetValue(enabled);
                    wxCommandEvent toggle(wxEVT_CHECKBOX, update->GetId());
                    update->ProcessWindowEvent(toggle);
                    check(dialog->FindWindow(wxID_OK)->GetLabel() == (enabled ? "Save and update" : "Save and install"),
                          "Save button must identify the selected Git operation");
                }
                auto* edit = find("kicad.blocks.library-dependencies.edit");
                rows->SetItemState(1, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
                check(edit && edit->IsEnabled(), "Missing Edit dependency action");
                DependencyEditProbe probe;
                probe.StartOnce(300);
                wxCommandEvent click(wxEVT_BUTTON, edit->GetId());
                edit->ProcessWindowEvent(click);
                check(probe.accepted && text->GetText().Contains("~0.2.0"), "Corrected draft did not reach TOML");
                tabs->SetSelection(1);
                inspect("-toml");
            } else {
                auto* installed = wxDynamicCast(find("kicad.blocks.installed"), wxListCtrl);
                check(installed && installed->GetItemCount() == 2, "Incomplete installed graph");
                auto draft = text->GetText();
                text->SetFocus();
                wxStyledTextEvent dwell(wxEVT_STC_DWELLSTART, text->GetId());
                dwell.SetPosition(text->PositionFromLine(2) + 2);
                text->ProcessWindowEvent(dwell);
                check(text->CallTipActive(), "No version tooltip");
                text->CallTipCancel();
                text->GotoPos(text->PositionFromLine(4) + 4);
                wxKeyEvent shortcut(wxEVT_KEY_DOWN);
                shortcut.m_keyCode = WXK_SPACE;
                shortcut.SetControlDown(true);
                text->ProcessWindowEvent(shortcut);
                check(text->AutoCompActive(), "No completions for [dep");
                text->AutoCompCancel();
                draft.Replace("0.2.0", "2.0.0");
                text->SetText(draft);
                tabs->SetSelection(0);
                inspect("-diagnostic");
            }
            return;
        } else if (suffix == "-picker") {
            auto* rows = wxDynamicCast(find("kicad.blocks.manager.rows"), wxListCtrl);
            auto* select = find("kicad.blocks.manager.select");
            check(rows && rows->GetItemCount() == 2 && select && select->IsEnabled(), "Missing library chooser");
        } else {
            auto* rows = wxDynamicCast(find("kicad.blocks.manager.rows"), wxListCtrl);
            auto* add = find("kicad.blocks.manager.add");
            auto* close = dialog->FindWindow(wxID_CLOSE);
            check(rows && rows->GetItemCount() && add && add->IsEnabled() && close, "Missing manager actions");
            check(add->GetScreenRect().Intersects(wxRect(dialog->GetScreenRect().x, close->GetScreenRect().y,
                      dialog->GetSize().x, close->GetSize().y)), "Manager actions wrapped");
            if (suffix == "-implementations") {
                auto* open = find("kicad.blocks.manager.open");
                auto* more = static_cast<blocks_ui::ActionMenu*>(find("kicad.blocks.manager.more"));
                check(more && more->items().FindItem(wxString::FromUTF8("Remove…")) != wxNOT_FOUND,
                      "Missing implementation menu");
                const auto remove = more->items().FindItem(wxString::FromUTF8("Remove…"));
                check(open && open->IsEnabled() && !more->items().IsEnabled(remove) &&
                          rows->GetItemText(0, 1) == "Default", "Base schematic is unavailable or removable");
                more->choose(remove);
                check(dialog->IsModal(), "Disabled command closed the manager");
            } else {
                auto* edit = find("kicad.blocks.manager.edit");
                auto* remove = find("kicad.blocks.manager.remove");
                check(edit && edit->IsEnabled() && remove && remove->IsEnabled(), "Selected row is not editable");
            }
        }
        if (suffix != "-details")
            capture_window(dialog, suffix);
        if (suffix == "-parameters") {
            auto* search = wxDynamicCast(find("kicad.blocks.manager.search"), wxSearchCtrl);
            auto* rows = wxDynamicCast(find("kicad.blocks.manager.rows"), wxListCtrl);
            auto* edit = find("kicad.blocks.manager.edit");
            check(search && !search->IsShown() && rows, "Small manager has a permanent search bar");
            wxKeyEvent find_key(wxEVT_CHAR_HOOK);
            find_key.m_keyCode = 'F';
            find_key.SetControlDown(true);
            dialog->ProcessWindowEvent(find_key);
            check(search->IsShown(), "Ctrl+F did not reveal the filter");
            search->SetValue("missing");
            check(!edit->IsEnabled(), "Filtered-out parameter is still editable");
            search->SetValue("boolean");
            check(edit->IsEnabled() && rows->GetItemCount() == 1 && rows->GetItemText(0) == "ENABLE",
                  "Filtering changed the selected parameter identity");
            wxKeyEvent copy(wxEVT_CHAR_HOOK);
            copy.m_keyCode = 'C';
            copy.SetControlDown(true);
            rows->ProcessWindowEvent(copy);
            wxClipboardLocker lock;
            wxTextDataObject value;
            if (!lock)
                check(false, "Cannot open the test clipboard");
            check(wxTheClipboard->GetData(value) && value.GetText().StartsWith("ENABLE\t") &&
                      value.GetText().Contains("boolean"), "Ctrl+C missed the selected row");
        }
        seen = true;
        auto* close = dialog->FindWindow(suffix == "-picker" ? wxID_CANCEL : wxID_CLOSE);
        check(close && close->IsShownOnScreen(), "Missing Close button");
        wxCommandEvent click(wxEVT_BUTTON, close->GetId());
        close->ProcessWindowEvent(click);
    }
};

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
    snapshot.modifiers = KUA_UI_CANVAS_MOD_SHIFT;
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




uint64_t properties_panel_for(uint64_t editor_handle)
{
    return editor_handle == kEditorHandle && properties_panel ? kProperties : 0;
}

uint64_t properties_grid_for(uint64_t panel_handle)
{
    return panel_handle == kProperties && properties_grid ? kPropertiesGrid : 0;
}

int32_t properties_append_category(uint64_t grid, const char* label, const char* name)
{
    if (grid != kPropertiesGrid || !label || !name || std::string(name) != "kicad_blocks_selection" ||
        properties_category)
        return -1;
    properties_grid->Append(new wxPropertyCategory(wxString::FromUTF8(label), wxString::FromUTF8(name)));
    properties_category = true;
    return 1;
}

int32_t properties_append_string(uint64_t grid, const char* category, const char* label, const char* name,
                                 const char* value)
{
    if (grid != kPropertiesGrid || !category || !label || !name || !value ||
        std::string(category) != "kicad_blocks_selection" || !properties_category)
        return -1;
    properties_grid->AppendIn(properties_grid->GetPropertyByName(wxString::FromUTF8(category)),
                              new wxStringProperty(wxString::FromUTF8(label), wxString::FromUTF8(name),
                                                   wxString::FromUTF8(value)));
    return properties_values.emplace(name, value).second ? 1 : -1;
}

int32_t properties_set_string(uint64_t grid, const char* name, const char* value)
{
    if (grid != kPropertiesGrid || !name || !value)
        return -1;
    const auto found = properties_values.find(name);
    if (found == properties_values.end())
        return -1;
    found->second = value;
    return 1;
}

int32_t properties_get_index(uint64_t grid, const char* name)
{
    if (grid != kPropertiesGrid || !name)
        return -1;
    if (properties_category && std::string(name) == "kicad_blocks_selection")
        return 0;
    int32_t index = 1;
    for (const auto& [key, _value] : properties_values) {
        if (key == name)
            return index;
        ++index;
    }
    return -1;
}

int32_t properties_set_read_only(uint64_t grid, const char* name, int32_t read_only)
{
    if (grid != kPropertiesGrid || !name || properties_values.find(name) == properties_values.end())
        return -1;
    properties_grid->SetPropertyReadOnly(wxString::FromUTF8(name), read_only != 0);
    properties_read_only[name] = read_only != 0;
    return 1;
}

int32_t properties_delete(uint64_t grid, const char* name)
{
    if (grid != kPropertiesGrid || !name)
        return -1;
    if (std::string(name) == "kicad_blocks_selection") {
        if (!properties_category)
            return 0;
        properties_grid->DeleteProperty(wxString::FromUTF8(name));
        properties_category = false;
        properties_values.clear();
        properties_read_only.clear();
        return 1;
    }
    const auto found = properties_values.find(name);
    if (found == properties_values.end())
        return 0;
    properties_grid->DeleteProperty(wxString::FromUTF8(name));
    properties_read_only.erase(name);
    properties_values.erase(found);
    return 1;
}

int32_t builtin_field_value(uint64_t editor_handle, const char* document_uuid, const char* sheet_path,
                            const char* item_uuid, uint32_t field_kind, int32_t* field_found, char* buffer,
                            uint32_t capacity)
{
    if (editor_handle != kEditorHandle || !document_uuid || !sheet_path || !item_uuid || !field_found ||
        std::string(document_uuid) != "project" || std::string(sheet_path) != "/root" ||
        std::string(item_uuid) != "x1")
        return -1;
    if (!selected) {
        *field_found = 0;
        return 0;
    }
    std::string value;
    switch (field_kind) {
    case KUA_UI_DOCUMENT_FIELD_REFERENCE:
        value = "X1";
        break;
    case KUA_UI_DOCUMENT_FIELD_VALUE:
        value = "Buck Converter";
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
        if (capacity == 0 || document(value, buffer, capacity) >= static_cast<int>(capacity))
            return -1;
    }
    return static_cast<int32_t>(value.size());
}

// A test double for the opaque preview table. This exercises the packaged
// extension's routing and lifetime only. GAL drawing belongs to KUA's live test.
std::map<uint64_t, wxPanel*> previews;
std::map<uint64_t, int> loads;
double scale = 1;
bool reject_board = false;
constexpr uint64_t preview_base = 1000;

KUA_PreviewApi preview_api()
{
    KUA_PreviewApi api{};
    api.ui_preview_create = [](uint64_t editor, uint64_t parent, uint32_t kind, const KUA_PreviewOptions*,
                               uint64_t* token, uint64_t* window) {
        check(editor == kEditorHandle && parent == kPanelHandle && !previews.count(kind), "Wrong preview owner");
        *token = kind;
        *window = preview_base + kind;
        previews[kind] = new wxPanel(browser_panel);
        return 1;
    };
    api.ui_preview_load_symbol = [](uint64_t token, const char* library, const char* name, int32_t, uint32_t) {
        check(token == KUA_PREVIEW_SYMBOL && wxString::FromUTF8(library).EndsWith(".kicad_sym") &&
                  name && *name, "Wrong symbol source");
        ++loads[token];
        return 1;
    };
    api.ui_preview_load_schematic = [](uint64_t token, const char*, const char* file) {
        check(token == KUA_PREVIEW_SCHEMATIC && wxString::FromUTF8(file).EndsWith(".kicad_sch"),
              "Wrong schematic source");
        ++loads[token];
        return 1;
    };
    api.ui_preview_load_pcb_layout = [](uint64_t token, const char*, const char* file) {
        check(token == KUA_PREVIEW_PCB_LAYOUT && wxString::FromUTF8(file).EndsWith(".kicad_pcb"),
              "Wrong board source");
        ++loads[token];
        return reject_board ? -1 : 1;
    };
    api.ui_preview_destroy = [](uint64_t token) {
        check(previews.count(token) == 1, "Double preview destruction");
        previews[token]->Destroy();
        previews.erase(token);
        return 1;
    };
    api.ui_preview_refresh = [](uint64_t) { return 1; };
    api.ui_preview_fit = [](uint64_t) { scale = 1; return 1; };
    api.ui_preview_get_viewport = [](uint64_t, KUA_PreviewViewport* value) { value->scale = scale; return 1; };
    api.ui_preview_set_viewport = [](uint64_t, const KUA_PreviewViewport* value) { scale = value->scale; return 1; };
    return api;
}

void* native_window(uint64_t token)
{
    if (token >= preview_base && previews.count(token - preview_base))
        return previews.at(token - preview_base);
    if (token == kProperties)
        return properties_panel;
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
        options->direction != KUA_AUI_FLOATING || (options->flags & KUA_AUI_DOCKABLE) == 0)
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
        .Float()
        .FloatingPosition(32, 32)
        .FloatingSize(std::getenv("BLOCKS_NARROW") ? wxSize(640, 500) :
                      wxSize(options->best_width, options->best_height))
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
        return document(std::getenv("BLOCKS_PROJECT"), out, n);
    };
    editor.ui_document_get_identity = [](uint64_t, char* out, uint32_t n) {
        return document("project", out, n);
    };
    editor.ui_schematic_get_current_sheet_path = [](uint64_t, char* out, uint32_t n) {
        return document("/root", out, n);
    };
    editor.ui_action_get_count = [](uint64_t) { return 5; };
    editor.ui_action_get_descriptor = [](uint64_t, uint32_t i, KUA_UiActionDescriptor* value,
                                         char* name, uint32_t size, char* group, uint32_t capacity) {
        const char* names[] = {"eeschema.InteractiveDrawing.placeSymbol", "eeschema.InteractiveEdit.changeSymbols",
                               "eeschema.InteractiveEdit.properties", "eeschema.EditorControl.editWithSymbolEditor",
                               "eeschema.InteractiveEdit.updateSymbol"};
        if (i >= 5)
            return 0;
        document(names[i], name, size);
        document("", group, capacity);
        value->ui_id = 22000 + i;
        return 1;
    };
    editor.ui_selection_get_count = [](uint64_t) { return selected ? 1 : 0; };
    editor.ui_selection_get_item_identity = [](uint64_t, uint32_t index, char* id, uint32_t ni,
                                             char* kind, uint32_t nk, char* doc, uint32_t nd,
                                             char* sheet, uint32_t ns) {
        if (!selected || index != 0)
            return -1;
        document("x1", id, ni);
        document("SCH_SYMBOL", kind, nk);
        document("project", doc, nd);
        document("/root", sheet, ns);
        return 1;
    };
    editor.ui_document_get_builtin_field_value = builtin_field_value;
    static bool undone = false;
    editor.ui_schematic_read_symbol = [](uint64_t, const char*, const char*, const char* uuid,
                                        KUA_SchematicSymbolVisitor visit, void* context) -> int32_t {
        if (std::string(uuid) != "x1")
            return 0;
        const bool applied = !undone && wxFileExists(wxGetHomeDir() + "/applied");
        const KUA_SymbolFieldView fields[] = {{"KB_PARAM_OUTPUT_VOLTAGE", applied ? "1.8" : "3.3"},
                                              {"KB_PARAM_ENABLE", "true"},
                                              {"KB_PROFILE", applied ? "" : "standard"},
                                              {"KB_LAYOUT", "compact"}};
        const KUA_SchematicSymbolView symbol{std::getenv("BLOCKS_PROJECT"), "KBlocks",
                                             std::getenv("BLOCKS_SYMBOL"), "X1", fields, 4};
        return visit(&symbol, context);
    };
    editor.ui_selection_observe = [](uint64_t, KUA_UiSelectionEventCallback cb, void* data) {
        selection_callback = cb;
        selection_data = data;
        return uint64_t{1};
    };
    editor.ui_selection_unobserve = [](uint64_t) { selection_callback = nullptr; return 1; };
    KUA_PropertiesApi properties{};
    properties.ui_properties_get_panel = properties_panel_for;
    properties.ui_properties_get_grid = properties_grid_for;
    properties.ui_property_grid_append_category = properties_append_category;
    properties.ui_property_grid_append_string_in_category = properties_append_string;
    properties.ui_property_grid_set_string = properties_set_string;
    properties.ui_property_grid_get_property_index = properties_get_index;
    properties.ui_property_grid_set_read_only = properties_set_read_only;
    properties.ui_property_grid_delete = properties_delete;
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
    host.properties = &properties;
    auto preview = preview_api();
    host.previews = &preview;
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
    // Give the host translated captions before its first idle event.
    auto append_native = [&] {
        auto* native = new wxMenu();
        native->Append(22000, "Symbol platzieren");
        native->Append(22001, "Symbole wechseln");
        bar->Append(native, "Schaltplan");
        return native;
    };
    auto* local = append_native();
    plugin.editor(plugin.instance, &context);
    check(canvas_subscription_count == 1 && canvas_input_callback,
          "Blocks did not subscribe to native canvas input");
    KUA_UiCanvasInputEvent unhandled_event{};
    unhandled_event.event_kind = KUA_UI_CANVAS_RIGHT_DOWN;
    check(canvas_input_callback(kEditorHandle, &unhandled_event, canvas_input_user_data) == 0,
          "Blocks consumed a canvas event that should pass through");

    unhandled_event.event_kind = KUA_UI_CANVAS_RIGHT_UP;
    check(canvas_input_callback(kEditorHandle, &unhandled_event, canvas_input_user_data) == 0,
          "Blocks consumed KiCad's right-click");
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

    wxIdleEvent firstIdle;
    frame->ProcessWindowEvent(firstIdle);
    const auto configure = wxString::FromUTF8("Configure Block…");
    auto verify_menu = [&] {
        check(local->GetMenuItemCount() == 4 &&
              local->FindItemByPosition(1)->GetItemLabelText() == wxString::FromUTF8("Functional Block…") &&
              local->FindItemByPosition(3)->GetItemLabelText() == configure &&
              !local->FindItemByPosition(3)->IsEnabled(), "Wrong translated editor menu or selection state");
    };
    verify_menu();
    delete bar->Remove(0);
    local = append_native();
    wxIdleEvent rebuild;
    frame->ProcessWindowEvent(rebuild);
    verify_menu();
    delete bar->Remove(1);
    check(bar->GetMenuCount() == 1, "Missing menu");
    // Eeschema repopulates its bar after the primary frame notification.
    delete bar->Remove(0);
    wxIdleEvent idle;
    frame->ProcessWindowEvent(idle);
    frame->ProcessWindowEvent(idle);
    check(bar->GetMenuCount() == 1, "Host menu rebuild lost or duplicated Blocks");
    auto* menu = bar->GetMenu(0);
    check(menu->GetMenuItemCount() == 9, "Unexpected top-level Blocks command count");
    for (const auto* section : {"Library tools", "Local copy", "Reports", "PCB layouts"}) {
        const int group = menu->FindItem(section);
        check(group != wxNOT_FOUND && menu->FindItem(group)->IsSubMenu() &&
                  menu->FindItem(group)->GetSubMenu()->GetMenuItemCount() >= 2,
              "Missing grouped Blocks commands");
    }
    auto* library_tools = menu->FindItem(menu->FindItem("Library tools"))->GetSubMenu();
    for (const char* label : {"Library folders…", "Edit facade in Symbol Editor…", "Implementations…",
                              "PCB layouts…", "Parameters…", "Profiles…"})
        check(library_tools->FindItem(wxString::FromUTF8(label)) != wxNOT_FOUND, "Missing library editor");
    int id = menu->FindItem("Browse and place blocks");
    check(id != wxNOT_FOUND, "Missing browser action");
    wxCommandEvent click(wxEVT_MENU, id);
    menu->GetEventHandler()->ProcessEvent(click);
    wxYield();
    auto* panel = browser_panel;
    check(panel && panel->GetName() == "kicad.blocks.library" && panel->IsShown(), "Missing browser panel");
    const auto& attached = dock_manager->GetPane(panel);
    check(attached.IsOk() && attached.IsFloating() && attached.IsShown(),
          "Browser panel was not attached as a visible floating AUI pane");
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
    check(browser_panel == panel,
          "Symbol Editor closed the browser pane");

    auto* records = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.records", panel), wxTreeListCtrl);
    auto* search = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.search", panel), wxSearchCtrl);
    auto* count = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.result-count", panel), wxStaticText);
    check(search && records && records->GetNextSibling(records->GetFirstItem()).IsOk() &&
          records->GetSelection().IsOk(), "Expected grouped libraries and a selected block");
    auto* tabs = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.preview", panel), wxNotebook);
    check(tabs && tabs->GetPageCount() == 4 && tabs->GetPageText(1) == "Schematic" &&
          tabs->GetPageText(2) == "PCB", "Missing native drawing tabs");
    check(count && count->GetLabel() == "2 blocks" &&
              records->GetItemText(records->GetSelection(), 1).Contains("3.3 V"),
          "Missing Blocks heading or result count");
    auto choose = [&](const char* name, int index) {
        auto* choice = wxDynamicCast(wxWindow::FindWindowByName(name, panel), wxChoice);
        check(choice && choice->IsEnabled(), "Missing preview selector");
        choice->SetSelection(index);
        wxCommandEvent event(wxEVT_CHOICE, choice->GetId());
        event.SetEventObject(choice);
        choice->GetEventHandler()->ProcessEvent(event);
    };
    const int initial_loads = loads[KUA_PREVIEW_SYMBOL];
    check(initial_loads > 0 && previews.size() == 1, "Facade did not load lazily");
    auto shown = [&](const char* name) {
        auto* item = wxWindow::FindWindowByName(name, panel);
        return item && item->IsShown();
    };
    check(!shown("kicad.blocks.variant") && !shown("kicad.blocks.layout"), "Facade shows unrelated pickers");
    check(shown("kicad.blocks.edit-facade"), "No direct visual facade editor");
    tabs->SetSelection(1);
    check(!shown("kicad.blocks.edit-facade"), "Facade editor is still visible on the schematic tab");
    check(shown("kicad.blocks.variant") && !shown("kicad.blocks.layout"), "Wrong schematic controls");
    choose("kicad.blocks.variant", 0);
    check(loads[KUA_PREVIEW_SCHEMATIC] == 1, "Schematic did not load");
    auto* test_view = previews.at(KUA_PREVIEW_SCHEMATIC);
    check(shown("kicad.blocks.navigation") && !shown("Zoom in") && !shown("Fit preview"),
          "Expected canvas gestures without a camera toolbar");
    wxMouseEvent scroll(wxEVT_MOUSEWHEEL);
    scroll.SetEventObject(test_view);
    scroll.m_wheelRotation = 120;
    scroll.m_wheelDelta = 120;
    test_view->ProcessWindowEvent(scroll);
    scale = 2;  // Stand in for the host zoom. Real mouse input is tested in live_capture.py.
    wxMilliSleep(180);
    wxYield();
    check(scale == 2, "Deferred fit overwrote the user's zoom");
    wxMouseEvent fit(wxEVT_LEFT_DCLICK);
    fit.SetEventObject(test_view);
    test_view->ProcessWindowEvent(fit);
    check(scale == 1, "Double click did not fit the active drawing");
    reject_board = true;
    tabs->SetSelection(2);
    check(!shown("kicad.blocks.variant") && shown("kicad.blocks.layout"), "Wrong board controls");
    check(!previews.count(KUA_PREVIEW_PCB_LAYOUT) && !previews.at(KUA_PREVIEW_SCHEMATIC)->IsShown(),
          "Failed load left stale graphics visible");
    reject_board = false;
    choose("kicad.blocks.layout", 0);
    check(loads[KUA_PREVIEW_PCB_LAYOUT] == 2 && previews.size() == 3, "PCB retry failed");
    tabs->SetSelection(0);
    check(loads[KUA_PREVIEW_SYMBOL] == initial_loads, "Camera lost on view switch");
    check(!search->GetToolTipText().empty() && !records->GetToolTipText().empty(), "Missing keyboard help");
    wxKeyEvent findKey(wxEVT_CHAR_HOOK);
    findKey.m_keyCode = 'F';
    findKey.SetControlDown(true);
    findKey.SetEventObject(records);
    check(panel->ProcessWindowEvent(findKey), "Find shortcut was not handled");
    auto* filter = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.filter-libraries", panel), wxSearchCtrl);
    auto* libraries = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.roots", panel), wxListBox);
    auto* names = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.names", panel), wxListBox);
    auto* ports = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.ports", panel), wxStaticText);
    check(filter && libraries && names && names->GetCount() == 2 && names->IsShownOnScreen() &&
          ports && ports->IsShownOnScreen() && ports->GetLabelText().Contains("VIN"),
          "Missing columns or persistent port summary");
    filter->SetValue("signals");
    wxYield();
    check(names->GetCount() == 1 && names->GetStringSelection() == "Signal Driver", "Library filter failed");
    filter->Clear();
    choose("kicad.blocks.view", 1);
    wxYield();
    check(records->IsShownOnScreen() && !names->IsShownOnScreen(), "Could not switch to the tree");
    search->SetValue("signal");
    wxYield();
    check(count->GetLabel() == "1 block", "Filtered result count is stale");
    check(records->GetSelection().IsOk() && records->GetItemText(records->GetSelection()) == "Signal Driver", "Search failed");
    search->SetValue("absent");
    auto* place = wxWindow::FindWindowByLabel("Place block", panel);
    check(count->GetLabel() == "0 blocks", "Empty result count is stale");
    check(!records->GetSelection().IsOk() || !records->GetItemData(records->GetSelection()),
          "A filtered-out block is still selected");
    check(place && !place->IsEnabled(), "Empty search must disable placement");
    check(previews.empty(), "Filter retained a stale preview");
    auto* manage = static_cast<blocks_ui::ActionMenu*>(wxWindow::FindWindowByName("kicad.blocks.manage", panel));
    check(manage && manage->IsEnabled(), "Manage not available for an empty library");
    auto command = [&](const char* label, bool enabled) {
        const auto id = manage->items().FindItem(wxString::FromUTF8(label));
        check(id != wxNOT_FOUND && manage->items().IsEnabled(id) == enabled, "Missing or mis-gated Manage action");
        return id;
    };
    command("Reload libraries", true);
    auto* library_button = wxWindow::FindWindowByName("kicad.blocks.libraries", panel);
    check(library_button && library_button->IsEnabled(), "Missing library management on empty search");
    command("Publish…", false);
    command("Parameters…", false);
    command("PCB layouts…", false);
    search->Clear();
    wxYield();
    command("Parameters…", true);
    tabs->SetSelection(3);  // Never capture a simulated drawing.
    check(shown("kicad.blocks.navigation") && !shown("kicad.blocks.layout") &&
              !shown("kicad.blocks.variant"), "Details still shows preview controls");
    auto* summary = wxWindow::FindWindowByName("kicad.blocks.details", panel);
    check(summary && summary->IsShown() && wxWindow::FindWindowByLabel("Parameter defaults", summary) &&
              wxWindow::FindWindowByLabel("VIN", summary) && wxWindow::FindWindowByLabel("Input", summary),
          "Block details did not show parameter defaults and connections");
    command("Implementations…", true);
    command("Profiles…", true);
    command("Publish…", true);
    command("Edit facade in Symbol Editor…", true);
    command("Facade pin table…", true);
    DialogCapture capture_dialog;
    capture_dialog.inspect("-picker");
    wxCommandEvent library_command(wxEVT_MENU, library_tools->FindItem(wxString::FromUTF8("Parameters…")));
    library_tools->GetEventHandler()->ProcessEvent(library_command);
    check(capture_dialog.seen, "Library tools did not offer a block picker");
    for (const auto& entry : std::map<std::string, std::string>{{"Implementations…", "-implementations"},
                                                               {"Parameters…", "-parameters"},
                                                               {"Profiles…", "-profiles"}}) {
        capture_dialog.inspect(wxString::FromUTF8(entry.second));
        manage->choose(command(entry.first.c_str(), true));
        check(capture_dialog.seen, "Manager did not open");
    }
    auto* details = wxWindow::FindWindowByName("kicad.blocks.details.open", panel);
    check(details && details->IsShownOnScreen() && details->GetLabel() == wxString::FromUTF8("Full details…"),
          "Missing full block details action or caption");
    capture_dialog.inspect("-details");
    wxCommandEvent show_details(wxEVT_BUTTON, details->GetId());
    details->ProcessWindowEvent(show_details);
    check(capture_dialog.seen, "Full details did not open");
    manage->choose(command("PCB layouts…", true));
    wxYield();
    auto* layout_dialog = wxWindow::FindWindowByName("kicad.blocks.layout-manager", frame);
    auto* layout_rows = wxDynamicCast(
        wxWindow::FindWindowByName("kicad.blocks.layout-manager.rows", layout_dialog),
        wxListCtrl
    );
    wxListItem layout_column;
    const bool has_three_columns =
        layout_rows &&
        layout_rows->GetColumn(0, layout_column) &&
        layout_rows->GetColumn(1, layout_column) &&
        layout_rows->GetColumn(2, layout_column);
    check(layout_dialog && layout_dialog->IsShown() && has_three_columns,
          "Native PCB layout manager did not display its report-mode table");
    auto action_menu = [](wxWindow* owner, const char* name, const std::vector<std::string>& labels) {
        auto* control = static_cast<blocks_ui::ActionMenu*>(wxWindow::FindWindowByName(name, owner));
        check(control && control->IsShownOnScreen(), "Missing action menu");
        for (const auto& label : labels)
            check(control->items().FindItem(wxString::FromUTF8(label)) != wxNOT_FOUND, "Missing popup command");
        return control;
    };
    action_menu(layout_dialog, "kicad.blocks.layout-manager.more", {"Remove…", "Set default"});
    auto* assign = action_menu(layout_dialog, "kicad.blocks.layout-manager.assign", {"Default"});
    check(wxWindow::FindWindowByName("kicad.blocks.layout-manager.add", layout_dialog) && assign->IsEnabled(),
          "Native PCB layout manager is missing an editing action");
    auto* open_pcb = wxWindow::FindWindowByName("kicad.blocks.layout-manager.open", layout_dialog);
    check(open_pcb && open_pcb->IsEnabled() && layout_dialog->GetLabel().Contains("Buck Converter"),
          "Missing Open PCB or ambiguous manager target");
    wxMilliSleep(100);
    wxYield();
    capture_window(layout_dialog, "-layouts");
    auto* layout_close = wxWindow::FindWindowByName("kicad.blocks.layout-manager.close", layout_dialog);
    check(layout_close != nullptr, "Native PCB layout manager is missing Close");
    wxCommandEvent close_layout_manager(wxEVT_BUTTON, layout_close->GetId());
    layout_close->GetEventHandler()->ProcessEvent(close_layout_manager);
    wxYield();
    check(!layout_dialog->IsShown(), "Native PCB layout manager did not hide on Close");

    wxCommandEvent show_libraries(wxEVT_BUTTON, library_button->GetId());
    library_button->ProcessWindowEvent(show_libraries);
    wxYield();
    auto* library_dialog = wxWindow::FindWindowByName("kicad.blocks.library-manager", frame);
    auto* library_rows = wxDynamicCast(
        wxWindow::FindWindowByName("kicad.blocks.library-manager.rows", library_dialog),
        wxListCtrl
    );
    wxListItem library_column;
    const bool has_five_columns =
        library_rows &&
        library_rows->GetColumn(0, library_column) &&
        library_rows->GetColumn(1, library_column) &&
        library_rows->GetColumn(2, library_column) &&
        library_rows->GetColumn(3, library_column) &&
        library_rows->GetColumn(4, library_column);
    check(library_dialog && library_dialog->IsShown() && has_five_columns &&
              library_rows->GetItemCount() >= 1 && library_rows->GetItemText(0, 1) == "1.5.0",
          "Native library manager did not display the registered library version");
    action_menu(library_dialog, "kicad.blocks.library-manager.add",
                {"Existing folder…", "Create library…", "Add from Git…"});
    auto* more = action_menu(library_dialog, "kicad.blocks.library-manager.more",
                             {"Change folder…", "Unregister…", "Set default"});
    check(!more->IsEnabled(), "Environment library registration must be protected");
    check(library_rows->GetItemState(0, wxLIST_STATE_SELECTED) == wxLIST_STATE_SELECTED,
          "The default library should be selected on opening the manager");
    for (int i = 0; i < 10; ++i) {
        wxMilliSleep(30);
        wxYield();
    }
    auto* deps = wxWindow::FindWindowByName("kicad.blocks.library-manager.dependencies", library_dialog);
    check(deps && deps->IsEnabled(), "No dependency action for selected library");
    if (std::getenv("BLOCKS_NARROW")) {
        library_dialog->SetSize(library_dialog->FromDIP(690), library_dialog->GetSize().y);
        library_dialog->CentreOnParent();
        wxYield();
        wxMilliSleep(100);
    }
    auto* library_close = wxWindow::FindWindowByName("kicad.blocks.library-manager.close", library_dialog);
    check(library_close != nullptr, "Native library manager is missing Close");
    // On GTK the toplevel resize and child allocations can land on different frames.
    for (int attempt = 0; attempt < 12; ++attempt) {
        wxMilliSleep(25);
        wxYield();
        if (library_close->GetScreenRect().GetRight() < library_dialog->GetScreenRect().GetRight())
            break;
    }
    check(library_dialog->GetScreenRect().Contains(library_close->GetScreenRect()) &&
              library_dialog->GetScreenRect().Contains(library_rows->GetScreenRect()),
          "Narrow library manager clipped its actions or rows");
    library_dialog->Update();
    wxYield();
    capture_window(library_dialog, "-libraries");
    capture_dialog.inspect("-dependencies");
    wxCommandEvent show_dependencies(wxEVT_BUTTON, deps->GetId());
    deps->ProcessWindowEvent(show_dependencies);
    check(capture_dialog.seen, "Dependencies did not open for the registered library");
    wxCommandEvent close_library_manager(wxEVT_BUTTON, library_close->GetId());
    library_close->GetEventHandler()->ProcessEvent(close_library_manager);
    wxYield();
    check(!library_dialog->IsShown(), "Native library manager did not hide on Close");

    properties_panel = new wxPanel(frame);
    auto* layout = new wxBoxSizer(wxVERTICAL);
    auto* grid = new wxPropertyGrid(properties_panel, wxID_ANY);
    properties_grid = grid;
    grid->Append(new wxPropertyCategory("Symbol"));
    grid->Append(new wxStringProperty("Reference", wxPG_LABEL, "X1"));
    grid->Append(new wxStringProperty("Value", wxPG_LABEL, "Buck Converter"));
    layout->Add(grid, 0, wxEXPAND);
    grid->SetMinSize(wxSize(-1, 165));
    properties_panel->SetSizer(layout);
    dock_manager->AddPane(properties_panel, wxAuiPaneInfo().Center().Caption("Properties").CaptionVisible());
    dock_manager->Update();
    grid->SetSplitterPosition(127);
    auto notify = [](bool active) {
        check(selection_callback, "Missing selection observer");
        selected = active;
        selection_callback(kEditorHandle, KUA_UI_SELECTION_CHANGED, active ? 1 : 0, selection_data);
    };
    auto wait_for = [](auto predicate, const char* message) {
        const auto limit = std::chrono::steady_clock::now() + std::chrono::seconds(6);
        while (!predicate() && std::chrono::steady_clock::now() < limit) {
            wxYield();
            wxMilliSleep(10);
        }
        check(predicate(), message);
    };
    // Dispatch the production forms and cancel before any write. Only the
    // worker's copied data and the two native file choices are fixtures.
    class ReviewHook final : public wxModalDialogHook, public wxTimer
    {
        wxDialog* current{};
        wxString view;
        bool manager{}, opened{};
      public:
        bool seen = false;
        explicit ReviewHook(const wxString& screen) : view(screen) { Register(); }
        int Enter(wxDialog* dialog) override
        {
            check(dialog->GetParent() == frame, "Wrong review owner");
            if (auto* file = wxDynamicCast(dialog, wxFileDialog)) {
                const auto path = wxGetHomeDir() +
                    (file->HasFlag(wxFD_SAVE) ? "/Power_blocks.kicad_pcb" : "/Compact.kicad_pcb");
                file->SetPath(path);
                for (int attempt = 0; attempt < 100 && file->GetPath() != path; ++attempt) {
                    wxYield();
                    wxMilliSleep(10);
                }
                check(file->GetPath() == path, "File chooser did not select the board fixture");
                return wxID_OK;
            }
            if (auto* directory = wxDynamicCast(dialog, wxDirDialog)) {
                // Supply the accepted value that a native selection would store.
                directory->wxDirDialogBase::SetPath(wxGetHomeDir());
                return wxID_OK;
            }
            if (seen)
                return wxID_CANCEL;
            current = dialog;
            manager = current->GetName() == "kicad.blocks.manager";
            if (manager)
                check(!opened, "Manager reappeared without its edit form");
            if (std::getenv("BLOCKS_NARROW"))
                current->SetSize(current->FromDIP(manager ? 595 : 477), current->GetSize().y);
            check(StartOnce(280), "Cannot schedule form review");
            return wxID_NONE;
        }
        void Notify() override
        {
            check(current && current->IsModal(), "No modal form");
            auto find = [&](const char* name) { return wxWindow::FindWindowByName(name, current); };
            if (manager) {
                auto* edit = find("kicad.blocks.manager.edit");
                check(edit && edit->IsEnabled(), "Manager has no Edit action");
                if (view == "-pin-form")
                    capture_window(current, "-pins");
                opened = true;
                wxCommandEvent click(wxEVT_BUTTON, edit->GetId());
                edit->ProcessWindowEvent(click);
                return;
            }
            if (view == "-create") {
                auto* name = wxDynamicCast(find("name"), wxTextCtrl);
                auto* root = wxDynamicCast(find("root"), wxChoice);
                check(name && name->GetValue() == "New power stage" && root && root->GetSelection() == 0,
                      "Create review lost its source or library");
                auto* description = find("description");
                check(description && description->GetScreenRect().GetBottom() <=
                          description->GetParent()->GetScreenRect().GetBottom(), "Clipped description field");
            } else if (view == "-board-form") {
                auto* net = wxDynamicCast(find("net-2"), wxComboBox);
                check(find("layout") && find("angle") && net && net->GetCount() == 3 && net->IsEditable(),
                      "Board form lost its editable net choices");
                capture_window(current, view);
                auto* rotate = find("kicad.blocks.board.rotate");
                auto* angle = wxDynamicCast(find("angle"), wxTextCtrl);
                check(rotate && angle && !angle->IsShown(), "Expected collapsed coordinates");
                wxCommandEvent click(wxEVT_BUTTON, rotate->GetId());
                rotate->ProcessWindowEvent(click);
                check(angle->GetValue() == "90", "Quarter turn not applied");
                view = "-board-review";
                current->EndModal(wxID_OK);
                return;
            } else if (view == "-board-review") {
                auto* list = wxDynamicCast(find("kicad.blocks.review"), wxListCtrl);
                check(list && list->GetItemCount() == 3 && list->GetItemText(0, 3) == "90" &&
                          list->GetItemText(2, 5) == "VOUT", "Missing mapped net");
                int width = 0;
                for (int i = 0; i < list->GetColumnCount(); ++i)
                    width += list->GetColumnWidth(i);
                check(width <= list->GetClientSize().x, "Board net heading extends past the review table");
            } else {
                check(opened && find(view == "-pin-form" ? "length" :
                                     view == "-profile-form" ? "param-ENABLE" : "default"), "Incomplete edit form");
            }
            capture_window(current, view);
            if (view == "-pin-form") {
                auto* position = find("kicad.blocks.pin-position");
                auto* x = wxDynamicCast(find("x"), wxTextCtrl);
                auto* angle = wxDynamicCast(find("angle"), wxTextCtrl);
                check(position && x && angle && !x->IsShown(), "Expected an interactive pin diagram");
                double before = 0, after = 0;
                check(x->GetValue().ToCDouble(&before), "Missing initial pin coordinate");
                wxKeyEvent nudge(wxEVT_CHAR_HOOK);
                nudge.m_keyCode = WXK_RIGHT;
                position->ProcessWindowEvent(nudge);
                check(x->GetValue().ToCDouble(&after) && std::abs(after - before - 1.27) < 0.001,
                      "Pin did not move one grid step");
                nudge.m_keyCode = 'R';
                position->ProcessWindowEvent(nudge);
                check(angle->GetValue() == "90", "Pin did not rotate");
            }
            seen = true;
            current->EndModal(wxID_CANCEL);
        }
    };
    for (const auto& pair : std::map<std::string, std::string>{{"Parameters…", "-parameter-form"},
                                                               {"Profiles…", "-profile-form"},
                                                               {"Facade pin table…", "-pin-form"}}) {
        ReviewHook review(wxString::FromUTF8(pair.second));
        manage->choose(command(pair.first.c_str(), true));
        check(review.seen, "Manager did not open a native edit form");
    }
    auto invoke = [](wxMenu* target, const wxString& label) {
        const int id = target->FindItem(label);
        check(id != wxNOT_FOUND && target->IsEnabled(id), "Missing active menu item");
        wxCommandEvent event(wxEVT_MENU, id);
        target->GetEventHandler()->ProcessEvent(event);
    };
    {
        ReviewHook review("-create");
        invoke(menu, "Create block from selection or sheet");
        wait_for([&] { return review.seen; }, "No native creation review");
    }
    {
        ReviewHook review("-activity");
        invoke(library_tools, "Validate registered libraries");
        auto activity = [] { return wxWindow::FindWindowByName("kicad.blocks.activity"); };
        wait_for([&] {
            auto* report = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.activity.report", activity()), wxTextCtrl);
            return report && !report->IsEmpty();
        },
                 "No completed operation");
        wxMilliSleep(50);
        wxYield();
        capture_window(activity(), "-activity");
        activity()->Hide();
    }
    notify(true);
    auto find = [](const char* name) { return wxWindow::FindWindowByName(name, properties_panel); };
    wait_for([&] { return find("KB_PARAM_OUTPUT_VOLTAGE") != nullptr; }, "No live Properties fields");
    {
        ReviewHook review("-board-form");
        invoke(menu->FindItem(menu->FindItem("PCB layouts"))->GetSubMenu(), "Apply selected PCB layout");
        wait_for([&] { return review.seen; }, "No PCB import review");
    }
    check(properties_category && properties_values.size() == 3 && properties_read_only.size() == 3 &&
              properties_values["kicad_blocks_instance"] == "X1 · Shared" &&
              properties_values["kicad_blocks_revision"].find("Version") == 0 &&
              properties_values["kicad_blocks_implementation"] == "Base",
          "Block Properties were not resolved from the selected instance");
    check(std::all_of(properties_read_only.begin(), properties_read_only.end(),
                      [](const auto& item) { return item.second; }),
          "Native Properties selection rows were not all read-only");
    // Simulate KiCad opening its ordinary single-symbol popup. Other
    // popups, including a symbol ambiguity chooser, must remain unchanged.
    {
        wxMenu popup;
        popup.SetInvokingWindow(frame);
        popup.Append(22002, "Eigenschaften");
        popup.Append(22003, "Symbol bearbeiten");
        auto open_popup = [&] {
            wxMenuEvent opened(wxEVT_MENU_OPEN, 0, &popup);
            opened.SetEventObject(&popup);
            popup.GetEventHandler()->ProcessEvent(opened);
        };
        open_popup();
        check(popup.GetMenuItemCount() == 2, "Unrelated popup modified");
        popup.Append(22004, "Symbol aktualisieren");
        popup.UpdateUI();
        check(popup.GetMenuItemCount() == 7, "Missing commands before popup layout");
        open_popup();
        open_popup();
        check(popup.GetMenuItemCount() == 7 && popup.FindItemByPosition(1)->GetItemLabelText() == configure,
              "Missing or duplicate symbol context commands");
        // Simulate KiCad rebuilding a dirty menu inside its open handler.
        for (size_t i : {6u, 4u, 3u, 1u})
            popup.Destroy(popup.FindItemByPosition(i));
        wait_for([&] { return popup.GetMenuItemCount() == 7; }, "Commands lost when the popup was rebuilt");
        popup.SetInvokingWindow(nullptr);
    }
    auto* block = find("kicad.blocks.instance");
    check(block && block->IsShown() && block->GetParent() == properties_panel &&
          grid->GetParent() == properties_panel, "Properties parent was replaced");
    auto* voltage = wxDynamicCast(find("KB_PARAM_OUTPUT_VOLTAGE"), wxTextCtrl);
    auto* apply = find("kicad.blocks.apply");
    auto* revert = find("kicad.blocks.revert");
    check(voltage && apply && revert && !apply->IsEnabled(), "Unexpected initial draft");
    auto click_button = [](wxWindow* control) {
        wxCommandEvent event(wxEVT_BUTTON, control->GetId());
        control->GetEventHandler()->ProcessEvent(event);
    };
    auto* actions = static_cast<blocks_ui::ActionMenu*>(find("kicad.blocks.actions"));
    check(actions && actions->items().FindItem("Open implementation") != wxNOT_FOUND &&
              actions->items().FindItem("Refresh") != wxNOT_FOUND, "Missing instance actions");
    auto* source = wxDynamicCast(find("kicad.blocks.instance.source"), wxPropertyGrid);
    check(source && source->GetPropertyByLabel("OUTPUT_VOLTAGE") && source->GetPropertyByLabel("Revision") &&
              source->GetPropertyByLabel("PCB layouts") && source->GetPropertyByLabel("1   VIN") &&
              source->GetPropertyByLabel("1   VIN")->HasFlag(wxPG_PROP_READONLY),
          "Incomplete or editable source properties");
    check(actions->items().FindItem("Reset parameters to defaults") != wxNOT_FOUND,
          "Missing parameter reset");
    const int edit_symbol = actions->items().FindItem("Edit facade in Symbol Editor");
    check(edit_symbol != wxNOT_FOUND && actions->items().IsEnabled(edit_symbol), "Missing Symbol Editor action");
    voltage->SetValue("1.8");
    check(!actions->items().IsEnabled(edit_symbol), "Draft did not gate Symbol Editor");
    check(!actions->items().IsEnabled(actions->items().FindItem("Open implementation")) &&
              actions->items().IsEnabled(actions->items().FindItem("Refresh")), "Draft did not gate instance actions");
    check(apply->IsEnabled(), "No staged change");
    // Simulate KiCad rebuilding its own grid while the selection is unchanged.
    check(layout->Detach(block), "Could not simulate removal from the host sizer");
    properties_delete(kPropertiesGrid, "kicad_blocks_selection");
    wait_for([&] { return properties_category && properties_read_only.size() == 3; }, "Lost grid rows");
    check(block->GetContainingSizer() == layout && layout->GetItemCount() == 2,
          "Properties slot was lost or duplicated during host refresh");
    check(voltage == find("KB_PARAM_OUTPUT_VOLTAGE") && voltage->GetValue() == "1.8" && apply->IsEnabled(),
          "Rebuilding summary rows discarded the draft or replaced its control");
    click_button(revert);
    voltage = wxDynamicCast(find("KB_PARAM_OUTPUT_VOLTAGE"), wxTextCtrl);
    check(voltage && voltage->GetValue() == "3.3" && !apply->IsEnabled(), "Revert failed");
    voltage->SetValue("1.8");
    check(place->GetSize().GetWidth() >= place->GetBestSize().GetWidth(), "Place button clipped");
    // Wait for the new native widgets' first paint after Revert rebuilt the form.
    bool painted = false;
    block->Bind(wxEVT_PAINT, [&painted](wxPaintEvent& e) { painted = true; e.Skip(); });
    block->Refresh();
    wait_for([&] { return painted; }, "Properties form did not paint");
    frame->Update();
    if (std::getenv("BLOCKS_SCREENSHOT")) {
        check(apply->IsShownOnScreen() && place->IsShownOnScreen() &&
                  apply->GetScreenRect().GetBottom() <= frame->GetScreenRect().GetBottom() &&
                  place->GetScreenRect().GetBottom() <= panel->GetScreenRect().GetBottom(),
              "Primary actions clipped at constrained size");
        auto* floating = wxGetTopLevelParent(panel);
        floating->Raise();
        wxYield();
        auto* create = wxDynamicCast(wxWindow::FindWindowByName("kicad.blocks.create", panel), wxButton);
        check(create && create->GetSize().x >= create->GetTextExtent(create->GetLabelText()).x + panel->FromDIP(52)
              && create->GetScreenRect().GetRight() < place->GetScreenRect().GetLeft(), "Create action clipped");
        capture_window(panel, "-tree");
        choose("kicad.blocks.view", 0);
        wxYield();
        wxMilliSleep(150);
        wxYield();
        check(names->IsShownOnScreen() && libraries->IsShownOnScreen() && !records->IsShownOnScreen(),
              "Could not restore the browser columns");
        capture_window(panel, "");
        floating->Lower();
        frame->Raise();
        auto* pages = wxDynamicCast(source->GetParent(), wxNotebook);
        check(pages && pages->GetPageText(0).Contains("X1"), "Instance reference invisible in Properties");
        const auto initial_size = frame->GetSize();
        frame->SetSize(frame->FromDIP(480), initial_size.y);
        pages->SetSelection(1);
        wxYield();
        wxMilliSleep(100);
        wxYield();
        capture_window(frame, "-source");
        frame->SetSize(initial_size);
        pages->SetSelection(0);
    }
    click_button(apply);
    wait_for([&] {
        auto* current = wxDynamicCast(find("KB_PARAM_OUTPUT_VOLTAGE"), wxTextCtrl);
        return current && current->IsEnabled() && current->GetValue() == "1.8" && !apply->IsEnabled();
    }, "Saved values did not reload");
    undone = true;
    wait_for([&] {
        auto* current = wxDynamicCast(find("KB_PARAM_OUTPUT_VOLTAGE"), wxTextCtrl);
        return current && current->GetValue() == "3.3" && !apply->IsEnabled();
    }, "External field change on unchanged selection was ignored");
    notify(false);
    check(!block->IsShown() && grid->IsShown(), "Deselection left a stale form");
    check(!properties_category && properties_values.empty() && grid->GetPropertyByName("Reference") &&
              !grid->GetPropertyByName("kicad_blocks_selection"), "Properties cleanup touched unrelated fields");
    dock_manager->DetachPane(properties_panel);
    properties_panel->Hide();
    dock_manager->Update();
    check(place->IsEnabled(), "Clearing search did not restore placement");
    wxCommandEvent placeClick(wxEVT_BUTTON, place->GetId());
    place->GetEventHandler()->ProcessEvent(placeClick);
    plugin.editor(plugin.instance, nullptr);
    wxYield();
    check(!find("kicad.blocks.instance") && !selection_callback, "Properties survived reset");
    check(!properties_category && properties_values.empty() && properties_read_only.empty(),
          "Selection Properties rows survived editor reset");
    check(canvas_unsubscription_count == 1 && !canvas_input_callback,
          "Canvas input subscription survived editor reset");
    check(previews.empty(), "Preview survived reset");
    check(bar->GetMenuCount() == 0, "Menu survived reset");
    check(dock_manager->GetAllPanes().GetCount() == 0, "AUI pane remained attached after editor reset");
    check(browser_panel == nullptr,
          "Browser panel survived reset");

    plugin.editor(plugin.instance, &context);
    wxYield();
    check(!properties_category && properties_values.empty(), "Unrelated Properties contain stale block data");
    check(canvas_subscription_count == 2 && canvas_input_callback,
          "Canvas input subscription was not recreated after editor reset");
    check(bar->GetMenuCount() == 1, "Menu was not recreated after editor reset");
    auto* recreated_menu = bar->GetMenu(0);
    const int recreated_id = recreated_menu->FindItem("Browse and place blocks");
    check(recreated_id != wxNOT_FOUND, "Recreated menu is missing the browser action");
    wxCommandEvent recreate_click(wxEVT_MENU, recreated_id);
    recreated_menu->GetEventHandler()->ProcessEvent(recreate_click);
    wxYield();
    auto* recreated_panel = browser_panel;
    check(recreated_panel && recreated_panel == browser_panel && recreated_panel->IsShown(),
          "Recreated menu did not lazily create and show a new browser pane");
    check(dock_manager->GetAllPanes().GetCount() == 1,
          "Recreated browser did not create exactly one AUI pane");

    plugin.shutdown(plugin.instance);
    wxYield();
    check(!properties_category && properties_values.empty() && properties_read_only.empty(),
          "Selection Properties rows survived extension shutdown");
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
    frame->SetClientSize(std::getenv("BLOCKS_NARROW") ? wxSize(610, 520) : wxSize(1366, 900));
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
