#pragma once

#include <wx/clipbrd.h>
#include <wx/dataobj.h>

namespace
{
// Keep the original cells available even when native column rendering elides them.
void bind_row_tools(wxListCtrl* list)
{
    auto values = [list](long row) {
        wxArrayString cells;
        for (int i = 0; i < list->GetColumnCount(); ++i)
            cells.Add(list->GetItemText(row, i));
        return cells;
    };
    auto copy = [](const wxString& value) {
        wxClipboardLocker lock;
        if (!lock)
            return;
        wxTheClipboard->SetData(new wxTextDataObject(value));
    };
    list->Bind(wxEVT_CHAR_HOOK, [list, values, copy](wxKeyEvent& event) {
        const long row = list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED);
        if (row != wxNOT_FOUND && event.GetModifiers() == wxMOD_CMD && event.GetKeyCode() == 'C')
            copy(wxJoin(values(row), '\t', 0));
        else
            event.Skip();
    });
    list->Bind(wxEVT_CONTEXT_MENU, [list, values, copy](wxContextMenuEvent& event) {
        int flags = 0;
        const long row = event.GetPosition() == wxDefaultPosition
            ? list->GetNextItem(-1, wxLIST_NEXT_ALL, wxLIST_STATE_SELECTED)
            : list->HitTest(list->ScreenToClient(event.GetPosition()), flags);
        if (row == wxNOT_FOUND)
            return;
        list->SetItemState(row, wxLIST_STATE_SELECTED, wxLIST_STATE_SELECTED);
        // Snapshot the text before entering the native popup's event loop.
        const auto cells = values(row);
        wxMenu popup;
        popup.Append(wxID_COPY, "Copy row\tCtrl+C");
        popup.AppendSeparator();
        std::map<int, size_t> columns;
        for (size_t i = 0; i < cells.size(); ++i) {
            wxListItem heading;
            list->GetColumn(i, heading);
            auto* item = popup.Append(wxID_ANY, "Copy " + heading.GetText());
            item->Enable(!cells[i].empty());
            columns.emplace(item->GetId(), i);
        }
        const int id = list->GetPopupMenuSelectionFromUser(popup);
        if (id == wxID_COPY)
            copy(wxJoin(cells, '\t', 0));
        else if (columns.count(id))
            copy(cells[columns.at(id)]);
    });
    list->Bind(wxEVT_MOTION, [list, hint = list->GetToolTipText()](wxMouseEvent& event) {
        int flags = 0;
        const long row = list->HitTest(event.GetPosition(), flags);
        wxString tip = hint;
        if (row != wxNOT_FOUND) {
            for (int i = 0; i < list->GetColumnCount(); ++i) {
                wxRect rect;
                if (!list->GetSubItemRect(row, i, rect) || !rect.Contains(event.GetPosition()))
                    continue;
                const auto text = list->GetItemText(row, i);
                if (list->GetTextExtent(text).x + list->FromDIP(12) > list->GetColumnWidth(i) || text.Contains("\n"))
                    tip = text;
                break;
            }
        }
        if (tip != list->GetToolTipText())
            list->SetToolTip(tip);
        event.Skip();
    });
}

int table_height(size_t rows)
{
    return 40 + 25 * static_cast<int>(std::clamp<size_t>(rows, 5, 14));
}
} // namespace
