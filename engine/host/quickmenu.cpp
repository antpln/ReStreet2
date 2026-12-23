#include "quickmenu.hpp"
#include "quickmenu_font.hpp"

#include <algorithm>
#include <cstring>
#include <cmath>

namespace quickmenu {
namespace {

constexpr int kEntries = 10;
constexpr Command kCommands[kEntries] = {Command::resume, Command::graphics, Command::controllers, Command::online, Command::mods,
                                         Command::save,   Command::load,     Command::keys,        Command::change_keys, Command::quit};
// the program's key for the same thing, shown dim at the right end of the entry
constexpr const char *kKeys[kEntries] = {"F1", "", "F3", "", "", "F5", "F8", "", "", ""};
constexpr int kVisibleRows = 11;  // lines of the keys page shown at once; the page scrolls
constexpr int kKeysPageChars = 58;

constexpr std::uint32_t rgba(int r, int g, int b, int a) {
    return static_cast<std::uint32_t>(r) | static_cast<std::uint32_t>(g) << 8 | static_cast<std::uint32_t>(b) << 16 | static_cast<std::uint32_t>(a) << 24;
}
// The game's own menu colours: worn paper, black brush strokes, red.
constexpr std::uint32_t kPanel = rgba(218, 211, 188, 245), kFrame = rgba(150, 140, 112, 255), kTitle = rgba(168, 30, 26, 255),
                        kText = rgba(52, 49, 44, 255), kBar = rgba(20, 19, 18, 255), kBarText = rgba(244, 242, 234, 255),
                        kDim = rgba(112, 105, 90, 255), kBarDim = rgba(190, 184, 168, 255);

std::uint32_t hash(std::uint32_t x, std::uint32_t y) {
    std::uint32_t h = x * 374761393u + y * 668265263u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return h ^ (h >> 16);
}

float noise(float x, float y) {  // 0 to 1, smooth
    const int xi = static_cast<int>(std::floor(x)), yi = static_cast<int>(std::floor(y));
    float fx = x - xi, fy = y - yi;
    fx = fx * fx * (3 - 2 * fx);
    fy = fy * fy * (3 - 2 * fy);
    const auto at = [](int a, int b) { return static_cast<float>(hash(static_cast<std::uint32_t>(a), static_cast<std::uint32_t>(b)) & 0xFFFFu) / 65535.0f; };
    return (at(xi, yi) * (1 - fx) + at(xi + 1, yi) * fx) * (1 - fy) + (at(xi, yi + 1) * (1 - fx) + at(xi + 1, yi + 1) * fx) * fy;
}

std::uint32_t mix(std::uint32_t under, std::uint32_t over, float k) {
    std::uint32_t r = 0;
    for (int s = 0; s < 32; s += 8) {
        const float a = static_cast<float>((under >> s) & 255u), b = static_cast<float>((over >> s) & 255u);
        r |= static_cast<std::uint32_t>(std::clamp(a + (b - a) * k, 0.0f, 255.0f)) << s;
    }
    return r;
}

struct Canvas {
    Picture &p;
    void fill(int x, int y, int w, int h, std::uint32_t color) {
        const int x0 = std::max(0, x), y0 = std::max(0, y), x1 = std::min(p.width, x + w), y1 = std::min(p.height, y + h);
        for (int j = y0; j < y1; ++j) std::fill(p.rgba.begin() + j * p.width + x0, p.rgba.begin() + j * p.width + x1, color);
    }
    // worn paper with ragged, darker edges
    void paper(int s) {
        const float unit = 1.0f / static_cast<float>(s);
        for (int y = 0; y < p.height; ++y)
            for (int x = 0; x < p.width; ++x) {
                const float fx = x * unit, fy = y * unit;
                const float edge = static_cast<float>(std::min(std::min(x, p.width - 1 - x), std::min(y, p.height - 1 - y))) * unit;
                const float rag = noise(fx * 0.35f, fy * 0.35f) * 3.0f + noise(fx * 1.3f, fy * 1.3f) * 1.2f;
                const float streak = noise(fx * 0.5f, fy * 0.03f) * 0.6f + noise(fx * 0.06f, fy * 0.05f) * 0.4f;
                float light = 0.90f + 0.13f * streak + 0.02f * noise(fx * 3.0f, fy * 3.0f);
                if (edge < 12.0f) light -= 0.16f * (1.0f - edge / 12.0f) * (0.6f + 0.4f * noise(fx * 0.2f, fy * 0.2f));
                std::uint32_t c = kPanel;
                std::uint32_t lit = 0;
                for (int k = 0; k < 24; k += 8) lit |= static_cast<std::uint32_t>(std::clamp(((c >> k) & 255u) * light, 0.0f, 255.0f)) << k;
                const float alpha = std::clamp((edge - rag) * 0.9f, 0.0f, 1.0f);
                p.rgba[static_cast<std::size_t>(y) * p.width + x] = lit | static_cast<std::uint32_t>(alpha * 246.0f) << 24;
            }
    }
    // a brush stroke: rough long sides, fading out to the right
    void brush(int x, int y, int w, int h, std::uint32_t color, float fade = 0.35f) {
        for (int j = std::max(0, y - h / 8); j < std::min(p.height, y + h + h / 8); ++j)
            for (int i = std::max(0, x); i < std::min(p.width, x + w); ++i) {
                const float u = static_cast<float>(i - x) / static_cast<float>(w), v = static_cast<float>(j - y) / static_cast<float>(h);
                const float rough = 0.10f * (noise(i * 0.03f + 7.0f, v > 0.5f ? 3.0f : 9.0f) - 0.5f);
                float k = std::clamp((std::min(v + 0.03f, 1.03f - v) + rough) * static_cast<float>(h) * 0.5f, 0.0f, 1.0f);
                k *= std::clamp((u + 0.01f) * 60.0f, 0.0f, 1.0f);
                const float gone = std::clamp((u - (1.0f - fade)) / fade, 0.0f, 1.0f);
                k *= std::clamp(1.0f - gone * (0.9f + 0.9f * noise(u * 5.0f, j * 0.35f)), 0.0f, 1.0f);
                std::uint32_t &dst = p.rgba[static_cast<std::size_t>(j) * p.width + i];
                const std::uint32_t a = std::max(dst >> 24, static_cast<std::uint32_t>(k * 255.0f));
                dst = (mix(dst, color, k) & 0xFFFFFFu) | a << 24;
            }
    }
    // the height of a line is 8 * s as before; returns where the text ends
    static float glyph_scale(int s) { return 11.0f * s / kFontHeight; }
    static int width(int s, const std::string &line) {
        float w = 0;
        for (unsigned char c : line) w += kFontGlyphs[(c >= 32 && c <= 126 ? c : '?') - 32].width;
        return static_cast<int>(w * glyph_scale(s) + 0.5f);
    }
    void text(int x, int y, int s, const std::string &line, std::uint32_t color) {
        const float k = glyph_scale(s), top = static_cast<float>(y) + 7.2f * s - kFontBase * k;
        float left = static_cast<float>(x);
        for (unsigned char ch : line) {
            const FontGlyph &g = kFontGlyphs[(ch >= 32 && ch <= 126 ? ch : '?') - 32];
            const auto at = [&](int gx, int gy) -> float {
                if (gx < 0 || gy < 0 || gx >= g.width || gy >= kFontHeight) return 0.0f;
                const char v = g.rows[gy * g.width + gx];
                return static_cast<float>(v <= '9' ? v - '0' : v - 'a' + 10) / 15.0f;
            };
            for (int j = std::max(0, static_cast<int>(top)); j < std::min(p.height, static_cast<int>(top + kFontHeight * k) + 1); ++j)
                for (int i = std::max(0, static_cast<int>(left)); i < std::min(p.width, static_cast<int>(left + g.width * k) + 1); ++i) {
                    float cover = 0;  // the mean over the pixel (2 x 2 bilinear samples: the table is at most about twice as big)
                    for (int n = 0; n < 4; ++n) {
                        const float u = (i + 0.25f + 0.5f * (n & 1) - left) / k - 0.5f, v = (j + 0.25f + 0.5f * (n >> 1) - top) / k - 0.5f;
                        const int ui = static_cast<int>(std::floor(u)), vi = static_cast<int>(std::floor(v));
                        const float a = u - ui, b = v - vi;
                        cover += (at(ui, vi) * (1 - a) + at(ui + 1, vi) * a) * (1 - b) + (at(ui, vi + 1) * (1 - a) + at(ui + 1, vi + 1) * a) * b;
                    }
                    cover *= 0.25f;
                    if (cover <= 0.0f) continue;
                    std::uint32_t &dst = p.rgba[static_cast<std::size_t>(j) * p.width + i];
                    const std::uint32_t alpha = std::max(dst >> 24, static_cast<std::uint32_t>(cover * 255.0f));
                    dst = (mix(dst, color, cover) & 0xFFFFFFu) | alpha << 24;
                }
            left += g.width * k;
        }
    }
};

std::string entry_text(int i, const Values &, bool quit_armed) {
    switch (kCommands[i]) {
    case Command::resume: return "Resume";
    case Command::controllers: return "Controllers and players";
    case Command::save: return "Quick save";
    case Command::load: return "Quick load";
    case Command::graphics: return "Graphics";
    case Command::mods: return "Mods";
    case Command::online: return "Online";
    case Command::keys: return "Show keys";
    case Command::change_keys: return "Change keys";
    case Command::quit: return quit_armed ? "Really quit?  Enter / Cross again" : "Quit the game";
    default: return "";
    }
}

}  // namespace

int Menu::count() const { return page_ == Page::keys ? key_rows_ + 2 : page_ == Page::controllers ? 1 : page_ == Page::graphics ? graphics_rows_ + 1 : kEntries; }

void Menu::show_graphics(int rows) {
    main_selected_ = page_ == Page::main ? selected_ : main_selected_;
    page_ = Page::graphics;
    graphics_rows_ = rows;
    capturing_ = false;
    selected_ = 0;
}

void Menu::set_rows(int rows) {
    graphics_rows_ = rows;
    selected_ = std::min(selected_, rows);  // (row `rows` is Back)
}

void Menu::show_controllers() {
    main_selected_ = page_ == Page::main ? selected_ : main_selected_;
    page_ = Page::controllers;
    capturing_ = false;
    selected_ = 0;
}

void Menu::fit() {
    const int shown = std::min(key_rows_, kVisibleRows);
    if (selected_ < key_rows_) {
        if (selected_ < top_) top_ = selected_;
        if (selected_ >= top_ + shown) top_ = selected_ - shown + 1;
    }
    top_ = std::clamp(top_, 0, std::max(0, key_rows_ - shown));
}

bool Menu::back() {
    if (page_ == Page::main) return false;
    page_ = Page::main;
    selected_ = main_selected_;
    capturing_ = false;
    defaults_armed_ = false;
    return true;
}

void Menu::open() {
    open_ = true;
    quit_armed_ = false;
    page_ = Page::main;
    capturing_ = false;
    defaults_armed_ = false;
    top_ = 0;
    selected_ = 0;  // always starts on Resume, so a second press of the key that opened it gives the game back
}

void Menu::move(int delta) {
    quit_armed_ = false;
    defaults_armed_ = false;
    const int n = count();
    selected_ = (selected_ + delta % n + n) % n;
    if (page_ == Page::keys) fit();
}

Command Menu::choose() {
    if (page_ == Page::graphics) {
        if (selected_ < graphics_rows_) return Command::graphics_row;
        back();
        return Command::none;
    }
    if (page_ == Page::controllers) return Command::none;  // (the window hands each controller's buttons to the page itself)
    if (page_ == Page::keys) {
        if (selected_ < key_rows_) {
            capturing_ = true;
            return Command::key_edit;
        }
        if (selected_ == key_rows_) {
            if (!defaults_armed_) {
                defaults_armed_ = true;  // asks once
                return Command::none;
            }
            defaults_armed_ = false;
            return Command::key_defaults;
        }
        back();
        return Command::none;
    }
    const Command c = kCommands[selected_];
    if (c == Command::graphics || c == Command::mods || c == Command::online) return c;  // (the window opens the page: it knows how many rows there are)
    if (c == Command::controllers) {
        show_controllers();
        return c;
    }
    if (c == Command::change_keys) {
        main_selected_ = selected_;
        page_ = Page::keys;
        selected_ = 0;
        top_ = 0;
        capturing_ = false;
        defaults_armed_ = false;
        return c;
    }
    if (c != Command::quit) return c;
    if (quit_armed_) return c;
    quit_armed_ = true;  // asks once
    return Command::none;
}

Command Menu::side() const {
    return page_ == Page::graphics && selected_ < graphics_rows_ ? Command::graphics_row : Command::none;
}

bool Menu::select_at(int x, int y) {
    if (page_ == Page::controllers) return false;
    if (page_ == Page::graphics) {
        if (entry_h_ <= 0 || x < entry_x_ || x >= entry_x_ + entry_w_ || y < entry_y_ || y >= entry_y_ + (graphics_rows_ + 1) * entry_h_) return false;
        selected_ = (y - entry_y_) / entry_h_;
        return true;
    }
    if (page_ == Page::keys) {
        if (capturing_ || entry_h_ <= 0 || x < entry_x_ || x >= entry_x_ + entry_w_) return false;
        int now = -1;
        if (y >= rows_y_ && y < rows_y_ + keys_shown_ * entry_h_) now = top_ + (y - rows_y_) / entry_h_;
        else if (y >= footer_y_ && y < footer_y_ + 2 * entry_h_) now = key_rows_ + (y - footer_y_) / entry_h_;
        if (now < 0) return false;
        if (now != selected_) defaults_armed_ = false;
        selected_ = now;
        return true;
    }
    if (entry_h_ <= 0 || x < entry_x_ || x >= entry_x_ + entry_w_ || y < entry_y_ || y >= entry_y_ + kEntries * entry_h_) return false;
    const int now = (y - entry_y_) / entry_h_;
    if (now != selected_) quit_armed_ = false;
    selected_ = now;
    return true;
}

void Menu::draw_keys(int window_width, int window_height, const Values &values, Picture &out) {
    static const std::string kTitleText = "Change keys - the game waits", kHint = "Enter / click: change a key     Esc / Circle: back",
                             kFixed = "Not usable: F1 F2 F3 F5 F8 F9 F10 F11 (the program's)", kCapture = "Press a key or mouse button... (Esc: cancel)";
    key_rows_ = static_cast<int>(values.key_rows.size());
    fit();
    const int n = key_rows_, shown = std::min(n, kVisibleRows);
    keys_shown_ = shown;
    const int pad = 8, bar_h = 12, bar_pad = 5, label_chars = 18, keys_chars = 30;
    const int units_w = 2 * pad + 2 * bar_pad + kKeysPageChars * 6;
    const int units_h = pad + 8 + 12 + shown * bar_h + 3 + 2 * bar_h + 11 + 12 + 12 + 8 + pad;
    const int s = std::clamp(std::min(window_height * 4 / 5 / units_h, window_width * 23 / 25 / units_w), 1, 6);
    out.width = units_w * s;
    out.height = units_h * s;
    out.x = std::max(0, (window_width - out.width) / 2);
    out.y = std::max(0, (window_height - out.height) / 2);
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, kPanel);
    Canvas c{out};
    c.paper(s);
    const auto fit_text = [](const std::string &t, std::size_t max) { return t.size() <= max ? t : t.substr(0, max - 3) + "..."; };
    const int text_x = (pad + bar_pad) * s, inner_w = out.width - 2 * pad * s;
    int y = pad * s;
    c.text(text_x, y, s, kTitleText, kTitle);
    if (n > shown) {
        const std::string where = std::to_string(top_ + 1) + "-" + std::to_string(top_ + shown) + " of " + std::to_string(n);
        c.text(out.width - text_x - Canvas::width(s, where), y, s, where, kDim);
    }
    y += 8 * s + 6 * s;
    c.fill(pad * s, y, inner_w, std::max(1, s / 2), kFrame);
    y += 6 * s;
    entry_x_ = out.x + pad * s;
    entry_w_ = inner_w;
    entry_h_ = bar_h * s;
    rows_y_ = out.y + y;
    const auto line = [&](int index, const std::string &left, const std::string &right) {
        const bool lit = index == selected_;
        if (lit) c.brush(pad * s, y, inner_w, bar_h * s, kBar, 0.06f);
        const std::uint32_t color = lit ? kBarText : kText;
        c.text(text_x, y + 2 * s, s, left, color);
        if (!right.empty()) c.text(text_x + (label_chars + 1) * 6 * s, y + 2 * s, s, fit_text(right, keys_chars), color);
        y += bar_h * s;
    };
    for (int r = 0; r < shown; ++r) {
        const int index = top_ + r;
        const Values::KeyRow &row = values.key_rows[index];
        if (index == selected_ && capturing_) line(index, kCapture, "");
        else line(index, row.label, row.keys);
    }
    y += 3 * s;
    footer_y_ = out.y + y;
    line(n, defaults_armed_ ? "Really put back the default keys?  Enter / Cross again" : "Put back the default keys", "");
    line(n + 1, "Back", "");
    y += 5 * s;
    c.fill(pad * s, y, inner_w, std::max(1, s / 2), kFrame);
    y += 6 * s;
    c.text(text_x, y, s, fit_text(values.key_note, kKeysPageChars), kTitle);
    y += 12 * s;
    c.text(text_x, y, s, kHint, kDim);
    y += 12 * s;
    c.text(text_x, y, s, kFixed, kDim);
}

namespace {

// A controller of about 30 x 20 font pixels: the body in the player's colour, sticks and buttons where this family has them.
// families as in controllers.hpp: 0 PlayStation, 1 Xbox, 2 Nintendo, 3 Steam, 4 keyboard, 5 other
void draw_pad(Canvas &c, int x, int y, int s, int family, std::uint32_t body, std::uint32_t dark) {
    const auto box = [&](int bx, int by, int w, int h, std::uint32_t color) { c.fill(x + bx * s, y + by * s, w * s, h * s, color); };
    if (family == 4) {
        box(1, 4, 28, 13, body);
        for (int row = 0; row < 3; ++row)
            for (int k = 0; k < 8; ++k) box(3 + k * 3, 6 + row * 3, 2, 2, dark);
        box(8, 15, 13, 1, dark);
        return;
    }
    box(4, 3, 22, 11, body);
    box(6, 2, 5, 1, body);   // shoulder buttons
    box(19, 2, 5, 1, body);
    box(2, 5, 4, 10, body);  // grips
    box(24, 5, 4, 10, body);
    box(1, 9, 4, 8, body);
    box(25, 9, 4, 8, body);
    if (family == 0) box(1, 14, 3, 5, body), box(26, 14, 3, 5, body);  // long grips
    const auto stick = [&](int sx, int sy) {
        box(sx, sy + 1, 4, 2, dark);
        box(sx + 1, sy, 2, 4, dark);
    };
    const auto cross = [&](int dx, int dy) {
        box(dx, dy + 1, 5, 1, dark);
        box(dx + 2, dy - 1, 1, 5, dark);
    };
    const int face_x = 20, face_y = 6;
    box(face_x + 1, face_y - 2, 2, 1, dark);
    box(face_x - 1, face_y, 1, 2, dark);
    box(face_x + 4, face_y, 1, 2, dark);
    box(face_x + 1, face_y + 3, 2, 1, dark);
    if (family == 0) {
        cross(5, 6);
        box(12, 4, 6, 4, dark);  // touch pad
        stick(9, 9);
        stick(17, 9);
    } else if (family == 3) {
        cross(4, 6);
        box(10, 4, 10, 6, dark);  // screen
        stick(6, 10);
        stick(19, 10);
    } else {
        stick(5, 5);
        cross(9, 10);
        stick(16, 9);
        if (family == 1) box(14, 4, 2, 2, dark);                          // the logo button
        if (family == 2) box(11, 4, 2, 1, dark), box(17, 4, 2, 1, dark);  // - and +
    }
}

}  // namespace

void Menu::draw_graphics(int window_width, int window_height, const Values &values, Picture &out) {
    const int pad = 10, row_h = 14, rows = static_cast<int>(values.choices.size()) + 1;
    const int units_w = 320, units_h = pad + 20 + rows * row_h + 8 + 12 + 14 + pad;
    const int s = std::clamp(std::min(window_height * 9 / 10 / units_h, window_width * 19 / 20 / units_w), 1, 6);
    out.width = units_w * s;
    out.height = units_h * s;
    out.x = std::max(0, (window_width - out.width) / 2);
    out.y = std::max(0, (window_height - out.height) / 2);
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, 0);
    Canvas c{out};
    c.paper(s);
    int y = pad * s;
    c.brush(pad * s - 2 * s, y, units_w * s * 2 / 5, 13 * s, kBar, 0.3f);
    c.text((pad + 4) * s, y + 2 * s, s, values.choices_title, kBarText);
    y += 20 * s;
    entry_x_ = out.x + pad * s;
    entry_w_ = out.width - 2 * pad * s;
    entry_h_ = row_h * s;
    entry_y_ = out.y + y;
    for (int i = 0; i < rows; ++i) {
        const bool lit = i == selected_, last = i == rows - 1;
        if (lit) c.brush(pad * s, y, entry_w_, row_h * s, kBar, 0.06f);
        const std::uint32_t color = lit ? kBarText : kText;
        c.text((pad + 6) * s, y + 3 * s, s, last ? "Back" : values.choices[i].label, color);
        if (!last) {
            const std::string v = lit && !values.choices_act ? "< " + values.choices[i].value + " >" : values.choices[i].value;
            c.text(out.width - (pad + 24) * s - Canvas::width(s, v), y + 3 * s, s, v, lit ? kBarText : kTitle);
        }
        y += row_h * s;
    }
    y += 8 * s;
    if (selected_ < static_cast<int>(values.choices.size())) c.text((pad + 6) * s, y, s, values.choices[selected_].note, kDim);
    y += 12 * s;
    c.text((pad + 6) * s, y, s, values.choices_act ? "Enter / Cross: choose     Circle / Esc: back     Start: done"
                                                   : "Left / Right: change     Circle / Esc: back     Start: done", kDim);
}

void Menu::draw_controllers(int window_width, int window_height, const Values &values, Picture &out) {
    static const std::string kTitleText = "Controllers - press a button to see which one it is", kHint = "Start (Options, Menu, +), Enter or Esc: done";
    const int pad = 8, row_h = 26, chars = 58, rows = static_cast<int>(values.seats.size());
    std::string waiting;
    for (const std::string &w : values.waiting) waiting += (waiting.empty() ? "Not playing: " : ", ") + w;
    const int units_w = 2 * pad + chars * 6, units_h = pad + 8 + 12 + rows * row_h + 6 + 12 + 12 + 11 + 8 + pad;
    const int s = std::clamp(std::min(window_height * 9 / 10 / units_h, window_width * 19 / 20 / units_w), 1, 6);
    out.width = units_w * s;
    out.height = units_h * s;
    out.x = std::max(0, (window_width - out.width) / 2);
    out.y = std::max(0, (window_height - out.height) / 2);
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, kPanel);
    entry_h_ = 0;
    Canvas c{out};
    c.paper(s);
    const auto fit_text = [](const std::string &t, std::size_t max) { return t.size() <= max ? t : t.substr(0, max - 3) + "..."; };
    int y = pad * s;
    c.text(pad * s, y, s, kTitleText, kTitle);
    y += 14 * s;
    c.fill(pad * s, y, out.width - 2 * pad * s, std::max(1, s / 2), kFrame);
    y += 6 * s;
    for (int i = 0; i < rows; ++i) {
        const Values::SeatRow &row = values.seats[i];
        const std::uint32_t color = rgba(row.r, row.g, row.b, 255), dim = rgba(row.r / 3 + 130, row.g / 3 + 125, row.b / 3 + 110, 255);
        const bool empty = row.names.empty();
        if (row.lit) c.brush(pad * s, y, out.width - 2 * pad * s, (row_h - 2) * s, kBar, 0.2f);
        c.fill(pad * s, y, 3 * s, (row_h - 2) * s, empty ? dim : color);
        c.text((pad + 7) * s, y + 5 * s, 2 * s, "P" + std::to_string(i + 1), empty ? dim : color);
        if (!empty) draw_pad(c, (pad + 36) * s, y + 2 * s, s, row.family, color, kBar);
        const int text_x = (pad + 74) * s;
        const std::size_t room = static_cast<std::size_t>(chars - 13);
        if (empty) {
            c.text(text_x, y + 8 * s, s, fit_text(row.hint, room), kDim);
        } else {
            std::string name = row.names[0];
            for (std::size_t n = 1; n < row.names.size(); ++n) name += " + " + row.names[n];
            c.text(text_x, y + 3 * s, s, fit_text(name, room), row.lit ? kBarText : kText);
            c.text(text_x, y + 14 * s, s, fit_text(row.hint, room), row.lit ? kBarDim : kDim);
        }
        y += row_h * s;
    }
    y += 6 * s;
    c.text(pad * s, y, s, fit_text(waiting, chars), kTitle);
    y += 12 * s;
    c.text(pad * s, y, s, fit_text(waiting.empty() ? "" : values.join_hint, chars), kDim);
    y += 12 * s;
    c.fill(pad * s, y, out.width - 2 * pad * s, std::max(1, s / 2), kFrame);
    y += 8 * s;
    c.text(pad * s, y, s, kHint, kDim);
}

void Menu::draw(int window_width, int window_height, const Values &values, Picture &out) {
    if (page_ == Page::graphics) {
        draw_graphics(window_width, window_height, values, out);
        return;
    }
    if (page_ == Page::controllers) {
        draw_controllers(window_width, window_height, values, out);
        return;
    }
    if (page_ == Page::keys) {
        draw_keys(window_width, window_height, values, out);
        return;
    }
    static const std::string kTitleText = "ReStreet 2 - paused", kHint = "Enter / Cross: OK     F1 / Esc / Circle: back";
    std::string lines[kEntries];
    std::size_t chars = std::max(kTitleText.size(), kHint.size());
    for (int i = 0; i < kEntries; ++i) {
        lines[i] = entry_text(i, values, quit_armed_);
        chars = std::max(chars, lines[i].size() + 5);  // room for the dim key at the right end
    }
    // everything in font pixels first; one font pixel is `s` window pixels, as big as fits in about 80 % of the window
    const int pad = 8, bar_h = 14, bar_pad = 5;
    const int units_w = 2 * pad + 2 * bar_pad + static_cast<int>(chars) * 6;
    const int units_h = pad + 8 + 12 + kEntries * bar_h + 11 + 8 + pad;
    const int s = std::clamp(std::min(window_height * 4 / 5 / units_h, window_width * 23 / 25 / units_w), 1, 6);
    out.width = units_w * s;
    out.height = units_h * s;
    out.x = std::max(0, (window_width - out.width) / 2);
    out.y = std::max(0, (window_height - out.height) / 2);
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, kPanel);
    Canvas c{out};
    c.paper(s);
    int y = pad * s;
    c.text((pad + bar_pad) * s, y, s, kTitleText, kTitle);
    y += 8 * s + 6 * s;
    c.fill(pad * s, y, out.width - 2 * pad * s, std::max(1, s / 2), kFrame);
    y += 6 * s;
    entry_x_ = out.x + pad * s;
    entry_y_ = out.y + y;
    entry_w_ = out.width - 2 * pad * s;
    entry_h_ = bar_h * s;
    for (int i = 0; i < kEntries; ++i) {
        const bool lit = i == selected_;
        if (lit) c.brush(pad * s, y, out.width - 2 * pad * s, bar_h * s, kBar, 0.06f);
        c.text((pad + bar_pad) * s, y + 3 * s, s, lines[i], lit ? kBarText : kText);
        const std::string key = kKeys[i];
        c.text(out.width - (pad + bar_pad) * s - Canvas::width(s, key), y + 3 * s, s, key, lit ? kBarDim : kDim);
        y += bar_h * s;
    }
    y += 5 * s;
    c.fill(pad * s, y, out.width - 2 * pad * s, std::max(1, s / 2), kFrame);
    y += 6 * s;
    c.text((pad + bar_pad) * s, y, s, kHint, kDim);
}

void Menu::draw_note(int window_width, int window_height, const std::string &text, Picture &out) {
    const int pad = 5;
    const int units_w = 2 * pad + static_cast<int>(text.size()) * 6, units_h = 2 * pad + 8;
    const int s = std::clamp(std::min(window_height / 240, window_width * 9 / 10 / units_w), 1, 6);
    out.width = units_w * s;
    out.height = units_h * s;
    out.x = std::max(0, (window_width - out.width) / 2);
    out.y = std::max(0, window_height / 20);
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, kPanel);
    Canvas c{out};
    c.paper(s);
    c.text(pad * s, pad * s, s, text, kTitle);
}

void Menu::draw_stats(int window_width, int window_height, const std::string &text, Picture &out) {
    const int s = std::clamp(window_height / 300, 1, 4);
    const int pad = 3 * s;
    out.width = std::min(window_width, Canvas::width(s, text) + 2 * pad);
    out.height = 8 * s + 2 * pad;
    out.x = std::max(0, window_width - out.width - 6 * s);
    out.y = 6 * s;
    out.rgba.assign(static_cast<std::size_t>(out.width) * out.height, kPanel);
    Canvas c{out};
    c.paper(s);
    c.text(pad, pad, s, text, kTitle);
}

}  // namespace quickmenu
