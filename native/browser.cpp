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
 * @brief Replace a native list/choice control with copied display strings.
 *
 * The Python layer keeps the catalog objects and identity mapping. This
 * helper transfers labels only; it never stores a pointer to a Python object.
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
 * @brief Native, editor-themed view of the functional-block catalog.
 *
 * The dialog owns its wxWidgets controls and is parented to the KiCad editor
 * frame. Search, selection and button events emit plain action/value strings
 * through Send. The embedded Python layer owns catalog records, filters and
 * the selected block identity; the C++ view keeps only presentation state.
 * All construction and control updates occur on the owning GUI thread.
 */
struct Browser final : wxDialog
{
    wxSearchCtrl* search;
    wxListBox* records;
    wxTextCtrl* summary;
    wxChoice *variants, *layouts;
    wxButton *open, *board, *manage, *publish, *place;

    /**
     * @brief Build the catalog browser and connect its native controls.
     *
     * @param parent Live KiCad editor frame; wxWidgets owns the dialog through
     * this parent relationship.
     * @param send GUI-thread callback that forwards copied action/value
     * strings to the embedded Python entry point.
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
     * @brief Refresh details and available implementation/layout choices.
     *
     * The controls copy the supplied strings and enable only actions with a
     * usable choice. No library record or KiCad object is retained here.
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
 * @brief Per-editor coordinator for the Blocks menu and modeless browser.
 *
 * KiCad's menu bar owns the attached wxMenu, and the editor frame owns the
 * parented Browser dialog. This coordinator tracks them through wxWeakRef so
 * editor/frame teardown does not leave dereferenceable stale wxWidgets
 * pointers. close() destroys the browser and detaches/destroys the menu only
 * while the corresponding frame and attachment are still live. The
 * wxWidgets thread owns every method on this facade.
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
     * @brief Attach this editor's Blocks menu and bind copied events to Python.
     *
     * @param callback Embedded Python command callback. KUA adapts it to a
     * GUI-thread Send callable whose arguments are ordinary strings.
     * @param commands Stable action keys with their user-visible labels and
     * help strings.
     *
     * The current editor frame is borrowed from KUA. Its menu bar takes
     * ownership of the Blocks menu after Append succeeds; the frame also
     * owns the parented modeless browser. This object coordinates those
     * native lifetimes without owning the wxWidgets objects itself.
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

    /** @brief Remove editor-owned UI; safe to call more than once. */
    ~Editor() { close(); }

    /**
     * @brief Destroy the browser and detach the Blocks menu if still attached.
     *
     * A destroyed or already-detached frame/menu is treated as normal
     * lifecycle teardown. The weak references are cleared after cleanup.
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
     * @brief Show or raise the modeless browser and return its current query.
     *
     * Creating, showing and raising the dialog must happen on the KiCad GUI
     * thread. Repeated calls reuse the existing browser and preserve its
     * search text.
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
     * @brief Enable menu commands that match the current selection shape.
     *
     * The Python entry point passes only counts and a sheet predicate. The
     * command handler re-reads item identities from the active editor when
     * a command is dispatched.
     */
    void selection(int count, int symbols, bool sheet)
    {
        if (!frame || !menu)
            return;
        for (const auto& [key, item] : items) {
            if (key == "create-block")
                // Component selections can become blocks when their named labels are included.
                item->Enable(count == 0 || sheet || symbols > 0);
            else if (key == "apply-multiple-pcb-layouts")
                item->Enable(count >= 2 && symbols == count);
            else if (key == "open-implementation" || key == "configure-instance" || key == "make-local-copy" ||
                     key == "synchronize-local-copy" || key == "apply-pcb-layout")
                item->Enable(count == 1 && symbols == 1);
        }
    }

    /** @brief Replace browser result labels and select the requested row. */
    void results(const Strings& labels, int index)
    {
        if (browser)
            fill(*browser->records, labels, index);
    }

    /** @brief Forward copied detail/choice strings to the visible browser. */
    void details(const std::string& text, const Strings& implementations, const Strings& layouts)
    {
        if (browser)
            browser->details(text, implementations, layouts);
    }

    /**
     * @brief Present an action error on the owning editor.
     *
     * This is the last-resort UI boundary for exceptions caught by the
     * Python event handler; errors are not allowed to unwind through wx events.
     */
    void error(const std::string& text)
    {
        wxMessageBox(wxString::FromUTF8(text), "KiCad Blocks", wxOK | wxICON_ERROR, frame.get());
    }
};

} // namespace

/**
 * @brief Register the wxWidgets Editor facade in KUA's embedded Python module.
 *
 * Instances are created and released by native KUA editor lifecycle callbacks.
 * The bound methods are GUI-thread operations; long-running project IPC work
 * belongs in the separate ipc_worker.py process.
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
