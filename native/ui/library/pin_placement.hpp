#pragma once

#include <wx/dcbuffer.h>
#include <cmath>

namespace
{
// Unit-local symbol coordinates in mm, with Y increasing upwards. The
// underlying catalog writer still checks identity and revision at save time.
using PinContext = std::vector<std::tuple<std::string, std::string, double, double, double, double, bool>>;

class PinPlacement final : public wxPanel
{
    PinContext pins;
    wxTextCtrl *x, *y, *angle, *length;
    double radiusX = 5.08, radiusY = 3.81;
    static constexpr double step = 1.27;
    bool moving = false;
    wxPoint offset;

    double scale() const
    {
        const auto size = GetClientSize();
        return std::max(0.001, std::min((size.x - FromDIP(56)) / (2 * radiusX),
                                       (size.y - FromDIP(52)) / (2 * radiusY)));
    }

    wxPoint origin() const { return {GetClientSize().x / 2, GetClientSize().y / 2}; }

    wxPoint screen(double px, double py) const
    {
        auto coord = [](double v) { return static_cast<int>(std::round(std::clamp(v, -1e5, 1e5))); };
        return origin() + wxPoint(coord(px * scale()), coord(-py * scale()));
    }

    static double read(wxTextCtrl* field)
    {
        double n = 0;
        return field->GetValue().ToCDouble(&n) && std::isfinite(n) ? n : 0.;
    }

    void move(wxPoint mouse)
    {
        auto delta = mouse - offset - origin();
        auto write = [this](wxTextCtrl* control, int v) {
            double mm = step * std::round(v / (step * scale()));
            control->ChangeValue(wxString::FromCDouble(mm, 2));
        };
        write(x, delta.x);
        write(y, -delta.y);
        Refresh(false);
    }

    void paint(wxPaintEvent&)
    {
        wxAutoBufferedPaintDC dc(this);
        dc.SetBackground(wxBrush(wxSystemSettings::GetColour(wxSYS_COLOUR_WINDOW)));
        dc.Clear();
        const int w = GetClientSize().x, h = GetClientSize().y;
        const auto zero = origin();
        dc.SetPen(wxPen(wxSystemSettings::GetColour(wxSYS_COLOUR_3DSHADOW)));
        const double pitch = step * scale();
        const int stride = std::max(1, static_cast<int>(std::ceil(FromDIP(8) / pitch)));
        const int nx = static_cast<int>(zero.x / (stride * pitch));
        const int ny = static_cast<int>(zero.y / (stride * pitch));
        for (int i = -nx; i <= nx; ++i)
            for (int j = -ny; j <= ny; ++j)
                dc.DrawPoint(screen(i * stride * step, j * stride * step));
        dc.DrawLine(zero.x - 6, zero.y, zero.x + 7, zero.y);
        dc.DrawLine(zero.x, zero.y - 6, zero.x, zero.y + 7);
        for (auto [number, name, px, py, degrees, size, selected] : pins) {
            if (selected) {
                px = read(x);
                py = read(y);
                degrees = read(angle);
                size = read(length);
            }
            const auto ink = wxSystemSettings::GetColour(selected ? wxSYS_COLOUR_HIGHLIGHT : wxSYS_COLOUR_WINDOWTEXT);
            const auto start = screen(px, py);
            const double radians = std::fmod(degrees, 360.) * 3.141592653589793 / 180.;
            const double dx = std::cos(radians), dy = std::sin(radians);
            const auto end = screen(px + dx * size, py + dy * size);
            dc.SetPen(wxPen(ink, FromDIP(selected ? 3 : 1)));
            dc.SetBrush(selected ? wxBrush(ink) : *wxTRANSPARENT_BRUSH);
            dc.DrawLine(start, end);
            dc.DrawCircle(start, FromDIP(selected ? 5 : 3));
            dc.SetFont(selected ? GetFont().Bold() : GetFont());
            dc.SetTextForeground(ink);
            const wxString text = wxString::FromUTF8(name);
            const auto extent = dc.GetTextExtent(text);
            const int gap = FromDIP(6);
            const int tx = dx > .5 ? gap : dx < -.5 ? -extent.x - gap : -extent.x / 2;
            const int ty = dy > .5 ? -extent.y - gap : dy < -.5 ? gap : -extent.y / 2;
            dc.DrawText(text, end + wxPoint(tx, ty));
            const wxString n = wxString::FromUTF8(number);
            const auto ne = dc.GetTextExtent(n);
            dc.DrawText(n, (start.x + end.x - ne.x) / 2 + (std::abs(dy) > .5 ? ne.x + gap : 0),
                        (start.y + end.y) / 2 - ne.y - FromDIP(2));
        }
    }

  public:
    PinPlacement(wxWindow* parent, const PinContext& context, wxTextCtrl* xField, wxTextCtrl* yField,
                 wxTextCtrl* rotation, wxTextCtrl* pinLength)
        : wxPanel(parent, wxID_ANY, wxDefaultPosition, wxDefaultSize, wxBORDER_SIMPLE),
          pins(context), x(xField), y(yField), angle(rotation), length(pinLength)
    {
        SetName("kicad.blocks.pin-position");
        SetToolTip("Click or drag the highlighted pin on a 1.27 mm grid. R rotates it. Arrow keys move it.");
        SetMinSize(FromDIP(wxSize(280, 212)));
        SetBackgroundStyle(wxBG_STYLE_PAINT);
        SetCursor(wxCursor(wxCURSOR_CROSS));
        for (const auto& pin : pins) {
            radiusX = std::max(radiusX, std::abs(std::get<2>(pin)) + step);
            radiusY = std::max(radiusY, std::abs(std::get<3>(pin)) + step);
        }
        for (auto* field : {x, y, angle, length})
            field->Bind(wxEVT_TEXT, [this](wxCommandEvent& e) { Refresh(false); e.Skip(); });
        Bind(wxEVT_PAINT, &PinPlacement::paint, this);
        Bind(wxEVT_LEFT_DOWN, [this](wxMouseEvent& e) {
            SetFocus();
            auto delta = e.GetPosition() - screen(read(x), read(y));
            offset = std::abs(delta.x) <= FromDIP(9) && std::abs(delta.y) <= FromDIP(9) ? delta : wxPoint();
            moving = true;
            CaptureMouse();
            move(e.GetPosition());
        });
        Bind(wxEVT_MOTION, [this](wxMouseEvent& e) {
            if (moving && e.LeftIsDown())
                move(e.GetPosition());
        });
        Bind(wxEVT_LEFT_UP, [this](wxMouseEvent& e) {
            if (moving)
                move(e.GetPosition());
            moving = false;
            if (HasCapture())
                ReleaseMouse();
        });
        Bind(wxEVT_MOUSE_CAPTURE_LOST, [this](wxMouseCaptureLostEvent&) { moving = false; });
        Bind(wxEVT_CHAR_HOOK, [this](wxKeyEvent& e) {
            int dx = 0, dy = 0;
            switch (e.GetKeyCode()) {
            case WXK_LEFT: --dx; break;
            case WXK_RIGHT: ++dx; break;
            case WXK_UP: ++dy; break;
            case WXK_DOWN: --dy; break;
            case 'R': angle->SetValue(wxString::Format("%d", int(std::fmod(read(angle) + 90, 360)))); return;
            default: e.Skip(); return;
            }
            x->SetValue(wxString::FromCDouble(read(x) + dx * step));
            y->SetValue(wxString::FromCDouble(read(y) + dy * step));
        });
    }
};
} // namespace
