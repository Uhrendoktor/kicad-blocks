/**
 * @file browser.cpp
 * @brief Native wxWidgets menu and browser for the KUA Blocks extension.
 * @details The editor frame is borrowed through KUA and tracked weakly. This file owns only the Blocks menu,
 * its menu items and the non-modal browser dialog. Embedded Python owns library records and block operations;
 * the native view receives copied display strings and sends command/value pairs back to that interpreter.
 * Actions that need KiCad IPC are handed to the separate worker by native/extension.py so the editor event
 * loop remains available to service the IPC request.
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

/**
 * @brief Replace a native list or choice's visible items with copied UTF-8 labels.
 * @details The control owns its wxString copies; no Python or model storage is retained by the widget.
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

// Use ordinary wx controls and the editor's theme. Only copy display strings
// into the view. Python owns the records and resolves selections by identity.
/**
 * @brief Non-modal native browser dialog parented to the current editor frame.
 * @details All controls and sizers are children of this dialog and follow wxWidgets ownership. The browser
 * displays labels and copied summaries only; it does not retain library records, block paths or KiCad model
 * objects. User actions are emitted through Send and handled by the owning editor's embedded-Python module.
 */
struct Browser final : wxDialog
{
    wxSearchCtrl* search;
    wxListBox* records;
    wxTextCtrl* summary;
    wxChoice *variants, *layouts;
    wxButton *open, *board, *manage, *publish, *place;

    /**
     * @brief Construct the browser controls and connect their events to the editor-thread callback.
     * @param parent Borrowed primary editor frame; wx owns the dialog as its child.
     * @param send Callback that forwards a command name and copied UTF-8 value to the Python controller.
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
     * @brief Refresh the selected block's summary and available implementation/layout labels.
     * @param text Already-formatted display text; no record or model object crosses the native view boundary.
     * @param implementations Ordered implementation labels, with the default supplied first by Python.
     * @param boards Ordered PCB-layout labels; an empty list disables the board action.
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
 * @brief Frame-scoped native host for the Blocks menu and browser.
 * @details The editor frame is borrowed and held through wxWeakRef. On successful menu-bar append, the menu
 * is owned by the wxMenuBar; this class keeps only weak references and non-owning menu-item pointers. close()
 * removes the menu before discarding those pointers and destroys the browser. The Send callback is the
 * KUA-managed route back to the editor's embedded-Python interpreter.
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
     * @brief Attach this editor's Blocks menu and retain a safe callback to its Python controller.
     * @param callback Python command handler owned by the current KUA interpreter.
     * @param commands Native menu commands as action, visible label and help-text tuples.
     * @throws std::runtime_error When the borrowed editor frame or its menu bar is unavailable.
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

    /** @brief Remove native UI resources; safe to call repeatedly and from the destructor. */
    ~Editor() { close(); }

    /**
     * @brief Destroy the browser and detach the Blocks menu without owning the editor frame.
     * @details wxWeakRef makes editor destruction observable. If the menu bar is already gone, no stale
     * native pointer is dereferenced. The menu is deleted only after it has been removed from the bar.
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
     * @brief Show or raise the existing non-modal browser for this editor.
     * @return The current search query, allowing Python to refresh the list without resetting user input.
     * @throws std::runtime_error When the editor frame has already been destroyed.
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
     * @brief Update native menu enablement from a copied selection summary.
     * @param count Number of selected items on the active editor.
     * @param symbols Number of those items that are schematic symbols.
     * @param sheet True only for a single selected hierarchical sheet symbol.
     * @details This changes availability only; it does not execute editor operations or retain selection items.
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

    /** @brief Replace visible browser results and select the supplied zero-based row when valid. */
    void results(const Strings& labels, int index)
    {
        if (browser)
            fill(*browser->records, labels, index);
    }

    /** @brief Forward copied block details to the browser if it is still alive. */
    void details(const std::string& text, const Strings& implementations, const Strings& layouts)
    {
        if (browser)
            browser->details(text, implementations, layouts);
    }

    /** @brief Display a user-facing error with this editor as the transient parent when still available. */
    void error(const std::string& text)
    {
        wxMessageBox(wxString::FromUTF8(text), "KiCad Blocks", wxOK | wxICON_ERROR, frame.get());
    }
};

} // namespace

/**
 * @brief Register the editor-scoped native UI class in the embedded Python module.
 * @param module KUA's module for this extension interpreter.
 * @details Python owns the Editor wrapper and calls close() from its editor-reset and shutdown handlers.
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
