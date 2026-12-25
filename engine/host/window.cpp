#ifdef PS2_PROFILE_GENERATE
extern "C" int __llvm_profile_write_file(void);
#endif
#include "window.hpp"
#include "adaptive_scale.hpp"
#include "big_stack_thread.hpp"
#include "stick_map.hpp"

#include "ps2/system.hpp"
#include "ps2/menu_link.hpp"

#ifdef _WIN32
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <psapi.h>
#include <shellapi.h>
#endif
#include <SDL.h>
#include <SDL_syswm.h>
#ifdef __APPLE__
#include <SDL_metal.h>
#include <mach/mach.h>
#endif
#ifndef _WIN32
#include <sys/resource.h>
#include <unistd.h>
#endif
#ifdef __linux__
#include <csignal>
#include <cerrno>
#include <cstring>
#include <sys/prctl.h>
#include <sys/syscall.h>
#ifdef __GLIBC__
#include <execinfo.h>
#endif
#endif

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <mutex>
#include <cmath>
#include <filesystem>
#include <functional>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>

#include "keymap.hpp"
#include "quickmenu.hpp"
#include "code_entry.hpp"
#include "lobby_link.hpp"
#include "controllers.hpp"
#include "ps2/crash.hpp"
#include "ps2/hitch.hpp"
#include "ps2/os.hpp"
#include "ps2/video.hpp"
#include "ps2/memory.hpp"
#include "stretch.hpp"
#ifdef PS2_GPU
#include "../runtime/src/gs/gpu/overlay.hpp"  // the quick menu's panel in the WebGPU present pass
#endif

int virtual_rumble_success() {
    // These sdl2-compat versions pass the SDL2 result directly to an SDL3
    // bool callback. Zero would discard the motor state and the stop event.
    SDL_version v;
    SDL_GetVersion(&v);
    return v.major == 2 && v.minor == 32 && (v.patch == 74 || v.patch == 76) ? 1 : 0;
}

namespace {

enum Button : std::uint16_t {
    kSelect = 1u << 0, kL3 = 1u << 1, kR3 = 1u << 2, kStart = 1u << 3,
    kUp = 1u << 4, kRight = 1u << 5, kDown = 1u << 6, kLeft = 1u << 7,
    kL2 = 1u << 8, kR2 = 1u << 9, kL1 = 1u << 10, kR1 = 1u << 11,
    kTriangle = 1u << 12, kCircle = 1u << 13, kCross = 1u << 14, kSquare = 1u << 15,
};

struct PadBinding {
    SDL_GameControllerButton button;
    std::uint16_t mask;
};

constexpr PadBinding kPadButtons[] = {
    {SDL_CONTROLLER_BUTTON_A, kCross},          {SDL_CONTROLLER_BUTTON_B, kCircle},
    {SDL_CONTROLLER_BUTTON_X, kSquare},         {SDL_CONTROLLER_BUTTON_Y, kTriangle},
    {SDL_CONTROLLER_BUTTON_LEFTSHOULDER, kL1},  {SDL_CONTROLLER_BUTTON_RIGHTSHOULDER, kR1},
    {SDL_CONTROLLER_BUTTON_LEFTSTICK, kL3},     {SDL_CONTROLLER_BUTTON_RIGHTSTICK, kR3},
    {SDL_CONTROLLER_BUTTON_BACK, kSelect},      {SDL_CONTROLLER_BUTTON_START, kStart},
    {SDL_CONTROLLER_BUTTON_DPAD_UP, kUp},       {SDL_CONTROLLER_BUTTON_DPAD_DOWN, kDown},
    {SDL_CONTROLLER_BUTTON_DPAD_LEFT, kLeft},   {SDL_CONTROLLER_BUTTON_DPAD_RIGHT, kRight},
};

SDL_Window *g_window = nullptr;
#ifdef __APPLE__
SDL_MetalView g_metal_view = nullptr;
#endif
SDL_Renderer *g_renderer = nullptr;
SDL_Texture *g_texture = nullptr;
SDL_AudioDeviceID g_audio = 0;
ps2sound::SoundPipe *g_pipe = nullptr;  // the game's sound: pushed by the emulation thread, played (and stretched) by the device thread, host/stretch.hpp
// the keyboard drives the first controller port along with the first game controller, a second one is player 2
// PS2_MULTITAP=1: four players (else two). PS2_KEYBOARD_PLAYER=1: the keyboard is player 1 alone and controllers start at player 2.
constexpr int kPlayers = 4;
const int g_players = std::getenv("PS2_MULTITAP") && std::strcmp(std::getenv("PS2_MULTITAP"), "1") == 0 ? kPlayers : 2;
const int g_first_pad = std::getenv("PS2_KEYBOARD_PLAYER") && std::strcmp(std::getenv("PS2_KEYBOARD_PLAYER"), "1") == 0 ? 1 : 0;
SDL_GameController *g_pads[kPlayers] = {};  // the controller of each player (seat_pads)
// Every connected controller, playing or not (F3, "Controllers and players" in the quick menu).
struct OpenPad {
    SDL_GameController *pad;
    int id;
    controllers::Model model;
    Uint32 lit_until = 0;  // its row is lit: a button of it was just pressed
    int stick = 0;         // one menu step per push
    bool back = false, start = false;
    bool resuming = true;
};
bool g_pad_focus = true;
struct PadState {
    Uint32 select_since = 0, select_tap_until = 0;
    bool combo = false;
    std::uint16_t blocked = 0;  // buttons already down when focus, mapping or player changed
    double strong = 0;
    bool weak = false;
    Uint32 sent = 0;
    bool center_left = true, center_right = true;
};
PadState g_pad_state[kPlayers];
quickmenu::Menu g_menu;
std::string g_keys_path;
std::vector<OpenPad> g_open_pads;
controllers::Seats g_seats;
int g_keyboard_seat = 0;  // the player who also has the keyboard and the mouse, -1: nobody
Uint32 g_keyboard_lit_until = 0;
bool g_page_lit = false;  // a row of the controllers page is lit, so the page must be drawn again when that ends
// PS2_PAD_LOG=1 prints every change of what the two controller ports send to the game, and every rumble request
bool g_pad_log = false;
std::uint32_t g_tex_w = 0, g_tex_h = 0;
bool g_tex_wide = false;  // the shape the SDL presenter's logical size was set for
std::uint64_t g_last = 0;
std::vector<std::uint32_t> g_pixels;
bool g_gpu_present = false;

// Where the window thread is in its own loop ("asking the system for events", "drawing") and since when. Always on: two stores per
// step. The Linux watchdog prints it when no frame comes, so a window thread that is stuck in one call names the call (docs/linux.md,
// "The window freeze").
std::atomic<const char *> g_window_stage{nullptr};
std::atomic<std::int64_t> g_window_stage_since_ns{0};
void window_stage(const char *name) {
    g_window_stage_since_ns.store(ps2::hitch::now_ns(), std::memory_order_relaxed);
    g_window_stage.store(name, std::memory_order_release);
}

// --- keyboard and mouse (host/keymap.cpp, docs/keys.md) ---
//
// Which key works which button comes from keys.ini (written with the defaults on the first start, read again when the window
// gets the focus back after the file changed). The arrow keys are the D-pad only: they used to push the left stick as well, and
// a menu that reads both moved two entries for one press.
keymap::Config g_keys = keymap::defaults();
std::filesystem::file_time_type g_keys_time{};
int g_mouse_sum_x = 0, g_mouse_sum_y = 0;  // mouse counts since the last sample (only while the mouse pushes a stick)
Uint32 g_mouse_sample = 0;
double g_mouse_vx = 0.0, g_mouse_vy = 0.0;  // counts per millisecond, smoothed
Uint32 g_wheel_up_until = 0, g_wheel_down_until = 0;
int g_last_dx = 0, g_last_dy = -1;  // the last direction the walk keys gave, for a roll without one

// The picture look (F2): how the picture is enlarged and smoothed for the window (display only, the game and the saved pictures do not
// change). The choice sits in keys.ini ('look = ...'); PS2_LOOK=0..5 or a look word overrides it for a run and is not written.
int g_look = keymap::kDefaultLook;
// The picture effects of the GPU renderer (docs/experiments/graphics.md), from the Graphics page: PS2_SCENE bits and PS2_TAPS. They travel in the
// upper bits of the display options.
int g_effects = 0, g_distance = 0;
void send_options();
bool g_look_forced = false;

// The title shows the speed; for a few seconds after F5, F8 or F9 a message is put in front of it.
std::string g_speed_title = "ps2-native-recomp";
std::string g_game_title;  // optional PS2_WINDOW_TITLE, supplied by the launcher
std::string g_notice_text;
const char *const kStartNotice = "F1 = menu";  // the title for the first 30 s
Uint32 g_notice_until = 0;
// A short tone mixed into the game's sound says that a key worked, which the title cannot do in full screen. 0 none, else the kind of
// the message (1 saved, 2 loaded, 3 report written, 4 trouble). PS2_NO_BEEP=1 turns it off.
std::atomic<int> g_beep_request{0};
bool g_beep_on = true;

// The quick menu (F1, the extra menu key of keys.ini (none by default), hold Select then press Start or the Guide button on a controller;
// host/quickmenu.cpp). While it is open the
// emulation thread waits at the end of its frame (on_vblank), so the game stands still and makes no sound, and the window thread keeps
// drawing the last picture with the panel over it. The game's controller ports get nothing while it is open, and after it a port gets
// nothing until its buttons are all let go (the Enter or Cross that chose "Resume" must not reach the game).
std::atomic<bool> g_menu_hold{false};
std::string g_key_note;  // the keys page's message line: what the last change did
int g_choice_rows = 0;      // rows of the open page of choices
bool g_choice_mods = false;  // it is the list of mods, not the graphics page
bool g_choice_online = false;  // it is the Online page (docs/online.md): the lobby the launcher keeps, through g_lobby
lobby::Link g_lobby;           // the launcher's control port (RESTREET_LOBBY); not available when the game was started by hand
std::uint64_t g_lobby_shown = 0;  // the lobby state the page shows
std::string g_lobby_note;      // the page's own message ("Code copied"); the launcher's status comes with the state
CodeEntry g_code;              // the code typed on the page
bool g_code_editing = false;   // the code row takes the keys
enum class OnlineAction { none, host, join, copy_internet, copy_local, start, leave };
struct OnlineRow {
    std::string label, value, note;
    OnlineAction action = OnlineAction::none;
};
std::vector<OnlineRow> online_rows();
void stop_code_editing();
void online_row(int row);
void menu_command(quickmenu::Command c, int step);
// A page in the game's own menus waits for a key or takes a code (settings_page): keys and buttons are its, as with the quick menu open.
int g_native_key = -1;      // the row of the keys page that waits
bool g_native_code = false;
bool native_editing() { return g_native_key >= 0 || g_native_code; }
bool g_menu_direct = false;  // the graphics page was opened from the game's own menu: back leaves to the game
bool g_menu_redraw = false;  // show the picture again: the panel changed while the game sends none
quickmenu::Picture g_menu_picture;
SDL_Texture *g_menu_texture = nullptr;  // the panel for the SDL renderer (PS2_SDL_RENDERER=1)
int g_menu_texture_w = 0, g_menu_texture_h = 0;
Uint32 g_menu_opened_ticks = 0;

// The inner resolution (PS2_SCALE): the one of this run, and the one keys.ini holds for the next start (the menu changes that one).
int g_scale_now = 1, g_scale_next = 1;
bool g_scale_locked = false;  // PS2_SCALE was set before the start: keys.ini does not count
// The filter of upscaled 2D art (PS2_SHARP_2D: 0 soft, 1 sharp, 2 sharpest), the same way: this run's and keys.ini's for the next start.
int g_sharp_now = 1, g_sharp_next = 1;
bool g_sharp_locked = false;
// A short note drawn over the picture for a moment after the menu is closed ("Saved", "Loaded"): the menu asked for a quick save or load
bool g_note_wanted = false;  // a save or load was asked by the menu: the next message about it is shown over the picture
std::string g_note_text;  // not empty while the note is up
Uint32 g_note_until = 0;
bool g_overlay_on = false;  // g_menu_picture is laid over the game's picture (the menu, the note, or the stats line)
// The stats line (F10, or PS2_SHOW_STATS=1 from the start): frames a second, resolution and renderer, and online the round trip and the input delay.
bool g_stats_on = std::getenv("PS2_SHOW_STATS") && std::string(std::getenv("PS2_SHOW_STATS")) == "1";
std::string g_stats_text;
std::atomic<std::uint32_t> g_emu_frames{0};  // frames the emulation finished (its thread counts, the window thread reads)
std::uint64_t g_script_extra = 0;  // the pad script's clock goes on while the menu is open (the game's frames stand still)

void refresh_title() {
    std::string title = g_speed_title;
    if (!g_notice_text.empty()) title = g_notice_text + "   |   " + title;
    if (!g_game_title.empty()) title = g_game_title + "   |   " + title;
    SDL_SetWindowTitle(g_window, title.c_str());
}

bool create_renderer() {
    g_renderer = SDL_CreateRenderer(g_window, -1, SDL_RENDERER_ACCELERATED);
    if (!g_renderer) g_renderer = SDL_CreateRenderer(g_window, -1, SDL_RENDERER_SOFTWARE);
    if (!g_renderer) {
        std::fprintf(stderr, "SDL: %s\n", SDL_GetError());
        return false;
    }
    return true;
}

#ifdef __APPLE__
void destroy_metal_view() {
    if (!g_metal_view) return;
    SDL_Metal_DestroyView(g_metal_view);
    g_metal_view = nullptr;
}
#endif

bool attach_gpu() {
    if (std::getenv("PS2_SDL_RENDERER")) return false;
    SDL_SysWMinfo info;
    SDL_VERSION(&info.version);
    if (!SDL_GetWindowWMInfo(g_window, &info)) return false;
    ps2::WindowTarget target;
    int w = 0, h = 0;
    SDL_GetWindowSizeInPixels(g_window, &w, &h);
    target.width = static_cast<std::uint32_t>(w);
    target.height = static_cast<std::uint32_t>(h);
    switch (info.subsystem) {
#if defined(__APPLE__) && defined(SDL_VIDEO_DRIVER_COCOA)
    case SDL_SYSWM_COCOA:
        g_metal_view = SDL_Metal_CreateView(g_window);
        if (!g_metal_view) return false;
        target.kind = ps2::WindowTarget::Metal;
        target.surface = SDL_Metal_GetLayer(g_metal_view);
        break;
#endif
#if defined(SDL_VIDEO_DRIVER_X11)
    case SDL_SYSWM_X11:
        target.kind = ps2::WindowTarget::X11;
        target.display = info.info.x11.display;
        target.window = static_cast<std::uint64_t>(info.info.x11.window);
        break;
#endif
#if defined(SDL_VIDEO_DRIVER_WAYLAND)
    case SDL_SYSWM_WAYLAND:
        target.kind = ps2::WindowTarget::Wayland;
        target.display = info.info.wl.display;
        target.surface = info.info.wl.surface;
        break;
#endif
#if defined(SDL_VIDEO_DRIVER_WINDOWS)
    case SDL_SYSWM_WINDOWS:
        target.kind = ps2::WindowTarget::Win32;
        target.display = info.info.win.hinstance;
        target.surface = info.info.win.window;
        break;
#endif
    default: return false;
    }
    const bool attached = ps2::attach_window(target);
#ifdef __APPLE__
    if (!attached) destroy_metal_view();
#endif
    return attached;
}

// A controller's stick, stretched from the pad's round gate to the console's square one (host/stick_map.hpp). An axis the keyboard
// or the mouse already pushed (not 0x80) is left alone; the keyboard's own diagonal is shorter on purpose (push_stick).
void stick(SDL_GameController *pad, SDL_GameControllerAxis ax, SDL_GameControllerAxis ay, std::uint8_t &x, std::uint8_t &y) {
    std::uint8_t px, py;
    stick_map::to_bytes(SDL_GameControllerGetAxis(pad, ax), SDL_GameControllerGetAxis(pad, ay), px, py);
    if (x == 0x80) x = px;
    if (y == 0x80) y = py;
}

void rumble(int port) {
    PadState &state = g_pad_state[port];
    SDL_GameController *pad = g_pads[port];
    if (!pad) return;
    const std::uint16_t motors = ps2::pad_rumble(port);
    const double strong = (motors >> 8) < 16 ? 0.0 : std::sqrt((motors >> 8) / 255.0);
    const bool weak = motors & 1u;
    const Uint32 now = SDL_GetTicks();
    if (std::fabs(strong - state.strong) <= 0.08 && weak == state.weak && (!(strong > 0.0 || weak) || now - state.sent < 100)) return;
    if (g_pad_log && (strong != state.strong || weak != state.weak))
        std::fprintf(stderr, "[pad] frame %llu port %d rumble: large motor %u, small motor %s\n", static_cast<unsigned long long>(ps2::frames_run()), port + 1,
                     motors >> 8, weak ? "on" : "off");
    state.strong = strong;
    state.weak = weak;
    state.sent = now;
    SDL_GameControllerRumble(pad, static_cast<Uint16>(strong * 65535.0), weak ? 0xFFFF : 0, strong > 0.0 || weak ? 200 : 0);
}

const char *pad_kind(SDL_GameController *pad) {
    switch (SDL_GameControllerGetType(pad)) {
    case SDL_CONTROLLER_TYPE_XBOX360: return "Xbox 360";
    case SDL_CONTROLLER_TYPE_XBOXONE: return "Xbox One/Series";
    case SDL_CONTROLLER_TYPE_PS3: return "DualShock 3";
    case SDL_CONTROLLER_TYPE_PS4: return "DualShock 4";
    case SDL_CONTROLLER_TYPE_PS5: return "DualSense";
    case SDL_CONTROLLER_TYPE_NINTENDO_SWITCH_PRO: return "Switch Pro";
    case SDL_CONTROLLER_TYPE_VIRTUAL: return "virtual";
    default: return "generic";
    }
}

const char *or_unknown(const char *name) { return name ? name : "a controller"; }

void say(const std::string &text);  // a line over the picture for a moment
void menu_paint(bool show_again);

OpenPad *open_pad_of(SDL_JoystickID id) {
    for (OpenPad &p : g_open_pads)
        if (p.id == id) return &p;
    return nullptr;
}

// A connection, mapping or focus change ends the old input gesture, including
// the delayed Select tap. Never send that tap or rumble to the next player.
void reset_port(int port) {
    const auto &state = g_pad_state[port];
    if (g_pads[port] && (state.strong || state.weak) && SDL_GameControllerGetAttached(g_pads[port]))
        SDL_GameControllerRumble(g_pads[port], 0, 0, 0);
    g_pad_state[port] = {};
    g_pad_state[port].blocked = 0xFFFF;
}

// Keep the previous direction until the stick returns to center or crosses the opposite threshold.
int stick_step(OpenPad &p, int value) {
    const int was = p.stick;
    if (value < -20000) p.stick = -1;
    else if (value > 20000) p.stick = 1;
    else if (std::abs(value) < 8000) p.stick = 0;
    return p.stick == was ? 0 : p.stick;
}

void resume_pad(OpenPad &p) {
    p.stick = 0;
    p.back = p.start = false;
    p.resuming = true;
    const int player = g_seats.player(p.id);
    if (player >= 0) reset_port(player);
}

// Hands the seats to the players: which controller is read for whom, its light and its number.
void seat_pads() {
    for (int player = 0; player < kPlayers; ++player) {
        const OpenPad *p = open_pad_of(g_seats.at(player));
        if (g_pads[player] == (p ? p->pad : nullptr)) continue;
        reset_port(player);
        g_pads[player] = p ? p->pad : nullptr;
        if (!p) continue;
        const controllers::Color c = controllers::player_color(player);
        SDL_GameControllerSetPlayerIndex(p->pad, player);
        SDL_GameControllerSetLED(p->pad, c.r, c.g, c.b);
    }
    for (const OpenPad &p : g_open_pads)
        if (g_seats.player(p.id) < 0) SDL_GameControllerSetLED(p.pad, 40, 40, 40);
}

std::string seats_path() { return ps2::os::utf8(ps2::os::path(g_keys_path).parent_path() / "controllers.ini"); }

// A failed read (even after some bytes) must not turn into a write of defaults or a partial file.
enum class SettingsRead { ok, missing, failed };

SettingsRead read_settings(const std::string &file, std::string &text) {
    std::FILE *f = ps2::os::open(file, "rb");
    if (!f) {
        std::error_code error;
        const auto status = std::filesystem::symlink_status(ps2::os::path(file), error);
        return status.type() == std::filesystem::file_type::not_found ? SettingsRead::missing : SettingsRead::failed;
    }
    char buffer[4096];
    while (const std::size_t n = std::fread(buffer, 1, sizeof buffer, f)) text.append(buffer, n);
    const bool ok = !std::ferror(f);
    std::fclose(f);
    return ok ? SettingsRead::ok : SettingsRead::failed;
}

void read_seats() {
    g_seats.first = g_first_pad;
    g_seats.limit = g_players;
    std::string text;
    if (!g_keys_path.empty() && read_settings(seats_path(), text) == SettingsRead::ok) g_keyboard_seat = g_seats.read(text);
}

// The player's settings files are replaced whole, so a crash or a full disk never leaves half of one. A file that is a link
// (settings kept in another folder) stays one: the file it points to is replaced.
bool write_settings(const std::string &file, const std::string &text) {
    std::error_code error;
    auto target = ps2::os::path(file);
    const auto status = std::filesystem::symlink_status(target, error);
    if (std::filesystem::is_symlink(status)) target = std::filesystem::canonical(target, error);
    if (error && status.type() != std::filesystem::file_type::not_found) {
        std::fprintf(stderr, "[settings] cannot resolve %s: %s\n", file.c_str(), error.message().c_str());
        return false;
    }
    std::string why;
    if (ps2::os::replace_file(ps2::os::utf8(target), text.data(), text.size(), &why)) return true;
    std::fprintf(stderr, "[settings] %s\n", why.c_str());
    return false;
}

void write_seats() {
    if (g_keys_path.empty()) return;
    const std::string text = "# Which controller is which player; made by the Controllers page (F3). Delete this file to start afresh.\n" +
                             g_seats.text() + "keyboard = " + std::to_string(g_keyboard_seat + 1) + "\n";
    write_settings(seats_path(), text);
}

void close_pad(SDL_JoystickID id, bool disconnected = true);

#ifdef __linux__
const controllers::Source g_controller_source = controllers::input_source(ps2::os::env("RESTREET_CONTROLLER_SOURCE"));
#else
constexpr auto g_controller_source = controllers::Source::mixed;
#endif

bool steam_device(int index) {
    return controllers::steam_virtual(SDL_JoystickGetDeviceVendor(index), SDL_JoystickGetDeviceProduct(index));
}

// SDL device indices change when another controller disappears. Open the current
// list as a batch, and use only instance IDs for the lifetime of a connection.
void discover_pads() {
    struct Candidate {
        OpenPad device;
        std::string key;
        int order;
    };
    std::vector<Candidate> pending;
    const int count = SDL_NumJoysticks();
    if (count < 0) return;

    // Decide before seating or dispatching buttons. Never merge by model, serial
    // or timing: two people can have identical pads and press at the same time.
    bool steam = false;
    for (int i = 0; i < count && !steam; ++i)
        steam = steam_device(i) && SDL_IsGameController(i);
    const auto allowed = [steam](bool is_steam) { return controllers::accepts(g_controller_source, steam, is_steam); };
    for (std::size_t n = g_open_pads.size(); n > 0; --n) {
        const auto &p = g_open_pads[n - 1];
        if (!allowed(controllers::steam_virtual(SDL_GameControllerGetVendor(p.pad), SDL_GameControllerGetProduct(p.pad))))
            close_pad(p.id, false);
    }
    for (int i = 0; i < count; ++i) {
        if (!allowed(steam_device(i))) continue;
        const SDL_JoystickID id = SDL_JoystickGetDeviceInstanceID(i);
        if (id < 0 || open_pad_of(id) || !SDL_IsGameController(i)) continue;
        const int order = SDL_JoystickGetDevicePlayerIndex(i);
        SDL_GameController *pad = SDL_GameControllerOpen(i);
        if (!pad) {
            std::fprintf(stderr, "[pad] cannot open controller %d: %s\n", i, SDL_GetError());
            continue;
        }
        SDL_Joystick *joystick = SDL_GameControllerGetJoystick(pad);
        if (SDL_JoystickInstanceID(joystick) != id || !SDL_GameControllerGetAttached(pad)) {
            SDL_GameControllerClose(pad);
            continue;
        }
        const auto vendor = SDL_GameControllerGetVendor(pad), product = SDL_GameControllerGetProduct(pad);
        OpenPad p{pad, id, controllers::identify(vendor, product, SDL_GameControllerGetType(pad), or_unknown(SDL_GameControllerName(pad)))};
        char make[40] = {};
        if (vendor) std::snprintf(make, sizeof make, "%04x:%04x", vendor, product);
        else SDL_JoystickGetGUIDString(SDL_JoystickGetGUID(joystick), make, sizeof make);
        const char *serial = SDL_GameControllerGetSerial(pad);
        const std::string key = controllers::device_key(std::string(make) + (serial && *serial ? std::string(" ") + serial : ""));
        pending.push_back({p, key, order});
    }
    if (pending.empty()) return;
    // Keep saved seats ahead of newcomers. Otherwise respect SDL's player order
    // (including Steam Input slots) before assigning our colours and numbers.
    std::stable_sort(pending.begin(), pending.end(), [](const Candidate &a, const Candidate &b) {
        return a.order >= 0 && (b.order < 0 || a.order < b.order);
    });
    for (bool preferred : {true, false}) {
        for (const Candidate &c : pending) {
            const OpenPad &p = c.device;
            if (open_pad_of(p.id) || preferred != (g_seats.preferred(c.key) >= 0)) continue;
            const int player = g_seats.add(p.id, c.key);
            g_open_pads.push_back(p);
            if (player >= 0) {
                std::fprintf(stderr, "[pad] %s (%s) in port %d\n", or_unknown(SDL_GameControllerName(p.pad)), p.model.name.c_str(), player + 1);
                say("Player " + std::to_string(player + 1) + ": " + p.model.name);
            } else {
                std::fprintf(stderr, "[pad] %s is waiting for a free player\n", p.model.name.c_str());
                say(p.model.name + " is not playing (F3 or Select + Start: Controllers)");
            }
        }
    }
    seat_pads();
    if (g_menu.is_open()) menu_paint(true);
}

void close_pad(SDL_JoystickID id, bool disconnected) {
    for (std::size_t i = 0; i < g_open_pads.size(); ++i) {
        if (g_open_pads[i].id != id) continue;
        const OpenPad p = g_open_pads[i];
        const int player = g_seats.player(p.id);
        std::fprintf(stderr, "[pad] %s %s\n", p.model.name.c_str(), disconnected ? "disconnected" : "inactive after input source change");
        g_seats.remove(p.id);
        g_open_pads.erase(g_open_pads.begin() + static_cast<std::ptrdiff_t>(i));
        seat_pads();
        SDL_GameControllerClose(p.pad);
        if (disconnected && player >= 0) say("Player " + std::to_string(player + 1) + ": " + p.model.name + " disconnected");
        if (g_menu.is_open()) menu_paint(true);
        return;
    }
}

// Keep stale events out of both gameplay and the quick menu.
bool accept_pad_event(const SDL_Event &e, bool &scan) {
    if (e.type == SDL_CONTROLLERDEVICEADDED || e.type == SDL_CONTROLLERDEVICEREMOVED) scan = true;
    if (e.type == SDL_CONTROLLERDEVICEREMAPPED) {
        if (OpenPad *p = open_pad_of(e.cdevice.which)) resume_pad(*p);
        scan = true;
    }
    const bool window_event = e.type == SDL_WINDOWEVENT && (!g_window || e.window.windowID == SDL_GetWindowID(g_window));
    const bool lost = e.type == SDL_APP_WILLENTERBACKGROUND || (window_event && e.window.event == SDL_WINDOWEVENT_FOCUS_LOST);
    const bool gained = e.type == SDL_APP_DIDENTERFOREGROUND || (window_event && e.window.event == SDL_WINDOWEVENT_FOCUS_GAINED);
    if (lost || gained) {
        scan = true;
        if (!SDL_GetHintBoolean(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, SDL_FALSE)) {
            g_pad_focus = gained;
            for (auto &p : g_open_pads) resume_pad(p);
        }
    }
    if (e.type == SDL_CONTROLLERBUTTONDOWN || e.type == SDL_CONTROLLERBUTTONUP || e.type == SDL_CONTROLLERAXISMOTION) {
        const bool axis = e.type == SDL_CONTROLLERAXISMOTION;
        OpenPad *p = open_pad_of(axis ? e.caxis.which : e.cbutton.which);
        if (!p || !g_pad_focus || p->resuming || !SDL_GameControllerGetAttached(p->pad)) return false;
        // SDL's polled state can already include the second button when processing
        // the first event. Only the second press should open the menu.
        if (!axis && e.cbutton.button == SDL_CONTROLLER_BUTTON_BACK) p->back = e.type == SDL_CONTROLLERBUTTONDOWN;
        if (!axis && e.cbutton.button == SDL_CONTROLLER_BUTTON_START) p->start = e.type == SDL_CONTROLLERBUTTONDOWN;
    }
    return true;
}

void sync_pads(bool scan) {
    // A Bluetooth or virtual pad can disappear while events are suspended.
    // Reap it before seating replacements, even when SDL delivered no removal.
    for (std::size_t i = g_open_pads.size(); i > 0; --i) {
        auto &p = g_open_pads[i - 1];
        if (!SDL_GameControllerGetAttached(p.pad)) {
            close_pad(p.id);
            scan = true;
        }
    }
    static Uint32 last_scan = 0;
    const Uint32 now = SDL_GetTicks();
    if (scan || now - last_scan >= 1000) {
        last_scan = now;
        discover_pads();
    }
}

// --- PS2_PAD_SCRIPT: virtual controllers, to test without hardware ---
//
// PS2_PAD_SCRIPT=<file> plugs in virtual game controllers (SDL's virtual joysticks, which go through the same game controller
// code as a real pad) and plays a sequence on them, one step per line, at a video frame of the game:
//   <frame> plug <n>                          plugs in virtual controller n (0 to 3)
//   <frame> unplug <n>                        pulls it out again
//   <frame> button <n> <name> <frames>        holds a button: a b x y back guide start leftstick rightstick leftshoulder
//                                             rightshoulder dpup dpdown dpleft dpright
//   <frame> axis <n> <name> <value> <frames>  holds a stick or a trigger: leftx lefty rightx righty from -32768 to 32767 (0 is
//                                             the middle, negative is left or up), lefttrigger righttrigger from 0 to 32767
// Lines starting with # are comments. Controller input then counts while the window is in the background too, so a test
// does not depend on which window has the focus.
struct Step {
    enum Kind { kPlug, kUnplug, kButton, kAxis };
    std::uint64_t frame = 0, frames = 0;
    Kind kind = kPlug;
    int pad = 0, control = 0, value = 0;
    unsigned vendor = 0, product = 0;  // plug: "<frame> plug <n> [vendor product]" in hex, what it says it is
};

struct Hold {
    std::uint64_t until = 0;
    int pad = 0, control = 0;
    bool axis = false;
};

struct VirtualPad {
    SDL_Joystick *joystick = nullptr;
    Uint16 low = 0, high = 0;
};

std::vector<Step> g_script;
std::size_t g_next_step = 0;
std::vector<Hold> g_holds;
VirtualPad g_virtual[4];

int SDLCALL virtual_rumble(void *user, Uint16 low, Uint16 high) {
    const int n = static_cast<int>(reinterpret_cast<std::intptr_t>(user));
    VirtualPad &v = g_virtual[n];
    if (low != v.low || high != v.high)
        std::fprintf(stderr, "[pad] frame %llu virtual controller %d rumbles: low %u high %u\n", static_cast<unsigned long long>(ps2::frames_run()), n, low, high);
    v.low = low;
    v.high = high;
    return virtual_rumble_success();
}

Sint16 raw_axis(int control, int value) {
    // the game controller layer maps a trigger's whole joystick range onto 0..32767, so a trigger at rest is the joystick minimum
    if (control == SDL_CONTROLLER_AXIS_TRIGGERLEFT || control == SDL_CONTROLLER_AXIS_TRIGGERRIGHT)
        return static_cast<Sint16>(std::clamp(value * 2 - 32768, -32768, 32767));
    return static_cast<Sint16>(std::clamp(value, -32768, 32767));
}

void load_pad_script(const std::string &path) {
    std::FILE *f = ps2::os::open(path, "r");
    if (!f) {
        std::fprintf(stderr, "[pad] cannot read %s\n", path.c_str());
        return;
    }
    char line[256];
    int number = 0;
    while (std::fgets(line, sizeof line, f)) {
        ++number;
        char what[32] = {}, name[32] = {};
        unsigned long long frame = 0, frames = 0;
        int pad = 0, value = 0;
        if (line[0] == '#') continue;
        const int fields = std::sscanf(line, "%llu %31s %d %31s", &frame, what, &pad, name);
        if (fields <= 0) continue;
        Step step;
        step.frame = frame;
        step.pad = pad;
        const std::string w = what;
        bool ok = fields >= 3 && pad >= 0 && pad < 4;
        if (ok && (w == "plug" || w == "unplug")) {
            step.kind = w == "plug" ? Step::kPlug : Step::kUnplug;
            std::sscanf(line, "%*u %*s %*d %x %x", &step.vendor, &step.product);
        }
        else if (ok && w == "button" && std::sscanf(line, "%*u %*s %*d %*s %llu", &frames) == 1) {
            step.kind = Step::kButton;
            step.control = SDL_GameControllerGetButtonFromString(name);
            ok = step.control != SDL_CONTROLLER_BUTTON_INVALID;
        } else if (ok && w == "axis" && std::sscanf(line, "%*u %*s %*d %*s %d %llu", &value, &frames) == 2) {
            step.kind = Step::kAxis;
            step.control = SDL_GameControllerGetAxisFromString(name);
            step.value = value;
            ok = step.control != SDL_CONTROLLER_AXIS_INVALID;
        } else ok = false;
        if (!ok) {
            std::fprintf(stderr, "[pad] %s line %d is not a step: %s", path.c_str(), number, line);
            continue;
        }
        step.frames = frames;
        g_script.push_back(step);
    }
    std::fclose(f);
    std::stable_sort(g_script.begin(), g_script.end(), [](const Step &a, const Step &b) { return a.frame < b.frame; });
    std::fprintf(stderr, "[pad] playing %zu steps from %s on virtual controllers\n", g_script.size(), path.c_str());
}

void plug_virtual(int n, bool on, unsigned vendor = 0, unsigned product = 0) {
    VirtualPad &v = g_virtual[n];
    if (on == (v.joystick != nullptr)) return;
    if (!on) {
        // An old release must not cut short a new press on the replacement.
        std::erase_if(g_holds, [n](const Hold &h) { return h.pad == n; });
        v.low = v.high = 0;
        const SDL_JoystickID id = SDL_JoystickInstanceID(v.joystick);
        SDL_JoystickClose(v.joystick);
        v.joystick = nullptr;
        for (int i = 0; i < SDL_NumJoysticks(); ++i)
            if (SDL_JoystickGetDeviceInstanceID(i) == id) {
                SDL_JoystickDetachVirtual(i);
                break;
            }
        return;
    }
    static const char *const kNames[4] = {"ps2run virtual controller 0", "ps2run virtual controller 1", "ps2run virtual controller 2",
                                          "ps2run virtual controller 3"};
    SDL_VirtualJoystickDesc desc;
    SDL_zero(desc);
    desc.version = SDL_VIRTUAL_JOYSTICK_DESC_VERSION;
    desc.type = SDL_JOYSTICK_TYPE_GAMECONTROLLER;
    desc.naxes = SDL_CONTROLLER_AXIS_MAX;
    desc.nbuttons = SDL_CONTROLLER_BUTTON_DPAD_RIGHT + 1;
    desc.name = kNames[n];
    desc.vendor_id = static_cast<Uint16>(vendor);
    desc.product_id = static_cast<Uint16>(product);
    desc.userdata = reinterpret_cast<void *>(static_cast<std::intptr_t>(n));
    desc.Rumble = virtual_rumble;
    const int device = SDL_JoystickAttachVirtualEx(&desc);
    v.joystick = device >= 0 ? SDL_JoystickOpen(device) : nullptr;
    if (!v.joystick) {
        std::fprintf(stderr, "[pad] cannot attach virtual controller %d: %s\n", n, SDL_GetError());
        return;
    }
    SDL_JoystickSetVirtualAxis(v.joystick, SDL_CONTROLLER_AXIS_TRIGGERLEFT, SDL_JOYSTICK_AXIS_MIN);
    SDL_JoystickSetVirtualAxis(v.joystick, SDL_CONTROLLER_AXIS_TRIGGERRIGHT, SDL_JOYSTICK_AXIS_MIN);
}

// runs before SDL reads its events, which apply the values set here (and bring the plug and unplug events)
void play_pad_script() {
    static Uint32 last_ticks = SDL_GetTicks(), menu_ms = 0;
    const Uint32 ticks = SDL_GetTicks();
    if (g_menu.is_open()) {
        menu_ms += ticks - last_ticks;
        g_script_extra += menu_ms / 17;  // about one frame of the script per 1/60 s while the game waits
        menu_ms %= 17;
    }
    last_ticks = ticks;
    const std::uint64_t now = ps2::frames_run() + g_script_extra;
    for (auto h = g_holds.begin(); h != g_holds.end();) {
        if (now < h->until) {
            ++h;
            continue;
        }
        if (SDL_Joystick *j = g_virtual[h->pad].joystick) {
            if (h->axis) SDL_JoystickSetVirtualAxis(j, h->control, raw_axis(h->control, 0));
            else SDL_JoystickSetVirtualButton(j, h->control, SDL_RELEASED);
        }
        h = g_holds.erase(h);
    }
    for (; g_next_step < g_script.size() && g_script[g_next_step].frame <= now; ++g_next_step) {
        const Step &s = g_script[g_next_step];
        if (s.kind == Step::kPlug || s.kind == Step::kUnplug) {
            plug_virtual(s.pad, s.kind == Step::kPlug, s.vendor, s.product);
            continue;
        }
        SDL_Joystick *j = g_virtual[s.pad].joystick;
        if (!j) {
            std::fprintf(stderr, "[pad] frame %llu: virtual controller %d is not plugged in\n", static_cast<unsigned long long>(now), s.pad);
            continue;
        }
        if (s.kind == Step::kAxis) SDL_JoystickSetVirtualAxis(j, s.control, raw_axis(s.control, s.value));
        else SDL_JoystickSetVirtualButton(j, s.control, SDL_PRESSED);
        g_holds.push_back(Hold{now + s.frames, s.pad, s.control, s.kind == Step::kAxis});
    }
}

// --- the key file and the key card ---

void apply_mouse_mode() {
    // a mouse that pushes a stick needs the pointer locked in the window, else it runs into the window's edge
    const bool want = g_window && g_keys.mouse_stick != 0 && !g_menu.is_open() && (SDL_GetWindowFlags(g_window) & SDL_WINDOW_INPUT_FOCUS);
    if ((SDL_GetRelativeMouseMode() == SDL_TRUE) != want) SDL_SetRelativeMouseMode(want ? SDL_TRUE : SDL_FALSE);
    g_mouse_sum_x = g_mouse_sum_y = 0;
    g_mouse_vx = g_mouse_vy = 0.0;
}

void remember_keys_time() {
    std::error_code error;
    const auto t = std::filesystem::last_write_time(ps2::os::path(g_keys_path), error);
    if (!error) g_keys_time = t;
}

// Reads keys.ini; writes it with the defaults when it is missing. A line that cannot be read is logged and ignored.
void load_keys() {
    std::string text;
    const auto result = read_settings(g_keys_path, text);
    const bool have = result == SettingsRead::ok;
    if (result == SettingsRead::failed) {
        std::fprintf(stderr, "[keys] cannot read %s: the default keys are used\n", g_keys_path.c_str());
    } else if (result == SettingsRead::missing) {
        if (write_settings(g_keys_path, keymap::default_file_text()))
            std::fprintf(stderr, "[keys] wrote %s with the default keys\n", g_keys_path.c_str());
        else
            std::fprintf(stderr, "[keys] cannot write %s: the default keys are used and cannot be changed\n", g_keys_path.c_str());
    }
    keymap::Config config = keymap::defaults();
    std::vector<std::string> problems;
    if (have) keymap::parse(text, config, problems);
    for (const std::string &p : problems) std::fprintf(stderr, "[keys] %s, %s\n", g_keys_path.c_str(), p.c_str());
    g_keys = config;
    if (!g_look_forced && config.look >= 0) g_look = config.look;
    g_keys.look = g_look;
    send_options();
    remember_keys_time();
    std::fprintf(stderr, "[keys] %s: %s%zu problem%s; mouse stick %s\n", g_keys_path.c_str(), have ? "read, " : "defaults, ", problems.size(),
                 problems.size() == 1 ? "" : "s", g_keys.mouse_stick == 0 ? "off" : g_keys.mouse_stick == 1 ? "left" : "right");
    apply_mouse_mode();
}

// when the window gets the focus back, and when the key card opens: pick up changes the player made to keys.ini
void send_options() {
    ps2::set_video_options(static_cast<std::uint32_t>(g_look) | static_cast<std::uint32_t>(g_effects) << 16 | static_cast<std::uint32_t>(g_distance) << 20 | 1u << 24);
}

// PS2_GRAPHICS_FILE: where the Graphics page keeps the effects ("scene = 3", "distance = 0") and the renderer the launcher starts the game
// with ("renderer = 1": the graphics card's hardware, PS2_GPU_HW); without it PS2_SCENE and PS2_TAPS decide alone.
int g_renderer_now = 0, g_renderer_next = 0;
// The screen shape the picture is shown at: 2 follows the game's own Widescreen option (follow_game_widescreen), 1 16:9, 0 4:3.
// "widescreen = N" in graphics.ini; PS2_SCREEN=16:9 or 4:3 (the launcher's --widescreen / --no-widescreen) and --widescreen win.
int g_screen_mode = 2;
// The filter between the samples of pictures the game drew and reads again at 2x and above (GPU renderer, PS2_GPU_HW_FINE bit 2): "detail = N" in
// graphics.ini. The pipelines are made with it, so a change is used at the next start.
int g_detail_now = 1, g_detail_next = 1;
void read_effects() {
    g_renderer_now = g_renderer_next = ps2::os::env("PS2_GPU_HW") == "1" ? 1 : 0;
    g_effects = std::clamp(std::atoi(ps2::os::env("PS2_SCENE").c_str()), 0, 7);
    g_distance = std::atoi(ps2::os::env("PS2_TAPS").c_str()) > 1 ? 1 : 0;
    const std::string path = ps2::os::env("PS2_GRAPHICS_FILE");
    std::FILE *f = path.empty() ? nullptr : ps2::os::open(path, "rb");
    if (f) {
        char line[128];
        while (std::fgets(line, sizeof line, f)) {
            int v = 0;
            if (std::sscanf(line, "scene = %d", &v) == 1) g_effects = std::clamp(v, 0, 7);
            if (std::sscanf(line, "distance = %d", &v) == 1) g_distance = v ? 1 : 0;
            if (std::sscanf(line, "renderer = %d", &v) == 1) g_renderer_next = v ? 1 : 0;
            if (std::sscanf(line, "stats = %d", &v) == 1 && !std::getenv("PS2_SHOW_STATS")) g_stats_on = v != 0;
            if (std::sscanf(line, "widescreen = %d", &v) == 1) g_screen_mode = std::clamp(v, 0, 2);
            if (std::sscanf(line, "detail = %d", &v) == 1) g_detail_now = g_detail_next = v ? 1 : 0;
        }
        std::fclose(f);
    }
    if (const std::string shape = ps2::os::env("PS2_SCREEN"); shape == "16:9" || shape == "4:3") g_screen_mode = shape == "16:9" ? 1 : 0;
    if (ps2::g_options.widescreen) g_screen_mode = 1;  // --widescreen on the command line
    if (g_screen_mode != 2) ps2::g_options.widescreen = g_screen_mode == 1;
    if (ps2::os::env("PS2_GPU_HW_FINE").empty()) ps2::os::set_env("PS2_GPU_HW_FINE", g_detail_now ? "7" : "5");
    else g_detail_now = g_detail_next = (std::atoi(ps2::os::env("PS2_GPU_HW_FINE").c_str()) & 2) != 0;
    ps2::os::set_env("PS2_SCENE", std::to_string(g_effects));
    ps2::os::set_env("PS2_TAPS", g_distance ? "4" : "1");
    send_options();
}

// PS2_MODS_FILE: the installed mods, one line each: 1 or 0, the folder, the title (tab between). The launcher writes it and follows it.
struct Mod {
    bool on;
    std::string folder, title;
};
std::vector<Mod> g_mods;
bool g_mods_changed = false;

void read_mods() {
    if (g_mods_changed) return;
    g_mods.clear();
    const std::string path = ps2::os::env("PS2_MODS_FILE");
    std::FILE *f = path.empty() ? nullptr : ps2::os::open(path, "rb");
    if (!f) return;
    char line[512];
    while (std::fgets(line, sizeof line, f) && g_mods.size() < 24) {
        std::string s = line;
        while (!s.empty() && (s.back() == '\n' || s.back() == '\r')) s.pop_back();
        const std::size_t a = s.find('\t'), b = a == std::string::npos ? a : s.find('\t', a + 1);
        if (b != std::string::npos) g_mods.push_back({s[0] == '1', s.substr(a + 1, b - a - 1), s.substr(b + 1, 34)});
    }
    std::fclose(f);
}

void toggle_mod(int row) {
    if (row < 0 || row >= static_cast<int>(g_mods.size())) return;
    g_mods[row].on = !g_mods[row].on;
    std::string text;
    for (const Mod &m : g_mods) text += (m.on ? "1\t" : "0\t") + m.folder + "\t" + m.title + "\n";
    if (!write_settings(ps2::os::env("PS2_MODS_FILE"), text)) {
        g_mods[row].on = !g_mods[row].on;
        return;
    }
    g_mods_changed = true;
    std::fprintf(stderr, "[menu] mod %s %s for the next start\n", g_mods[row].folder.c_str(), g_mods[row].on ? "on" : "off");
}

void write_effects() {
    const std::string path = ps2::os::env("PS2_GRAPHICS_FILE");
    if (path.empty()) return;
    char text[256];
    std::snprintf(text, sizeof text, "# Picture effects, made by the Graphics page. Delete this file for the defaults.\n"
                                     "scene = %d\ndistance = %d\nrenderer = %d\nstats = %d\nwidescreen = %d\ndetail = %d\n",
                  g_effects, g_distance, g_renderer_next, g_stats_on ? 1 : 0, g_screen_mode, g_detail_next);
    write_settings(path, text);
}

void reload_keys_if_changed() {
    if (g_keys_path.empty()) return;
    std::error_code error;
    const auto t = std::filesystem::last_write_time(ps2::os::path(g_keys_path), error);
    if (error || t != g_keys_time) load_keys();  // missing: written again with the defaults
}

#ifdef _WIN32
void edit_keys_file() {
    const std::wstring path = ps2::os::path(g_keys_path).wstring();
    if (reinterpret_cast<INT_PTR>(ShellExecuteW(nullptr, L"open", path.c_str(), nullptr, nullptr, SW_SHOWNORMAL)) <= 32)
        ShellExecuteW(nullptr, L"open", L"notepad.exe", (L"\"" + path + L"\"").c_str(), nullptr, SW_SHOWNORMAL);
}
#endif

// F1 (or the help key, H by default): the key card. A message box of the system. The buttons are the quick save and the quick load,
// for laptops where F5 and F8 need the Fn key.
//
// Windows and macOS: the box blocks the window thread while it is open (Windows keeps answering the window's messages inside the box;
// the game holds: the picture stands, the sound goes quiet, and it goes on where it was when the box closes).
//
// Everywhere else (Linux, the BSDs): the box runs on a thread of its own and the game keeps running behind it. SDL's box there is a
// separate program (zenity) or a window of the compositor, and the window thread must never wait for it: a box that is hidden by the
// compositor, opened on another workspace, or simply not noticed stopped the whole game for as long as it stood (the window thread
// answers the compositor, draws the pictures and takes the emulation's frames; GTA III froze 14 s that way on 2026-10-29,
// docs/linux.md "The window freeze"). The answer is taken in poll(), on the window thread.
#if !defined(_WIN32) && !defined(__APPLE__)
#define PS2_KEY_CARD_ON_A_THREAD 1
#endif

enum KeyCardChoice { kCardClose, kCardSave, kCardLoad, kCardEdit };

struct KeyCard {
    std::string text;
    std::atomic<int> state{0};  // 0 no box, 1 the box is open (its thread is in SDL_ShowMessageBox), 2 closed, the answer waits in poll()
    std::atomic<int> chosen{kCardClose};
    std::atomic<bool> failed{false};
    ps2::hitch::Clock::time_point opened{};
};
// never destroyed: a box that is still open when the program ends must not meet a destroyed object
KeyCard &g_card = *new KeyCard;
Uint32 g_focus_gained_ticks = 0;  // when the window last got the keyboard focus, for the log line when the card opens

void close_menu_if_open(const char *why);

// what happens after the box: the cursor back, the mouse mode again, the button that was chosen
void key_card_answer(int chosen) {
    SDL_ShowCursor(g_menu.is_open() ? SDL_ENABLE : SDL_DISABLE);
    apply_mouse_mode();
    if (chosen == kCardSave || chosen == kCardLoad) {
        close_menu_if_open("a button of the key card");  // the card was opened from the menu, which still holds the game
        g_note_wanted = true;
        ps2::quick_request(chosen == kCardSave ? ps2::QuickKey::save : ps2::QuickKey::load);
    }
#ifdef _WIN32
    else if (chosen == kCardEdit) edit_keys_file();
#endif
}

// the window thread, once per pass of poll(): the box on its thread has closed
void take_key_card_answer() {
#ifdef PS2_KEY_CARD_ON_A_THREAD
    if (g_card.state.load(std::memory_order_acquire) != 2) return;
    const double seconds = ps2::hitch::ms_since(g_card.opened) / 1000.0;
    if (!g_card.failed.load()) std::fprintf(stderr, "[keys] the key card was closed after %.1f s (the game ran on behind it)\n", seconds);
    const int chosen = g_card.chosen.load();
    g_card.state.store(0, std::memory_order_release);
    key_card_answer(chosen);
#endif
}

// why: the name of the key that opened it, for the log (how a card opens that nobody meant to open is the question this answers)
void show_key_card(const char *why) {
#ifdef PS2_KEY_CARD_ON_A_THREAD
    if (g_card.state.load(std::memory_order_acquire) != 0) return;  // one box at a time
#endif
    reload_keys_if_changed();
    g_card.text = keymap::card_text(g_keys);
    if (!g_keys_path.empty())
        g_card.text += "\nTo change keys: \"Change keys\" in the quick menu, or edit this file (the game reads it again when you come back):\n" + g_keys_path + "\n";
    if (g_notice_text == kStartNotice) {
        g_notice_text.clear();
        refresh_title();
    }
    const Uint32 since_focus = SDL_GetTicks() - g_focus_gained_ticks;
    std::fprintf(stderr, "[keys] the key card opens (%s; the window got the keyboard focus %s)\n", why,
                 g_focus_gained_ticks && since_focus < 3000 ? (std::to_string(since_focus) + " ms before").c_str() : "more than 3 s before or never");
    SDL_SetRelativeMouseMode(SDL_FALSE);  // the box needs the pointer
    SDL_ShowCursor(SDL_ENABLE);
    g_card.opened = ps2::hitch::Clock::now();
#ifdef PS2_KEY_CARD_ON_A_THREAD
    g_card.failed.store(false);
    g_card.chosen.store(kCardClose);
    g_card.state.store(1, std::memory_order_release);
    std::thread([] {
        SDL_MessageBoxButtonData buttons[] = {
            {SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT, kCardClose, "Close"},
            {0, kCardSave, "Quick save (F5)"},
            {0, kCardLoad, "Quick load (F8)"},
        };
        SDL_MessageBoxData box{};
        box.flags = SDL_MESSAGEBOX_INFORMATION;
        box.window = nullptr;  // the box is not tied to the game window, whose thread is not the one that waits for it
        box.title = "Keys (F1)";
        box.message = g_card.text.c_str();
        box.numbuttons = static_cast<int>(std::size(buttons));
        box.buttons = buttons;
        int chosen = kCardClose;
        if (SDL_ShowMessageBox(&box, &chosen) != 0) {
            std::fprintf(stderr, "[keys] cannot show the key card: %s\n", SDL_GetError());
            g_card.failed.store(true);
            chosen = kCardClose;
        }
        g_card.chosen.store(chosen);
        g_card.state.store(2, std::memory_order_release);
    }).detach();
#else
    SDL_MessageBoxButtonData buttons[] = {
        {SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT, kCardClose, "Close"},
        {0, kCardSave, "Quick save (F5)"},
        {0, kCardLoad, "Quick load (F8)"},
#ifdef _WIN32
        {0, kCardEdit, "Edit keys.ini"},
#endif
    };
    SDL_MessageBoxData box{};
    box.flags = SDL_MESSAGEBOX_INFORMATION;
    box.window = g_window;
    box.title = "Keys (F1)";
    box.message = g_card.text.c_str();
    box.numbuttons = static_cast<int>(std::size(buttons));
    box.buttons = buttons;
    int chosen = kCardClose;
    if (SDL_ShowMessageBox(&box, &chosen) != 0) {
        std::fprintf(stderr, "[keys] cannot show the key card: %s\n", SDL_GetError());
        chosen = kCardClose;
    }
    key_card_answer(chosen);
#endif
}

// A stick pushed by keys: all the way in a direction; two keys make a diagonal that is as far from the middle as a straight push
// (not 1.4 times as far, which the game would take as a push past the stick's circle).
void push_stick(int dx, int dy, std::uint8_t &x, std::uint8_t &y) {
    const bool diagonal = dx != 0 && dy != 0;
    if (dx) x = diagonal ? static_cast<std::uint8_t>(0x80 + dx * 90) : (dx < 0 ? 0x00 : 0xFF);
    if (dy) y = diagonal ? static_cast<std::uint8_t>(0x80 + dy * 90) : (dy < 0 ? 0x00 : 0xFF);
}

// the mouse as a stick: how fast it moves, sampled every 16 ms (the window thread runs more often than the game's frames)
void mouse_stick_value(std::uint8_t &x, std::uint8_t &y) {
    const Uint32 now = SDL_GetTicks();
    const Uint32 dt = now - g_mouse_sample;
    if (dt >= 16) {
        g_mouse_vx = g_mouse_vx * 0.5 + 0.5 * g_mouse_sum_x / dt;
        g_mouse_vy = g_mouse_vy * 0.5 + 0.5 * g_mouse_sum_y / dt;
        g_mouse_sum_x = g_mouse_sum_y = 0;
        g_mouse_sample = now;
    }
    const auto level = [&](double v) {
        double d = v * 60.0 * g_keys.mouse_speed;
        // past the game's own dead zone at once, so slow mouse moves still turn the camera
        if (std::abs(d) > 2.0) d += std::copysign(g_keys.mouse_deadzone * 127.0, d);
        return static_cast<std::uint8_t>(std::clamp(128.0 + d, 0.0, 255.0));
    };
    x = level(g_keys.mouse_invert & 1 ? -g_mouse_vx : g_mouse_vx);
    y = level(g_keys.mouse_invert & 2 ? -g_mouse_vy : g_mouse_vy);
}

// the keyboard and the mouse as the first controller
void read_keyboard(const Uint8 *keys, std::uint16_t &pressed, std::uint8_t &lx, std::uint8_t &ly, std::uint8_t &rx, std::uint8_t &ry) {
    static const std::uint16_t kDpad[] = {kUp, kDown, kLeft, kRight};
    // mouse buttons only count while the window is the one in front (a click on another window is not for the game)
    const bool focus = !g_window || (SDL_GetWindowFlags(g_window) & SDL_WINDOW_INPUT_FOCUS);
    const Uint32 mouse = focus ? SDL_GetMouseState(nullptr, nullptr) : 0;
    const Uint32 now = SDL_GetTicks();
    const auto down = [&](int input) {
        switch (input) {
        case keymap::kMouseLeft: return (mouse & SDL_BUTTON_LMASK) != 0;
        case keymap::kMouseMiddle: return (mouse & SDL_BUTTON_MMASK) != 0;
        case keymap::kMouseRight: return (mouse & SDL_BUTTON_RMASK) != 0;
        case keymap::kMouseX1: return (mouse & SDL_BUTTON_X1MASK) != 0;
        case keymap::kMouseX2: return (mouse & SDL_BUTTON_X2MASK) != 0;
        case keymap::kWheelUp: return static_cast<Sint32>(g_wheel_up_until - now) > 0;
        case keymap::kWheelDown: return static_cast<Sint32>(g_wheel_down_until - now) > 0;
        default: return input > 0 && input < SDL_NUM_SCANCODES && keys[input] != 0;
        }
    };
    const auto any = [&](int action) {
        for (int input : g_keys.inputs[action])
            if (down(input)) return true;
        return false;
    };
    for (int i = 0; i < 4; ++i)
        if (any(keymap::DpadUp + i)) pressed |= kDpad[i];
    static const struct {
        int action;
        std::uint16_t mask;
    } kButtons[] = {
        {keymap::Cross, kCross}, {keymap::Circle, kCircle}, {keymap::Square, kSquare}, {keymap::Triangle, kTriangle},
        {keymap::L1, kL1},       {keymap::R1, kR1},         {keymap::L2, kL2},         {keymap::R2, kR2},
        {keymap::L3, kL3},       {keymap::R3, kR3},         {keymap::Start, kStart},   {keymap::Select, kSelect},
    };
    for (const auto &b : kButtons)
        if (any(b.action)) pressed |= b.mask;
    if (any(keymap::Rage)) pressed |= kL3 | kR3;
    // two opposite keys together cancel each other
    const int ldx = (any(keymap::LeftRight) ? 1 : 0) - (any(keymap::LeftLeft) ? 1 : 0);
    const int ldy = (any(keymap::LeftDown) ? 1 : 0) - (any(keymap::LeftUp) ? 1 : 0);
    const int rdx = (any(keymap::RightRight) ? 1 : 0) - (any(keymap::RightLeft) ? 1 : 0);
    const int rdy = (any(keymap::RightDown) ? 1 : 0) - (any(keymap::RightUp) ? 1 : 0);
    push_stick(ldx, ldy, lx, ly);
    push_stick(rdx, rdy, rx, ry);
    if (ldx || ldy) {
        g_last_dx = ldx;
        g_last_dy = ldy;
    }
    // The roll: God of War's evade is a push of the right stick. While the roll key is held the walk keys push it too (the left
    // stick keeps its push, so Kratos faces the way he rolls); held with no walk key, it rolls the way he was last walking.
    if (any(keymap::Roll)) {
        const bool walking = ldx || ldy;
        push_stick(walking ? ldx : g_last_dx, walking ? ldy : g_last_dy, rx, ry);
    }
    if (g_keys.mouse_stick) {
        std::uint8_t mx = 0x80, my = 0x80;
        mouse_stick_value(mx, my);
        std::uint8_t &sx = g_keys.mouse_stick == 1 ? lx : rx, &sy = g_keys.mouse_stick == 1 ? ly : ry;
        if (sx == 0x80) sx = mx;
        if (sy == 0x80) sy = my;
    }
}

void poll_port(int port, const Uint8 *keys) {
    static bool plugged[kPlayers] = {};
    SDL_GameController *pad = g_pads[port];
    const bool there = pad || port == g_keyboard_seat;
    if (port > 0 && plugged[port] != there) {
        plugged[port] = there;
        ps2::set_pad_connected(port, plugged[port]);
    }
    std::uint16_t pressed = 0;
    std::uint8_t l2 = 0xFF, r2 = 0xFF;
    std::uint8_t lx = 0x80, ly = 0x80, rx = 0x80, ry = 0x80;
    if (port == g_keyboard_seat) read_keyboard(keys, pressed, lx, ly, rx, ry);
    PadState &state = g_pad_state[port];
    if (pad && g_pad_focus && !g_menu.is_open()) {
        for (const PadBinding &b : kPadButtons)
            if (b.button != SDL_CONTROLLER_BUTTON_BACK && SDL_GameControllerGetButton(pad, b.button)) pressed |= b.mask;
        // Select, then Start opens the quick menu, and the game must get neither. So the game gets this Select late: once it has been
        // held for 300 ms without Start, or as a short press when it is let go without Start. (Start first and then Select would
        // already have reached the game: the way is Select first.) A Select of the keyboard (Tab) is not held back.
        const bool sel = SDL_GameControllerGetButton(pad, SDL_CONTROLLER_BUTTON_BACK), st = SDL_GameControllerGetButton(pad, SDL_CONTROLLER_BUTTON_START);
        const Uint32 now = SDL_GetTicks();
        bool select_to_game = false;
        if (state.blocked & kSelect) {
            state.select_since = state.select_tap_until = 0;
            state.combo = false;
            if (sel) pressed |= kSelect;  // stay blocked until Select is really up
        } else if (sel) {
            if (!state.select_since) state.select_since = now ? now : 1;
            if (st) state.combo = true;
            select_to_game = !state.combo && now - state.select_since >= 300;
        } else {
            if (state.select_since && !state.combo) state.select_tap_until = now + 80;
            state.select_since = 0;
            state.combo = false;
        }
        if (state.select_tap_until && SDL_TICKS_PASSED(now, state.select_tap_until)) state.select_tap_until = 0;
        if (select_to_game || state.select_tap_until) pressed |= kSelect;
        if (sel && st && !(state.blocked & (kStart | kSelect))) pressed &= ~kStart;
        const auto trigger = [&](SDL_GameControllerAxis a, std::uint16_t bit, std::uint8_t &pressure) {
            const int v = SDL_GameControllerGetAxis(pad, a);
            if (v <= 2000 || (pressed & bit)) return;
            pressed |= bit;
            pressure = static_cast<std::uint8_t>(std::max(1, v * 255 / 32767));
        };
        trigger(SDL_CONTROLLER_AXIS_TRIGGERLEFT, kL2, l2);
        trigger(SDL_CONTROLLER_AXIS_TRIGGERRIGHT, kR2, r2);
        // Each stick re-arms independently so drift cannot block the buttons or the other stick.
        const auto read_stick = [&](bool &center, SDL_GameControllerAxis x, SDL_GameControllerAxis y, auto &bx, auto &by) {
            if (center && std::abs(SDL_GameControllerGetAxis(pad, x)) < 8000 && std::abs(SDL_GameControllerGetAxis(pad, y)) < 8000) center = false;
            if (!center) stick(pad, x, y, bx, by);
        };
        read_stick(state.center_left, SDL_CONTROLLER_AXIS_LEFTX, SDL_CONTROLLER_AXIS_LEFTY, lx, ly);
        read_stick(state.center_right, SDL_CONTROLLER_AXIS_RIGHTX, SDL_CONTROLLER_AXIS_RIGHTY, rx, ry);
    }
    if (g_menu.is_open() || native_editing() || !g_pad_focus) {
        state.select_since = state.select_tap_until = 0;
        state.combo = false;
        state.blocked = 0xFFFF;
        pressed = 0;
        lx = ly = rx = ry = 0x80;
        l2 = r2 = 0xFF;
    } else {
        // A held trigger must not prevent the other buttons from working.
        state.blocked &= pressed;
        pressed &= ~state.blocked;
        if (state.blocked & kL2) l2 = 0xFF;
        if (state.blocked & kR2) r2 = 0xFF;
        rumble(port);
    }
    static std::uint64_t last[kPlayers] = {~0ull, ~0ull, ~0ull, ~0ull};
    const std::uint64_t packed = pressed | (static_cast<std::uint64_t>(rx) << 16) | (static_cast<std::uint64_t>(ry) << 24) | (static_cast<std::uint64_t>(lx) << 32) |
                                 (static_cast<std::uint64_t>(ly) << 40) | (static_cast<std::uint64_t>(l2) << 48) | (static_cast<std::uint64_t>(r2) << 56);
    if (packed == last[port]) return;
    last[port] = packed;
    if (g_pad_log) {
        static const char *const kNames[16] = {"select", "l3", "r3", "start", "up", "right", "down", "left",
                                               "l2", "r2", "l1", "r1", "triangle", "circle", "cross", "square"};
        std::string names;
        for (int i = 0; i < 16; ++i)
            if (pressed & (1u << i)) names += std::string(" ") + kNames[i];
        std::fprintf(stderr, "[pad] frame %llu port %d buttons %04X%s, left stick %u %u, right stick %u %u, l2 %u r2 %u\n",
                     static_cast<unsigned long long>(ps2::frames_run()), port + 1, pressed, names.empty() ? " none" : names.c_str(), lx, ly, rx, ry,
                     pressed & kL2 ? l2 : 0, pressed & kR2 ? r2 : 0);
    }
    ps2::set_pad_pressure(8, l2, port);
    ps2::set_pad_pressure(9, r2, port);
    ps2::set_pad_buttons(pressed, port);
    ps2::set_pad_axis(0, rx, port);
    ps2::set_pad_axis(1, ry, port);
    ps2::set_pad_axis(2, lx, port);
    ps2::set_pad_axis(3, ly, port);
}

// keys.ini with some lines changed (`change` maps the file's text to the new text, e.g. with keymap::with_look), the other lines as they are
void rewrite_keys_file(const std::function<std::string(const std::string &)> &change, const char *what) {
    if (g_keys_path.empty()) return;
    std::string text;
    const auto result = read_settings(g_keys_path, text);
    if (result == SettingsRead::failed) {
        std::fprintf(stderr, "[keys] cannot read %s: the %s is kept until the game closes\n", g_keys_path.c_str(), what);
        return;
    }
    if (result == SettingsRead::missing) text = keymap::default_file_text();
    if (write_settings(g_keys_path, change(text))) {
        remember_keys_time();
    } else {
        std::fprintf(stderr, "[keys] cannot write %s: the %s is kept until the game closes\n", g_keys_path.c_str(), what);
    }
}

// F2: the next look (step -1: the one before, from the quick menu). The title says which one, and the choice goes into keys.ini (the
// other lines of the file stay as they are).
void cycle_look(int step = 1) {
    g_look = (g_look + step + keymap::kLookCount) % keymap::kLookCount;
    g_keys.look = g_look;
    send_options();
    g_notice_text = std::string("Picture look (F2): ") + keymap::look_name(g_look);
    g_notice_until = SDL_GetTicks() + 4000;
    refresh_title();
    std::fprintf(stderr, "[video] picture look %d: %s\n", g_look, keymap::look_name(g_look));
    if (g_look_forced) return;
    rewrite_keys_file([](const std::string &t) { return keymap::with_look(t, g_look); }, "look");
}

// --- the quick menu ---

void toggle_fullscreen() {
    const bool full = SDL_GetWindowFlags(g_window) & SDL_WINDOW_FULLSCREEN;
    SDL_SetWindowFullscreen(g_window, full ? 0 : SDL_WINDOW_FULLSCREEN_DESKTOP);
}

void window_pixels(int &w, int &h) {
    w = h = 0;
    if (g_renderer) SDL_GetRendererOutputSize(g_renderer, &w, &h);
    else SDL_GetWindowSizeInPixels(g_window, &w, &h);
}

// What the controllers page shows.
void controllers_values(quickmenu::Values &v) {
    const Uint32 now = SDL_GetTicks();
    const auto lit = [now](Uint32 until) { return static_cast<Sint32>(until - now) > 0; };
    g_page_lit = false;
    bool invited = false;
    for (int player = 0; player < g_players; ++player) {
        quickmenu::Values::SeatRow row;
        const controllers::Color c = controllers::player_color(player);
        row.r = c.r, row.g = c.g, row.b = c.b;
        if (const OpenPad *p = open_pad_of(g_seats.at(player))) {
            row.names.push_back(p->model.name);
            row.family = static_cast<int>(p->model.family);
            row.lit = lit(p->lit_until);
            row.hint = std::string("Up / Down: other player   ") + controllers::right_button(p->model.family) + ": leave";
        }
        if (g_keyboard_seat == player) {
            if (row.names.empty()) row.family = static_cast<int>(controllers::Family::keyboard), row.hint = "Up / Down: other player   Backspace: leave";
            row.names.push_back("Keyboard");
            row.lit = row.lit || lit(g_keyboard_lit_until);
        }
        if (row.names.empty()) {
            row.hint = invited ? "nobody" : "free: connect a controller";
            invited = true;
        }
        g_page_lit = g_page_lit || row.lit;
        v.seats.push_back(row);
    }
    for (const OpenPad &p : g_open_pads)
        if (g_seats.player(p.id) < 0) v.waiting.push_back(p.model.name + " (" + controllers::bottom_button(p.model.family) + ")");
    if (g_keyboard_seat < 0) v.waiting.push_back("Keyboard (Enter)");
    bool seat_free = false;
    for (int player = 0; player < g_players; ++player) seat_free = seat_free || g_seats.at(player) < 0;
    v.join_hint = seat_free ? "Press the button in brackets on it to join" : "Every player has one: let another one leave first";
}

// The APT settings pages and the window fallback show the same controls.
void choice_values(quickmenu::Values &v, bool online, bool mods) {
    static const char *const kSharp[] = {"Soft", "Sharp", "Sharpest"};
    const auto on = [](bool b) { return std::string(b ? "On" : "Off"); };
    v.choices_title = "GRAPHICS";
    if (online) {
        v.choices_title = "ONLINE";
        v.choices_act = true;
        for (const OnlineRow &r : online_rows()) v.choices.push_back({r.label, r.value, r.note});
    } else if (mods) {
        v.choices_title = g_mods.empty() ? "NO MODS INSTALLED" : "MODS";
        for (const Mod &m : g_mods) v.choices.push_back({m.title, on(m.on), g_mods_changed ? "Used when the game starts the next time." : m.folder});
    } else v.choices = {
        {"Resolution", std::to_string(g_scale_now) + "x", "How finely the 3D picture is drawn. 2x suits integrated graphics."},
        {"Picture", keymap::look_name(g_look), "How the picture is enlarged to the window. Crisp costs least on small graphics chips."},
        {"Text and menus", kSharp[std::clamp(g_sharp_next, 0, 2)], g_sharp_next != g_sharp_now ? "Used when the game starts the next time." : "The filter of flat artwork."},
        {"Full screen", on(v.fullscreen), ""},
        {"Color and contrast", on(g_effects & 1), "Richer color, smooth gradients. Cheap, except on small graphics chips."},
        {"Glow", on(g_effects & 2), "A soft glow around bright lights. Cheap, except on small graphics chips."},
        {"Contact shadows", on(g_effects & 4), "Darker creases and corners in close-ups. A small cost."},
        {"Distant detail", on(g_distance), "Cleaner ground and walls far away. A high cost."},
        {"Renderer", g_renderer_next ? "GPU" : "Classic",
         g_renderer_next != g_renderer_now ? "Used when the game starts the next time."
         : g_renderer_now ? "Draws with the graphics card's own hardware: faster at 3x. Experimental." : "The exact PS2 drawing. GPU is faster at 3x (experimental)."},
        {"Frame rate", on(g_stats_on), "Frames a second in a corner, and online the round trip and delay. F10 too."},
        {"Screen", g_screen_mode == 2 ? std::string("Auto (") + (ps2::g_options.widescreen ? "16:9)" : "4:3)") : g_screen_mode ? "16:9" : "4:3",
         "Auto follows the game's Options > Audio/Video > Widescreen."},
        {"Upscaled detail", on(g_detail_next),
         g_detail_next != g_detail_now ? "Used when the game starts the next time."
         : "GPU renderer, 2x and above: effects in full detail. Off is faster on small graphics chips."},
    };
}

// Makes the panel (the menu, or the note after it) for the window's size and hands it to the one who draws (or takes it away).
void menu_paint(bool show_again) {
    if (show_again) g_menu_redraw = true;
    g_overlay_on = g_menu.is_open() || !g_note_text.empty() || (g_stats_on && !g_stats_text.empty());
    if (!g_overlay_on) {
#ifdef PS2_GPU
        if (g_gpu_present) ps2::gs::gpu::set_overlay(nullptr, 0, 0, 0, 0);
#endif
        return;
    }
    int w = 0, h = 0;
    window_pixels(w, h);
    if (g_menu.is_open()) {
        g_scale_now = g_scale_next = static_cast<int>(ps2::video_scale());
        quickmenu::Values v;
        v.look = keymap::look_name(g_look);
        v.scale_now = g_scale_now;
        v.scale_next = g_scale_next;
        v.scale_locked = false;
        v.sharp_now = g_sharp_now;
        v.sharp_next = g_sharp_next;
        v.sharp_locked = g_sharp_locked;
        v.fullscreen = SDL_GetWindowFlags(g_window) & SDL_WINDOW_FULLSCREEN;
        if (g_menu.on_keys_page()) {
            for (int a = 0; a < keymap::kChangeableCount; ++a) v.key_rows.push_back({keymap::action_label(a), keymap::keys_text(g_keys, a)});
            v.key_note = g_key_note;
        }
        if (g_menu.on_graphics_page()) {
            choice_values(v, g_choice_online, g_choice_mods);
        }
        if (g_menu.on_controllers_page()) controllers_values(v);
        g_menu.draw(w, h, v, g_menu_picture);
    } else if (!g_note_text.empty()) {
        quickmenu::Menu::draw_note(w, h, g_note_text, g_menu_picture);
    } else {
        quickmenu::Menu::draw_stats(w, h, g_stats_text, g_menu_picture);
    }
    const quickmenu::Picture &p = g_menu_picture;
#ifdef PS2_GPU
    if (g_gpu_present) {
        ps2::gs::gpu::set_overlay(p.rgba.data(), static_cast<std::uint32_t>(p.width), static_cast<std::uint32_t>(p.height), static_cast<std::uint32_t>(p.x),
                                  static_cast<std::uint32_t>(p.y));
        return;
    }
#endif
    if (!g_renderer) return;
    if (!g_menu_texture || g_menu_texture_w != p.width || g_menu_texture_h != p.height) {
        if (g_menu_texture) SDL_DestroyTexture(g_menu_texture);
        // ABGR8888 is a packed format: red in the low byte of the 32-bit value, as the panel is made
        g_menu_texture = SDL_CreateTexture(g_renderer, SDL_PIXELFORMAT_ABGR8888, SDL_TEXTUREACCESS_STREAMING, p.width, p.height);
        if (g_menu_texture) SDL_SetTextureBlendMode(g_menu_texture, SDL_BLENDMODE_BLEND);
        g_menu_texture_w = p.width;
        g_menu_texture_h = p.height;
    }
    if (g_menu_texture) SDL_UpdateTexture(g_menu_texture, nullptr, p.rgba.data(), p.width * 4);
}

// the SDL renderer: the panel on top of the game's picture, in window pixels (the game's picture is drawn with a logical size)
void draw_menu_sdl() {
    if (!g_overlay_on || !g_menu_texture) return;
    int lw = 0, lh = 0;
    SDL_RenderGetLogicalSize(g_renderer, &lw, &lh);
    SDL_RenderSetLogicalSize(g_renderer, 0, 0);
    const SDL_Rect place{g_menu_picture.x, g_menu_picture.y, g_menu_picture.width, g_menu_picture.height};
    SDL_RenderCopy(g_renderer, g_menu_texture, nullptr, &place);
    if (lw && lh) SDL_RenderSetLogicalSize(g_renderer, lw, lh);
}

// the last picture once more, with the panel as it is now: the game sends no new ones while it waits
void menu_show_again() {
    g_menu_redraw = false;
#ifdef PS2_GPU
    if (g_gpu_present) {
        ps2::gs::gpu::present_again();
        return;
    }
#endif
    if (!g_renderer || !g_texture) return;
    SDL_RenderClear(g_renderer);
    SDL_RenderCopy(g_renderer, g_texture, nullptr, nullptr);
    draw_menu_sdl();
    SDL_RenderPresent(g_renderer);
}

void open_menu(const char *why) {
    if (g_menu.is_open()) return;
    reload_keys_if_changed();
    g_note_text.clear();
    g_key_note.clear();
    g_menu.open();
    g_menu.set_key_rows(keymap::kChangeableCount);
    g_menu_hold.store(true, std::memory_order_release);
    g_menu_opened_ticks = SDL_GetTicks();
    SDL_SetRelativeMouseMode(SDL_FALSE);  // the pointer can click the entries
    SDL_ShowCursor(SDL_ENABLE);
    if (g_notice_text == kStartNotice) {
        g_notice_text.clear();
        refresh_title();
    }
    std::fprintf(stderr, "[menu] the quick menu opens (%s) at frame %llu; the game waits\n", why, static_cast<unsigned long long>(ps2::frames_run()));
    menu_paint(true);
}

void close_menu(const char *why) {
    if (!g_menu.is_open()) return;
    stop_code_editing();
    g_menu.close();
    g_menu_direct = false;
    for (auto &state : g_pad_state) {
        state.blocked = 0xFFFF;
        state.center_left = state.center_right = true;
    }
    menu_paint(true);  // takes the panel away (shown at once, before the game's next picture)
    SDL_ShowCursor(SDL_DISABLE);
    apply_mouse_mode();
    std::fprintf(stderr, "[menu] the quick menu closes (%s) after %.1f s; the game goes on\n", why, (SDL_GetTicks() - g_menu_opened_ticks) / 1000.0);
    g_menu_hold.store(false, std::memory_order_release);
}

void open_controllers(const char *why) {
    open_menu(why);
    g_menu.show_controllers();
    menu_paint(true);
}

void say(const std::string &text) {
    if (!g_window || g_menu.is_open()) return;
    g_note_text = text;
    g_note_until = SDL_GetTicks() + 3500;
    menu_paint(false);
}

void seats_changed() {
    seat_pads();
    write_seats();
    for (int player = 0; player < g_players; ++player)
        if (const OpenPad *p = open_pad_of(g_seats.at(player))) std::fprintf(stderr, "[menu] player %d: %s\n", player + 1, p->model.name.c_str());
    std::fprintf(stderr, "[menu] keyboard: player %d\n", g_keyboard_seat + 1);
}

// The controllers page: every controller acts for itself, so nobody has to know which one is the first.
bool controllers_event(const SDL_Event &e, int stick) {
    const auto pulse = [](OpenPad &p) {
        p.lit_until = SDL_GetTicks() + 500;
        SDL_GameControllerRumble(p.pad, 0x6000, 0x6000, 120);
    };
    const auto keyboard = [](int seat) {
        g_keyboard_seat = seat;
        g_keyboard_lit_until = SDL_GetTicks() + 500;
        seats_changed();
    };
    switch (e.type) {
    case SDL_KEYDOWN: {
        const SDL_Scancode k = e.key.keysym.scancode;
        if (e.key.repeat) return true;
        g_keyboard_lit_until = SDL_GetTicks() + 500;
        if (k == SDL_SCANCODE_F3 || k == SDL_SCANCODE_F1) close_menu("its key");
        else if (k == SDL_SCANCODE_ESCAPE) close_menu("Esc");
        else if (k == SDL_SCANCODE_F11) toggle_fullscreen();
        else if (k == SDL_SCANCODE_RETURN || k == SDL_SCANCODE_KP_ENTER || k == SDL_SCANCODE_SPACE) {
            if (g_keyboard_seat < 0) {
                int seat = 0;  // an empty place, else with player 1
                for (int p = g_players - 1; p >= 0; --p)
                    if (g_seats.at(p) < 0) seat = p;
                keyboard(seat);
            } else {
                close_menu("Enter");
            }
        } else if (g_keyboard_seat >= 0 && (k == SDL_SCANCODE_UP || k == SDL_SCANCODE_W)) keyboard(std::max(0, g_keyboard_seat - 1));
        else if (g_keyboard_seat >= 0 && (k == SDL_SCANCODE_DOWN || k == SDL_SCANCODE_S)) keyboard(std::min(g_players - 1, g_keyboard_seat + 1));
        else if (k == SDL_SCANCODE_BACKSPACE || k == SDL_SCANCODE_DELETE) keyboard(-1);
        break;
    }
    case SDL_CONTROLLERBUTTONDOWN: {
        OpenPad *p = open_pad_of(e.cbutton.which);
        if (!p) return true;
        bool changed = false;
        pulse(*p);
        switch (e.cbutton.button) {
        case SDL_CONTROLLER_BUTTON_A: changed = g_seats.join(p->id); break;
        case SDL_CONTROLLER_BUTTON_B: changed = g_seats.leave(p->id); break;
        case SDL_CONTROLLER_BUTTON_DPAD_UP: changed = g_seats.move(p->id, -1); break;
        case SDL_CONTROLLER_BUTTON_DPAD_DOWN: changed = g_seats.move(p->id, 1); break;
        case SDL_CONTROLLER_BUTTON_START: case SDL_CONTROLLER_BUTTON_GUIDE: close_menu("Start"); return true;
        default: break;
        }
        if (changed) seats_changed();
        break;
    }
    case SDL_CONTROLLERAXISMOTION: {
        OpenPad *p = open_pad_of(e.caxis.which);
        if (!p || !stick) return true;
        pulse(*p);
        if (g_seats.move(p->id, stick)) seats_changed();
        break;
    }
    case SDL_KEYUP: case SDL_CONTROLLERBUTTONUP: case SDL_MOUSEMOTION: case SDL_MOUSEBUTTONDOWN: case SDL_MOUSEBUTTONUP: case SDL_MOUSEWHEEL: return true;
    default: return false;
    }
    if (g_menu.is_open()) menu_paint(true);
    return true;
}

void close_menu_if_open(const char *why) { close_menu(why); }

void set_notice(const std::string &text) {
    g_notice_text = text;
    g_notice_until = SDL_GetTicks() + 5000;
    refresh_title();
}

// the lines of keys.ini for these buttons, written with the keys now in force (comments and every other line stay as they are)
void write_key_lines(const std::vector<int> &actions) {
    if (actions.empty()) return;
    rewrite_keys_file(
        [&](const std::string &text) {
            std::string out = text;
            for (int a : actions) out = keymap::with_inputs(out, a, g_keys.inputs[a]);
            return out;
        },
        "new keys");
}

// the key card's and the menu's idea of a mouse button
int mouse_input(Uint8 button) {
    switch (button) {
    case SDL_BUTTON_LEFT: return keymap::kMouseLeft;
    case SDL_BUTTON_MIDDLE: return keymap::kMouseMiddle;
    case SDL_BUTTON_RIGHT: return keymap::kMouseRight;
    case SDL_BUTTON_X1: return keymap::kMouseX1;
    case SDL_BUTTON_X2: return keymap::kMouseX2;
    default: return 0;
    }
}

// SDL2-compat can report a full step in preciseY alone. Ignore sideways motion and sub-step trackpad noise.
int wheel_step(const SDL_MouseWheelEvent &wheel) {
    if (wheel.y) return wheel.y > 0 ? 1 : -1;
    return wheel.preciseY >= 1 ? 1 : wheel.preciseY <= -1 ? -1 : 0;
}

// The keys page waits for a key: the next key or mouse button (wheel too) is the highlighted button's new key. Esc or a controller button
// cancels. Always true for the events that belong to input (nothing reaches the game).
bool capture_event(const SDL_Event &e) {
    const auto stop = [] {
        if (g_native_key >= 0) g_native_key = -1;
        else g_menu.stop_capture();
    };
    const auto show = [] {
        if (g_menu.is_open()) menu_paint(true);
    };
    int input = 0;
    switch (e.type) {
    case SDL_KEYDOWN:
        if (e.key.repeat) return true;
        if (e.key.keysym.scancode == SDL_SCANCODE_ESCAPE) {
            stop();
            g_key_note = "Nothing changed.";
            show();
            return true;
        }
        input = e.key.keysym.scancode;
        break;
    case SDL_MOUSEBUTTONDOWN: input = mouse_input(e.button.button); break;
    case SDL_MOUSEWHEEL:
        if (const int step = wheel_step(e.wheel)) input = step > 0 ? keymap::kWheelUp : keymap::kWheelDown;
        break;
    case SDL_CONTROLLERBUTTONDOWN:
        stop();
        g_key_note = "Nothing changed.";
        show();
        return true;
    case SDL_KEYUP: case SDL_MOUSEBUTTONUP: case SDL_MOUSEMOTION: case SDL_CONTROLLERBUTTONUP: case SDL_CONTROLLERAXISMOTION: return true;
    default: return false;
    }
    if (input == 0) return true;
    std::vector<int> changed;
    std::string message;
    const int action = g_native_key >= 0 ? g_native_key : g_menu.key_row();
    if (!keymap::assign_input(g_keys, action, input, changed, message)) {
        g_key_note = message;  // (it stays waiting)
    } else {
        stop();
        g_key_note = message;
        write_key_lines(changed);
        std::fprintf(stderr, "[menu] keys: %s\n", message.c_str());
    }
    show();
    return true;
}

constexpr int kGraphicsRows = 12;
void toggle_stats();

void open_choices(bool mods) {
    g_choice_mods = mods;
    g_choice_online = false;
    if (mods) read_mods();
    g_choice_rows = mods ? static_cast<int>(g_mods.size()) : kGraphicsRows;
    g_menu.show_graphics(g_choice_rows);
}

void graphics_row(int row, int step) {
    // SDK menu tests can step through these choices without writing any setting or changing the test renderer.
    const bool preview = !g_window;
    switch (row) {
    case 0:
        g_scale_now = g_scale_next = ((preview ? g_scale_now : static_cast<int>(ps2::video_scale())) - 1 + step + 4) % 4 + 1;
        if (preview) break;
        ps2::set_video_scale(static_cast<std::uint32_t>(g_scale_next));
        g_keys.scale = g_scale_next;
        rewrite_keys_file([](const std::string &t) { return keymap::with_scale(t, g_scale_next); }, "resolution");
        std::fprintf(stderr, "[menu] resolution switched live to %dx\n", g_scale_next);
        break;
    case 1:
        if (preview) g_look = (g_look + step + keymap::kLookCount) % keymap::kLookCount;
        else cycle_look(step);
        break;
    case 2:
        if (g_sharp_locked) {
            set_notice("Text and menus are set by PS2_SHARP_2D; remove it to choose here");
            break;
        }
        g_sharp_next = (g_sharp_next + step + 3) % 3;
        if (preview) break;
        g_keys.sharp_2d = g_sharp_next;
        rewrite_keys_file([](const std::string &t) { return keymap::with_sharp_2d(t, g_sharp_next); }, "2D art filter");
        break;
    case 3: if (!preview) toggle_fullscreen(); break;
    case 10:  // the screen shape, at once (both presenters read it every frame): Auto (the game's Widescreen option), 16:9, 4:3
        g_screen_mode = (g_screen_mode + (step < 0 ? 2 : 1)) % 3;
        if (preview) break;
        if (g_screen_mode != 2) ps2::g_options.widescreen = g_screen_mode == 1;
        write_effects();
        std::fprintf(stderr, "[menu] screen %s\n", g_screen_mode == 2 ? "auto" : g_screen_mode ? "16:9" : "4:3");
        break;
    case 11:  // the filter between samples of drawn pictures (GPU renderer), at the next start
        g_detail_next = !g_detail_next;
        if (preview) break;
        write_effects();
        std::fprintf(stderr, "[menu] upscaled detail %s for the next start\n", g_detail_next ? "on" : "off");
        break;
    case 9:  // the stats line (F10 does the same), kept in graphics.ini
        if (preview) { g_stats_on = !g_stats_on; break; }
        toggle_stats();
        write_effects();
        break;
    case 8:  // the renderer: the launcher reads graphics.ini when it starts the game (restreet_play.py, PS2_GPU_HW)
        g_renderer_next = !g_renderer_next;
        if (preview) break;
        write_effects();
        std::fprintf(stderr, "[menu] renderer %s for the next start\n", g_renderer_next ? "GPU" : "classic");
        break;
    case 4: case 5: case 6: case 7:
        if (row == 7) g_distance = !g_distance;
        else g_effects ^= 1 << (row - 4);
        if (preview) break;
        send_options();
        write_effects();
        std::fprintf(stderr, "[menu] effects %d, distant detail %d\n", g_effects, g_distance);
        break;
    default: break;
    }
}

using ps2::menu::SettingsPage;
using ps2::menu::SettingsRows;

// The controllers in the order they were found, then the keyboard: left and right go through the players and "Not playing".
bool seat_row(int row, int step) {
    const int pads = static_cast<int>(g_open_pads.size());
    if (row > pads) return false;
    if (row == pads) {
        g_keyboard_seat = (g_keyboard_seat + 1 + step + g_players + 1) % (g_players + 1) - 1;
    } else {
        const SDL_JoystickID id = g_open_pads[static_cast<std::size_t>(row)].id;
        const int seat = g_seats.player(id);
        const bool changed = seat < 0 ? g_seats.join(id) : seat + step < 0 || seat + step >= g_players ? g_seats.leave(id) : g_seats.move(id, step);
        if (!changed) return false;
    }
    seats_changed();
    return true;
}

// Called on the window thread only (or a headless SDK menu test, with no SDL window or settings files).
bool settings_page(SettingsPage page, int row, int step, SettingsRows &rows) {
    quickmenu::Values v;
    const bool preview = !g_window && g_keys_path.empty();  // an SDK menu test: no keys, no controllers
    if (page == SettingsPage::graphics) {
        if (row >= kGraphicsRows && step) return false;
        if (g_window) g_scale_now = static_cast<int>(ps2::video_scale());
        if (step) graphics_row(row, step);
        if (g_window) v.fullscreen = SDL_GetWindowFlags(g_window) & SDL_WINDOW_FULLSCREEN;
        else {
            static bool fullscreen = false;
            if (step && row == 3) fullscreen = !fullscreen;
            v.fullscreen = fullscreen;
        }
        choice_values(v, false, false);
    } else if (page == SettingsPage::keys) {
        if (step) {
            if (preview || row >= keymap::kChangeableCount) return false;
            reload_keys_if_changed();
            g_key_note.clear();
            g_native_key = row;
        }
        for (int a = 0; a < keymap::kChangeableCount; ++a) {
            const bool waits = a == g_native_key;
            rows.push_back({keymap::action_label(a), waits ? "Press a key" : keymap::keys_text(g_keys, a),
                            !g_key_note.empty() ? g_key_note : waits ? "A key or mouse button. Esc keeps the old one." : "Cross, then the new key."});
        }
    } else if (page == SettingsPage::online) {
        if (step) {
            if (!g_window || row >= static_cast<int>(online_rows().size())) return false;
            online_row(row);
            g_native_code = g_code_editing;
        }
        for (const OnlineRow &r : online_rows())  // the first says where things stand, too long for a row
            rows.push_back(rows.empty() ? ps2::menu::SettingsRow{"Lobby", "", r.label + ". " + r.note} : ps2::menu::SettingsRow{r.label, r.value, r.note});
    } else if (page == SettingsPage::game) {
        static Uint32 asked_at = 0;  // Quit was chosen once: the question stands for five seconds
        bool quit_asked = asked_at && SDL_GetTicks() - asked_at < 5000;
        if (step) {
            if (!g_window || row > 2) return false;
            const bool quit = row == 2 && quit_asked;
            quit_asked = row == 2 && !quit;
            asked_at = quit_asked ? std::max<Uint32>(SDL_GetTicks(), 1) : 0;
            if (row < 2) {
                g_note_wanted = true;  // the answer ("Saved") is shown over the picture
                ps2::quick_request(row ? ps2::QuickKey::load : ps2::QuickKey::save);
            } else if (quit) menu_command(quickmenu::Command::quit, 1);
        }
        rows.push_back({"Quick save", "", "Keeps this exact moment. F5 does the same."});
        rows.push_back({"Quick load", "", "Goes back to the last quick save. F8 does the same."});
        rows.push_back({"Quit the game", quit_asked ? "Sure?" : "", quit_asked ? "Once more to quit." : "The memory card is written first."});
    } else if (page == SettingsPage::controllers) {
        if (preview) return !step;
        if (step && !seat_row(row, step)) return false;
        const auto player = [](int seat) { return seat < 0 ? std::string("Not playing") : "Player " + std::to_string(seat + 1); };
        constexpr auto note = "Left and right choose the player.";
        for (const OpenPad &p : g_open_pads) rows.push_back({p.model.name, player(g_seats.player(p.id)), note});
        rows.push_back({"Keyboard", player(g_keyboard_seat), note});
    } else if (!g_window) {
        return !step;
    } else if (page == SettingsPage::mods) {
        read_mods();
        if (step) {
            if (row >= static_cast<int>(g_mods.size())) return false;
            const bool before = g_mods[row].on;
            toggle_mod(row);
            if (g_mods[row].on == before) return false;
        }
        choice_values(v, false, true);
    }
    for (const auto &c : v.choices) rows.push_back({c.label, c.value, c.note});
    return true;
}

// APT runs on the emulation thread. Only the window thread can touch SDL or the settings behind F1.
// A single request suffices: all rows drawn in one frame share a snapshot, refreshed on every edit.
struct SettingsRequest {
    std::mutex mutex;
    std::condition_variable ready;
    std::atomic<bool> pending{false};
    SettingsPage page{};
    int row = 0, step = 0;
    bool ok = false;
    SettingsRows rows;
} g_settings;

void service_settings() {
    if (!g_settings.pending.load()) return;
    std::lock_guard<std::mutex> lock(g_settings.mutex);
    if (!g_settings.pending.load()) return;  // timed out while waiting for the window
    g_settings.rows.clear();
    g_settings.ok = settings_page(g_settings.page, g_settings.row, g_settings.step, g_settings.rows);
    g_settings.pending.store(false);
    g_settings.ready.notify_one();
}

bool request_settings(SettingsPage page, int row, int step, SettingsRows &rows) {
    static std::uint64_t frame = 0;
    static bool valid = false;
    const auto now = ps2::frame_count();
    std::unique_lock<std::mutex> lock(g_settings.mutex);
    if (!valid || step || frame != now || page != g_settings.page) {
        g_settings.page = page;
        g_settings.row = row;
        g_settings.step = step;
        g_settings.pending.store(true);
        ps2::wake_render_thread();
        valid = g_settings.ready.wait_for(lock, std::chrono::milliseconds(500), [] { return !g_settings.pending.load(); });
        if (!valid) {
            g_settings.pending.store(false);
            return false;
        }
        frame = now;
    }
    rows = g_settings.rows;
    return g_settings.ok;
}

// --- the Online page ---------------------------------------------------------------------------------------------------------

int local_players() {  // the players who have a controller (or the keyboard) on the controllers page, at least one
    int n = 0;
    for (int p = 0; p < g_players; ++p) n += g_seats.at(p) >= 0 || g_keyboard_seat == p;
    return std::max(n, 1);
}

std::vector<OnlineRow> online_rows() {
    std::vector<OnlineRow> rows;
    if (!g_lobby.available()) {
        rows.push_back({"Online play needs the launcher", "", "Start the game with ./restreet play to host or join.", OnlineAction::none});
        return rows;
    }
    const lobby::State st = g_lobby.state();
    const std::string status = !g_lobby_note.empty() ? g_lobby_note : !st.status.empty() ? st.status : "Not in a lobby";
    rows.push_back({status, "", "", OnlineAction::none});
    if (st.role == "none") {
        rows.push_back({"Host a lobby", "", "Friends join with the code this shows.", OnlineAction::host});
        rows.push_back({"Join with a code", g_code.shown(),
                        g_code_editing ? "Type it (Ctrl+V pastes) or Up / Down / Left / Right; Enter joins, Esc stops."
                                       : "Enter or Cross, then type the host's code.", OnlineAction::join});
        return rows;
    }
    if (st.role == "joining") {
        rows.push_back({"Stop joining", "", "", OnlineAction::leave});
        return rows;
    }
    const bool host = !st.members.empty() && st.members[0].me;
    if (!st.code_internet.empty()) rows.push_back({"Code for the internet", st.code_internet, "Enter copies it.", OnlineAction::copy_internet});
    if (!st.code_local.empty()) rows.push_back({"Code for this network", st.code_local, "Enter copies it.", OnlineAction::copy_local});
    for (const lobby::Member &m : st.members) {
        std::string value = std::to_string(m.players) + (m.players == 1 ? " player" : " players");
        if (m.rtt >= 0) value += ", " + std::to_string(m.rtt) + " ms";
        rows.push_back({m.name + (m.me ? " (you)" : ""), value, m.ports.empty() ? "" : "Controller ports " + m.ports + ".", OnlineAction::none});
    }
    if (host && st.role != "online")
        rows.push_back({"Start online game", "", st.can_start ? "Every computer starts the game again at the title, together." : "Needs 2 to 4 computers, 4 players at most.",
                        OnlineAction::start});
    rows.push_back({host ? "Close the lobby" : "Leave the lobby", "", st.role == "online" ? "Ends the online game for everyone." : "", OnlineAction::leave});
    return rows;
}

void open_online() {
    g_choice_mods = false;
    g_choice_online = true;
    g_code_editing = false;
    if (g_lobby.available()) g_lobby.send("players\t" + std::to_string(local_players()));
    g_choice_rows = static_cast<int>(online_rows().size());
    g_menu.show_graphics(g_choice_rows);
    if (g_choice_rows > 1) g_menu.move(1);  // the first row only says where things stand
    g_lobby_shown = g_lobby.version();
}

void refresh_online() {  // the lobby changed: new rows, same highlight
    if (!g_menu.is_open()) return;  // (the game's own menu asks for its rows again)
    g_choice_rows = static_cast<int>(online_rows().size());
    g_menu.set_rows(g_choice_rows);
    g_lobby_shown = g_lobby.version();
    menu_paint(true);
}

void stop_code_editing() {
    if (!g_code_editing) return;
    g_code_editing = g_native_code = false;
    SDL_StopTextInput();
}

void online_row(int row) {
    const std::vector<OnlineRow> rows = online_rows();
    if (row < 0 || row >= static_cast<int>(rows.size())) return;
    const lobby::State st = g_lobby.state();
    g_lobby_note.clear();
    switch (rows[static_cast<std::size_t>(row)].action) {
    case OnlineAction::none: break;
    case OnlineAction::host: g_lobby.send("host\t" + std::to_string(local_players())); break;
    case OnlineAction::join:
        g_code_editing = true;
        SDL_StartTextInput();
        break;
    case OnlineAction::copy_internet: case OnlineAction::copy_local:
        SDL_SetClipboardText((rows[static_cast<std::size_t>(row)].action == OnlineAction::copy_internet ? st.code_internet : st.code_local).c_str());
        g_lobby_note = "Code copied: paste it to your friends";
        break;
    case OnlineAction::start: g_lobby.send("start"); break;
    case OnlineAction::leave: g_lobby.send("leave"); break;
    }
    refresh_online();
}

void join_with_code() {
    if (!g_code.complete()) {
        g_lobby_note = "A code has 12 letters and digits";
        refresh_online();
        return;
    }
    stop_code_editing();
    g_lobby.send("join\t" + g_code.letters + "\t" + std::to_string(local_players()));
    refresh_online();
}

// keys and buttons while the code row takes them
bool code_event(const SDL_Event &e) {
    switch (e.type) {
    case SDL_TEXTINPUT:
        for (const char *c = e.text.text; *c; ++c) g_code.type(*c);
        refresh_online();
        return true;
    case SDL_KEYDOWN: {
        const SDL_Scancode k = e.key.keysym.scancode;
        const bool ctrl = (e.key.keysym.mod & (KMOD_CTRL | KMOD_GUI)) != 0;
        if (ctrl && k == SDL_SCANCODE_V) {
            if (char *text = SDL_GetClipboardText()) {
                g_code.paste(text);
                SDL_free(text);
            }
        } else if (k == SDL_SCANCODE_BACKSPACE) g_code.backspace();
        else if (k == SDL_SCANCODE_LEFT) g_code.left();
        else if (k == SDL_SCANCODE_RIGHT) g_code.right();
        else if (k == SDL_SCANCODE_UP) g_code.up();
        else if (k == SDL_SCANCODE_DOWN) g_code.down();
        else if (k == SDL_SCANCODE_RETURN || k == SDL_SCANCODE_KP_ENTER) { if (!e.key.repeat) join_with_code(); return true; }
        else if (k == SDL_SCANCODE_ESCAPE) stop_code_editing();
        refresh_online();
        return true;
    }
    case SDL_KEYUP: case SDL_TEXTEDITING: case SDL_CONTROLLERBUTTONUP: return true;
    case SDL_CONTROLLERBUTTONDOWN:
        switch (e.cbutton.button) {
        case SDL_CONTROLLER_BUTTON_DPAD_UP: g_code.up(); break;
        case SDL_CONTROLLER_BUTTON_DPAD_DOWN: g_code.down(); break;
        case SDL_CONTROLLER_BUTTON_DPAD_LEFT: g_code.left(); break;
        case SDL_CONTROLLER_BUTTON_DPAD_RIGHT: g_code.right(); break;
        case SDL_CONTROLLER_BUTTON_A: join_with_code(); return true;
        case SDL_CONTROLLER_BUTTON_B: stop_code_editing(); break;
        case SDL_CONTROLLER_BUTTON_X: g_code.backspace(); break;
        default: break;
        }
        refresh_online();
        return true;
    default: return false;
    }
}

// once a frame of the window: the lobby's news, and the launcher asking the game to end so that it starts it again
void lobby_tick() {
    if (!g_lobby.available()) return;
    static bool quitting = false;
    std::string reason;
    if (!quitting && g_lobby.quit_requested(reason)) {
        quitting = true;
        std::fprintf(stderr, "[online] the launcher starts the game again (%s): the memory card is written, the game ends\n", reason.c_str());
        ps2::flush_memory_card();
        ps2::halt("the launcher starts the game again");
        close_menu("the launcher starts the game again");
        return;
    }
    static bool noted = false;
    if (!noted && g_window) {  // the last online game ended: the page says why
        noted = true;
        if (const char *note = std::getenv("RESTREET_LOBBY_NOTE"); note && *note) {
            open_menu("the last online game ended");
            open_online();
            menu_paint(true);
        }
    }
    if (g_menu.is_open() && g_choice_online && g_menu.on_graphics_page() && g_lobby.version() != g_lobby_shown) refresh_online();
}

// what an entry does; step is -1 or 1 for left and right (Enter and a click go forward)
void menu_command(quickmenu::Command c, int step) {
    using quickmenu::Command;
    switch (c) {
    case Command::none: menu_paint(true); return;  // (Quit asked once: the entry shows the question)
    case Command::resume: close_menu("Resume"); return;
    case Command::save:
        close_menu("Quick save");
        g_note_wanted = true;  // the answer ("Saved") is shown over the picture
        ps2::quick_request(ps2::QuickKey::save);
        return;
    case Command::load:
        close_menu("Quick load");
        g_note_wanted = true;
        ps2::quick_request(ps2::QuickKey::load);
        return;
    case Command::look: cycle_look(step); break;
    case Command::scale: case Command::sharp_2d: break;  // (rows of the Graphics page)
    case Command::fullscreen: toggle_fullscreen(); break;
    case Command::graphics: open_choices(false); break;
    case Command::mods: open_choices(true); break;
    case Command::online: open_online(); break;
    case Command::graphics_row:
        if (g_choice_online) { online_row(g_menu.key_row()); return; }
        if (g_choice_mods) toggle_mod(g_menu.key_row());
        else graphics_row(g_menu.key_row(), step);
        break;
    case Command::controllers: break;  // (the menu has switched to its controllers page)
    case Command::change_keys: g_key_note.clear(); break;  // (the menu has switched to its keys page)
    case Command::key_edit: g_key_note.clear(); break;     // (the highlighted line waits for a key now)
    case Command::key_defaults: {
        std::vector<int> changed;
        keymap::restore_default_inputs(g_keys, changed);
        write_key_lines(changed);
        g_key_note = changed.empty() ? "These are the default keys already." : "The default keys are back.";
        std::fprintf(stderr, "[menu] the default keys are back (%zu button%s changed)\n", changed.size(), changed.size() == 1 ? "" : "s");
        break;
    }
    case Command::keys:
        // the menu stays open behind the card (the game keeps holding); the card's own buttons close it when they save or load
        show_key_card("Keys in the quick menu");
        break;
    case Command::quit:
        std::fprintf(stderr, "[menu] Quit the game: the memory card is written, the game ends\n");
        ps2::flush_memory_card();  // right away, as when the window is closed
        ps2::halt("quit from the quick menu");
        close_menu("Quit the game");  // a game that waits for the menu must go on to see the halt
        return;
    }
    menu_paint(true);
}

bool is_help_key(SDL_Scancode k) {
    const std::vector<int> &keys = g_keys.inputs[keymap::Help];
    return std::find(keys.begin(), keys.end(), static_cast<int>(k)) != keys.end();
}

bool is_menu_key(SDL_Scancode k) {
    const std::vector<int> &keys = g_keys.inputs[keymap::Menu];
    return k == SDL_SCANCODE_F1 || std::find(keys.begin(), keys.end(), static_cast<int>(k)) != keys.end();
}

// the pointer in window pixels (events can be in the SDL renderer's logical units; the mouse state is not)
bool menu_pointer_select() {
    int x = 0, y = 0, ww = 1, wh = 1, pw = 0, ph = 0;
    SDL_GetMouseState(&x, &y);
    SDL_GetWindowSize(g_window, &ww, &wh);
    window_pixels(pw, ph);
    return g_menu.select_at(x * pw / std::max(ww, 1), y * ph / std::max(wh, 1));
}

// Keys, buttons and the mouse for the menu. True when the event was the menu's (while it is open every key and button is).
// Pick Sides (1) and the Options list (3) show prompts for these pages (tools/apt/edits/menu_prompts.py); the game's own commands say which
// screen is up (front_screen in tools/runtime/build_restreet_runtime.py). 0: no prompt, 1: controllers (Circle), 2: graphics (Square).
int menu_prompt(const SDL_Event &e) {
    std::uint32_t screen = 0;
    std::memcpy(&screen, ps2::g_ram + 0x8F200u, 4);
    if (screen != 1 && screen != 3) return 0;
    static const bool native = ps2::os::env("PS2_NATIVE_SETTINGS") == "1";
    if (native && screen == 3) return 0;  // APT handles Circle and Square itself in Options.
    int asked = 0;
    if (e.type == SDL_CONTROLLERBUTTONDOWN) asked = e.cbutton.button == SDL_CONTROLLER_BUTTON_B ? 1 : e.cbutton.button == SDL_CONTROLLER_BUTTON_X ? 2 : 0;
    else if (e.type == SDL_KEYDOWN && !e.key.repeat) {
        const auto is = [&e](int action) {
            for (int input : g_keys.inputs[action])
                if (input == static_cast<int>(e.key.keysym.scancode)) return true;
            return false;
        };
        asked = is(keymap::Circle) ? 1 : is(keymap::Square) ? 2 : 0;
    }
    return asked == 2 && screen != 3 ? 0 : asked;
}

bool menu_event(const SDL_Event &e) {
    using quickmenu::Command;
    if (g_native_key >= 0) return capture_event(e);
    if (g_native_code && code_event(e)) return true;
    // Track pushes in event order even during play. Polling at menu open would also see pushes queued after F1.
    int stick = 0;
    if (e.type == SDL_CONTROLLERAXISMOTION && e.caxis.axis == SDL_CONTROLLER_AXIS_LEFTY) {
        if (OpenPad *p = open_pad_of(e.caxis.which)) stick = stick_step(*p, e.caxis.value);
    }
    if (!g_menu.is_open()) {
        if (const int asked = menu_prompt(e)) {
            if (asked == 1) open_controllers("the game's Controllers prompt");
            else {
                open_menu("the game's Graphics prompt");
                open_choices(false);
                g_menu_direct = true;
                menu_paint(true);
            }
            return true;
        }
        if (e.type == SDL_KEYDOWN && !e.key.repeat && is_menu_key(e.key.keysym.scancode)) {
            open_menu((std::string("key ") + SDL_GetScancodeName(e.key.keysym.scancode)).c_str());
            return true;
        }
        if (e.type == SDL_KEYDOWN && !e.key.repeat && e.key.keysym.scancode == SDL_SCANCODE_F3) {
            open_controllers("key F3");
            return true;
        }
        if (e.type == SDL_CONTROLLERBUTTONDOWN && g_seats.player(e.cbutton.which) < 0) {  // a controller without a player asks to play
            open_controllers("a controller that has no player");
            return true;
        }
        if (e.type == SDL_CONTROLLERBUTTONDOWN) {
            const OpenPad *pad = open_pad_of(e.cbutton.which);
            const int b = e.cbutton.button;
            const bool both = (b == SDL_CONTROLLER_BUTTON_START || b == SDL_CONTROLLER_BUTTON_BACK) && pad && pad->back && pad->start;
            if (b == SDL_CONTROLLER_BUTTON_GUIDE || both) {
                open_menu(b == SDL_CONTROLLER_BUTTON_GUIDE ? "the controller's Guide button" : "Select + Start on the controller");
                return true;
            }
        }
        return false;
    }
    if (g_code_editing && g_choice_online && g_menu.on_graphics_page() && code_event(e)) return true;
    const auto side = [](int step) {
        if (!g_choice_online) menu_command(g_menu.side(), step);  // (left and right do nothing on the Online page: no row is a value)
    };
    const auto move = [](int step) {
        g_menu.move(step);
        menu_paint(true);
    };
    // Esc, Circle, the right mouse button: one page back on the keys page, else the menu closes
    const auto back = [](const char *why) {
        if (!g_menu_direct && g_menu.back()) menu_paint(true);
        else close_menu(why);
    };
    if (g_menu.on_controllers_page()) return controllers_event(e, stick);
    const auto choose_entry = []() {
        if (g_menu_direct && g_menu.on_graphics_page() && g_menu.key_row() == g_choice_rows) close_menu("Back");
        else menu_command(g_menu.choose(), 1);
    };
    if (g_menu.capturing()) return capture_event(e);
    if (e.type == SDL_KEYDOWN && !e.key.repeat && e.key.keysym.scancode == SDL_SCANCODE_F3) {
        g_menu.show_controllers();
        menu_paint(true);
        return true;
    }
    switch (e.type) {
    case SDL_KEYDOWN: {
        const SDL_Scancode k = e.key.keysym.scancode;
        if (!e.key.repeat && is_menu_key(k)) {
            close_menu("its key");
            return true;
        }
        switch (k) {
        case SDL_SCANCODE_UP: case SDL_SCANCODE_W: move(-1); break;
        case SDL_SCANCODE_DOWN: case SDL_SCANCODE_S: move(1); break;
        case SDL_SCANCODE_LEFT: case SDL_SCANCODE_A: side(-1); break;
        case SDL_SCANCODE_RIGHT: case SDL_SCANCODE_D: side(1); break;
        case SDL_SCANCODE_RETURN: case SDL_SCANCODE_KP_ENTER: case SDL_SCANCODE_SPACE:
            if (!e.key.repeat) choose_entry();
            break;
        case SDL_SCANCODE_ESCAPE: case SDL_SCANCODE_BACKSPACE:
            if (!e.key.repeat) back(k == SDL_SCANCODE_ESCAPE ? "Esc" : "Backspace");
            break;
        // the program's keys keep working; those that need the game running close the menu first
        case SDL_SCANCODE_F2: if (!e.key.repeat) menu_command(Command::look, 1); break;
        case SDL_SCANCODE_F5: if (!e.key.repeat) menu_command(Command::save, 1); break;
        case SDL_SCANCODE_F8: if (!e.key.repeat) menu_command(Command::load, 1); break;
        case SDL_SCANCODE_F9:
            if (!e.key.repeat) {
                close_menu("F9");
                ps2::quick_request(ps2::QuickKey::report);
            }
            break;
        case SDL_SCANCODE_F11: if (!e.key.repeat) menu_command(Command::fullscreen, 1); break;
        default:
            if (!e.key.repeat && is_help_key(k)) menu_command(Command::keys, 1);
            break;
        }
        return true;
    }
    case SDL_KEYUP: return true;
    case SDL_CONTROLLERBUTTONDOWN:
        switch (e.cbutton.button) {
        case SDL_CONTROLLER_BUTTON_DPAD_UP: move(-1); break;
        case SDL_CONTROLLER_BUTTON_DPAD_DOWN: move(1); break;
        case SDL_CONTROLLER_BUTTON_DPAD_LEFT: side(-1); break;
        case SDL_CONTROLLER_BUTTON_DPAD_RIGHT: side(1); break;
        case SDL_CONTROLLER_BUTTON_A: choose_entry(); break;  // Cross (the bottom button)
        case SDL_CONTROLLER_BUTTON_B: back("Circle"); break;              // Circle (the right one)
        case SDL_CONTROLLER_BUTTON_GUIDE: close_menu("the Guide button"); break;
        case SDL_CONTROLLER_BUTTON_START: close_menu("Start"); break;
        default: break;
        }
        return true;
    case SDL_CONTROLLERBUTTONUP: return true;
    case SDL_CONTROLLERAXISMOTION:
        if (stick) move(stick);
        return true;
    case SDL_MOUSEMOTION:
        if ((e.motion.xrel || e.motion.yrel) && menu_pointer_select()) menu_paint(true);  // only a pointer that moved (not one that the window moved under)
        return true;
    case SDL_MOUSEBUTTONDOWN:
        if (e.button.button == SDL_BUTTON_LEFT && menu_pointer_select()) choose_entry();
        else if (e.button.button == SDL_BUTTON_RIGHT) back("the right mouse button");
        return true;
    case SDL_MOUSEBUTTONUP: return true;
    case SDL_MOUSEWHEEL:
        if (const int step = wheel_step(e.wheel)) move(-step);
        return true;
    default: return false;
    }
}

// The stats line, made again twice a second while it is on: the frames the emulation finished in that time, the picture's resolution and
// renderer, and online the round trip the host measured and the input delay in frames.
void update_stats() {
    static Uint32 since = SDL_GetTicks();
    static std::uint32_t frames_then = g_emu_frames.load();
    const Uint32 now = SDL_GetTicks();
    if (now - since < 500) return;
    const std::uint32_t frames = g_emu_frames.load();
    const double fps = (frames - frames_then) * 1000.0 / static_cast<double>(now - since);
    since = now;
    frames_then = frames;
    if (!g_stats_on) return;
    char text[160];
    unsigned scale = ps2::video_scale();
#ifdef PS2_GPU
    scale = std::min(scale, ps2::gs::gpu::scale_limit.load(std::memory_order_relaxed));
#endif
    int n = std::snprintf(text, sizeof text, "%.0f fps  %ux %s", fps, scale, g_renderer_now ? "GPU" : "classic");
    const ps2::OnlineStatus on = ps2::online_status();
    if (on.on && n > 0 && n < static_cast<int>(sizeof text)) {
        if (on.rtt_ms >= 0) std::snprintf(text + n, sizeof text - n, "  online %d ms, delay %d", on.rtt_ms, on.delay);
        else std::snprintf(text + n, sizeof text - n, "  online, delay %d", on.delay);
    }
    if (g_stats_text != text) {
        g_stats_text = text;
        if (!g_menu.is_open() && g_note_text.empty()) menu_paint(false);
    }
}

void toggle_stats() {
    g_stats_on = !g_stats_on;
    if (!g_stats_on) g_stats_text.clear();
    if (!g_menu.is_open() && g_note_text.empty()) menu_paint(false);
}

void show_notice() {
    ps2::QuickNotice n;
    if (ps2::quick_notice(n)) {
        g_notice_text = n.text;
        g_notice_until = SDL_GetTicks() + (n.kind == 0 ? 5000u : 6000u);
        if (g_note_wanted && n.kind > 0) {  // the answer to a save or load that the menu asked for: shown over the picture for a moment
            g_note_wanted = false;
            if (!g_menu.is_open()) {
                g_note_text = n.text;
                g_note_until = SDL_GetTicks() + 2500;
                menu_paint(false);
            }
        }
        if (n.kind == 2 && g_pipe) g_pipe->flush();  // the sound from before the load (the tone comes on top of the game's sound, so it stays)
        if (g_beep_on && n.kind > 0) g_beep_request = n.kind;
        refresh_title();
    } else if (!g_notice_text.empty() && static_cast<Sint32>(SDL_GetTicks() - g_notice_until) >= 0) {
        g_notice_text.clear();
        refresh_title();
    }
    if (!g_note_text.empty() && static_cast<Sint32>(SDL_GetTicks() - g_note_until) >= 0) {
        g_note_text.clear();
        if (!g_menu.is_open()) menu_paint(false);
    }
    update_stats();
}

// PS2_HITCH_LOG=<ms>: SDL_PollEvent also pumps the system's messages and looks for controllers; say when it, or the handling of
// one event, took long (docs/hitches.md).
bool timed_poll_event(SDL_Event &e) {
    window_stage("asking the system for window events (SDL_PollEvent)");
    if (!ps2::hitch::on()) return SDL_PollEvent(&e) != 0;
    const auto t0 = ps2::hitch::Clock::now();
    const bool got = SDL_PollEvent(&e) != 0;
    const double ms = ps2::hitch::ms_since(t0);
    if (ms > ps2::hitch::threshold_ms() / 3)
        std::fprintf(stderr, "[hitch] SDL_PollEvent took %.1f ms (it returned %s, event type 0x%x)%s", ms, got ? "an event" : "nothing", got ? e.type : 0u, "\n");
    return got;
}

struct EventTimer {
    Uint32 type;
    ps2::hitch::Clock::time_point t0 = ps2::hitch::on() ? ps2::hitch::Clock::now() : ps2::hitch::Clock::time_point{};
    ~EventTimer() {
        if (!ps2::hitch::on()) return;
        const double ms = ps2::hitch::ms_since(t0);
        if (ms > ps2::hitch::threshold_ms() / 3) std::fprintf(stderr, "[hitch] handling the event of type 0x%x took %.1f ms%s", type, ms, "\n");
    }
};

void poll(const Uint8 *keyboard = nullptr) {
    window_stage("window thread: starting a pass of poll()");
    if (!g_script.empty()) play_pad_script();
    ps2::quick_watchdog();
    take_key_card_answer();
    bool scan = false;
    SDL_Event e;
    while (timed_poll_event(e)) {
        window_stage("handling a window event");
        const EventTimer event_timer{e.type};
        if (e.type == SDL_QUIT) {
            ps2::flush_memory_card();  // right away: a save made a moment ago must not wait for the emulation to wind down
            ps2::halt("window closed");
            close_menu("the window was closed");  // a game that waits for the menu must go on to see the halt
        }
        // A newly arrived Steam pad can replace a direct pad during this event
        // batch. Reconcile before a queued button can activate the menu twice.
        if (scan && (e.type == SDL_CONTROLLERBUTTONDOWN || e.type == SDL_CONTROLLERAXISMOTION)) {
            sync_pads(true);
            scan = false;
        }
        if (!accept_pad_event(e, scan)) continue;
        if (menu_event(e)) continue;
        if (e.type == SDL_KEYDOWN && e.key.keysym.scancode == SDL_SCANCODE_F11 && !e.key.repeat) toggle_fullscreen();
        // F1 the quick menu (menu_event), F5 quick save, F8 quick load, F9 "something is wrong here" (the game's own buttons: keys.ini,
        // host/keymap.cpp); a help key of the player's own shows the key card at once
        if (e.type == SDL_KEYDOWN && !e.key.repeat) {
            if (is_help_key(e.key.keysym.scancode))
                show_key_card((std::string("key ") + SDL_GetScancodeName(e.key.keysym.scancode) + " went down").c_str());
            if (e.key.keysym.scancode == SDL_SCANCODE_F2) cycle_look();
            if (e.key.keysym.scancode == SDL_SCANCODE_F5) ps2::quick_request(ps2::QuickKey::save);
            else if (e.key.keysym.scancode == SDL_SCANCODE_F8) ps2::quick_request(ps2::QuickKey::load);
            else if (e.key.keysym.scancode == SDL_SCANCODE_F9) ps2::quick_request(ps2::QuickKey::report);
            else if (e.key.keysym.scancode == SDL_SCANCODE_F10) {
                toggle_stats();
                write_effects();
            }
        }
        if (e.type == SDL_WINDOWEVENT && e.window.event == SDL_WINDOWEVENT_SIZE_CHANGED && g_gpu_present) {
            int w = 0, h = 0;
            SDL_GetWindowSizeInPixels(g_window, &w, &h);
            ps2::resize_window(static_cast<std::uint32_t>(w), static_cast<std::uint32_t>(h));
        }
        if (e.type == SDL_WINDOWEVENT && (e.window.event == SDL_WINDOWEVENT_SIZE_CHANGED || e.window.event == SDL_WINDOWEVENT_EXPOSED) && g_overlay_on)
            menu_paint(true);  // the panel for the new size
        if (e.type == SDL_WINDOWEVENT && (e.window.event == SDL_WINDOWEVENT_FOCUS_GAINED || e.window.event == SDL_WINDOWEVENT_FOCUS_LOST)) {
            if (e.window.event == SDL_WINDOWEVENT_FOCUS_GAINED) {
                g_focus_gained_ticks = SDL_GetTicks();
                reload_keys_if_changed();
            }
            apply_mouse_mode();
        }
        if (e.type == SDL_MOUSEMOTION && g_keys.mouse_stick) {
            g_mouse_sum_x += e.motion.xrel;
            g_mouse_sum_y += e.motion.yrel;
        }
        if (e.type == SDL_MOUSEWHEEL) {
            // a turn of the wheel is a press of about a tenth of a second, which the game sees for a few frames
            if (const int step = wheel_step(e.wheel)) (step > 0 ? g_wheel_up_until : g_wheel_down_until) = SDL_GetTicks() + 100;
        }
        if (e.type == SDL_JOYDEVICEADDED && !SDL_IsGameController(e.jdevice.which))
            std::fprintf(stderr, "[pad] %s has no SDL layout. Use a gamepad layout in Steam Input or add gamecontrollerdb.txt next to ps2run\n",
                         or_unknown(SDL_JoystickNameForIndex(e.jdevice.which)));
    }
    sync_pads(scan);
    for (auto &p : g_open_pads) {
        // Axis events are discarded while a pad connects or regains focus.
        if (p.resuming) stick_step(p, SDL_GameControllerGetAxis(p.pad, SDL_CONTROLLER_AXIS_LEFTY));
        p.resuming = false;
    }
    window_stage("reading the controllers");
    const auto after_events = ps2::hitch::on() ? ps2::hitch::Clock::now() : ps2::hitch::Clock::time_point{};
    if (!keyboard) keyboard = SDL_GetKeyboardState(nullptr);
    for (int port = 0; port < g_players; ++port) poll_port(port, keyboard);
    show_notice();
    service_settings();
    lobby_tick();
    if (g_page_lit && g_menu.is_open() && g_menu.on_controllers_page()) {  // a lit row goes dark again
        static Uint32 painted = 0;
        if (SDL_GetTicks() - painted > 100) {
            painted = SDL_GetTicks();
            menu_paint(true);
        }
    }
    if (g_menu_redraw) menu_show_again();
    if (ps2::hitch::on() && ps2::hitch::ms_since(after_events) > ps2::hitch::threshold_ms() / 3)
        std::fprintf(stderr, "[hitch] reading the controllers and the notice took %.1f ms%s", ps2::hitch::ms_since(after_events), "\n");
}

void show_pixels(const std::uint32_t *rgba, std::uint32_t w, std::uint32_t h) {
    if (w != g_tex_w || h != g_tex_h || g_tex_wide != ps2::g_options.widescreen) {
        g_tex_wide = ps2::g_options.widescreen;
        if (g_texture) SDL_DestroyTexture(g_texture);
        g_texture = SDL_CreateTexture(g_renderer, SDL_PIXELFORMAT_ABGR8888, SDL_TEXTUREACCESS_STREAMING, static_cast<int>(w), static_cast<int>(h));
        SDL_RenderSetLogicalSize(g_renderer, static_cast<int>(w), static_cast<int>(w) * (ps2::g_options.widescreen ? 9 : 3) / (ps2::g_options.widescreen ? 16 : 4));
        g_tex_w = w;
        g_tex_h = h;
    }
    SDL_UpdateTexture(g_texture, nullptr, rgba, static_cast<int>(w * 4));
    SDL_RenderClear(g_renderer);
    SDL_RenderCopy(g_renderer, g_texture, nullptr, nullptr);
    draw_menu_sdl();
    SDL_RenderPresent(g_renderer);
}

void present() {
    if (g_gpu_present) {
        ps2::present_frame();
        return;
    }
    std::uint32_t w = 0, h = 0;
    if (ps2::display_frame(g_pixels, w, h)) show_pixels(g_pixels.data(), w, h);
}

double audio_seconds() { return static_cast<double>(SDL_GetPerformanceCounter()) / static_cast<double>(SDL_GetPerformanceFrequency()); }

double queued_ms() { return g_pipe ? g_pipe->queued_ms() : 0.0; }  // the game's sound waiting for the device, in milliseconds of game time

void write_audio_dumps();
void note_audio();

// PS2_NO_LIMIT=1 (docs/speed.md): a window run goes as fast as it can, with no wait for the sound device and no wait for the clock, to
// measure what the processor threads and the graphics chip can do. The sound plays out of step (it is dropped when it runs too far
// behind). Off unless set; "0" counts as off.
// PS2_FAST_BOOT=N: the same until guest frame N, then the usual pace. The launcher sets it for online games, which start at boot on
// every computer: the game counts frames and never reads the host's clock, so going faster changes nothing the computers compare.
// While the game uses the memory card, and for 3.5 s (210 frames) after, it runs with no speed limit. A save of the profile is a burst of
// reads, about 175 frames of the "Save Game" screen with nothing to do, then about 2,500 page writes (7.5 s in all for one changed
// option, measured 2026-12-05). The other reads are at boot, before the intro film. The card answers at once
// here, so the data written is the same, only sooner; the sound of those frames is dropped. PS2_CARD_FAST=0 turns it off.
bool card_busy() {
    static const bool on = ps2::os::env("PS2_CARD_FAST") != "0";
    static std::uint64_t seen = 0, busy_until = 0;
    if (!on || ps2::online_status().on) return false;  // online, every computer keeps the same pace
    const std::uint64_t ops = ps2::memory_card_operations(), frame = ps2::frames_run();
    static const bool debug = ps2::os::env("PS2_PACE_DEBUG") == "1";
    if (debug && frame % 300 == 0) {
        std::uint32_t mode = 0, loading = 0;
        std::memcpy(&mode, ps2::g_ram + 0x537c90u, 4);
        std::memcpy(&loading, ps2::g_ram + 0x537e28u, 4);
        std::fprintf(stderr, "[pace-debug] frame %llu card ops %llu busy until %llu mode %u loading %u\n", static_cast<unsigned long long>(frame),
                     static_cast<unsigned long long>(ops), static_cast<unsigned long long>(busy_until), mode, loading);
    }
    if (ops != seen) {
        if (!busy_until || frame >= busy_until) std::fprintf(stderr, "[pace] the memory card is in use at frame %llu: no speed limit until it rests\n", static_cast<unsigned long long>(frame));
        busy_until = std::max(busy_until, frame + 210);
        seen = ops;
    }
    return frame < busy_until;
}

// ReStreet: the game's loading card (the player card with LOADING, before a match) runs with no speed limit too. The word at 0x537c90
// is the game's mode (0 in every menu, 1 in every match, 2 while it loads one) and the word at 0x537e28 is 1 only while loading (found
// 2026-12-05 from 7 states one route apart and checked in about 40 saved states). The card shows about 6.7 s at the game's pace, most
// of it with the disc idle and the game waiting; frames are the same, only sooner. PS2_LOAD_FAST=0 turns it off.
bool game_loading() {
    static const bool on = ps2::os::env("PS2_LOAD_FAST") != "0";
    if (!on || ps2::online_status().on) return false;  // online, every computer keeps the same pace
    std::uint32_t mode = 0, loading = 0;
    std::memcpy(&mode, ps2::g_ram + 0x537c90u, 4);
    std::memcpy(&loading, ps2::g_ram + 0x537e28u, 4);
    // Quitting a match from the pause menu leaves the same two words (2 and 1) for the whole menu that follows (found 2026-12-05 by replaying
    // a player's session: the main menu ran unpaced). So only a load entered from a menu (mode 0 before the 2) counts, and never for more
    // than 20 s (1,200 frames; a loading card takes about 400).
    static bool was = false;
    static std::uint32_t before = 0;  // the last mode other than 2
    static std::uint64_t since = 0;
    const std::uint64_t frame = ps2::frames_run();
    if (mode != 2) before = mode;
    bool now = mode == 2 && loading == 1 && before == 0;
    if (now && !was) since = frame;
    if (now && frame - since > 1200) now = false, before = 2;  // (stays off until the game leaves mode 2)
    if (now != was) {
        was = now;
        std::fprintf(stderr, "[pace] %s at frame %llu\n", now ? "the game is loading: no speed limit" : "loading done: the usual pace", static_cast<unsigned long long>(frame));
    }
    return now;
}

bool no_limit() {
    static const bool on = [] {
        const std::string value = ps2::os::env("PS2_NO_LIMIT");
        const bool set = !value.empty() && value != "0";
        if (set) std::fprintf(stderr, "[pace] PS2_NO_LIMIT is set: the game runs with no speed limit; the sound plays out of step\n");
        return set;
    }();
    static const std::uint64_t fast_until = [] {
        const std::string value = ps2::os::env("PS2_FAST_BOOT");
        return value.empty() ? 0ull : std::strtoull(value.c_str(), nullptr, 10);
    }();
    static bool told = false;
    if (card_busy() || game_loading()) return true;
    if (fast_until && !told) {
        if (ps2::frames_run() < fast_until) return true;
        told = true;
        std::fprintf(stderr, "[pace] fast boot done at frame %llu after %.1f s; the usual pace from now on\n",
                     static_cast<unsigned long long>(ps2::frames_run()), SDL_GetTicks() / 1000.0);
    }
    return on;
}

// PS2_PACE=audio: the sound device paces the game (the game waits while more than ~80 ms of sound is waiting), as before. A device
// that takes its sound in large blocks (wireless headsets over WASAPI) then makes the frames uneven: seven of 20 ms, one of 30 ms, one
// of 3 ms, about six times a second (measured with Urban Reign and a Corsair HS80), which shows as judder in every camera pan even
// at a steady 50 fps. By default the clock paces the game instead, one frame every 1/50 or 1/60 s, and the sound only steers that
// clock: frames up to 1% longer while more sound than kSteerMs is waiting, up to 1% shorter while less. The sound stretcher still
// covers a game that runs slow.
bool audio_paced() {
    static const bool on = ps2::os::env("PS2_PACE") == "audio";
    return on;
}

constexpr double kSteerMs = 90.0;  // the sound the clock-paced game keeps waiting for the device: enough that a device taking large blocks does not dip it under the stretcher's gap guard (~45 ms with a 20 ms frame), which would stretch the sound for no reason

// Sleep for most of the wait, then yield until the deadline. SDL_Delay needs a longer margin.
void wait_until(std::uint64_t target) {
    const std::uint64_t frequency = SDL_GetPerformanceFrequency();
    for (;;) {
        const std::uint64_t now = SDL_GetPerformanceCounter();
        if (now >= target) return;
        const double left_ms = static_cast<double>(target - now) * 1000.0 / static_cast<double>(frequency);
#ifdef __linux__
        // Leave only the last fraction of a millisecond to yield on a high-resolution timer.
        if (left_ms > 0.35) std::this_thread::sleep_for(std::chrono::duration<double, std::milli>(left_ms - 0.25));
#else
        if (left_ms > 2.0) SDL_Delay(static_cast<Uint32>(left_ms - 1.5));
#endif
        else std::this_thread::yield();
    }
}

void pace() {
    const bool unlimited = no_limit();
#ifdef PS2_GPU
    static const bool adaptive = g_renderer_now && ps2::os::env("PS2_ADAPTIVE_SCALE") == "1"
                                 && ps2::os::env("PS2_GS_SHADER").empty();
    if (adaptive) {
        using Clock = std::chrono::steady_clock;
        static AdaptiveScale scale;
        static auto last = Clock::now();
        const auto now = Clock::now();
        std::uint32_t mode = 0;
        std::memcpy(&mode, ps2::g_ram + 0x537c90u, 4);
        const bool playing = mode == 1 && !unlimited && !ps2::online_status().on;
        const unsigned requested = ps2::video_scale();
        const auto actual = scale.sample(requested, playing, std::chrono::duration<double, std::milli>(now - last).count(),
                                         ps2::g_options.pal ? 50 : 60);
        ps2::gs::gpu::scale_limit.store(actual < requested ? actual : 4u, std::memory_order_relaxed);
        last = now;
    }
#endif
    if (unlimited) return;
    static bool stuck = false;  // the device took no sound for a second; the clock paces the game until it takes some again
    if (g_audio && !audio_paced() && !stuck) {
        g_pipe->frame(audio_seconds());
        const double started = audio_seconds();
        const double frequency = static_cast<double>(SDL_GetPerformanceFrequency());
        const double steer = std::clamp((g_pipe->queued_ms() - kSteerMs) / kSteerMs * 0.02, -0.01, 0.01);
        const auto period = static_cast<std::uint64_t>(frequency / (ps2::g_options.pal ? 50.0 : 60.0) * (1.0 + steer));
        const std::uint64_t now = SDL_GetPerformanceCounter();
        // Up to PS2_PACE_CATCHUP frames late (default 1), the next frames run without waiting to make the time up; further behind (a load,
        // a hold) the count starts again from now. A wider window did not raise the 3x GPU renderer's 56 frames a second (2026-12-05: 56.1
        // against 56.4 and 55.9 against 55.0, the same silence): its slow frames come in GPU-bound stretches with no spare time to make up.
        static const std::uint64_t catch_up = [] {
            const std::string v = ps2::os::env("PS2_PACE_CATCHUP");
            const long n = v.empty() ? 1 : std::strtol(v.c_str(), nullptr, 10);
            return static_cast<std::uint64_t>(std::clamp(n, 1L, 60L));
        }();
        if (g_last && now < g_last + (catch_up + 1) * period) {
            g_last += period;
            wait_until(g_last);
        } else {
            g_last = now;
        }
        // a device that takes far less than the game makes (or none at all) must still hold the game: the old wait, as a ceiling
        const double hold = audio_seconds();
        while (g_pipe->queued_ms() > 3.0 * kSteerMs && audio_seconds() - hold < 1.0) SDL_Delay(1);
        const double waited = audio_seconds() - started;
        g_pipe->note_wait(waited);
        note_audio();
        if (audio_seconds() - hold >= 1.0) {
            std::fprintf(stderr, "[audio] the sound device took no sound for a second (unplugged?); the clock paces the game until it does\n");
            stuck = true;
        }
        return;
    }
    if (g_audio && !(stuck && g_pipe->full())) {
        // The audio device clock paces emulation: wait while more than ~80 ms of sound is waiting. The pipe times the game between
        // the frames (how much it slows down decides how much the sound is stretched) and does not count this wait as slowness.
        g_pipe->frame(audio_seconds());
        const double started = audio_seconds();
        while (g_pipe->full() && audio_seconds() - started < 1.0) SDL_Delay(1);  // at most a second: a stopped device must not hold the game
        const double waited = audio_seconds() - started;
        g_pipe->note_wait(waited);
        note_audio();
        if (!stuck && waited >= 1.0) std::fprintf(stderr, "[audio] the sound device took no sound for a second (unplugged?); the clock paces the game until it does\n");
        stuck = waited >= 1.0;
        return;
    }
    const std::uint64_t frequency = SDL_GetPerformanceFrequency();
    const std::uint64_t period = frequency / (ps2::g_options.pal ? 50 : 60);
    const std::uint64_t now = SDL_GetPerformanceCounter();
    if (g_last && now - g_last < period) {
        SDL_Delay(static_cast<Uint32>((period - (now - g_last)) * 1000 / frequency));
        g_last += period;
    } else {
        g_last = now;
    }
}

double process_cpu_seconds() {
#ifdef _WIN32
    FILETIME created, exited, kernel, user;
    GetProcessTimes(GetCurrentProcess(), &created, &exited, &kernel, &user);
    const auto ticks = [](const FILETIME &t) { return static_cast<double>((static_cast<std::uint64_t>(t.dwHighDateTime) << 32) | t.dwLowDateTime); };
    return (ticks(kernel) + ticks(user)) / 1e7;
#else
    rusage usage{};
    getrusage(RUSAGE_SELF, &usage);
    return static_cast<double>(usage.ru_utime.tv_sec + usage.ru_stime.tv_sec) + static_cast<double>(usage.ru_utime.tv_usec + usage.ru_stime.tv_usec) / 1e6;
#endif
}

double resident_mb() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS counters{};
    GetProcessMemoryInfo(GetCurrentProcess(), &counters, sizeof counters);
    return static_cast<double>(counters.WorkingSetSize) / (1024.0 * 1024.0);
#elif defined(__APPLE__)
    mach_task_basic_info_data_t info{};
    mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
    if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO, reinterpret_cast<task_info_t>(&info), &count) != KERN_SUCCESS) return 0.0;
    return static_cast<double>(info.resident_size) / (1024.0 * 1024.0);
#else
    long pages = 0, resident = 0;
    if (std::FILE *f = std::fopen("/proc/self/statm", "r")) {
        if (std::fscanf(f, "%ld %ld", &pages, &resident) != 2) resident = 0;
        std::fclose(f);
    }
    return static_cast<double>(resident) * static_cast<double>(sysconf(_SC_PAGESIZE)) / (1024.0 * 1024.0);
#endif
}

void show_speed() {
    static std::uint64_t start = 0, frames = 0;
    static double cpu_start = 0.0, gpu_start = 0.0;
    const std::uint64_t now = SDL_GetPerformanceCounter();
    const int cur_scale = static_cast<int>(ps2::video_scale());
    if (cur_scale != g_scale_now) {
        g_scale_now = g_scale_next = g_keys.scale = cur_scale;
        rewrite_keys_file([cur_scale](const std::string &t) { return keymap::with_scale(t, cur_scale); }, "resolution");
    }
    if (!start) {
        start = now;
        cpu_start = process_cpu_seconds();
        gpu_start = ps2::gpu_busy_ms();
    }
    ++frames;
    const double seconds = static_cast<double>(now - start) / static_cast<double>(SDL_GetPerformanceFrequency());
    if (seconds < 1.0) return;
    const double cpu = process_cpu_seconds(), gpu = ps2::gpu_busy_ms();
    char title[192];
    const double queued = queued_ms();
    char stretched[40] = "";  // "audio 62 ms" is the game's sound waiting; when it is played slower, by how much
    if (g_pipe && g_pipe->tempo() < 0.995) std::snprintf(stretched, sizeof stretched, ", stretched x%.1f", 1.0 / g_pipe->tempo());
    std::snprintf(title, sizeof title, "ps2-native-recomp  %.1f fps  CPU %.0f%%  GPU %.0f%%  RAM %.0f MB  audio %.0f ms%s", static_cast<double>(frames) / seconds,
                  (cpu - cpu_start) / seconds * 100.0, (gpu - gpu_start) / (seconds * 10.0), resident_mb(), queued, stretched);
    g_speed_title = title;
    refresh_title();
    start = now;
    frames = 0;
    cpu_start = cpu;
    gpu_start = gpu;
}

// PS2_PRESENT_LOG=1: once a second, how long the emulation thread waited per frame for the window thread (post_present: the
// window thread is two pictures behind) and for the sound (pace), and how the window thread's time was spent (docs/speed.md).
struct WaitLog {
    using Clock = std::chrono::steady_clock;
    bool on = std::getenv("PS2_PRESENT_LOG") != nullptr;
    Clock::time_point since = Clock::now();
    double post = 0, sound = 0, seen_working = 0, seen_idle = 0;
    double seen_gpu_busy_ms = ps2::gpu_busy_ms();
    std::atomic<double> working{0}, idle{0};  // written by the window thread, read by the emulation thread
    std::uint32_t frames = 0;
    static double ms(Clock::time_point from) { return std::chrono::duration<double, std::milli>(Clock::now() - from).count(); }
    void emulation_frame() {
        if (++frames < 60) return;
        const double seconds = std::chrono::duration<double>(Clock::now() - since).count();
        const double gpu_busy = ps2::gpu_busy_ms();
        std::fprintf(stderr, "[waits] %.1f frames/s; emulation thread per frame: waiting for the window thread %.2f ms, for the sound %.2f ms; window thread per second: rendering %.0f ms, no work %.0f ms; GPU busy %.2f ms/s\n",
                     frames / seconds, post / frames, sound / frames, (working.load() - seen_working) / seconds, (idle.load() - seen_idle) / seconds,
                     gpu_busy - seen_gpu_busy_ms);
        since = Clock::now();
        post = sound = 0;
        seen_working = working.load();
        seen_idle = idle.load();
        seen_gpu_busy_ms = gpu_busy;
        frames = 0;
    }
};
WaitLog g_waits;

// PS2_FRAME_LOG=<file>: one line per emulated frame, to find what happens when a scene suddenly gets slow (docs/speed.md, the arena).
// Columns: frame number, milliseconds since the previous frame, CPU milliseconds all the threads used meanwhile, milliseconds the emulation
// thread waited for the window thread and for the sound, shapes drawn, vector programs run by the slow interpreter, sound queued (ms),
// the time at the end of the frame (CLOCK_MONOTONIC seconds, the clock of perf record -k CLOCK_MONOTONIC, to find a slow frame in a profile).
struct FrameLog {
    std::FILE *file = nullptr;
    std::uint64_t last_counter = 0, last_prims = 0, last_interpreted = 0;
    double last_cpu = 0;
    FrameLog() {
        const std::string path = ps2::os::env("PS2_FRAME_LOG");
        if (!path.empty()) {
            file = ps2::os::open(path, "w");
            if (file) std::fprintf(file, "frame wall_ms cpu_ms wait_window_ms wait_sound_ms shapes interpreted audio_ms mono_s\n");
        }
    }
    void frame(double wait_window_ms, double wait_sound_ms, double queued_ms) {
        const std::uint64_t now = SDL_GetPerformanceCounter();
        const double cpu = process_cpu_seconds();
        const std::uint64_t prims = ps2::primitives_drawn(), interpreted = ps2::vu1_interpreted_calls();
        if (last_counter)
            std::fprintf(file, "%llu %.2f %.2f %.2f %.2f %llu %llu %.0f %.4f\n", static_cast<unsigned long long>(ps2::frames_run()),
                         static_cast<double>(now - last_counter) * 1000.0 / static_cast<double>(SDL_GetPerformanceFrequency()), (cpu - last_cpu) * 1000.0,
                         wait_window_ms, wait_sound_ms, static_cast<unsigned long long>(prims - last_prims), static_cast<unsigned long long>(interpreted - last_interpreted), queued_ms,
                         std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count());
        last_counter = now;
        last_cpu = cpu;
        last_prims = prims;
        last_interpreted = interpreted;
        if (ps2::frames_run() % 60 == 0) std::fflush(file);
    }
};
FrameLog g_frame_log;

// ReStreet: the game's own Audio / Video menu has a Resolution row (an APT edit) that stores the choice as visual
// option 1, which the game keeps at +0x168 of its settings object (pointer at 0x4779b4) and saves with the profile.
// Values 11-14 are inner resolution 1-4 (the game's own default for option 1 is 1, which must mean "no choice"),
// so any other value leaves keys.ini / PS2_SCALE / F1 in charge. Only a
// change of the game's value is applied, so F1 still works. PS2_GAME_RESOLUTION=0 turns this off.
void follow_game_resolution() {
    static const bool off = [] { const char *e = std::getenv("PS2_GAME_RESOLUTION"); return e && e[0] == '0'; }();
    static std::uint32_t last = 0;
    if (off) return;
    std::uint32_t settings = 0, value = 0;
    std::memcpy(&settings, ps2::g_ram + 0x4779b4u, 4);
    settings &= 0x1ffffffu;
    if (settings < 0x100000u || settings + 0x16cu > 0x2000000u) return;
    std::memcpy(&value, ps2::g_ram + settings + 0x168u, 4);
    if (value == last) return;
    last = value;
    if (value < 11 || value > 14 || value - 10 == ps2::video_scale()) return;
    ps2::set_video_scale(value - 10);
    std::fprintf(stderr, "[restreet] resolution %ux from the game's settings\n", value - 10);
}

// ReStreet: the game's own Widescreen option (Options > Audio/Video) is the word at 0x505884, 1 on and 0 off; the game switches its
// picture as soon as it changes (found 2026-12-05 by two states one frame apart that differ only by that toggle; 1 in every state of a
// card with the option on, 0 with it off or before a profile is loaded). With the Screen row on Auto the picture is shown at 16:9 while it is 1.
// PS2_GAME_WIDESCREEN=0 turns this off.
void follow_game_widescreen() {
    static const bool off = [] { const char *e = std::getenv("PS2_GAME_WIDESCREEN"); return e && e[0] == '0'; }();
    if (off || g_screen_mode != 2) return;
    std::uint32_t value = 0;
    std::memcpy(&value, ps2::g_ram + 0x505884u, 4);
    if (value > 1) return;  // not the option (another game, or memory not set up yet)
    if (ps2::g_options.widescreen != (value == 1)) {
        ps2::g_options.widescreen = value == 1;
        std::fprintf(stderr, "[restreet] screen %s from the game's Widescreen option\n", value ? "16:9" : "4:3");
    }
}

void on_vblank() {
    g_emu_frames.fetch_add(1, std::memory_order_relaxed);
    follow_game_resolution();
    follow_game_widescreen();
    show_speed();
    poll();
    present();
    pace();
    if (g_frame_log.file) g_frame_log.frame(0.0, 0.0, queued_ms());
    if (g_menu.is_open()) {  // the quick menu: this thread is the window's too, so it answers the window while the game waits
        const double since = audio_seconds();
        while (g_menu.is_open()) {
            poll();
            SDL_Delay(10);
        }
        if (g_pipe) g_pipe->note_wait(audio_seconds() - since);  // the wait is no slowness of the game: no stretched sound after it
        g_last = 0;
    }
}

// The quick menu with threads: the emulation thread waits here, at the end of its frame, until the menu closes.
void hold_for_menu() {
    if (!g_menu_hold.load(std::memory_order_acquire)) return;
    const double since = audio_seconds();
    while (g_menu_hold.load(std::memory_order_acquire)) std::this_thread::sleep_for(std::chrono::milliseconds(2));
    if (g_pipe) g_pipe->note_wait(audio_seconds() - since);  // the wait is no slowness of the game: no stretched sound after it
    g_last = 0;
}

// PS2_AUDIO_DUMP=<file.wav>: the sound exactly as the stretcher hands it to the sound device (no silence where it ran short),
// PS2_AUDIO_HEARD=<file.wav>: what the speaker got, silence included. 48000 Hz 16-bit stereo. The header is brought up to date
// about once a second, so a run that is killed keeps a file that plays up to there.
class WavOut {
public:
    ~WavOut() { close(); }
    bool open(const std::string &path) {
        file_ = ps2::os::open(path, "wb");
        if (!file_) std::fprintf(stderr, "[audio] cannot write %s\n", path.c_str());
        path_ = path;
        if (file_) header();
        return file_ != nullptr;
    }
    void write(const std::int16_t *samples, std::size_t frames) {
        if (!file_ || frames_ + frames > (0xFFFFFFFFull - 36) / 4) return;
        std::fwrite(samples, 4, frames, file_);
        frames_ += frames;
        if (frames_ - synced_ >= 48000) header();
    }
    void close() {
        if (!file_) return;
        header();
        std::fclose(file_);
        file_ = nullptr;
        std::fprintf(stderr, "[audio] wrote %llu samples (%.2f s) to %s\n", static_cast<unsigned long long>(frames_), static_cast<double>(frames_) / 48000.0, path_.c_str());
    }

private:
    void header() {
        const std::uint32_t bytes = static_cast<std::uint32_t>(frames_ * 4);
        const std::uint32_t words[] = {0x46464952u, 36 + bytes, 0x45564157u, 0x20746D66u, 16, 0x00020001u, 48000, 48000 * 4, 0x00100004u, 0x61746164u, bytes};
        std::fseek(file_, 0, SEEK_SET);
        std::fwrite(words, 4, sizeof words / 4, file_);
        std::fseek(file_, 0, SEEK_END);
        std::fflush(file_);
        synced_ = frames_;
    }
    std::FILE *file_ = nullptr;
    std::string path_;
    std::uint64_t frames_ = 0, synced_ = 0;
};

WavOut g_dump, g_heard;

// PS2_AUDIO_PUSHLOG=<file>: when the sound chip pushed its sound and when each video frame ended (time in seconds, kind and size, waiting
// ms, frame), written at the end. tests/stretch_test.cpp replay <file> runs the sound pipe on the real timing (docs/sound.md).
struct PushLog {
    struct Row {
        double time;
        int kind, frames;
        float waiting;
        unsigned frame;
    };
    std::vector<Row> rows;
    std::string path = ps2::os::env("PS2_AUDIO_PUSHLOG");
    void add(int kind, int frames, double now) {
        if (!path.empty()) rows.push_back({now, kind, frames, static_cast<float>(queued_ms()), static_cast<unsigned>(ps2::frames_run())});
    }
    void write() {
        if (path.empty()) return;
        if (std::FILE *f = ps2::os::open(path, "w")) {
            for (const Row &r : rows) std::fprintf(f, "%.6f %d %.1f %u\n", r.time, r.kind * 100000 + r.frames, static_cast<double>(r.waiting), r.frame);
            std::fclose(f);
        }
        path.clear();
    }
};
PushLog g_pushlog;

struct Tone {
    int hz, ms;
};
constexpr Tone kBeepSaved[] = {{1047, 90}};
constexpr Tone kBeepLoaded[] = {{784, 80}, {0, 40}, {1047, 80}};
constexpr Tone kBeepReport[] = {{1047, 70}, {0, 40}, {784, 70}, {0, 40}, {523, 110}};
constexpr Tone kBeepTrouble[] = {{196, 300}};
bool g_beep_running = false;

// Adds the tone that was asked for to the game's sound (48000 Hz stereo), in place. Runs on the sound device's thread.
void mix_beep(std::int16_t *samples, std::size_t frames) {
    static const Tone *seq = nullptr;
    static std::size_t count = 0, index = 0;
    static int left = 0, total = 0;
    static double phase = 0.0;
    if (const int kind = g_beep_request.exchange(0)) {
        seq = kind == 1 ? kBeepSaved : kind == 2 ? kBeepLoaded : kind == 3 ? kBeepReport : kBeepTrouble;
        count = kind == 1 ? std::size(kBeepSaved) : kind == 2 ? std::size(kBeepLoaded) : kind == 3 ? std::size(kBeepReport) : std::size(kBeepTrouble);
        index = 0;
        total = left = seq[0].ms * 48;
        phase = 0.0;
    }
    g_beep_running = seq != nullptr;
    for (std::size_t i = 0; seq && i < frames; ++i) {
        while (left == 0) {
            if (++index >= count) {
                seq = nullptr;
                g_beep_running = false;
                return;
            }
            total = left = seq[index].ms * 48;
            phase = 0.0;
        }
        const int position = total - left--;
        if (!seq[index].hz) continue;
        const double ramp = std::min({1.0, position / 240.0, left / 240.0});  // 5 ms in and out, so the tone does not click
        const int v = static_cast<int>(std::sin(phase) * ramp * 3500.0);
        phase += 2.0 * 3.14159265358979 * seq[index].hz / 48000.0;
        for (int ch = 0; ch < 2; ++ch) samples[i * 2 + ch] = static_cast<std::int16_t>(std::clamp(samples[i * 2 + ch] + v, -32768, 32767));
    }
}

// The sound chip's batches of 32 frames arrive here on the emulation thread.
void queue_audio(const std::int16_t *samples, std::size_t frames) {
    const double now = audio_seconds();
    g_pushlog.add(0, static_cast<int>(frames), now);
    g_pipe->push(samples, frames, now);
}

// The sound device asks for its next block (its own thread): the pipe hands over the game's sound, stretched when the game is slow,
// and the tone for F5, F8 and F9 is mixed on top.
void audio_callback(void *, Uint8 *stream, int length) {
    static thread_local bool named = false;  // the sound device's own thread
    if (!named) {
        named = true;
        ps2::crash::enter_thread(ps2::crash::Thread::Sound);
    }
    ps2::crash::test_poll(ps2::crash::Thread::Sound);
    g_pipe->render(reinterpret_cast<std::int16_t *>(stream), static_cast<std::size_t>(length) / 4, audio_seconds(), mix_beep);
}

void write_audio_dumps() {
    static std::vector<std::int16_t> chunk;
    if (g_pipe->device_tap.on) {
        chunk.clear();
        g_pipe->device_tap.take(chunk);
        g_dump.write(chunk.data(), chunk.size() / 2);
    }
    if (g_pipe->heard_tap.on) {
        chunk.clear();
        g_pipe->heard_tap.take(chunk);
        g_heard.write(chunk.data(), chunk.size() / 2);
    }
}

// once per video frame (from pace): the dump files, and a line when the sound had to stop for lack of sound
void note_audio() {
    static std::uint64_t seen = 0, last_report = 0;
    write_audio_dumps();
    g_pushlog.add(1, 0, audio_seconds());
    const std::uint64_t dry = g_pipe->stats().dry;
    const std::uint64_t now = SDL_GetPerformanceCounter();
    if (dry > seen && (!last_report || now - last_report > 5 * SDL_GetPerformanceFrequency())) {
        std::fprintf(stderr, "[audio] the sound ran dry at frame %llu (%llu times so far): the game runs slower than real time%s\n", static_cast<unsigned long long>(ps2::frames_run()),
                     static_cast<unsigned long long>(dry), g_pipe->config().stretch ? " than the sound can be stretched to" : "");
        last_report = now;
    }
    seen = dry;
}

// at the end of a window run: how much sound the game made, how it was played, and how much silence there was
void finish_audio() {
    if (g_audio && g_pipe) {
        SDL_CloseAudioDevice(g_audio);  // the device thread stops here
        g_audio = 0;
        write_audio_dumps();
        const ps2sound::PipeStats s = g_pipe->stats();
        const double wall = s.first >= 0.0 ? s.last - s.first : 0.0;
        std::fprintf(stderr, "[audio] the device got %.2f s of sound in %.2f s; the queue ran dry %llu times (about %.2f s of silence in between), %llu samples dropped\n",
                     static_cast<double>(s.pushed) / 48000.0, wall, static_cast<unsigned long long>(s.dry), static_cast<double>(s.silence) / 48000.0,
                     static_cast<unsigned long long>(s.dropped));
        if (g_pipe->config().stretch)
            std::fprintf(stderr, "[audio] stretching: %.2f s of game sound played as %.2f s, %.2f s of that stretched (slowest tempo x%.2f; %.2f s at the limit of x%.1f, where it runs dry like without stretching)\n",
                         s.consumed / 48000.0, static_cast<double>(s.played) / 48000.0, static_cast<double>(s.stretched) / 48000.0, 1.0 / s.slowest,
                         static_cast<double>(s.at_cap) / 48000.0, g_pipe->config().max_ratio);
        else
            std::fprintf(stderr, "[audio] stretching is off (PS2_AUDIO_STRETCH=0)\n");
        g_pushlog.write();
        g_dump.close();
        g_heard.close();
    }
}

}

void poll_input(const unsigned char *keyboard) { poll(keyboard); }

void read_input_settings(const std::string &keys_path) {
    g_keys_path = keys_path;
    g_keyboard_seat = 0;
    read_seats();
    load_keys();
}

bool open_window(bool fullscreen) {
    const std::string script = ps2::os::env("PS2_PAD_SCRIPT"), pad_log = ps2::os::env("PS2_PAD_LOG"), no_beep = ps2::os::env("PS2_NO_BEEP");
    g_beep_on = no_beep.empty() || no_beep == "0";
    g_pad_log = !pad_log.empty() && pad_log != "0";
    if (!script.empty()) SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
#ifdef __linux__
    // SDL2 otherwise hides Steam virtual pads by default. Honour Steam's own
    // filtering in Auto and opt in explicitly for the two manual Steam modes.
    constexpr auto hint = "SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD";
    if (g_controller_source == controllers::Source::steam || g_controller_source == controllers::Source::mixed)
        SDL_SetHintWithPriority(hint, "1", SDL_HINT_OVERRIDE);
    else if (!ps2::os::env("SteamAppId").empty() || !ps2::os::env("SteamGameId").empty())
        SDL_SetHintWithPriority(hint, "1", SDL_HINT_DEFAULT);
#endif
    SDL_SetHint(SDL_HINT_GAMECONTROLLER_USE_BUTTON_LABELS, "0");  // by place: Cross is the bottom button of every controller, Nintendo's too
    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_GAMECONTROLLER) != 0) {
        std::fprintf(stderr, "SDL: %s\n", SDL_GetError());
        return false;
    }
    // button layouts for pads SDL does not know by itself: a gamecontrollerdb.txt next to ps2run (SDL_GAMECONTROLLERCONFIG_FILE
    // and SDL_GAMECONTROLLERCONFIG work too)
    if (char *base = SDL_GetBasePath()) {
        const std::string db = std::string(base) + "gamecontrollerdb.txt";
        SDL_free(base);
        if (SDL_RWops *file = SDL_RWFromFile(db.c_str(), "rb")) std::fprintf(stderr, "[pad] %d button layouts from %s\n", SDL_GameControllerAddMappingsFromRW(file, 1), db.c_str());
    }
    if (!script.empty()) load_pad_script(script);
    read_effects();
    if (const std::string word = ps2::os::env("PS2_LOOK"); !word.empty()) {
        for (int i = 0; i < keymap::kLookCount; ++i)
            if (word == keymap::look_word(i) || word == std::to_string(i)) g_look = i, g_look_forced = true;
        if (!g_look_forced) std::fprintf(stderr, "[video] PS2_LOOK=%s is not crisp, crisp_edges, soft, soft_edges, sharp, sharp_edges or 0 to 5, ignored\n", word.c_str());
    }
    const std::string keys = ps2::os::env("PS2_KEYS");
    read_input_settings(keys.empty() ? ps2::quick_folder("keys.ini") : keys);  // next to the memory card, like the quick saves
    // The inner resolution: PS2_SCALE when it is set, else the 'scale' line of keys.ini (the quick menu writes it), else 1. It is read
    // when the graphics start (run_window, after this), so setting it here is in time.
    g_scale_locked = !ps2::os::env("PS2_SCALE").empty();
    if (!g_scale_locked && g_keys.scale >= 1 && g_keys.scale <= 4) {
        ps2::os::set_env("PS2_SCALE", std::to_string(g_keys.scale));
        std::fprintf(stderr, "[video] resolution %dx from %s (scale = %d)\n", g_keys.scale, g_keys_path.c_str(), g_keys.scale);
    }
    // The picture pace (ps2/pace.hpp): the 'pace' line of keys.ini, unless PS2_PACE is set. The runtime reads it at boot, after this.
    if (!g_keys.pace.empty() && ps2::os::env("PS2_PACE").empty()) {
        ps2::os::set_env("PS2_PACE", g_keys.pace);
        ps2::os::set_env("PS2_PACE_FROM", g_keys_path);
    }
    g_scale_now = std::clamp(std::atoi(ps2::os::env("PS2_SCALE").c_str()), 1, 4);
    g_scale_next = g_scale_now;
    ps2::set_video_scale(static_cast<std::uint32_t>(g_scale_now));
    // the 2D art filter the same way: PS2_SHARP_2D, else the 'sharp_2d' line of keys.ini, else sharp (gpu.cpp reads it at its start)
    g_sharp_locked = !ps2::os::env("PS2_SHARP_2D").empty();
    if (!g_sharp_locked && g_keys.sharp_2d >= 0) ps2::os::set_env("PS2_SHARP_2D", std::to_string(g_keys.sharp_2d));
    g_sharp_now = ps2::os::env("PS2_SHARP_2D").empty() ? 1 : std::clamp(std::atoi(ps2::os::env("PS2_SHARP_2D").c_str()), 0, 2);
    g_sharp_next = g_sharp_locked ? g_sharp_now : (g_keys.sharp_2d >= 0 ? g_keys.sharp_2d : g_sharp_now);
    Uint32 flags = SDL_WINDOW_RESIZABLE | SDL_WINDOW_ALLOW_HIGHDPI | (fullscreen ? SDL_WINDOW_FULLSCREEN_DESKTOP : 0u);
#ifdef __APPLE__
    if (!std::getenv("PS2_SDL_RENDERER")) flags |= SDL_WINDOW_METAL;
#endif
    g_game_title = ps2::os::env("PS2_WINDOW_TITLE");
    const std::string initial_title = g_game_title.empty() ? g_speed_title : g_game_title + "   |   " + g_speed_title;
    g_window = SDL_CreateWindow(initial_title.c_str(), SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED, ps2::g_options.widescreen || g_screen_mode == 2 ? 1280 : 960, 720, flags);  // Auto: most cards have the game's Widescreen on
    if (!g_window) {
        std::fprintf(stderr, "SDL: %s\n", SDL_GetError());
        return false;
    }
    SDL_ShowWindow(g_window);
    SDL_RaiseWindow(g_window);
#ifdef _WIN32
    SDL_SysWMinfo wm_info;
    SDL_VERSION(&wm_info.version);
    if (SDL_GetWindowWMInfo(g_window, &wm_info) && wm_info.subsystem == SDL_SYSWM_WINDOWS) {
        ShowWindow(static_cast<HWND>(wm_info.info.win.window), SW_SHOWNORMAL);
        SetForegroundWindow(static_cast<HWND>(wm_info.info.win.window));
    }
#endif
    SDL_SetHint(SDL_HINT_RENDER_SCALE_QUALITY, "linear");
    SDL_AudioSpec want{}, have{};
    want.freq = 48000;
    want.format = AUDIO_S16SYS;
    want.channels = 2;
    want.samples = 1024;
    // PS2_AUDIO_STRETCH=0 plays the sound as it comes (silence where it runs short); PS2_AUDIO_STRETCH_MAX=<ratio> changes the limit
    static ps2sound::PipeConfig config;
    const std::string stretch = ps2::os::env("PS2_AUDIO_STRETCH"), stretch_max = ps2::os::env("PS2_AUDIO_STRETCH_MAX");
    config.stretch = stretch != "0";
    if (const double limit = std::atof(stretch_max.c_str()); limit >= 1.5 && limit <= 20.0) config.max_ratio = limit;
    static ps2sound::SoundPipe pipe(config);
    g_pipe = &pipe;
    want.callback = audio_callback;
    g_audio = SDL_OpenAudioDevice(nullptr, 0, &want, &have, 0);
    if (g_audio) {
        // SDL converts the 48000 Hz stereo queue to whatever the device itself runs at
        SDL_AudioSpec device{};
        char *name = nullptr;
        if (SDL_GetDefaultAudioInfo(&name, &device, 0) == 0)
            std::fprintf(stderr, "[audio] sound device %s (%s): %d Hz, %d channels; the game's sound is 48000 Hz stereo\n", name ? name : "?",
                         SDL_GetCurrentAudioDriver(), device.freq, device.channels);
        SDL_free(name);
        const std::string dump = ps2::os::env("PS2_AUDIO_DUMP");
        if (!dump.empty() && g_dump.open(dump)) {
            g_pipe->device_tap.on = true;
            std::fprintf(stderr, "[audio] writing the sound that goes to the device to %s\n", dump.c_str());
        }
        const std::string heard = ps2::os::env("PS2_AUDIO_HEARD");
        if (!heard.empty() && g_heard.open(heard)) {
            g_pipe->heard_tap.on = true;
            std::fprintf(stderr, "[audio] writing what the speaker plays (silence included) to %s\n", heard.c_str());
        }
        std::fprintf(stderr, "[audio] %s\n", config.stretch ? "when the game runs slower than real time its sound is played slower, with the same pitch (PS2_AUDIO_STRETCH=0 switches that off)"
                                                          : "stretching is off: the sound is played as it comes, with silence where the game was too slow");
        SDL_PauseAudioDevice(g_audio, 0);
        ps2::set_audio_sink(queue_audio);
    } else {
        std::fprintf(stderr, "[audio] no sound device: %s\n", SDL_GetError());
    }
    discover_pads();
    SDL_ShowCursor(SDL_DISABLE);  // no pointer over the game (the title bar and the window's edge still show it)
    g_notice_text = kStartNotice;
    std::fprintf(stderr, "[menu] the quick menu: F1%s on the keyboard, hold Select then press Start (or Guide) on a controller\n",
                 g_keys.inputs[keymap::Menu].empty() ? "" : (" or " + keymap::input_name(g_keys.inputs[keymap::Menu][0])).c_str());
    g_notice_until = SDL_GetTicks() + 30000;
    refresh_title();
    apply_mouse_mode();
    return true;
}

#ifdef __linux__
// A window run whose game stops (no new frame) used to stay silent: the owner closed the window, nothing answered, the compositor's
// "not responding" window killed the process, and the log ended without a word about where the threads were. This watches the frame
// counter; after kWatchdogSeconds without a new frame it writes one line and the stack of every thread (each thread is sent SIGUSR2 and
// writes its own, which is what the unwinder needs), once per stall. Nothing here touches the game.
namespace {
constexpr int kWatchdogSeconds = 10;
std::atomic<int> g_stack_done{0};

void write_number(long long value) {
    char digits[24];
    int n = 0;
    unsigned long long v = value < 0 ? 0ull : static_cast<unsigned long long>(value);
    do digits[n++] = static_cast<char>('0' + v % 10);
    while ((v /= 10) && n < 23);
    char text[24];
    for (int i = 0; i < n; ++i) text[i] = digits[n - 1 - i];
    ssize_t ignored = write(2, text, static_cast<std::size_t>(n));
    (void)ignored;
}

void on_stack_request(int) {
    const int saved = errno;
    char name[32] = {};
    prctl(PR_GET_NAME, name, 0, 0, 0);
    ssize_t ignored = write(2, "[watchdog] thread ", 18);
    write_number(syscall(SYS_gettid));
    ignored = write(2, " (", 2);
    ignored = write(2, name, std::strlen(name));
    ignored = write(2, "):\n", 3);
    (void)ignored;
#ifdef __GLIBC__
    void *frames[48];
    const int count = backtrace(frames, 48);
    backtrace_symbols_fd(frames, count, 2);
#endif
    g_stack_done.fetch_add(1);
    errno = saved;
}

void report_threads(std::uint64_t frame, int stalled_seconds) {
    std::fprintf(stderr, "[watchdog] no new frame for %d s (stuck at frame %llu); the stack of every thread, as addresses in ps2run (addr2line -f -C -e ps2run <address>):\n", stalled_seconds,
                 static_cast<unsigned long long>(frame));
    {
        const ps2::hitch::PresentStage &stage = ps2::hitch::present_stage();
        const char *where = stage.name.load(std::memory_order_acquire);
        if (where)
            std::fprintf(stderr, "[watchdog] the window thread has been in \"%s\" for %.1f s\n", where,
                         static_cast<double>(ps2::hitch::now_ns() - stage.since_ns.load(std::memory_order_relaxed)) / 1e9);
        else
            std::fprintf(stderr, "[watchdog] the window thread is not in the hand-over of a picture to the screen\n");
        const char *loop = g_window_stage.load(std::memory_order_acquire);
        if (loop)
            std::fprintf(stderr, "[watchdog] the window thread's loop has been in \"%s\" for %.1f s\n", loop,
                         static_cast<double>(ps2::hitch::now_ns() - g_window_stage_since_ns.load(std::memory_order_relaxed)) / 1e9);
        if (g_card.state.load() == 1) std::fprintf(stderr, "[watchdog] the key card is open (its box runs on a thread of its own)\n");
    }
    std::fflush(stderr);
    const pid_t self = getpid();
    std::error_code error;
    for (const auto &entry : std::filesystem::directory_iterator("/proc/self/task", error)) {
        const long tid = std::strtol(entry.path().filename().string().c_str(), nullptr, 10);
        if (tid <= 0 || tid == syscall(SYS_gettid)) continue;
        const int before = g_stack_done.load();
        if (syscall(SYS_tgkill, self, tid, SIGUSR2) != 0) continue;
        for (int waited = 0; g_stack_done.load() == before && waited < 500; ++waited) std::this_thread::sleep_for(std::chrono::milliseconds(2));
        if (g_stack_done.load() == before) std::fprintf(stderr, "[watchdog] thread %ld did not answer in 1 s (blocked inside the kernel)\n", tid);
    }
}

void watchdog() {
    ps2::crash::enter_thread(ps2::crash::Thread::Watchdog);
    std::signal(SIGUSR2, on_stack_request);
#ifdef __GLIBC__
    void *warm[2];
    backtrace(warm, 2);  // loads the unwinder now, not inside the handler
#endif
    std::uint64_t seen = ps2::frames_run();
    auto since = std::chrono::steady_clock::now();
    bool reported = false;
    for (;;) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
        const std::uint64_t frame = ps2::frames_run();
        const auto now = std::chrono::steady_clock::now();
        const int stalled = static_cast<int>(std::chrono::duration_cast<std::chrono::seconds>(now - since).count());
        if (g_menu_hold.load()) since = now;  // the game waits for the quick menu: no stall
        if (frame != seen) {
            if (reported) std::fprintf(stderr, "[watchdog] the game runs again at frame %llu after %d s\n", static_cast<unsigned long long>(frame), stalled);
            seen = frame;
            since = now;
            reported = false;
        } else if (!reported && stalled >= kWatchdogSeconds) {
            reported = true;
            report_threads(frame, stalled);
        }
    }
}
}  // namespace
#endif

void enable_menu_preview() { ps2::menu::set_settings_handler(settings_page); }

int run_window(const std::function<int()> &emulate) {
    if (g_lobby.start_from_env())  // started by the launcher: its lobby is on the Online page, and an online game's end goes back to it
        ps2::g_options.on_online_end = [](const std::string &why) { g_lobby.send("ended\t" + why); };
    ps2::init_graphics();
    g_gpu_present = attach_gpu();
    std::fprintf(stderr, "[window] %s\n", g_gpu_present ? "presenting through WebGPU" : "presenting through SDL");
    if (!g_gpu_present && !create_renderer()) return 1;
    const bool threads = !std::getenv("PS2_ONE_THREAD") && !std::getenv("PS2_TIME") && ps2::g_options.frames_dir.empty();
    if (ps2::os::env("PS2_NATIVE_SETTINGS") == "1")
        ps2::menu::set_settings_handler(threads ? request_settings : settings_page);
    if (!threads) {
        ps2::g_options.on_vblank = on_vblank;
        // The game runs on this thread, so while it waits for a live translation (15 to 35 s) it must still take the window's messages, or
        // Windows marks the window "not responding" and ends the program when it is clicked (ee_live.cpp, while_pumping).
        ps2::g_options.keep_alive = [] { poll(); };
        const int result = emulate();
        finish_audio();
#ifdef __APPLE__
        destroy_metal_view();
#endif
        return result;
    }
    ps2::g_options.on_vblank = [] {
        g_emu_frames.fetch_add(1, std::memory_order_relaxed);
        follow_game_widescreen();
        // Let the drawing thread work while the clock runs, then release the picture at
        // the deadline. PS2_PACE_BEFORE_PRESENT=0 restores the previous order.
        static const bool before = ps2::os::env("PS2_PACE_BEFORE_PRESENT") != "0" && !audio_paced();
        const auto start = WaitLog::Clock::now();
        if (before) pace();
        const auto t0 = WaitLog::Clock::now();
        ps2::post_present();
        const auto t1 = WaitLog::Clock::now();
        if (!before) pace();
        hold_for_menu();
        const double pace_ms = std::chrono::duration<double, std::milli>(t0 - start).count() + WaitLog::ms(t1);
        if (ps2::hitch::on()) {  // PS2_HITCH_LOG=<ms>: a frame of the emulation thread that took long, and what it waited for (docs/hitches.md)
            static auto last = WaitLog::Clock::now();
            static double last_cpu = ps2::hitch::thread_cpu_ms();
            const auto now = WaitLog::Clock::now();
            const double frame_ms = std::chrono::duration<double, std::milli>(now - last).count(), cpu = ps2::hitch::thread_cpu_ms();
            if (frame_ms > ps2::hitch::threshold_ms())
                std::fprintf(stderr, "[hitch] frame %llu took %.1f ms: waited for the window thread %.1f ms, for the sound %.1f ms; the emulation thread itself used %.1f ms of CPU; sound queued %.0f ms\n",
                             static_cast<unsigned long long>(ps2::frames_run()), frame_ms, std::chrono::duration<double, std::milli>(t1 - t0).count(), pace_ms, cpu - last_cpu, queued_ms());
            last = now;
            last_cpu = cpu;
        }
        if (g_frame_log.file)
            g_frame_log.frame(std::chrono::duration<double, std::milli>(t1 - t0).count(), pace_ms, queued_ms());
        if (g_waits.on) {
            g_waits.post += std::chrono::duration<double, std::milli>(t1 - t0).count();
            g_waits.sound += pace_ms;
            g_waits.emulation_frame();
        }
    };
    ps2::start_render_thread();
    if (!std::getenv("PS2_NO_VU_THREAD")) {
        ps2::start_vu_thread();
        std::thread(ps2::run_vu_thread).detach();
    }
#ifdef __linux__
    if (!std::getenv("PS2_NO_WATCHDOG")) std::thread(watchdog).detach();
#endif
    std::atomic<bool> done{false};
    int result = 0;
    ps2::host::BigStackThread emulation([&] {
        result = emulate();
        done.store(true);
        ps2::wake_render_thread();
    });
    const std::function<void(const std::uint32_t *, std::uint32_t, std::uint32_t)> copy = show_pixels, none;
    while (!done.load()) {
        if (ps2::hitch::on()) {  // PS2_HITCH_LOG=<ms>: the window's own event handling
            const auto p0 = WaitLog::Clock::now();
            poll();
            const double p_ms = WaitLog::ms(p0);
            if (p_ms > ps2::hitch::threshold_ms() / 3) std::fprintf(stderr, "[hitch] window event polling took %.1f ms (around frame %llu)\n", p_ms, static_cast<unsigned long long>(ps2::frames_run()));
        } else {
            poll();
        }
        window_stage("drawing the pictures of the emulation (render_pending)");
        if (!g_waits.on) {
            if (ps2::render_pending(g_gpu_present, g_gpu_present ? none : copy, show_speed, 8.0) == ps2::Rendered::idle) {
                window_stage("waiting for the emulation to post work (wait_render_work)");
                ps2::wait_render_work(4);
            }
            continue;
        }
        const auto t0 = WaitLog::Clock::now();
        const bool idle = ps2::render_pending(g_gpu_present, g_gpu_present ? none : copy, show_speed, 8.0) == ps2::Rendered::idle;
        const auto t1 = WaitLog::Clock::now();
        if (idle) {
            window_stage("waiting for the emulation to post work (wait_render_work)");
            ps2::wait_render_work(4);
        }
        g_waits.working.store(g_waits.working.load() + std::chrono::duration<double, std::milli>(t1 - t0).count());
        if (idle) g_waits.idle.store(g_waits.idle.load() + WaitLog::ms(t1));
    }
    emulation.join();
    ps2::flush_memory_card();
    finish_audio();
#ifdef __APPLE__
    destroy_metal_view();
#endif
    if (g_card.state.load() == 0) SDL_Quit();  // a key card still open is on a thread inside SDL: the program ends without taking SDL down under it
    if (ps2::g_options.on_exit) ps2::g_options.on_exit();  // the host's log copy hands over the last lines before the process ends
    std::fflush(nullptr);
#ifdef PS2_PROFILE_GENERATE
    __llvm_profile_write_file();  // (./restreet tune: the profile would be lost with the quick exit)
#endif
    std::_Exit(result);
}
