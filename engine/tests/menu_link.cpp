// No game data: what mods' menus keep in the console's memory and the commands they send (runtime/src/menu_link.cpp). A save state can put
// anything into that memory. Build: ninja ps2menulinktest (prints "menu link: 0 failed").
#include "ps2/menu_link.hpp"

#include <cstdio>
#include <cstring>
#include <map>
#include <random>
#include <string>

#include "ps2/memory.hpp"

extern "C" int ps2_menu_command(std::uint32_t at, std::uint32_t answer_at, std::uint32_t room);
extern "C" std::uint32_t ps2_menu_answer_room();
extern "C" void ps2_menu_answered(std::uint32_t at, std::uint32_t length);

namespace {
using namespace ps2::menu;
int failed = 0, checks = 0;
void check(bool ok, const std::string &message) {
    ++checks;
    if (ok) return;
    ++failed;
    std::fprintf(stderr, "FAIL: %s\n", message.c_str());
}

constexpr std::uint32_t kAround = 0x4000u;
void clear() {
    std::memset(ps2::g_ram + kBase - kAround, 0xA5, kEnd - kBase + 2u * kAround);
    std::memset(ps2::g_ram + kBase, 0, kEnd - kBase);
}
bool around_untouched() {
    for (std::uint32_t k = 0; k < kAround; ++k)
        if (ps2::g_ram[kBase - 1u - k] != 0xA5 || ps2::g_ram[kEnd + k] != 0xA5) return false;
    return true;
}

void against_a_map() {
    clear();
    std::mt19937 rng(7);
    std::map<std::string, std::string> want;
    for (int i = 0; i < 20000; ++i) {
        const std::string key = "mod:" + std::to_string(rng() % 60);
        if (rng() % 4 == 0) {
            erase_value(key);
            want.erase(key);
        } else {
            want[key] = std::string(rng() % 40, static_cast<char>('a' + rng() % 26));
            check(set_value(key, want[key]).empty(), "set");
        }
    }
    for (int i = 0; i < 60; ++i) {
        const std::string key = "mod:" + std::to_string(i);
        std::string value;
        const bool has = get_value(key, value);
        check(has == (want.count(key) == 1) && (!has || value == want[key]), "the value of " + key);
    }
    for (int i = 0; i < 60; ++i) erase_value("mod:" + std::to_string(i));
    bool zero = true;
    for (std::uint32_t at = kBase; at < kEnd; ++at) zero = zero && ps2::g_ram[at] == 0;
    check(zero, "with every value gone the memory is as it was");
}

void full() {
    clear();
    int n = 0;
    while (n < 1000 && set_value("k" + std::to_string(n), std::string(kMaxValue, 'x')).empty()) ++n;
    check(n > 100 && n < 1000, "it fills up and says so");
    check(set_value("k0", "short").empty(), "a value can still get shorter");
    check(around_untouched(), "full: nothing written outside");
    check(!set_value("a&b", "1").empty() && !set_value("a", "1&b=2").empty() && !set_value("", "1").empty() && !set_value("a", "1\n").empty(), "names and values a command cannot carry");
}

void damaged() {
    std::mt19937 rng(11);
    for (int round = 0; round < 3000; ++round) {
        clear();
        const std::uint32_t n = 1u + rng() % 2000u;
        for (std::uint32_t k = 0; k < n; ++k) ps2::g_ram[kValues + 4u + k] = static_cast<std::uint8_t>(rng() % 3 ? 'a' + rng() % 3 : rng() % 256);
        const std::uint32_t used = rng() % 3 == 0 ? rng() : rng() % 3000u;
        std::memcpy(ps2::g_ram + kValues, &used, 4);
        std::string value;
        for (const char *key : {"a", "b", "ab", "mod:wins"}) {
            get_value(key, value);
            set_value(key, "12345");
            erase_value(key);
        }
        if (!around_untouched()) return check(false, "a damaged table made it write outside, round " + std::to_string(round));
    }
    check(true, "damaged");
}

std::string send(const std::string &text, std::uint32_t room = 512) {
    const std::uint32_t at = 0x100000u, out = 0x110000u;
    std::memcpy(ps2::g_ram + at, text.c_str(), text.size() + 1u);
    std::memset(ps2::g_ram + out, 0x5A, 2048);
    const int n = ps2_menu_command(at, out, room);
    check(ps2::g_ram[out + room] == 0x5A, "an answer stays in its room");
    return n < 0 ? "-" : std::string(reinterpret_cast<const char *>(ps2::g_ram + out));
}

void commands() {
    clear();
    check(send("stadium?sub=getcount") == "-", "the game's own commands are left to it");
    check(send("mod?sub=get&key=a:b") == "value=&has=0", "no value yet");
    check(send("mod?sub=set&key=a:b&value=x=1 y") == "ok=1" && send("mod?sub=get&key=a:b") == "value=x=1 y&has=1", "a value is the rest of the text");
    send("mod?sub=set&key=long&value=" + std::string(900, 'v'));
    check(send("mod?sub=get&key=long", 64).size() == 63, "a long answer is cut");
    send("mod?sub=seed&key=a:r&value=5");
    const std::string one = send("mod?sub=random&key=a:r&n=1000"), two = send("mod?sub=random&key=a:r&n=1000");
    send("mod?sub=seed&key=a:r&value=5");
    check(one != two && send("mod?sub=random&key=a:r&n=1000") == one, "the same seed, the same numbers");
    check(send("NavTo?sub=navTo&currentId=f_MAIN_0350_bgo:XCLUB:main:f_bg_x:MAIN_OLD") ==
              "startAtSection=XCLUB&startAtSubSection=main&startAtBackground=f_bg_x&startAtContext=MAIN&forceReload=1", "a way to any screen");
    check(send("NavTo?sub=navTo&currentId=f_MAIN_0350_bnext_MAIN") == "-", "the game's own ways stay");
}

// Goals are noted in order while a mod waits for them, from the match's own count, and never through a pointer that leads nowhere.
void goals() {
    clear();
    const std::uint32_t game = 0x300000u, match = 0x310000u;
    const auto put = [](std::uint32_t at, std::uint32_t v) { std::memcpy(ps2::g_ram + at, &v, 4); };
    const auto play = [&](std::uint32_t home, std::uint32_t away) {
        put(match + 104u, home), put(match + 0x130u, away);
        ps2::menu::frame();
        std::string scored;
        get_value("match.scored", scored);
        return scored;
    };
    put(0x4779B0u, game), put(game + 12u, match);
    play(1, 0);
    bool zero = true;
    for (std::uint32_t at = kBase; at < kEnd; ++at) zero = zero && ps2::g_ram[at] == 0;
    check(zero, "goals: nothing is written when no mod waits");
    set_value("match.watch", "1");
    check(play(2, 0).empty(), "goals: a head start is not a goal");
    check(play(2, 1) == "a0201" && play(2, 1) == "a0201" && play(3, 1) == "a0201h0301", "goals: each once, in order");
    check(play(0, 0) == "a0201h0301" && play(1, 1) == "a0201h0301h0101a0101", "goals: a restart is not one, two at once are two");
    const auto counters = [&](const char *h, const char *a) {
        std::string x, y;
        return get_value("cup:home", x) && get_value("cup:away", y) && x == h && y == a;
    };
    set_value("match.goal_hook", "scoring cup:home cup:away -1 2 4 4 4");
    set_value("match.state", "started");
    erase_value("match.seen");
    play(1, 0);
    check(counters("4", "4"), "hook: ignore head start");
    const std::string checkpoint(reinterpret_cast<const char *>(ps2::g_ram + kValues), kEnd - kValues);
    play(3, 0); play(3, 0);
    check(counters("3", "4"), "hook: a multi-point goal counts once, unchanged frames do nothing");
    const std::string expected(reinterpret_cast<const char *>(ps2::g_ram + kValues), kEnd - kValues);
    std::memcpy(ps2::g_ram + kValues, checkpoint.data(), checkpoint.size());
    play(3, 0);
    check(std::memcmp(ps2::g_ram + kValues, expected.data(), expected.size()) == 0, "hook: same state after replaying a goal");
    play(4, 1); play(5, 1);
    check(counters("2", "3"), "hook: both sides, clamp at minimum");
    play(0, 0);
    check(counters("4", "4"), "hook: a restart resets both sides");
    set_value("match.goal_hook", "conceding cup:home cup:away 1 0 5 4 4");
    play(0, 1); play(0, 2);
    check(counters("5", "4"), "hook: conceding side and upper bound");
    set_value("match.seen", "0002");  // a state from before scores above 99 were kept
    play(0, 2);
    check(counters("5", "4"), "hook: the score as older states have it");
    set_value("cup:home", "9");
    play(0, 3);
    check(counters("5", "4"), "hook: a value a menu set too high comes back");
    play(100, 3);
    check(counters("5", "5"), "hook: more than 99 goals");
    play(100, 4);
    check(counters("5", "5"), "hook: the other side goes on after that");
    set_value("cup:away", "4");
    set_value("match.state", "finished");
    play(1, 2);
    check(counters("5", "4"), "hook: ignore finished matches");
    set_value("match.state", "started");
    for (const char *bad : {"scoring cup:home other:away -1 0 5 4 4", "scoring cup:home cup:away 2147483647 0 5 4 4",
                            "scoring cup:home cup:away -1 5 0 4 4", "scoring cup:home cup:away -1 0 5 4 4 extra", "scoring"}) {
        set_value("match.goal_hook", bad);
        erase_value("match.seen");
        play(0, 0); play(1, 0);
        check(counters("5", "4"), "hook: ignore malformed state");
    }
    for (std::uint32_t bad : {0u, 4u, 0x1FFFFFCu, 0x310001u, 0xFFFFFFFFu}) put(game + 12u, bad), ps2::menu::frame();
    put(0x4779B0u, 0xFFFFFFFCu), ps2::menu::frame();
    check(around_untouched(), "goals: damaged pointers");
}

// The first screen after a match is the mod's; the match's own first screen, and every other start of the menus, are the game's.
void first_screen() {
    clear();
    const std::uint32_t at = 0x120000u;
    auto ask = [&](const char *native) {
        send("NavTo?sub=initFIFAST");
        const std::uint32_t more = ps2_menu_answer_room();
        std::strcpy(reinterpret_cast<char *>(ps2::g_ram + at), native);
        ps2_menu_answered(at, static_cast<std::uint32_t>(std::strlen(native)) + 1u);
        return std::to_string(more) + " " + reinterpret_cast<const char *>(ps2::g_ram + at);
    };
    const char *const title = "startAtSection=BOOT&startAtSubSection=0100", *const match = "startAtSection=INGAME&startAtSubSection=1400";
    check(ask(title) == std::string("0 ") + title, "no match of a mod: the game's answer, and no more memory for it");
    set_value("match.then", "XCUP:done:f_bg_default:MAIN");
    set_value("match.state", "started");
    set_value("match.goal_hook", "active");
    check(ask(match) == std::string("256 ") + match, "in the match");
    check(ask(title).find("startAtSection=XCUP&startAtSubSection=done&") != std::string::npos, "after it");
    std::string state;
    get_value("match.state", state);
    check(state == "left", "a match without a result was left");
    check(!get_value("match.goal_hook", state), "hook: clear on return to front end");
    check(ask(title) == std::string("0 ") + title, "once");
}

}

int main() {
    against_a_map();
    full();
    damaged();
    commands();
    first_screen();
    goals();
    std::printf("menu link: %d of %d checks passed, %d failed\n", checks - failed, checks, failed);
    return failed ? 1 : 0;
}
