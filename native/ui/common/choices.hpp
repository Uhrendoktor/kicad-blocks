#pragma once

namespace
{
/**
 * @brief Replace a native list or choice's entries and apply a valid selection.
 *
 * @details wxNOT_FOUND explicitly clears the selection. A stale index from a
 * previously displayed result set is never passed through to wxWidgets.
 */
void fill(wxItemContainer& list, const Strings& labels, int selected = 0)
{
    wxArrayString items;
    for (const auto& label : labels)
        items.Add(wxString::FromUTF8(label));
    list.Set(items);

    if (selected >= 0 && selected < static_cast<int>(items.size()))
        list.SetSelection(selected);
    else
        list.SetSelection(wxNOT_FOUND);
}
} // namespace
