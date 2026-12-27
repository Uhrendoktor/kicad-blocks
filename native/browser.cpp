/**
 * @file browser.cpp
 * @brief Native wxWidgets presentation layer for the mixed KUA Blocks plugin.
 *
 * This file owns only the editor-facing menu and browser controls. Controls
 * exchange copied UTF-8 display values and semantic action names with the
 * Python entry module; they do not own block records, manifests, revisions or
 * KiCad document objects. Python resolves those identities and dispatches
 * longer operations through the packaged one-shot IPC worker.
 *
 * Construct and use these objects on the owning KiCad editor GUI thread.
 * Send callbacks are created by native_editor::callback(), which activates
 * the correct CPython subinterpreter and becomes inert after editor reset.
 */
#include <kicad_unstable_api/kua.hpp>
#include <kicad_unstable_api/native_editor.hpp>
#include <pybind11/stl.h>

#include <wx/artprov.h>
#include <wx/button.h>
#include <wx/choice.h>
#include <wx/dialog.h>
#include <wx/dirdlg.h>
#include <wx/frame.h>
#include <wx/listbox.h>
#include <wx/menu.h>
#include <wx/msgdlg.h>
#include <wx/sizer.h>
#include <wx/srchctrl.h>
#include <wx/textctrl.h>
#include <wx/utils.h>
#include <wx/weakref.h>

#include <map>

namespace py = pybind11;
using kua::embedded_python::native_editor;

namespace
{
using Strings = std::vector<std::string>;
using Command = std::tuple<std::string, std::string, std::string>;
using Send = std::function<void(const std::string&, const std::string&)>;

/** @brief Replace a native choice/list control using copied UTF-8 labels.
 *
 * The input strings are display data only. Selection indexes are translated
 * back into Python-owned records by the entry module, never treated as
 * persistent block identities.
 */
void fill(wxItemContainer& list, const Strings& labels, int selected = 0)
{
    wxArrayString items;
    for (const auto& label : labels)
        items.Add(wxString::FromUTF8(label));
    list.Set(items);
    if (!items.empty())
        list.SetSelection(selected);
}

/**
 * @brief Model-free browser dialog parented to one live KiCad editor frame.
 *
 * The dialog owns its wxWidgets controls, but no catalog data. Every event
 * sends a semantic command and copied text to Python. Python remains the
 * source of truth for filtering, record identity, variants and PCB layouts.
 */
struct Browser final : wxDialog
{
    wxSearchCtrl* search;
    wxListBox* records;
    wxTextCtrl* summary;
    wxChoice *variants, *layouts;
    wxButton *open, *board, *manage, *publish, *place;

    /**
     * @brief Construct the model-free catalog browser.
     * @param parent Owning editor frame; the dialog is a child of this frame.
     * @param send GUI-thread callback into the owning Python plugin interpreter.
     */
    Browser(wxFrame* parent, const Send& send)
        : wxDialog(parent, wxID_ANY, "Functional Block Library", wxDefaultPosition, wxDefaultSize,
                   wxDEFAULT_DIALOG_STYLE | wxRESIZE_BORDER)
    {
        const auto gap = FromDIP(8);
        auto* body = new wxBoxSizer(wxVERTICAL);
        auto row = [&] {
            auto* s = new wxBoxSizer(wxHORIZONTAL);
            body->Add(s, 0, wxEXPAND | wxALL, gap);
            return s;
        };
        auto button = [&](wxSizer* s, const char* text, const char* tip, auto click) {
            auto* b = new wxButton(this, wxID_ANY, text);
            b->SetToolTip(tip);
            b->Bind(wxEVT_BUTTON, [click](wxCommandEvent&) { click(); });
            s->Add(b, 0, wxLEFT | wxALIGN_CENTER_VERTICAL, gap);
            return b;
        };
        auto* tools = row();
        search = new wxSearchCtrl(this, wxID_ANY);
        search->SetDescriptiveText("Search blocks, pins, parameters and layouts");
        search->Bind(wxEVT_TEXT, [send](wxCommandEvent& e) { send("search", e.GetString().ToStdString(wxConvUTF8)); });
        tools->Add(search, 1, wxALIGN_CENTER_VERTICAL);
        button(tools, "Add library", "Register a folder of functional blocks", [this, send] {
            wxDirDialog dialog(this, "Add block library", {}, wxDD_DIR_MUST_EXIST);
            if (dialog.ShowModal() == wxID_OK)
                send("add-library", dialog.GetPath().ToStdString(wxConvUTF8));
        });
        button(tools, "Refresh", "Reload all registered libraries", [send] { send("refresh", ""); });

        auto* center = new wxBoxSizer(wxHORIZONTAL);
        records = new wxListBox(this, wxID_ANY);
        records->Bind(wxEVT_LISTBOX, [send](wxCommandEvent& e) { send("select", std::to_string(e.GetSelection())); });
        summary = new wxTextCtrl(this, wxID_ANY, {}, wxDefaultPosition, wxDefaultSize, wxTE_MULTILINE | wxTE_READONLY);
        summary->SetMargins(gap, gap);
        center->Add(records, 2, wxEXPAND | wxRIGHT, gap);
        center->Add(summary, 3, wxEXPAND);
        body->Add(center, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto* assets = row();
        variants = new wxChoice(this, wxID_ANY);
        variants->SetToolTip("Circuit implementation to open");
        assets->Add(variants, 1, wxALIGN_CENTER_VERTICAL);
        open = button(assets, "Open schematic", "Open the selected implementation", [this, send] {
            send("implementation",
                 variants->GetSelection() == 0 ? "" : variants->GetStringSelection().ToStdString(wxConvUTF8));
        });
        layouts = new wxChoice(this, wxID_ANY);
        layouts->SetToolTip("Stored PCB layout to open");
        assets->Add(layouts, 1, wxALIGN_CENTER_VERTICAL | wxLEFT, gap);
        board = button(assets, "Open PCB", "Open the selected stored layout",
                       [this, send] { send("layout", std::to_string(layouts->GetSelection())); });
        auto* actions = row();
        manage = button(actions, "Preview and manage",
                        "Preview this block and edit implementations, profiles and PCB layouts",
                        [send] { send("manage-block", ""); });
        publish = button(actions, "Publish", "Publish changes and refresh compatible instances",
                         [send] { send("publish", ""); });
        actions->AddStretchSpacer();
        place = button(actions, "Place block", "Register the facade and place it in Eeschema",
                       [send] { send("place", ""); });
        place->SetBitmap(wxArtProvider::GetBitmap(wxART_PLUS, wxART_BUTTON));
        SetSizer(body);
        auto minimum = body->CalcMin();
        minimum.IncTo(FromDIP(wxSize(560, 330)));
        SetMinClientSize(minimum);
        const auto screen = wxGetClientDisplayRect();
        auto size = FromDIP(wxSize(810, 535));
        size.DecTo(screen.GetSize());
        SetSize(size);
        CentreOnParent();
    }

    /**
     * @brief Render a copied block summary and its available open/publish choices.
     * @param text Display-only summary composed by Python from the selected record.
     * @param implementations Default implementation first, then named variants.
     * @param boards Display names for the block's stored PCB layouts.
     *
     * Empty choice lists disable their associated actions. The native dialog
     * does not resolve a variant or layout path itself.
     */
    void details(const std::string& text, const Strings& implementations, const Strings& boards)
    {
        summary->ChangeValue(wxString::FromUTF8(text));
        fill(*variants, implementations);
        fill(*layouts, boards.empty() ? Strings{"No PCB layout"} : boards);
        variants->Enable(!implementations.empty());
        layouts->Enable(!boards.empty());
        open->Enable(!implementations.empty());
        board->Enable(!boards.empty());
        manage->Enable(!implementations.empty());
        place->Enable(!implementations.empty());
        publish->Enable(!implementations.empty());
    }
};

/**
 * @brief Own the per-editor Blocks menu and the optional model-free browser.
 *
 * The editor frame, menu and browser may be destroyed by KiCad or wxWidgets
 * independently; weak references prevent the plugin from treating a stale
 * native pointer as live. The menu is transferred to the frame's menu bar
 * after Append succeeds. close() detaches and deletes it when still attached.
 *
 * All methods are GUI-thread-only. send is a lifecycle-aware callback into the
 * active subinterpreter, not a retained pybind11 function or a worker-thread
 * entry point.
 */
class Editor
{
    wxWeakRef<wxFrame> frame;
    wxWeakRef<Browser> browser;
    wxWeakRef<wxMenu> menu;
    std::map<std::string, wxMenuItem*> items;
    Send send;

  public:
    /**
     * @brief Attach the Blocks menu to the active editor.
     * @param callback Module-level Python command handler in this editor's
     * subinterpreter.
     * @param commands Semantic action IDs, visible labels and help text.
     * @throws std::runtime_error When the active frame or its menu bar is absent.
     */
    Editor(const py::function& callback, const std::vector<Command>& commands) : send(native_editor::callback(callback))
    {
        auto editor = native_editor::current();
        auto* window = kua::borrowed_wx_window(editor.host, editor.frame.value()).get();
        frame = wxDynamicCast(window, wxFrame);
        if (!frame || !frame->GetMenuBar())
            throw std::runtime_error("KiCad Blocks requires an editor menu bar");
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

    ~Editor() { close(); }

    /**
     * @brief Release plugin-owned browser and menu UI before editor reset.
     *
     * Browser::Destroy() is deferred by wxWidgets. The weak reference is
     * cleared immediately, so no later command can address the pending dialog.
     * Only the menu appended by this Editor is removed; the editor's menu bar
     * itself remains KiCad-owned.
     */
    void close()
    {
        if (browser) {
            browser->Destroy();
            browser = nullptr;
        }
        auto* bar = frame ? frame->GetMenuBar() : nullptr;
        if (bar && menu) {
            for (size_t i = 0; i < bar->GetMenuCount(); ++i)
                if (bar->GetMenu(i) == menu) {
                    delete bar->Remove(i);
                    break;
                }
        }
        menu = nullptr;
        items.clear();
        frame = nullptr;
    }

    /**
     * @brief Show or raise the non-modal browser and return its current query.
     * @return The search text currently displayed in the dialog.
     */
    std::string show_browser()
    {
        if (!frame)
            throw std::runtime_error("The editor closed");
        if (!browser)
            browser = new Browser(frame, send);
        browser->Show();
        browser->Raise();
        return browser->search->GetValue().ToStdString(wxConvUTF8);
    }

    /**
     * @brief Update menu enablement from a copied native selection summary.
     * @param count Number of selected items.
     * @param symbols Number of selected schematic symbols.
     * @param sheet True only for a single selected schematic sheet.
     *
     * This is presentation gating only. The worker re-reads and verifies the
     * live selection before performing any document operation.
     */
    void selection(int count, int symbols, bool sheet)
    {
        if (!frame || !menu)
            return;
        for (const auto& [key, item] : items) {
            if (key == "create-block")
                item->Enable(count == 0 || sheet);
            else if (key == "apply-multiple-pcb-layouts")
                item->Enable(count >= 2 && symbols == count);
            else if (key == "open-implementation" || key == "configure-instance" || key == "make-local-copy" ||
                     key == "synchronize-local-copy" || key == "apply-pcb-layout")
                item->Enable(count == 1 && symbols == 1);
        }
    }

    /** @brief Replace visible rows with Python-filtered display labels. */
    void results(const Strings& labels, int index)
    {
        if (browser)
            fill(*browser->records, labels, index);
    }

    /** @brief Forward the selected record's copied detail snapshot to the dialog. */
    void details(const std::string& text, const Strings& implementations, const Strings& layouts)
    {
        if (browser)
            browser->details(text, implementations, layouts);
    }

    /** @brief Display a synchronous UI-boundary error against the owning frame. */
    void error(const std::string& text)
    {
        wxMessageBox(wxString::FromUTF8(text), "KiCad Blocks", wxOK | wxICON_ERROR, frame.get());
    }
};

} // namespace

/**
 * @brief Register this plugin's native wxWidgets browser binding with pybind11.
 * @param module The dual-entry-point extension module imported in the plugin's
 * own CPython subinterpreter.
 *
 * The exported Editor object is an editor-scoped façade, not a global KiCad
 * client. The Python runtime creates one instance from on_editor_created() and
 * closes it from on_editor_reset()/shutdown().
 */
void kua_bind_plugin(py::module_& module)
{
    py::class_<Editor>(module, "Editor")
        .def(py::init<const py::function&, const std::vector<Command>&>())
        .def("show_browser", &Editor::show_browser)
        .def("selection", &Editor::selection)
        .def("results", &Editor::results)
        .def("details", &Editor::details)
        .def("error", &Editor::error)
        .def("close", &Editor::close);
}
