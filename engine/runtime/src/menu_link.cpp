// The game's menus and what mods add to them (menu_link.hpp).
#include "ps2/menu_link.hpp"

#include <algorithm>
#include <charconv>
#include <locale>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <sstream>
#include <vector>

#include "ps2/memory.hpp"
#include "ps2/system.hpp"

namespace ps2::menu {

namespace {

std::uint32_t word(std::uint32_t at) {
    std::uint32_t v;
    std::memcpy(&v, g_ram + at, 4);
    return v;
}
void put_word(std::uint32_t at, std::uint32_t v) { std::memcpy(g_ram + at, &v, 4); }

// The value of `name` in "command?a=b&name=value&c=d". rest: everything after it, for a value that is the last thing.
bool argument(const std::string &text, const char *name, std::string &out, bool rest = false) {
    const std::string want = std::string(name) + "=";
    std::size_t at = text.find('?');
    while (at != std::string::npos) {
        ++at;
        if (text.compare(at, want.size(), want) == 0) {
            at += want.size();
            out = text.substr(at, rest ? std::string::npos : text.find('&', at) - at);
            return true;
        }
        at = text.find('&', at);
    }
    return false;
}

// Where a key's entry starts (0: none), and how long it is. A damaged table counts as empty past the damage.
std::uint32_t find(const std::string &key, std::uint32_t &size, std::uint32_t &used) {
    used = std::min(word(kValues), kMaxValues);
    const char *const first = reinterpret_cast<const char *>(g_ram + kValues + 4u);
    for (std::uint32_t at = 0; at < used;) {
        const auto length = [&](std::uint32_t from) { return static_cast<std::uint32_t>(strnlen(first + from, used - from)); };
        const std::uint32_t k = length(at), v = at + k + 1u;
        if (v >= used) break;
        const std::uint32_t n = length(v);
        if (v + n >= used) break;
        size = k + n + 2u;
        if (key.size() == k && std::memcmp(first + at, key.data(), k) == 0) return kValues + 4u + at;
        at += size;
    }
    size = 0;
    return 0;
}

bool plain(const std::string &s) {
    return std::none_of(s.begin(), s.end(), [](char c) { return c == '&' || static_cast<unsigned char>(c) < 32u; });
}

std::uint32_t next_random(std::uint32_t x) {  // xorshift32: never 0
    x ^= x << 13;
    x ^= x >> 17;
    return x ^ (x << 5);
}

std::string seed(const std::string &key, std::uint32_t value) {
    // spread, so that seeds 1 and 2 do not begin alike
    value = (value ^ 0x9E3779B9u) * 2654435761u;
    return set_value("random:" + key, std::to_string(value ? value : 1u));
}

// What a player sees when a mod's menu cannot go on: over the picture, and in the log. Only the first of a kind: a menu may ask every frame.
// Nothing here reaches the game, so two computers of an online game stay the same.
std::string g_told_about;
void trouble(const std::string &about, const std::string &text) {
    if (g_told_about == about) return;
    g_told_about = about;
    menu_trouble(text);
}

// The mod a value belongs to, as far as its key says: "my_cup:wins".
std::string refused(const std::string &key, const std::string &why) {
    if (const auto colon = key.find(':'); colon != std::string::npos)
        trouble(key + why, "Mod " + key.substr(0, colon) + ": " + key.substr(colon + 1) + " was not kept: " + why);
    return "error=" + why;
}

// A screen of a mod says "mod?sub=ready" when its first picture is made. One that does not has stopped, and every menu with it.
constexpr std::uint64_t kReadyFrames = 600;
std::string g_opening;
std::uint64_t g_opened_at = 0;

std::string answer_mod(const std::string &text) {
    std::string sub, key, value;
    argument(text, "sub", sub);
    argument(text, "key", key);
    if (sub == "ready") {
        g_opening.clear();
        return "ok=1";
    }
    if (sub == "version") return "version=" + std::to_string(kVersion);
    if (sub == "get") {
        const bool has = get_value(key, value);
        return "value=" + value + "&has=" + (has ? "1" : "0");
    }
    if (sub == "set") {
        argument(text, "value", value, true);
        const std::string why = set_value(key, value);
        return why.empty() ? "ok=1" : refused(key, why);
    }
    if (sub == "seed") {
        argument(text, "value", value);
        const std::string why = seed(key, static_cast<std::uint32_t>(std::strtoul(value.c_str(), nullptr, 10)));
        return why.empty() ? "ok=1" : "error=" + why;
    }
    if (sub == "random") {
        std::string count;
        argument(text, "n", count);
        const std::uint32_t n = static_cast<std::uint32_t>(std::strtoul(count.c_str(), nullptr, 10));
        if (!get_value("random:" + key, value)) {
            if (const std::string why = seed(key, 0); !why.empty()) return "error=" + why;
            get_value("random:" + key, value);
        }
        const std::uint32_t x = next_random(static_cast<std::uint32_t>(std::strtoul(value.c_str(), nullptr, 10)));
        set_value("random:" + key, std::to_string(x ? x : 1u));
        return "value=" + std::to_string(n ? static_cast<std::uint32_t>(static_cast<std::uint64_t>(x) * n >> 32) : 0u);
    }
    return "error=unknown command";
}

// "..._bgo:SECTION:SUB:BACKGROUND:CONTEXT_OLDCONTEXT", the id the screen manager makes of Click("go:SECTION:SUB:BACKGROUND:CONTEXT")
bool answer_go(const std::string &text, std::string &answer) {
    if (text.rfind("NavTo?sub=navTo&", 0) != 0) return false;
    const std::size_t at = text.find("_bgo:");
    if (at == std::string::npos) return false;
    std::vector<std::string> part(1);
    for (std::size_t i = at + 5; i < text.size(); ++i) {
        if (text[i] == ':') part.emplace_back();
        else part.back() += text[i];
    }
    if (part.size() != 4) return false;
    part[3].resize(std::min(part[3].size(), part[3].find('_')));  // the screen manager puts its own context behind it
    answer = "startAtSection=" + part[0] + "&startAtSubSection=" + part[1] + "&startAtBackground=" + (part[2].empty() ? "useCurrent" : part[2]) +
             "&startAtContext=" + part[3] + "&forceReload=1";
    return true;
}

bool logging();

// A ruleset can adjust a pair of the launching mod's integer values on a score change.
// The descriptor and counters live in console RAM, so restoring a state restores the rule too.
void goal_hook(bool reset, bool home, bool away) {
    std::string descriptor, state;
    if (!get_value("match.goal_hook", descriptor) || !get_value("match.state", state) || state != "started") return;
    std::istringstream in(descriptor);
    in.imbue(std::locale::classic());
    std::string side, keys[2], extra;
    int by, low, high, initial[2];
    if (!(in >> side >> keys[0] >> keys[1] >> by >> low >> high >> initial[0] >> initial[1]) || (in >> extra)) return;
    if (side != "scoring" && side != "conceding") return;
    if (by < -1000000 || by > 1000000 || low < -1000000 || high > 1000000 || low >= high) return;
    const auto colon = keys[0].find(':');
    if (colon == std::string::npos || !colon || keys[0] == keys[1] || keys[0].substr(0, colon) != keys[1].substr(0, colon)) return;
    for (int i = 0; i < 2; ++i) {
        if (keys[i].size() > kMaxKey || keys[i].size() <= colon + 1 || keys[i].find(':') != colon ||
            keys[i].find(':', colon + 1) != std::string::npos || initial[i] < low || initial[i] > high) return;
    }
    if (side == "conceding") std::swap(home, away);
    for (int i = 0; i < 2; ++i) {
        const bool change = i == 0 ? home : away;
        if (!reset && !change) continue;
        int n = initial[i];
        if (!reset) {
            std::string value;
            if (!get_value(keys[i], value)) continue;
            const auto end = value.data() + value.size();
            const auto parsed = std::from_chars(value.data(), end, n);
            if (parsed.ec != std::errc{} || parsed.ptr != end) continue;
            n = std::clamp(n, low, high);  // a menu may have set it to anything
        }
        if (change) n = std::clamp(n + by, low, high);
        const auto error = set_value(keys[i], std::to_string(n));
        if (logging() || !error.empty())
            std::fprintf(stderr, "[goal-hook] frame %llu %s %s=%d %s\n", static_cast<unsigned long long>(frame_count()),
                         change ? "goal" : "reset", keys[i].c_str(), n, error.c_str());
    }
}

// The menus stand still while a match is played, so a mod that waits for goals (menu_events.as sets match.watch) cannot see them come. They
// are noted here, once a frame, from the match's own count, as "h0100" (who scored, and the score then) one after another in match.scored.
void note_goals() {
    if (word(kValues) == 0) return;
    std::string value;
    if (!get_value("match.watch", value) || value != "1") return;
    const auto pointer = [](std::uint32_t at) {
        const std::uint32_t p = word(at) & 0x1FFFFFFu;
        return p >= 0x100000u && p < 0x2000000u - 0x200u && (p & 3u) == 0 ? p : 0u;
    };
    const std::uint32_t game = pointer(0x4779B0u), match = game ? pointer(game + 12u) : 0u;
    if (!match) return;
    const std::uint32_t now[2] = {word(match + 104u), word(match + 0x130u)};
    if (now[0] > 9999u || now[1] > 9999u) return;
    char score[16];
    std::snprintf(score, sizeof score, "%02u%02u", now[0], now[1]);
    const bool listed = now[0] <= 99u && now[1] <= 99u;  // the list has two digits a side; a counter goes on after that
    char seen[16];
    std::snprintf(seen, sizeof seen, "%u %u", now[0], now[1]);
    unsigned before[2];
    const bool known = get_value("match.seen", value) && (std::sscanf(value.c_str(), "%u %u", &before[0], &before[1]) == 2 ||
                       (value.size() == 4 && std::sscanf(value.c_str(), "%2u%2u", &before[0], &before[1]) == 2));  // as the first states had it
    if (known && value == seen) return;
    bool increased[2] = {}, reset = !known;
    if (known) {
        std::string scored;
        get_value("match.scored", scored);
        for (int side = 0; side < 2; ++side) {
            increased[side] = now[side] > before[side];
            if (now[side] < before[side]) reset = true;
            if (increased[side] && listed && scored.size() + 5u <= kMaxValue) scored += (side ? "a" : "h") + std::string(score);  // two at once by one side: one event
        }
        set_value("match.scored", scored);
    }
    goal_hook(reset, increased[0], increased[1]);
    set_value("match.seen", seen);
}

bool logging() {
    static const bool on = std::getenv("PS2_MENU_LOG") != nullptr;
    return on;
}

// -- menu tests ----------------------------------------------------------------------------------------------------------------------

struct Script {
    std::vector<std::vector<std::string>> steps;  // [0] is the line's number
    std::size_t at = 0;
    std::uint64_t until = 0, rest = 0;  // the frame this step fails at; the frame the next one may start at
    std::string ask, told;              // what the screen manager is asked for next, and its last word
    bool waiting = false, on = false;
};
Script g_script;
std::string g_screen;  // the screen that last said it is there

void fail(const std::string &why) {
    const auto &step = g_script.steps[g_script.at];
    std::fprintf(stderr, "[menu-test] FAIL line %s, frame %llu, screen %s: %s\n", step[0].c_str(), static_cast<unsigned long long>(frame_count()), g_screen.c_str(),
                 why.c_str());
    g_script.on = false;
    halt("menu script failed");
}

// For `sdk menu preview --watch`, which goes on from a state saved at the main menu with a mod's changed screens: the game keeps the index of its
// menus (FE.BH) in memory from the start, so the state has the one from before the change. PS2_MENU_INDEX names a file with that index, then the
// new one, of the same length.
void fix_index() {
    static bool looked = false;
    if (looked) return;
    looked = true;
    const char *path = std::getenv("PS2_MENU_INDEX");
    if (!path || !std::getenv("PS2_MENU_SCRIPT")) return;
    std::ifstream in(path, std::ios::binary);
    const std::string both((std::istreambuf_iterator<char>(in)), {});
    const std::size_t half = both.size() / 2u;
    char *const ram = reinterpret_cast<char *>(g_ram), *const end = ram + 0x2000000u;
    int found = 0;
    if (half >= 32u && both.size() % 2u == 0 && both.compare(0, 4, "VivF") == 0 && both.compare(half, 12, both, 0, 12) == 0)  // two indexes of as many files
        for (char *at = ram; (at = std::search(at, end, both.begin(), both.begin() + static_cast<std::ptrdiff_t>(half))) != end; at += half, ++found)
            std::memcpy(at, both.data() + half, half);
    std::fprintf(stderr, "[menu-test] index %s\n", found ? "changed" : "not found");
}

// "mod?sub=probe&value=V" comes every frame from the screen manager of a test layer (tools/menu_test.py): V answers the last question.
std::string answer_probe(const std::string &text) {
    std::string value;
    if (argument(text, "value", value, true)) g_script.told = "=" + value;
    std::string ask;
    ask.swap(g_script.ask);
    return ask.empty() ? "ask=0" : ask;
}

}

bool get_value(const std::string &key, std::string &value) {
    std::uint32_t size, used;
    value.clear();
    const std::uint32_t at = key.empty() ? 0u : find(key, size, used);
    if (!at) return false;
    value.assign(reinterpret_cast<const char *>(g_ram + at) + key.size() + 1u, size - key.size() - 2u);
    return true;
}

void erase_value(const std::string &key) {
    std::uint32_t size, used;
    const std::uint32_t at = find(key, size, used), end = kValues + 4u + used;
    if (!at) return;
    std::memmove(g_ram + at, g_ram + at + size, end - at - size);  // the others move up, and what is left behind is zero: equal values
    std::memset(g_ram + end - size, 0, size);                      // are equal memory
    put_word(kValues, used - size);
}

std::string set_value(const std::string &key, const std::string &value) {
    if (key.empty() || key.size() > kMaxKey || !plain(key)) return "a key has 1 to 96 characters and no &";
    if (value.size() > kMaxValue || !plain(value)) return "a value has up to 1024 characters and no &";
    std::uint32_t size, used;
    const std::uint32_t at = find(key, size, used), first = kValues + 4u, add = static_cast<std::uint32_t>(key.size() + value.size()) + 2u;
    if (used - size + add > kMaxValues) return "no room for more values";
    erase_value(key);
    const std::uint32_t end = first + used - (at ? size : 0u);
    std::memcpy(g_ram + end, key.c_str(), key.size() + 1u);
    std::memcpy(g_ram + end + key.size() + 1u, value.c_str(), value.size() + 1u);
    put_word(kValues, end + add - first);
    return "";
}

bool command(const std::string &text, std::string &answer) {
    if (std::string scr; text.rfind("OnInitScreen?", 0) == 0 && argument(text, "scr", scr)) {
        g_screen = scr;
        g_opening = scr.rfind("f_X", 0) == 0 ? scr : "";
        g_opened_at = frame_count();
        if (g_script.on || logging()) std::fprintf(stderr, "[menu] frame %llu screen %s\n", static_cast<unsigned long long>(frame_count()), scr.c_str());
        return false;
    }
    if (text.rfind("mod?", 0) == 0) {
        answer = text.rfind("mod?sub=probe", 0) == 0 ? answer_probe(text) : answer_mod(text);
        return true;
    }
    return answer_go(text, answer);
}

void frame() {
    fix_index();
    note_goals();
    static std::uint64_t last = 0;
    if (frame_count() != last + 1u) g_opening.clear();  // a state was loaded: another screen may be open now
    last = frame_count();
    if (!g_opening.empty() && frame_count() > g_opened_at + kReadyFrames) {
        trouble(g_opening, "A mod's screen (" + g_opening + ") stopped. Close the game, then turn that mod off or update it.");
        g_opening.clear();
    }
    static const bool loaded = [] {
        const char *path = std::getenv("PS2_MENU_SCRIPT");
        if (!path) return false;
        std::ifstream in(path);
        std::string line;
        for (int n = 1; std::getline(in, line); ++n) {
            std::istringstream words(line);
            std::vector<std::string> step{std::to_string(n)};
            for (std::string w; words >> w && w[0] != '#';) step.push_back(w);
            if (step.size() > 1) g_script.steps.push_back(step);
        }
        g_script.on = true;
        if (!g_script.steps.empty()) return true;
        std::fprintf(stderr, "[menu-test] FAIL no steps in %s\n", path);
        halt("menu script failed");
        return false;
    }();
    if (!loaded || !g_script.on || frame_count() < g_script.rest) return;
    auto &s = g_script;
    if (s.at == s.steps.size()) {
        std::fprintf(stderr, "[menu-test] PASS %zu steps, frame %llu\n", s.steps.size(), static_cast<unsigned long long>(frame_count()));
        s.on = false;
        halt("menu script finished");
        return;
    }
    const auto &step = s.steps[s.at];
    const std::string &what = step[1];
    const auto text = [&](std::size_t i) { return i < step.size() ? step[i] : std::string(); };
    const auto number = [&](std::size_t i, std::uint64_t otherwise) { return i < step.size() ? std::strtoull(step[i].c_str(), nullptr, 10) : otherwise; };
    const auto done = [&](std::uint64_t rest = 0) {
        s.waiting = false;
        s.rest = frame_count() + rest;
        ++s.at;
    };
    const bool first = !s.waiting;
    s.waiting = true;
    if (what == "wait") done(number(2, 60));
    else if (what == "screen") {
        if (first) s.until = frame_count() + number(3, 1500);
        if (g_screen == text(2)) done(30);  // its first frames: a press now would be lost
        else if (frame_count() >= s.until) fail("still not at " + text(2));
    } else if (what == "press") {
        const std::uint64_t hold = number(3, 8);
        Press press;
        if (!parse_press(std::to_string(frame_count()) + ":" + text(2) + ":" + std::to_string(hold), press)) return fail("no button " + text(2));
        g_options.presses.push_back(press);
        done(hold + number(4, 16));
    } else if (what == "unplug" || what == "plug") {
        const auto player = number(2, 1);
        if (player < 1 || player > 4) return fail("a controller is 1 to 4");
        set_pad_connected(static_cast<int>(player) - 1, what == "plug");
        done(number(3, 60));
    } else if (what == "keep") {  // a state, where PS2_MENU_STATE says
        const char *path = std::getenv("PS2_MENU_STATE");
        if (!path) return fail("keep is for sdk menu preview --watch");
        g_options.save_state_path = path;
        g_options.save_state_frame = frame_count() + 1u;
        done(8);
    } else if (what == "shot") {
        auto &at = g_options.frame_capture_frames;
        at.insert(std::upper_bound(at.begin(), at.end(), frame_count()), frame_count());
        std::fprintf(stderr, "[menu-test] shot %s frame %llu\n", text(2).c_str(), static_cast<unsigned long long>(frame_count()));
        done(1);
    } else if (what == "expect" || what == "value") {
        std::string want = text(3);
        for (std::size_t i = 4; i < step.size(); ++i) want += " " + step[i];
        if (first) {
            s.until = frame_count() + 180;
            s.told.clear();
        }
        if (!first && !s.told.empty()) {
            const std::string got = s.told.substr(1);
            if (what == "value") {
                std::fprintf(stderr, "[menu-test] value %s = %s\n", text(2).c_str(), got.c_str());
                return done();
            }
            if (got == want) return done();
            if (frame_count() >= s.until) return fail(text(2) + " is \"" + got + "\", not \"" + want + "\"");
            s.told.clear();
        } else if (frame_count() >= s.until) return fail("the screen manager does not answer");
        // "interactive.r_0.label": the screen manager follows one name after the other
        std::istringstream names(text(2));
        int n = 0;
        s.ask.clear();
        for (std::string name; std::getline(names, name, '.'); ++n) s.ask += "&step" + std::to_string(n) + "=" + name;
        s.ask = "ask=get&steps=" + std::to_string(n) + s.ask;
    } else if (what == "go") {
        s.ask = "ask=go&section=" + text(2) + "&sub=" + text(3) + "&background=" + text(4) + "&context=" + text(5);
        g_screen.clear();
        done(2);
    } else fail("unknown step " + what);
}

}

// What game/hooks.inc calls.
static bool g_first_screen;  // the command now being answered asks where the menus begin, and a mod's match has a say in it
extern "C" int ps2_menu_command(std::uint32_t at, std::uint32_t answer_at, std::uint32_t room) {
    using namespace ps2::menu;
    const char *p = reinterpret_cast<const char *>(ps2::g_ram + (at & 0x1FFFFFFu));
    const std::string text(p, strnlen(p, std::min<std::size_t>(0x2000u, 0x2000000u - (at & 0x1FFFFFFu))));
    std::string answer;
    const bool ours = command(text, answer);
    std::string then;
    g_first_screen = text == "NavTo?sub=initFIFAST" && get_value("match.then", then) && !then.empty();
    if (logging() && text.rfind("mod?sub=probe", 0) != 0)
        std::fprintf(stderr, "[menu] frame %llu > %s%s%s\n", static_cast<unsigned long long>(ps2::frame_count()), text.c_str(), ours ? "\n[menu] < " : "", ours ? answer.c_str() : "");
    if (!ours) return -1;
    if (answer.size() + 1u > room) answer.resize(room - 1u);
    std::memcpy(ps2::g_ram + answer_at, answer.c_str(), answer.size() + 1u);
    return static_cast<int>(answer.size());
}
// The first screen after the menus were loaded (NavTo?sub=initFIFAST) is the game's choice, but for a match a mod's menu started: then it is
// the screen that menu named. In a match the same question is about the match's own screens, and the answer is left alone.
constexpr std::uint32_t kFirstScreenRoom = 256;
extern "C" std::uint32_t ps2_menu_answer_room() { return g_first_screen ? kFirstScreenRoom : 0u; }
extern "C" void ps2_menu_answered(std::uint32_t at, std::uint32_t length) {
    using namespace ps2::menu;
    if (g_first_screen && at) {
        char *const text = reinterpret_cast<char *>(ps2::g_ram + (at & 0x1FFFFFFu));
        std::string then, answer;
        if (!std::strstr(text, "startAtSection=INGAME&") && !std::strstr(text, "startAtSection=LOADING&") && get_value("match.then", then) &&
            answer_go("NavTo?sub=navTo&currentId=_bgo:" + then + "_", answer) && answer.size() < length + kFirstScreenRoom) {
            std::memcpy(text, answer.c_str(), answer.size() + 1u);
            std::string state;
            get_value("match.state", state);
            set_value("match.state", state == "started" ? "left" : state);
            set_value("match.then", "");
            erase_value("match.goal_hook");
        }
    }
    g_first_screen = false;
    if (ps2::menu::logging()) std::fprintf(stderr, "[menu] < %s\n", at ? reinterpret_cast<const char *>(ps2::g_ram + (at & 0x1FFFFFFu)) : "");
}
extern "C" void ps2_menu_load(std::uint32_t at) {
    if (ps2::menu::logging())
        std::fprintf(stderr, "[menu] frame %llu load %s\n", static_cast<unsigned long long>(ps2::frame_count()), reinterpret_cast<const char *>(ps2::g_ram + (at & 0x1FFFFFFu)));
}
