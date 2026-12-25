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
    send("mod?sub=set&key=a:s&value=");
    const std::string first = send("mod?sub=random&own=1&key=a:s&n=1000");
    std::string kept;
    check(get_value("a:s", kept) && !kept.empty() && !get_value("random:a:s", kept), "a row of its own stays in the value");
    get_value("a:s", kept);
    const std::string next = send("mod?sub=random&own=1&key=a:s&n=1000");
    set_value("a:s", kept);
    check(first != next && send("mod?sub=random&own=1&key=a:s&n=1000") == next, "a value put back goes on with the same numbers");
    get_value("a:s", kept);
    std::string shuffled;
    check(send("mod?sub=shuffle&own=1&key=a:s") == "ok=1" && get_value("a:s", shuffled) && shuffled != kept, "a shuffle begins another row");
    check(send("NavTo?sub=navTo&currentId=f_MAIN_0350_bgo:XCLUB:main:f_bg_x:MAIN_OLD") ==
              "startAtSection=XCLUB&startAtSubSection=main&startAtBackground=f_bg_x&startAtContext=MAIN&forceReload=1", "a way to any screen");
    clear();
    set_value("a:s", "1");
    std::memcpy(ps2::g_ram + kValues, &kMaxValues, sizeof kMaxValues);
    check(send("mod?sub=random&own=1&key=a:s&n=1000") == "error=no room for more values" && get_value("a:s", kept) && kept == "1",
          "a draw must advance the saved stream or report a full table");
    clear();
    check(send("NavTo?sub=navTo&currentId=f_MAIN_0350_bnext_MAIN") == "-", "the game's own ways stay");
    const std::string save = "NavTo?sub=navTo&currentId=f_BOOT_0100_bdone_TB";
    check(send(save) == "-", "the game's own save goes where it always does");
    set_value("menu.saved", "XCLUB:shop:f_bg_x:MAIN");
    check(send("NavTo?sub=navTo&currentId=f_BOOT_0300_bdone_TB") == "-", "a screen on the way to the save stays the game's");
    check(send(save).find("startAtSection=XCLUB&startAtSubSection=shop&") == 0, "a save a mod asked for goes on to the mod's screen");
    check(send(save) == "-", "once");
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
    check(ask(match) == std::string("256 ") + match, "in the match");
    check(ask(title).find("startAtSection=XCUP&startAtSubSection=done&") != std::string::npos, "after it");
    std::string state;
    get_value("match.state", state);
    check(state == "left", "a match without a result was left");
    check(ask(title) == std::string("0 ") + title, "once");
}

}

// The two player tables, as small as they can be: three players, the second the mod's, whose names have room for eight letters.
void dressing() {
    clear();
    const auto word = [](std::uint32_t at, std::uint32_t v) { std::memcpy(ps2::g_ram + at, &v, 4); };
    const auto half = [](std::uint32_t at, std::uint32_t v) { std::memcpy(ps2::g_ram + at, &v, 2); };
    const auto read = [](std::uint32_t at) { std::uint16_t v; std::memcpy(&v, ps2::g_ram + at, 2); return std::uint32_t(v); };
    struct Made { std::uint32_t pointer, at, fields, rows, texts; };
    const Made names{0x5042A0u, 0x900000u, 18, 0x900000u + 32u, 0x900000u + 32u + 108u}, looks{0x504090u, 0x910000u, 67, 0x910000u + 44u, 0x910000u + 44u + 404u};
    check(send("mod?sub=dress&player=600&like=7&number=9&position=2&last=NEW&first=BOY").rfind("error=", 0) == 0, "no tables: refused");
    for (const Made &t : {names, looks}) {
        word(t.pointer, t.at), word(t.at, t.fields), word(t.at + 4u, 3), word(t.at + 16u, t.texts - t.at);
        for (std::uint32_t r = 0; r < 3; ++r)
            for (std::uint32_t f = 0; f < t.fields; ++f) half(t.rows + (r * t.fields + f) * 2u, f ? r * 100u + f : (r == 0 ? 7u : r == 1 ? 600u : 601u));
    }
    const char pool[] = "OLD\0MAN\0AAAAAAAA\0BBBBBBBB\0LAST\0END";
    std::memcpy(ps2::g_ram + names.texts, pool, sizeof pool);
    const std::uint32_t offsets[3][2] = {{0, 4}, {8, 17}, {26, 26}};
    for (std::uint32_t r = 0; r < 3; ++r)
        for (std::uint32_t k = 0; k < 2; ++k) half(names.rows + (r * 18u + 1u + k) * 2u, offsets[r][k]);
    const auto look = [&](std::uint32_t r, std::uint32_t f) { return read(looks.rows + (r * 67u + f) * 2u); };
    const auto text = [&](std::uint32_t at) { return std::string(reinterpret_cast<const char *>(ps2::g_ram + names.texts + at)); };
    check(send("mod?sub=dress&player=600&like=7&kit=601&number=9&position=2&last=NEW&first=BOY") == "ok=1", "dressed");
    check(text(8) == "NEW" && text(17) == "BOY" && text(0) == "OLD" && text(4) == "MAN" && text(26) == "LAST", "only its own names change");
    check(look(1, 0) == 600u && look(1, 1) == 1u && look(1, 66) == 66u && look(1, 3) == 203u && look(1, 25) == 225u && look(1, 20) == 20u, "the look of one player, the kit of another");
    check(read(names.rows + (18u + 4u) * 2u) == 9u && read(names.rows + (18u + 6u) * 2u) == 2u, "number and position");
    check(send("mod?sub=dress&player=600&like=7&number=9&position=2&last=EIGHTLET&first=B") == "ok=1" && text(8) == "EIGHTLET" && look(1, 3) == 3u, "a longer name after a shorter one, its own kit");
    for (const char *bad : {"player=600&like=7&number=9&position=2&last=NINELETTR&first=B", "player=601&like=7&number=9&position=2&last=LONGER&first=B", "player=5&like=7&number=9&position=2&last=A&first=B",
                            "player=600&like=8&number=9&position=2&last=A&first=B", "player=600&like=7&kit=8&number=9&position=2&last=A&first=B", "player=600&like=7&number=0&position=2&last=A&first=B",
                            "player=600&like=7&number=9&position=4&last=A&first=B", "player=600&like=7&number=9&position=2&last=&first=B", "player=600&like=7&number=9&position=2&last=A", "player=-1&like=7&number=9&position=2&last=A&first=B"})
        check(send(std::string("mod?sub=dress&") + bad).rfind("error=", 0) == 0 && text(8) == "EIGHTLET" && text(26) == "LAST" && look(1, 1) == 1u, std::string("refused, and nothing changed: ") + bad);
    check(send("mod?sub=dress&player=601&like=7&number=9&position=2&last=A&first=B") == "error=shared player name" && text(26) == "LAST", "shared names stay intact");
    word(looks.at + 4u, 500u);
    word(looks.at + 16u, 44u + 500u * 67u * 2u);
    check(send("mod?sub=dress&player=600&like=7&number=9&position=2&last=CLUB&first=B") == "ok=1" && text(8) == "CLUB", "looks for more than 489 players");
    word(looks.at + 16u, 0xffffffffu);
    check(send("mod?sub=dress&player=600&like=7&number=9&position=2&last=A&first=B").rfind("error=", 0) == 0 && text(8) == "CLUB", "invalid look table size");
    word(looks.at + 16u, 44u + 500u * 67u * 2u);
    word(names.pointer, 0x1FFFFF0u);
    check(send("mod?sub=dress&player=600&like=7&number=9&position=2&last=A&first=B").rfind("error=", 0) == 0, "a pointer into nothing");
    word(names.pointer, 0), word(looks.pointer, 0);
}

int main() {
    against_a_map();
    full();
    damaged();
    commands();
    first_screen();
    dressing();
    goals();
    std::printf("menu link: %d of %d checks passed, %d failed\n", checks - failed, checks, failed);
    return failed ? 1 : 0;
}
