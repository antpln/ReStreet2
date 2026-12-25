// Tests the game controller path without a controller: SDL virtual controllers go through host/window.cpp (the code a window
// run uses) into the console's controller ports (runtime/src/iop/sio2.cpp), and the test reads back the bytes a game's pad
// driver gets, the way the IOP asks for them. No game is needed.
//
//   cmake --build build --target ps2padtest && build/ps2padtest
//
// It prints every check and ends with "pad test: N checks, M failed"; the exit code is 1 when one failed.

#define SDL_MAIN_HANDLED
#include "iop/sio2.hpp"
#include "keymap.hpp"
#include "ps2/os.hpp"
#include "ps2/menu_link.hpp"
#include "ps2/system.hpp"
#include "window.hpp"

#include <SDL.h>

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace {

int g_checks = 0, g_failed = 0;
Uint8 g_keyboard[SDL_NUM_SCANCODES] = {};

// One pass of the window's input code, then the frame boundary the emulation would reach: the host's pad state only goes on to the
// console's ports when the emulation takes it over once per frame (latch_pads in runtime/src/system.cpp, since 2026-10-25).
void pump() {
    poll_input(g_keyboard);
    ps2::latch_pads_now();
}

void check(bool ok, const char *format, ...) {
    ++g_checks;
    if (!ok) ++g_failed;
    std::printf("  [%s] ", ok ? "ok" : "FAIL");
    va_list args;
    va_start(args, format);
    std::vprintf(format, args);
    va_end(args);
    std::printf("\n");
}

// One exchange with the controller in `port` (0 or 1) as the IOP's pad driver makes it: the command bytes go into the SIO2
// FIFO and the same number of bytes comes back.
std::vector<std::uint8_t> exchange(int port, std::vector<std::uint8_t> command) {
    namespace sio2 = ps2::iop::sio2;
    sio2::write(0x1F808268u, 0xCu);
    const auto n = static_cast<std::uint32_t>(command.size());
    sio2::write(0x1F808200u, static_cast<std::uint32_t>(port) | (n << 8) | (n << 18));
    for (std::uint8_t b : command) sio2::write(0x1F808260u, b);
    std::vector<std::uint8_t> answer;
    for (std::uint32_t i = 0; i < n; ++i) answer.push_back(static_cast<std::uint8_t>(sio2::read(0x1F808264u)));
    return answer;
}

// the PS2 pad's state request (0x42) in pressure mode: 21 bytes back, buttons active low in 3 and 4, then the sticks (right
// x, right y, left x, left y) and twelve pressures (right left up down triangle circle cross square L1 R1 L2 R2)
std::vector<std::uint8_t> poll_state(int port, std::uint8_t small = 0, std::uint8_t large = 0) {
    std::vector<std::uint8_t> command(21, 0);
    command[0] = 0x01;
    command[1] = 0x42;
    command[3] = small;
    command[4] = large;
    return exchange(port, command);
}

std::uint16_t buttons(const std::vector<std::uint8_t> &a) { return static_cast<std::uint16_t>(~(a[3] | (a[4] << 8))); }

// what a game's pad library does at start: config mode, analog and locked, all pressures on, motors 0 and 1, config off
void set_up_pad(int port) {
    exchange(port, {0x01, 0x43, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00});
    exchange(port, {0x01, 0x44, 0x00, 0x01, 0x03, 0x00, 0x00, 0x00, 0x00});
    exchange(port, {0x01, 0x4F, 0x00, 0xFF, 0xFF, 0x03, 0x00, 0x00, 0x00});
    exchange(port, {0x01, 0x4D, 0x00, 0x00, 0x01, 0xFF, 0xFF, 0xFF, 0xFF});
    exchange(port, {0x01, 0x43, 0x00, 0x00, 0x5A, 0x5A, 0x5A, 0x5A, 0x5A});
}

struct Virtual {
    SDL_Joystick *joystick = nullptr;
    Uint16 low = 0, high = 0;
    int rumbles = 0;
};
Virtual g_virtual[5];

int SDLCALL on_rumble(void *user, Uint16 low, Uint16 high) {
    Virtual &v = *static_cast<Virtual *>(user);
    v.low = low;
    v.high = high;
    ++v.rumbles;
    return virtual_rumble_success();
}

void plug(int n, bool identical = false, bool steam = false) {
    g_virtual[n] = Virtual{};
    SDL_VirtualJoystickDesc desc;
    SDL_zero(desc);
    desc.version = SDL_VIRTUAL_JOYSTICK_DESC_VERSION;
    desc.type = SDL_JOYSTICK_TYPE_GAMECONTROLLER;
    desc.naxes = SDL_CONTROLLER_AXIS_MAX;
    desc.nbuttons = SDL_CONTROLLER_BUTTON_DPAD_RIGHT + 1;
    if (steam) {
        desc.vendor_id = 0x28de;
        desc.product_id = 0x11ff;
        desc.name = "Steam Virtual Gamepad";
    } else if (identical) {
        desc.vendor_id = 0x1234;
        desc.product_id = 0x5678;
        desc.name = "virtual gamepad";
    } else {
        static const char *const names[] = {"pad test controller A", "pad test controller B", "pad test controller C",
                                            "pad test controller D", "pad test controller E"};
        desc.name = names[n];
        desc.vendor_id = 0x1234;
        desc.product_id = 0x1000 + n;
    }
    desc.userdata = &g_virtual[n];
    desc.Rumble = on_rumble;
    const int device = SDL_JoystickAttachVirtualEx(&desc);
    g_virtual[n].joystick = device >= 0 ? SDL_JoystickOpen(device) : nullptr;
    if (!g_virtual[n].joystick) {
        std::printf("cannot attach a virtual controller: %s\n", SDL_GetError());
        return;
    }
    SDL_JoystickSetVirtualAxis(g_virtual[n].joystick, SDL_CONTROLLER_AXIS_TRIGGERLEFT, SDL_JOYSTICK_AXIS_MIN);
    SDL_JoystickSetVirtualAxis(g_virtual[n].joystick, SDL_CONTROLLER_AXIS_TRIGGERRIGHT, SDL_JOYSTICK_AXIS_MIN);
}

void unplug(int n) {
    const SDL_JoystickID id = SDL_JoystickInstanceID(g_virtual[n].joystick);
    SDL_JoystickClose(g_virtual[n].joystick);
    g_virtual[n].joystick = nullptr;
    for (int i = 0; i < SDL_NumJoysticks(); ++i)
        if (SDL_JoystickGetDeviceInstanceID(i) == id) {
            SDL_JoystickDetachVirtual(i);
            break;
        }
}

void button(int n, SDL_GameControllerButton b, bool down) {
    SDL_JoystickSetVirtualButton(g_virtual[n].joystick, b, down ? SDL_PRESSED : SDL_RELEASED);
    pump();
}

void axis(int n, SDL_GameControllerAxis a, int value) {
    SDL_JoystickSetVirtualAxis(g_virtual[n].joystick, a, static_cast<Sint16>(value));
    pump();
}

// a trigger value as the game controller layer gives it (0..32767) set on the virtual joystick's whole range
void trigger(int n, SDL_GameControllerAxis a, int value) { axis(n, a, std::min(value * 2 - 32768, 32767)); }

void focus(Uint8 type) {
    SDL_Event e{};
    e.type = SDL_WINDOWEVENT;
    e.window.event = type;
    SDL_PushEvent(&e);
    pump();
}

// A key as a window would report it: the event, and the state SDL_GetKeyboardState shows. SDL has no call to press one without a window.
void queue_key(SDL_Scancode k, bool down) {
    g_keyboard[k] = down ? 1 : 0;
    SDL_Event e{};
    e.type = down ? SDL_KEYDOWN : SDL_KEYUP;
    e.key.state = down ? SDL_PRESSED : SDL_RELEASED;
    e.key.keysym.scancode = k;
    if (SDL_PushEvent(&e) != 1) throw std::runtime_error(SDL_GetError());
}

void key(SDL_Scancode k, bool down) {
    queue_key(k, down);
    pump();
}

void tap_key(SDL_Scancode k) {
    key(k, true);
    key(k, false);
}

// the player's settings folder of this test, with these files in it, read as at the start of a run
struct Settings {
    std::filesystem::path folder = std::filesystem::temp_directory_path() / ("ps2padtest-" + std::to_string(SDL_GetPerformanceCounter()));
    Settings() {
        if (!ps2::os::set_env("PS2_GRAPHICS_FILE", ps2::os::utf8(folder / "graphics.ini")) ||
            !ps2::os::set_env("PS2_MODS_FILE", ps2::os::utf8(folder / "mods.txt")) ||
            !std::filesystem::create_directory(folder))
            throw std::runtime_error("cannot isolate the test settings");
    }
    ~Settings() {
        std::error_code error;
        std::filesystem::remove_all(folder, error);
    }
    void write(const char *name, const std::string &text) const { std::ofstream(folder / name, std::ios::binary) << text; }
    std::string read(const char *name) const {
        std::ifstream f(folder / name, std::ios::binary);
        return {std::istreambuf_iterator<char>(f), {}};
    }
    void load() const {
        read_input_settings(ps2::os::utf8(folder / "keys.ini"));
        pump();
    }
};

struct Expect {
    SDL_GameControllerButton sdl;
    const char *name;
    int bit;
    int pressure;  // index in the pressure bytes, -1 for buttons without one
};

constexpr Expect kButtons[] = {
    {SDL_CONTROLLER_BUTTON_A, "A -> cross", 14, 6},
    {SDL_CONTROLLER_BUTTON_B, "B -> circle", 13, 5},
    {SDL_CONTROLLER_BUTTON_X, "X -> square", 15, 7},
    {SDL_CONTROLLER_BUTTON_Y, "Y -> triangle", 12, 4},
    {SDL_CONTROLLER_BUTTON_LEFTSHOULDER, "LB -> L1", 10, 8},
    {SDL_CONTROLLER_BUTTON_RIGHTSHOULDER, "RB -> R1", 11, 9},
    {SDL_CONTROLLER_BUTTON_LEFTSTICK, "left stick press -> L3", 1, -1},
    {SDL_CONTROLLER_BUTTON_RIGHTSTICK, "right stick press -> R3", 2, -1},
    {SDL_CONTROLLER_BUTTON_BACK, "Back/View -> select", 0, -1},
    {SDL_CONTROLLER_BUTTON_START, "Start/Menu -> start", 3, -1},
    {SDL_CONTROLLER_BUTTON_DPAD_UP, "d-pad up -> up", 4, 2},
    {SDL_CONTROLLER_BUTTON_DPAD_DOWN, "d-pad down -> down", 6, 3},
    {SDL_CONTROLLER_BUTTON_DPAD_LEFT, "d-pad left -> left", 7, 1},
    {SDL_CONTROLLER_BUTTON_DPAD_RIGHT, "d-pad right -> right", 5, 0},
};

constexpr std::uint16_t cross = 1u << 14, circle = 1u << 13, square = 1u << 15, triangle = 1u << 12;
constexpr char bindings[] = "circle = Wheel Down\ntriangle = Wheel Up\n";

void pad_tap(int n, SDL_GameControllerButton b) {
    button(n, b, true);
    button(n, b, false);
}

void menu_stick() {
    std::printf("the quick menu opened while the stick is pushed\n");
    plug(0);
    pump();
    set_up_pad(0);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);
    check(poll_state(0)[8] > 0xF0, "running: the stick is pushed down (%02X)", poll_state(0)[8]);
    pad_tap(0, SDL_CONTROLLER_BUTTON_GUIDE);
    check(poll_state(0)[8] == 0x80, "the menu is open: the game's stick is let go");
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 31000);  // a held stick never stands quite still
    pad_tap(0, SDL_CONTROLLER_BUTTON_A);        // Resume, when the highlight did not move
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    button(0, SDL_CONTROLLER_BUTTON_X, true);
    const bool resumed = buttons(poll_state(0)) == square;
    check(resumed, "the stick held from play does not move the highlight off Resume (%04X)", buttons(poll_state(0)));
    button(0, SDL_CONTROLLER_BUTTON_X, false);
    if (!resumed) pad_tap(0, SDL_CONTROLLER_BUTTON_START);
    // the other way round: pushed in the menu, let go in play, then a new push in the menu must count
    tap_key(SDL_SCANCODE_F1);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);
    pad_tap(0, SDL_CONTROLLER_BUTTON_START);
    check(poll_state(0)[8] == 0x80, "a stick held when the menu closes does not reach the game");
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    tap_key(SDL_SCANCODE_F1);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);  // Resume -> Graphics
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    pad_tap(0, SDL_CONTROLLER_BUTTON_A);
    button(0, SDL_CONTROLLER_BUTTON_X, true);
    check(buttons(poll_state(0)) == 0, "the first push after opening the menu again moves the highlight");
    button(0, SDL_CONTROLLER_BUTTON_X, false);
    pad_tap(0, SDL_CONTROLLER_BUTTON_START);

    // The polled axis can already include motion queued after F1. That motion is a new push.
    queue_key(SDL_SCANCODE_F1, true);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);
    key(SDL_SCANCODE_F1, false);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    pad_tap(0, SDL_CONTROLLER_BUTTON_A);
    button(0, SDL_CONTROLLER_BUTTON_X, true);
    check(buttons(poll_state(0)) == 0, "a fresh push queued after F1 in the same poll moves the highlight");
    button(0, SDL_CONTROLLER_BUTTON_X, false);
    pad_tap(0, SDL_CONTROLLER_BUTTON_START);

    std::printf("pulled out with the menu open and a button held\n");
    tap_key(SDL_SCANCODE_F1);
    button(0, SDL_CONTROLLER_BUTTON_X, true);  // B would close the menu
    unplug(0);
    pump();
    plug(0);
    pump();
    pad_tap(0, SDL_CONTROLLER_BUTTON_START);
    check(buttons(poll_state(0)) == 0, "nothing is stuck after the controller comes back (%04X)", buttons(poll_state(0)));
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == cross, "and it plays at once");
    button(0, SDL_CONTROLLER_BUTTON_A, false);
    unplug(0);
    pump();
}

void keyboard_and_wheel(const Settings &settings) {
    settings.write("keys.ini", bindings);
    settings.load();
    std::printf("mouse wheel\n");
    const auto wheel = [](int x, int y) {
        SDL_Event e{};
        e.type = SDL_MOUSEWHEEL;
        e.wheel.x = x;
        e.wheel.y = y;
        // SDL2-compat translates these events through SDL3's floating-point wheel fields.
        e.wheel.preciseX = static_cast<float>(x);
        e.wheel.preciseY = static_cast<float>(y);
        check(SDL_PushEvent(&e) == 1, "queued wheel motion (%d, %d)", x, y);
        pump();
    };
    wheel(3, 0);
    check(buttons(poll_state(0)) == 0, "a sideways turn (trackpad, tilt wheel) is not Wheel Down (%04X)", buttons(poll_state(0)));
    SDL_Delay(120);
    wheel(0, -1);
    check(buttons(poll_state(0)) == circle, "Wheel Down presses its button");
    SDL_Delay(120);
    wheel(0, 1);
    check(buttons(poll_state(0)) == triangle, "Wheel Up presses its button, and the other one has ended");
    SDL_Delay(120);
    pump();

    std::printf("keys held while the window or the menu takes over\n");
    key(SDL_SCANCODE_SPACE, true);
    check(buttons(poll_state(0)) == cross, "Space is Cross");
    focus(SDL_WINDOWEVENT_FOCUS_LOST);
    check(buttons(poll_state(0)) == 0, "focus lost with Space held: let go");
    focus(SDL_WINDOWEVENT_FOCUS_GAINED);
    check(buttons(poll_state(0)) == 0, "focus back with Space still held: not pressed again");
    key(SDL_SCANCODE_SPACE, false);
    key(SDL_SCANCODE_SPACE, true);
    check(buttons(poll_state(0)) == cross, "a new press of Space counts");
    key(SDL_SCANCODE_F1, true);
    check(buttons(poll_state(0)) == 0, "F1 with Space held: the game sees it let go");
    key(SDL_SCANCODE_F1, false);
    key(SDL_SCANCODE_SPACE, false);
    key(SDL_SCANCODE_RETURN, true);
    check(buttons(poll_state(0)) == 0, "the Enter that chose Resume does not reach the game");
    key(SDL_SCANCODE_RETURN, false);
    key(SDL_SCANCODE_RETURN, true);
    check(buttons(poll_state(0)) == cross, "the next Enter does");
    key(SDL_SCANCODE_RETURN, false);

    std::printf("changing keys\n");
    auto config = keymap::defaults();
    std::vector<std::string> problems;
    keymap::parse("cross = F3, F4\n", config, problems);
    check(config.inputs[keymap::Cross] == std::vector<int>{SDL_SCANCODE_F4} && !problems.empty(),
          "keys.ini rejects F3 but keeps the usable key on the same line");
    tap_key(SDL_SCANCODE_F1);
    for (int i = 0; i < 8; ++i) tap_key(SDL_SCANCODE_DOWN);
    tap_key(SDL_SCANCODE_RETURN);  // Change keys
    for (int i = 0; i < keymap::Cross; ++i) tap_key(SDL_SCANCODE_DOWN);  // Cross
    tap_key(SDL_SCANCODE_RETURN);
    wheel(-1, 0);
    tap_key(SDL_SCANCODE_F3);
    check(settings.read("keys.ini") == bindings, "F3 belongs to the program and is not taken for a button");
    tap_key(SDL_SCANCODE_Q);  // L2's key: the two change places
    {
        const std::string text = settings.read("keys.ini");
        check(text.find("= Q\n") != std::string::npos && text.find("= Space, Enter, Keypad Enter\n") != std::string::npos,
              "Cross takes Q, and L2 gets the keys Cross had");
    }
    tap_key(SDL_SCANCODE_F1);
    key(SDL_SCANCODE_Q, true);
    check(buttons(poll_state(0)) == cross, "Q is only Cross now (%04X)", buttons(poll_state(0)));
    key(SDL_SCANCODE_Q, false);
}

void settings_replacement(const Settings &settings) {
    std::printf("settings replacement\n");
    // A hard link still sees the previous bytes after replacement, but sees every in-place write.
    settings.write("keys.ini", bindings);
    settings.load();
    const std::string before = settings.read("keys.ini");
    std::filesystem::create_hard_link(settings.folder / "keys.ini", settings.folder / "before");
    std::filesystem::create_directory(settings.folder / "keys.ini.tmp");
    tap_key(SDL_SCANCODE_F2);
    check(settings.read("keys.ini") == before, "failed temporary write leaves the previous keys intact");
    std::filesystem::remove(settings.folder / "keys.ini.tmp");
    tap_key(SDL_SCANCODE_F2);
    check(settings.read("before") == before && settings.read("keys.ini").starts_with(before + "look = "),
          "keys.ini is replaced whole and retains unrelated lines");

    settings.write("graphics.ini", "old\n");
    std::filesystem::create_hard_link(settings.folder / "graphics.ini", settings.folder / "old-graphics");
    tap_key(SDL_SCANCODE_F10);
    check(settings.read("old-graphics") == "old\n" && settings.read("graphics.ini").find("\nstats = ") != std::string::npos &&
          settings.read("graphics.ini").ends_with("detail = 1\n"), "F10 replaces the complete graphics settings");

    settings.write("mods.txt", "0\ta\tFirst\n1\tb\tSecond\n");
    std::filesystem::create_hard_link(settings.folder / "mods.txt", settings.folder / "old-mods");
    tap_key(SDL_SCANCODE_F1);
    for (int i = 0; i < 4; ++i) tap_key(SDL_SCANCODE_DOWN);
    tap_key(SDL_SCANCODE_RETURN);  // Mods
    tap_key(SDL_SCANCODE_RETURN);
    check(settings.read("old-mods") == "0\ta\tFirst\n1\tb\tSecond\n" && settings.read("mods.txt") == "1\ta\tFirst\n1\tb\tSecond\n",
          "toggling a mod replaces the whole list");
    std::filesystem::create_directory(settings.folder / "mods.txt.tmp");
    tap_key(SDL_SCANCODE_RETURN);
    check(settings.read("mods.txt") == "1\ta\tFirst\n1\tb\tSecond\n", "a failed mod toggle leaves the list intact");
    std::filesystem::remove(settings.folder / "mods.txt.tmp");
    tap_key(SDL_SCANCODE_RETURN);  // retry the same toggle
    tap_key(SDL_SCANCODE_F1);
    check(settings.read("mods.txt") == "0\ta\tFirst\n1\tb\tSecond\n", "the failed toggle can be retried");
#ifndef _WIN32
    // a file that cannot be read for the moment (another program holds it, its rights are wrong) is not a missing file
    const auto saved = settings.read("keys.ini");
    std::filesystem::permissions(settings.folder / "keys.ini", std::filesystem::perms::owner_write);
    if (!std::ifstream(settings.folder / "keys.ini")) {  // (root can read everything)
        tap_key(SDL_SCANCODE_F2);
        settings.load();
    }
    std::filesystem::permissions(settings.folder / "keys.ini", std::filesystem::perms::owner_read | std::filesystem::perms::owner_write);
    check(settings.read("keys.ini") == saved, "a keys.ini that cannot be read is not written over");
    settings.load();
    // a settings file kept elsewhere through a link stays a link
    std::filesystem::rename(settings.folder / "keys.ini", settings.folder / "mine");
    std::filesystem::create_symlink("mine", settings.folder / "keys.ini");
    const auto linked = settings.read("mine");
    tap_key(SDL_SCANCODE_F2);
    check(settings.read("mine") != linked && std::filesystem::is_symlink(settings.folder / "keys.ini") && settings.read("mine").find("look = ") != std::string::npos,
          "a linked keys.ini is written where the link points");
    std::filesystem::remove(settings.folder / "mine");
    settings.load();
    tap_key(SDL_SCANCODE_F2);
    check(std::filesystem::is_symlink(settings.folder / "keys.ini") && !std::filesystem::exists(settings.folder / "mine"),
          "an unavailable link target does not cause a replacement with default keys");
    std::filesystem::remove(settings.folder / "keys.ini");
#endif
}

void native_settings(const Settings &settings) {
    const std::string keys = settings.read("keys.ini"), graphics = settings.read("graphics.ini"), mods = settings.read("mods.txt");
    enable_menu_preview();
    auto send = [](const std::string &s) {
        std::string answer;
        ps2::menu::command(s, answer);
        return answer;
    };
    send("OnInitScreen?scr=f_RS_graphics");
    for (int i = 0; i < 12; ++i) {
        const std::string at = "&page=graphics&row=" + std::to_string(i);
        const auto before = send("restreet?sub=row" + at);
        const auto next = send("restreet?sub=change" + at + "&step=1");
        const auto back = send("restreet?sub=change" + at + "&step=-1");
        check(before.starts_with("rsCount=12&") && next != before && back == before, "native graphics row %d changes in both directions", i);
    }
    send("OnInitScreen?scr=f_RS_mods");
    check(send("restreet?sub=change&page=mods&row=0&step=1").ends_with("rsOK=0"), "preview has no access to installed mods");
    check(settings.read("keys.ini") == keys && settings.read("graphics.ini") == graphics && settings.read("mods.txt") == mods,
          "native menu preview leaves all settings files alone");

    // A key chosen on the native page: the press that starts it, every key until it is done and the key itself stay out of the game.
    settings.write("keys.ini", "cross = Space\n");
    settings.load();
    pump();
    send("OnInitScreen?scr=f_RS_keys");
    int cross = -1;
    std::string row;
    for (int i = 0; i < keymap::kChangeableCount && cross < 0; ++i)
        if (row = send("restreet?sub=row&page=keys&row=" + std::to_string(i)); row.find("rsValue=Space&") != std::string::npos) cross = i;
    check(cross >= 0, "the native keys page shows Space");
    const std::string at = "&page=keys&row=" + std::to_string(cross);
    check(send("restreet?sub=change" + at + "&step=1").find("rsValue=Press a key&") != std::string::npos, "the row waits for a key");
    tap_key(SDL_SCANCODE_ESCAPE);
    check(send("restreet?sub=row" + at).find("rsValue=Space&") != std::string::npos, "Esc keeps the old key");
    send("restreet?sub=change" + at + "&step=1");
    g_keyboard[SDL_SCANCODE_SPACE] = 1;
    pump();
    check(buttons(poll_state(0)) == 0, "the game gets no buttons while the row waits");
    g_keyboard[SDL_SCANCODE_SPACE] = 0;
    tap_key(SDL_SCANCODE_K);
    check(send("restreet?sub=row" + at).find("rsValue=K&") != std::string::npos && settings.read("keys.ini").find("cross       = K\n") != std::string::npos,
          "the new key is shown and written");

    send("OnInitScreen?scr=f_RS_controllers");
    const auto count = send("restreet?sub=row&page=controllers&row=0");
    const int keyboard = std::stoi(count.substr(count.find('=') + 1)) - 1;
    const std::string seat = "&page=controllers&row=" + std::to_string(keyboard);
    const auto first = send("restreet?sub=row" + seat);
    check(first.find("rsLabel=Keyboard&") != std::string::npos, "the keyboard is the last row");
    const auto moved = send("restreet?sub=change" + seat + "&step=1");
    check(moved != first && moved.ends_with("rsOK=1") && settings.read("controllers.ini").find("keyboard = ") != std::string::npos, "the keyboard changes player");
    check(send("restreet?sub=change" + seat + "&step=-1") == first, "and back");
    ps2::menu::set_settings_handler(nullptr);
}

void damaged_settings(const Settings &settings) {
    std::printf("damaged settings files\n");
    settings.write("keys.ini", "cross = Spa");
    settings.load();
    key(SDL_SCANCODE_SPACE, true);
    check(buttons(poll_state(0)) == cross, "damaged keys.ini retains the default Cross binding");
    key(SDL_SCANCODE_SPACE, false);
    settings.write("keys.ini", bindings);
    for (const char *line : {"keyboard = ", "keyboard = -5", "keyboard = 9", "keyboard = x", "keyboard = 0oops",
                             "# keyboard = 0", "keyb", "keyboard"}) {
        settings.write("controllers.ini", std::string("# Which controller is which player\n") + line);
        settings.load();
        key(SDL_SCANCODE_SPACE, true);
        check(buttons(poll_state(0)) == cross, "controllers.ini ends in '%s': player 1 still has the keyboard", line);
        key(SDL_SCANCODE_SPACE, false);
    }
    settings.write("controllers.ini", "keyboard = 0\r\n");
    settings.load();
    key(SDL_SCANCODE_SPACE, true);
    check(buttons(poll_state(0)) == 0, "keyboard = 0 is a choice (nobody has the keyboard) and stays one");
    key(SDL_SCANCODE_SPACE, false);
    settings.write("controllers.ini", "keyboard = 2\r\n");
    settings.load();
    key(SDL_SCANCODE_SPACE, true);
    check(buttons(poll_state(0)) == 0 && buttons(poll_state(1)) == cross, "keyboard = 2 sends Space only to player 2");
    key(SDL_SCANCODE_SPACE, false);
}

void controller_seats(const Settings &settings) {
    settings.write("controllers.ini", "keyboard = 1\n");
    settings.load();
    std::printf("five controllers, two places\n");
    for (int n = 0; n < 5; ++n) {
        plug(n);
        pump();
    }
    set_up_pad(1);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);
    tap_key(SDL_SCANCODE_F3);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 31000);
    focus(SDL_WINDOWEVENT_FOCUS_LOST);
    focus(SDL_WINDOWEVENT_FOCUS_GAINED);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 30000);
    check(settings.read("controllers.ini") == "keyboard = 1\n", "holding the stick while opening Controllers does not swap players");
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 32000);
    check(settings.read("controllers.ini").find("player2 = 1234:1000") != std::string::npos, "a new push on the F3 page moves the pad to player 2");
    axis(0, SDL_CONTROLLER_AXIS_LEFTY, 0);
    pad_tap(0, SDL_CONTROLLER_BUTTON_DPAD_UP);
    tap_key(SDL_SCANCODE_F3);
    settings.write("controllers.ini", "keyboard = 1\n");
    button(4, SDL_CONTROLLER_BUTTON_A, true);  // asks for a place: the Controllers page opens
    check(buttons(poll_state(0)) == 0 && buttons(poll_state(1)) == 0, "the fifth controller presses nothing for the others");
    button(4, SDL_CONTROLLER_BUTTON_A, false);
    pad_tap(4, SDL_CONTROLLER_BUTTON_A);
    pad_tap(4, SDL_CONTROLLER_BUTTON_START);
    button(1, SDL_CONTROLLER_BUTTON_Y, true);
    check(buttons(poll_state(1)) == triangle, "nobody lost a place to it");
    unplug(1);
    pump();
    check(exchange(1, {0x01, 0x42, 0x00, 0x00, 0x00})[1] == 0xFF, "player 2 pulled out with a button held: the port is empty");
    std::filesystem::create_hard_link(settings.folder / "controllers.ini", settings.folder / "seats-before");
    pad_tap(4, SDL_CONTROLLER_BUTTON_X);  // asks
    button(4, SDL_CONTROLLER_BUTTON_A, true);  // joins, and still holds the button when the page closes
    check(settings.read("controllers.ini").find("player2 = 1234:1004") != std::string::npos, "the choice is written down");
    check(settings.read("seats-before") == "keyboard = 1\n", "controllers.ini is replaced whole, never cut short first");
    pad_tap(4, SDL_CONTROLLER_BUTTON_START);
    set_up_pad(1);
    check(buttons(poll_state(1)) == 0, "the button that joined does not reach the game");
    button(4, SDL_CONTROLLER_BUTTON_A, false);
    button(4, SDL_CONTROLLER_BUTTON_B, true);
    check(buttons(poll_state(1)) == circle && buttons(poll_state(0)) == 0, "the waiting controller plays as player 2");
    button(4, SDL_CONTROLLER_BUTTON_B, false);
    for (int n : {0, 4}) unplug(n);
    pump();
    plug(4);  // the players come back in the other order
    pump();
    plug(0);
    pump();
    set_up_pad(1);
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    button(4, SDL_CONTROLLER_BUTTON_B, true);
    check(buttons(poll_state(0)) == cross && buttons(poll_state(1)) == circle, "both reconnected in the other order: the same places");
    for (int n : {0, 2, 3, 4}) unplug(n);
    pump();
}

}

int main() {
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    SDL_SetMainReady();
    SDL_SetHintWithPriority("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", "1", SDL_HINT_OVERRIDE);
    SDL_SetHintWithPriority(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "0", SDL_HINT_OVERRIDE);
    if (SDL_Init(SDL_INIT_GAMECONTROLLER) != 0) {
        std::printf("SDL: %s\n", SDL_GetError());
        return 1;
    }
    SDL_version v;
    SDL_GetVersion(&v);
    std::printf("SDL %d.%d.%d\n", v.major, v.minor, v.patch);
    if (SDL_NumJoysticks()) {
        std::printf("Disconnect physical and Steam Input controllers before running the virtual pad test.\n");
        SDL_Quit();
        return 1;
    }
    ps2::iop::sio2::reset();
    pump();

    std::printf("port 1 with no controller (the keyboard drives it)\n");
    {
        const auto a = exchange(0, {0x01, 0x42, 0x00, 0x00, 0x00});
        check(a[1] == 0x41 && a[2] == 0x5A, "port 1 answers as a digital pad: %02X %02X", a[1], a[2]);
        check(buttons(a) == 0, "no button pressed: %04X", buttons(a));
    }

    std::printf("controller A plugged in\n");
    plug(0);
    pump();
    check(SDL_NumJoysticks() >= 1 && SDL_IsGameController(SDL_NumJoysticks() - 1), "SDL sees it as a game controller");
    set_up_pad(0);
    {
        const auto a = poll_state(0);
        check(a[1] == 0x79, "the pad driver switched port 1 to analog with pressure: mode %02X", a[1]);
        check(buttons(a) == 0 && a[5] == 0x80 && a[6] == 0x80 && a[7] == 0x80 && a[8] == 0x80, "at rest: buttons %04X, sticks %02X %02X %02X %02X",
              buttons(a), a[5], a[6], a[7], a[8]);
    }

    std::printf("each button\n");
    for (const Expect &e : kButtons) {
        button(0, e.sdl, true);
        // the window holds Select back for 300 ms (the quick menu is Select, then Start), then gives it to the game
        if (e.sdl == SDL_CONTROLLER_BUTTON_BACK) {
            SDL_Delay(320);
            pump();
        }
        const auto a = poll_state(0);
        const bool pressure_ok = e.pressure < 0 || a[9 + e.pressure] == 0xFF;
        int others = 0;
        for (int i = 0; i < 12; ++i)
            if (i != e.pressure && a[9 + i]) ++others;
        check(buttons(a) == (1u << e.bit) && pressure_ok && !others, "%-24s buttons %04X%s", e.name, buttons(a),
              e.pressure < 0 ? "" : (std::string(", pressure ") + std::to_string(a[9 + e.pressure])).c_str());
        button(0, e.sdl, false);
        // a Select that was let go is still given to the game for 80 ms
        if (e.sdl == SDL_CONTROLLER_BUTTON_BACK) {
            SDL_Delay(120);
            pump();
        }
        check(buttons(poll_state(0)) == 0, "%-24s released", e.name);
    }
    button(0, SDL_CONTROLLER_BUTTON_GUIDE, true);
    // the Guide / Xbox / PS button has no PS2 button; it opens the quick menu (since 2026-10-26), which keeps every button from the game
    // until it is closed. A selects Resume.
    check(buttons(poll_state(0)) == 0, "Guide/Xbox/PS button: no PS2 button (it has none; it opens the quick menu)");
    button(0, SDL_CONTROLLER_BUTTON_GUIDE, false);
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == 0, "quick menu open: the game gets no button");
    button(0, SDL_CONTROLLER_BUTTON_A, false);

    std::printf("quick menu without a Guide button\n");
    SDL_JoystickSetVirtualButton(g_virtual[0].joystick, SDL_CONTROLLER_BUTTON_BACK, 1);
    button(0, SDL_CONTROLLER_BUTTON_START, true);
    check(buttons(poll_state(0)) == 0, "Select and Start arriving together do not reach the game");
    button(0, SDL_CONTROLLER_BUTTON_START, false);
    button(0, SDL_CONTROLLER_BUTTON_BACK, false);
    button(0, SDL_CONTROLLER_BUTTON_Y, true);
    check(buttons(poll_state(0)) == 0, "one chord opens the menu exactly once");
    button(0, SDL_CONTROLLER_BUTTON_Y, false);
    button(0, SDL_CONTROLLER_BUTTON_START, true);
    button(0, SDL_CONTROLLER_BUTTON_START, false);
    button(0, SDL_CONTROLLER_BUTTON_X, true);
    check(buttons(poll_state(0)) == (1u << 15), "Start resumes play without a stray Select tap");
    button(0, SDL_CONTROLLER_BUTTON_X, false);

    std::printf("triggers (L2, R2) with pressure\n");
    for (const auto &[sdl, name, bit, index] : {std::tuple{SDL_CONTROLLER_AXIS_TRIGGERLEFT, "LT -> L2", 8, 19}, std::tuple{SDL_CONTROLLER_AXIS_TRIGGERRIGHT, "RT -> R2", 9, 20}}) {
        for (const int value : {1000, 8192, 16384, 32767}) {
            trigger(0, sdl, value);
            const auto a = poll_state(0);
            const bool down = value > 2000;
            const int want = down ? std::max(1, value * 255 / 32767) : 0;
            const int got = a[index];
            check(((buttons(a) >> bit) & 1u) == (down ? 1u : 0u) && std::abs(got - want) <= 2, "%s at %5d: %s, pressure %3d (expected about %d)", name, value,
                  (buttons(a) >> bit) & 1u ? "pressed" : "not pressed", got, want);
        }
        trigger(0, sdl, 0);
        check(buttons(poll_state(0)) == 0, "%s released", name);
    }

    std::printf("sticks\n");
    struct StickCase {
        SDL_GameControllerAxis sdl;
        const char *name;
        int byte;
    };
    for (const StickCase &s : {StickCase{SDL_CONTROLLER_AXIS_LEFTX, "left stick x", 7}, StickCase{SDL_CONTROLLER_AXIS_LEFTY, "left stick y", 8},
                               StickCase{SDL_CONTROLLER_AXIS_RIGHTX, "right stick x", 5}, StickCase{SDL_CONTROLLER_AXIS_RIGHTY, "right stick y", 6}}) {
        std::string seen;
        bool ok = true;
        for (const auto &[value, want] : {std::pair{-32768, 0x00}, std::pair{-16384, 0x40}, std::pair{0, 0x80}, std::pair{16384, 0xC0}, std::pair{32767, 0xFF}}) {
            axis(0, s.sdl, value);
            const auto a = poll_state(0);
            ok = ok && a[s.byte] == want && buttons(a) == 0;
            for (int b = 5; b <= 8; ++b)
                if (b != s.byte && a[b] != 0x80) ok = false;
            char text[16];
            std::snprintf(text, sizeof text, " %02X", a[s.byte]);
            seen += text;
        }
        axis(0, s.sdl, 0);
        check(ok, "%-14s from full left/up to full right/down:%s (expected 00 40 80 C0 FF, the others stay 80)", s.name, seen.c_str());
    }

    std::printf("rumble\n");
    {
        poll_state(0, 1, 0xC0);
        pump();
        check(g_virtual[0].rumbles > 0 && g_virtual[0].high == 0xFFFF && std::abs(g_virtual[0].low - static_cast<int>(std::sqrt(0xC0 / 255.0) * 65535.0)) < 64,
              "game asks for small motor on, large motor 0xC0: the controller gets low %u high %u", g_virtual[0].low, g_virtual[0].high);
        poll_state(0, 0, 0);
        pump();
        check(g_virtual[0].low == 0 && g_virtual[0].high == 0, "game stops the motors: low %u high %u", g_virtual[0].low, g_virtual[0].high);
        poll_state(0, 1, 0xFF);
        pump();
        unplug(0);
        pump();
        const int before = g_virtual[0].rumbles;
        poll_state(0, 1, 0xFF);
        pump();
        check(g_virtual[0].rumbles == before, "rumble request after the controller was pulled out: nothing sent, no crash");
        poll_state(0, 0, 0);
    }

    std::printf("hot-plug\n");
    {
        plug(0);
        pump();
        button(0, SDL_CONTROLLER_BUTTON_A, true);
        check(buttons(poll_state(0)) == (1u << 14), "plugged in again while running: A -> cross works");
        unplug(0);
        pump();
        const auto a = poll_state(0);
        check(buttons(a) == 0 && a[7] == 0x80, "pulled out while A was held: no button stays stuck (%04X)", buttons(a));
        plug(0);
        pump();
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, -32768);
        check(poll_state(0)[7] == 0x00, "plugged in a third time: the left stick works");
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, 0);
    }

    std::printf("overlay, remap and reconnect\n");
    {
        button(0, SDL_CONTROLLER_BUTTON_BACK, true);
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, 32000);
        focus(SDL_WINDOWEVENT_FOCUS_LOST);
        button(0, SDL_CONTROLLER_BUTTON_BACK, false);
        button(0, SDL_CONTROLLER_BUTTON_A, true);
        check(buttons(poll_state(0)) == 0 && poll_state(0)[7] == 128, "overlay takes focus: both sticks and buttons are neutral");
        focus(SDL_WINDOWEVENT_FOCUS_GAINED);
        pump();
        check(buttons(poll_state(0)) == 0 && poll_state(0)[7] == 128, "a held overlay button and stick do not carry into play");
        button(0, SDL_CONTROLLER_BUTTON_Y, true);
        check(buttons(poll_state(0)) == (1u << 12) && poll_state(0)[7] == 128, "other buttons work while A and the stick are still held");
        button(0, SDL_CONTROLLER_BUTTON_A, false);
        button(0, SDL_CONTROLLER_BUTTON_Y, false);
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, 0);
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, -32768);
        check(poll_state(0)[7] == 0, "stick works after returning to center");
        axis(0, SDL_CONTROLLER_AXIS_LEFTX, 0);
        button(0, SDL_CONTROLLER_BUTTON_BACK, true);
        SDL_Event remap{};
        remap.type = SDL_CONTROLLERDEVICEREMAPPED;
        remap.cdevice.which = SDL_JoystickInstanceID(g_virtual[0].joystick);
        SDL_PushEvent(&remap);
        pump();
        button(0, SDL_CONTROLLER_BUTTON_BACK, false);
        pump();
        check(buttons(poll_state(0)) == 0, "remapping while Select is held cancels its pending tap");
        button(0, SDL_CONTROLLER_BUTTON_BACK, true);
        unplug(0);
        SDL_FlushEvent(SDL_CONTROLLERDEVICEREMOVED);
        pump();
        plug(0);
        SDL_FlushEvent(SDL_CONTROLLERDEVICEADDED);
        focus(SDL_WINDOWEVENT_FOCUS_GAINED);
        SDL_Event stale{};
        stale.type = SDL_CONTROLLERBUTTONDOWN;
        stale.cbutton.which = remap.cdevice.which;
        stale.cbutton.button = SDL_CONTROLLER_BUTTON_START;
        SDL_PushEvent(&stale);
        pump();
        check(buttons(poll_state(0)) == 0, "a replacement never inherits a delayed Select tap");
        button(0, SDL_CONTROLLER_BUTTON_A, true);
        check(buttons(poll_state(0)) == (1u << 14), "wake finds a missed connection and ignores the old instance's queued Start");
        button(0, SDL_CONTROLLER_BUTTON_A, false);
    }

    std::printf("second controller\n");
    {
        const auto before = exchange(1, {0x01, 0x42, 0x00, 0x00, 0x00});
        check(before[1] == 0xFF, "port 2 is empty before: %02X", before[1]);
        plug(1);
        pump();
        const auto digital = exchange(1, {0x01, 0x42, 0x00, 0x00, 0x00});
        check(digital[1] == 0x41, "controller B plugged in: port 2 answers (%02X)", digital[1]);
        set_up_pad(1);
        button(1, SDL_CONTROLLER_BUTTON_B, true);
        const auto a = poll_state(1), b = poll_state(0);
        check(buttons(a) == (1u << 13) && buttons(b) == 0, "B on controller B: port 2 circle (%04X), port 1 nothing (%04X)", buttons(a), buttons(b));
        button(1, SDL_CONTROLLER_BUTTON_B, false);
        button(0, SDL_CONTROLLER_BUTTON_Y, true);
        check(buttons(poll_state(0)) == (1u << 12) && buttons(poll_state(1)) == 0, "Y on controller A: port 1 triangle, port 2 nothing");
        button(0, SDL_CONTROLLER_BUTTON_Y, false);
        poll_state(1, 1, 0x80);
        pump();
        check(g_virtual[1].rumbles > 0 && g_virtual[0].low == 0, "rumble for port 2 goes to controller B only: B low %u high %u, A low %u", g_virtual[1].low,
              g_virtual[1].high, g_virtual[0].low);
        poll_state(1, 0, 0);
        unplug(1);
        pump();
        check(exchange(1, {0x01, 0x42, 0x00, 0x00, 0x00})[1] == 0xFF, "controller B pulled out: port 2 is empty again");
        check(buttons(poll_state(0)) == 0 && poll_state(0)[1] == 0x79, "port 1 is not disturbed");
    }

    unplug(0);
    pump();
    plug(0);
    SDL_FlushEvent(SDL_CONTROLLERDEVICEADDED);
    SDL_Delay(1050);
    pump();
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == (1u << 14), "periodic scan recovers a missed hotplug with no focus event");
    unplug(0);
    pump();

    std::printf("controller order and repeated wake cycles\n");
    {
        // Fresh virtual devices with no serial numbers and identical product IDs.
        // Set the SDL order opposite to enumeration, as a virtual pad driver can.
        plug(0, true);
        plug(1, true);
        SDL_JoystickSetPlayerIndex(g_virtual[1].joystick, 0);
        SDL_JoystickSetPlayerIndex(g_virtual[0].joystick, 1);
        pump();
        set_up_pad(1);
        button(1, SDL_CONTROLLER_BUTTON_A, true);
        check(buttons(poll_state(0)) == (1u << 14) && buttons(poll_state(1)) == 0, "SDL player order wins over device enumeration for two identical pads");
        button(1, SDL_CONTROLLER_BUTTON_A, false);
        bool stable = true;
        for (int i = 0; i < 32; ++i) {
            button(0, SDL_CONTROLLER_BUTTON_BACK, true);
            unplug(0);
            plug(0, true);
            if (i % 2 == 0) {
                SDL_FlushEvent(SDL_CONTROLLERDEVICEREMOVED);
                SDL_FlushEvent(SDL_CONTROLLERDEVICEADDED);
            }
            pump();
            button(0, SDL_CONTROLLER_BUTTON_B, true);
            stable = stable && buttons(poll_state(1)) == (1u << 13) && buttons(poll_state(0)) == 0;
            button(0, SDL_CONTROLLER_BUTTON_B, false);
            button(1, SDL_CONTROLLER_BUTTON_X, true);
            stable = stable && buttons(poll_state(0)) == (1u << 15) && buttons(poll_state(1)) == 0;
            button(1, SDL_CONTROLLER_BUTTON_X, false);
        }
        check(stable, "32 rapid replacements keep the other player in control");
        // A docked player can take P1 from the built-in controller without a keyboard.
        button(0, SDL_CONTROLLER_BUTTON_BACK, true);
        button(0, SDL_CONTROLLER_BUTTON_START, true);
        button(0, SDL_CONTROLLER_BUTTON_START, false);
        button(0, SDL_CONTROLLER_BUTTON_BACK, false);
        const auto tap = [](SDL_GameControllerButton b) {
            button(0, b, true);
            button(0, b, false);
        };
        tap(SDL_CONTROLLER_BUTTON_DPAD_DOWN);
        tap(SDL_CONTROLLER_BUTTON_DPAD_DOWN);
        tap(SDL_CONTROLLER_BUTTON_A);  // Controllers and players
        tap(SDL_CONTROLLER_BUTTON_DPAD_UP);
        tap(SDL_CONTROLLER_BUTTON_START);
        button(0, SDL_CONTROLLER_BUTTON_A, true);
        check(buttons(poll_state(0)) == (1u << 14) && buttons(poll_state(1)) == 0, "external controller can take P1 using only the quick menu");
        button(0, SDL_CONTROLLER_BUTTON_A, false);
        button(1, SDL_CONTROLLER_BUTTON_B, true);
        check(buttons(poll_state(1)) == (1u << 13) && buttons(poll_state(0)) == 0, "the previous P1 now controls P2");
        button(1, SDL_CONTROLLER_BUTTON_B, false);
        unplug(0);
        unplug(1);
        pump();
    }
#ifdef __linux__
    std::printf("Steam Input and direct input\n");
    plug(0);
    pump();
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == (1u << 14), "a direct pad works before Steam Input appears");
    plug(1, false, true);
    pump();
    check(buttons(poll_state(0)) == 0 && poll_state(1)[1] == 0xff, "Steam takes over without a second player or a held press");
    button(0, SDL_CONTROLLER_BUTTON_A, false);
    button(1, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == (1u << 14), "Steam virtual input reaches P1");
    button(1, SDL_CONTROLLER_BUTTON_A, false);
    button(0, SDL_CONTROLLER_BUTTON_A, true);
    check(buttons(poll_state(0)) == 0 && poll_state(1)[1] == 0xff, "a delayed physical copy cannot repeat a Steam press");
    button(0, SDL_CONTROLLER_BUTTON_A, false);
    button(0, SDL_CONTROLLER_BUTTON_BACK, true);
    button(0, SDL_CONTROLLER_BUTTON_START, true);
    button(0, SDL_CONTROLLER_BUTTON_START, false);
    button(0, SDL_CONTROLLER_BUTTON_BACK, false);
    button(1, SDL_CONTROLLER_BUTTON_Y, true);
    check(buttons(poll_state(0)) == (1u << 12), "the filtered device cannot open or navigate the menu");
    button(1, SDL_CONTROLLER_BUTTON_Y, false);
    unplug(1);
    pump();
    button(0, SDL_CONTROLLER_BUTTON_X, true);
    check(buttons(poll_state(0)) == (1u << 15), "the direct pad returns when the last Steam pad leaves");
    button(0, SDL_CONTROLLER_BUTTON_X, false);
    unplug(0);
    pump();
    plug(0, false, true);
    plug(1, false, true);
    pump();
    set_up_pad(1);
    button(0, SDL_CONTROLLER_BUTTON_B, true);
    button(1, SDL_CONTROLLER_BUTTON_B, true);
    check(buttons(poll_state(0)) == (1u << 13) && buttons(poll_state(1)) == (1u << 13), "two Steam controllers can press the same button together");
    unplug(0);
    unplug(1);
    pump();
#endif
    try {
        Settings settings;
        settings.load();
        check(settings.read("keys.ini") == keymap::default_file_text(), "a missing keys.ini gets the complete defaults");
        menu_stick();
        keyboard_and_wheel(settings);
        settings_replacement(settings);
        damaged_settings(settings);
        controller_seats(settings);
        native_settings(settings);
    } catch (const std::exception &error) {
        check(false, "settings test: %s", error.what());
    }
    std::printf("pad test: %d checks, %d failed\n", g_checks, g_failed);
    SDL_Quit();
    return g_failed ? 1 : 0;
}
