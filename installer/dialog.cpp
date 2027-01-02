// An out-of-process wx dialog. The IPC launcher owns no editor functionality.
#include <wx/wx.h>
#include <wx/statline.h>

class SetupApp final : public wxApp
{
  public:
    bool OnInit() override { return true; }
};

wxIMPLEMENT_APP_NO_MAIN(SetupApp);

int main(int argc, char** argv)
{
    if (argc < 3 || !wxEntryStart(argc, argv) || !wxTheApp->CallOnInit())
        return 1;
    const wxString mode = wxString::FromUTF8(argv[1]);
    const wxString text = wxString::FromUTF8(argv[2]);
    int result = 0;
    if (mode == "choose" && argc == 5) {
        const wxString installed = wxString::FromUTF8(argv[3]);
        wxDialog dialog(nullptr, wxID_ANY, "KiCad Blocks Setup");
        auto* body = new wxBoxSizer(wxVERTICAL);
        const int gap = dialog.FromDIP(12);
        auto line = [&](const wxString& value, bool heading = false) {
            auto* label = new wxStaticText(&dialog, wxID_ANY, {});
            label->SetLabelText(value);
            if (heading)
                label->SetFont(label->GetFont().Bold().Larger());
            label->Wrap(dialog.FromDIP(435));
            body->Add(label, 0, wxLEFT | wxRIGHT | wxTOP, gap);
        };
        line("KiCad Blocks  " + text, true);
        line(wxString::FromUTF8(argv[4]));
        if (!installed.empty())
            line(installed == "Installed" ? "Already installed" : "Installed version  " + installed);
        line("Save your work. After choosing an action, close all KiCad windows. "
             "Approve the system prompt and wait for confirmation before reopening KiCad.");
        body->Add(new wxStaticLine(&dialog), 0, wxEXPAND | wxALL, gap);
        auto* buttons = new wxBoxSizer(wxHORIZONTAL);
        if (!installed.empty()) {
            auto* remove = new wxButton(&dialog, wxID_REMOVE, wxString::FromUTF8("Uninstall…"));
            remove->Bind(wxEVT_BUTTON, [&](wxCommandEvent&) {
                if (wxMessageBox("Remove KiCad Blocks? Your libraries and shared KUA proxies will stay installed.",
                                 "Uninstall KiCad Blocks", wxYES_NO | wxNO_DEFAULT | wxICON_QUESTION, &dialog) == wxYES)
                    dialog.EndModal(wxID_REMOVE);
            });
            buttons->Add(remove);
        }
        buttons->AddStretchSpacer();
        buttons->Add(new wxButton(&dialog, wxID_CANCEL), 0, wxRIGHT, gap);
        buttons->Add(new wxButton(&dialog, wxID_OK, installed.empty() ? "Install" : "Update / Repair"));
        body->Add(buttons, 0, wxEXPAND | wxLEFT | wxRIGHT | wxBOTTOM, gap);
        dialog.SetSizerAndFit(body);
        dialog.CentreOnScreen();
        const int choice = dialog.ShowModal();
        result = choice == wxID_OK ? 10 : choice == wxID_REMOVE ? 11 : 0;
    } else {
        wxMessageBox(text, "KiCad Blocks Setup", wxOK | (mode == "error" ? wxICON_ERROR : wxICON_INFORMATION));
    }
    wxTheApp->OnExit();
    wxEntryCleanup();
    return result;
}
