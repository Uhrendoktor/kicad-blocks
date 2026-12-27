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
struct Browser final : wxDialog
{
    wxSearchCtrl* search;
    wxListBox* records;
    wxTextCtrl* summary;
    wxChoice *variants, *layouts;
    wxButton *open, *board, *manage, *publish, *place;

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
        center->Add(records, 2, wxEXPAND | wxRIGHT, gap);
        center->Add(summary, 3, wxEXPAND);
        body->Add(center, 1, wxEXPAND | wxLEFT | wxRIGHT, gap);

        auto* assets = row();
        variants = new wxChoice(this, wxID_ANY);
        assets->Add(variants, 1, wxALIGN_CENTER_VERTICAL);
        open = button(assets, "Open schematic", "Open the selected implementation", [this, send] {
            send("implementation",
                 variants->GetSelection() == 0 ? "" : variants->GetStringSelection().ToStdString(wxConvUTF8));
        });
        layouts = new wxChoice(this, wxID_ANY);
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

class Editor
{
    wxWeakRef<wxFrame> frame;
    wxWeakRef<Browser> browser;
    wxWeakRef<wxMenu> menu;
    std::map<std::string, wxMenuItem*> items;
    Send send;

  public:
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

    void results(const Strings& labels, int index)
    {
        if (browser)
            fill(*browser->records, labels, index);
    }

    void details(const std::string& text, const Strings& implementations, const Strings& layouts)
    {
        if (browser)
            browser->details(text, implementations, layouts);
    }

    void error(const std::string& text)
    {
        wxMessageBox(wxString::FromUTF8(text), "KiCad Blocks", wxOK | wxICON_ERROR, frame.get());
    }
};

// The GUI thread must be free to serve IPC. Execute the staged zipapp with
// separate arguments, never a shell or a network listener.
void launch(const std::string& archive, const Strings& arguments)
{
    wxString python;
    if (!wxGetEnv("KICAD_BLOCKS_PYTHON", &python))
        python = wxString::FromUTF8(BLOCKS_PYTHON);
    std::vector<std::wstring> values{python.ToStdWstring(), L"-E", wxString::FromUTF8(archive).ToStdWstring()};
    for (const auto& value : arguments)
        values.push_back(wxString::FromUTF8(value).ToStdWstring());
    std::vector<const wchar_t*> argv;
    for (const auto& value : values)
        argv.push_back(value.c_str());
    argv.push_back(nullptr);
    if (!wxExecute(argv.data(), wxEXEC_ASYNC))
        throw std::runtime_error("Cannot start the Blocks IPC interpreter");
}
} // namespace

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
    module.def("launch", &launch);
}
