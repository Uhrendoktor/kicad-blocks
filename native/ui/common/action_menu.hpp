#pragma once

#include <wx/button.h>
#include <wx/menu.h>
#include <wx/weakref.h>

#include <algorithm>
#include <functional>
#include <map>
#include <memory>
#include <string>

namespace blocks_ui
{
// Used in both the catalog and Properties. Resolve the ID only after the
// native popup closes. Refreshing a different selection invalidates old IDs.
class ActionMenu final : public wxButton
{
    using Dispatch = std::function<void(const std::string&, const std::string&)>;
    Dispatch send;
    std::shared_ptr<wxMenu> menu;
    std::map<int, std::string> commands;

  public:
    ActionMenu(wxWindow* parent, const char* name, const char* label, const Dispatch& dispatch)
        : wxButton(parent, wxID_ANY, wxString::FromUTF8(label) + wxString::FromUTF8(" ▾"),
                   wxDefaultPosition, wxDefaultSize, wxBU_EXACTFIT), send(dispatch)
    {
        SetName(wxString::FromUTF8(name));
        const int width = GetTextExtent(GetLabelText()).x + FromDIP(26);
        SetMinSize(wxSize(std::max(FromDIP(90), width), FromDIP(32)));
        reset();
        Bind(wxEVT_BUTTON, [this](wxCommandEvent&) {
            wxWeakRef<ActionMenu> owner(this);
            const auto snapshot = menu;
            const int id = GetPopupMenuSelectionFromUser(*snapshot, 0, GetClientSize().y);
            if (owner && !owner->IsBeingDeleted() && owner->menu == snapshot)
                owner->choose(id);
        });
    }

    void reset()
    {
        menu = std::make_shared<wxMenu>();
        commands.clear();
    }

    void add(const std::string& command, const std::string& label)
    {
        auto* item = menu->Append(wxID_ANY, wxString::FromUTF8(label));
        commands.emplace(item->GetId(), command);
    }

    void separator() { menu->AppendSeparator(); }

    void enable(const std::string& command, bool enabled)
    {
        for (const auto& [id, key] : commands)
            if (key == command)
                menu->Enable(id, enabled);
    }

    const wxMenu& items() const { return *menu; }

    void choose(int id)
    {
        const auto it = commands.find(id);
        if (it == commands.end() || !menu->IsEnabled(id) || !IsEnabled())
            return;
        const auto command = it->second;
        const auto dispatch = send;
        dispatch(command, "");
    }
};
} // namespace blocks_ui
