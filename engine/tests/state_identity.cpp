// No game data: a save state records what it was made with (state version 12, docs/versioning.md), and a load made with another game
// integration or other mods is refused with the reason, leaving the running machine as it was. Another engine alone is let through, and
// a version 11 state (no identity) and a version 10 one (written by the older writer path) still load.
#include "ps2/memory.hpp"
#include "ps2/os.hpp"
#include "ps2/system.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <random>
#include <string>
#include <vector>

namespace {
namespace fs = std::filesystem;

int failed = 0;

void check(bool ok, const std::string &message) {
    if (!ok) { ++failed; std::fprintf(stderr, "FAIL: %s\n", message.c_str()); }
}

constexpr std::uint32_t kMarker = 0x00200000u;  // a word of RAM the test changes between the save and the load

std::uint32_t marker() {
    std::uint32_t v;
    std::memcpy(&v, ps2::g_ram + kMarker, sizeof v);
    return v;
}

void set_marker(std::uint32_t v) { std::memcpy(ps2::g_ram + kMarker, &v, sizeof v); }

std::uint32_t version_of(const std::vector<std::uint8_t> &state) {
    std::uint32_t v = 0;
    if (state.size() >= 12) std::memcpy(&v, state.data() + 8, sizeof v);
    return v;
}

bool contains(const std::string &text, const std::string &part) { return text.find(part) != std::string::npos; }

bool contains(const std::vector<std::uint8_t> &bytes, const std::string &part) {
    return std::search(bytes.begin(), bytes.end(), part.begin(), part.end()) != bytes.end();
}

std::vector<std::uint8_t> read_state(const fs::path &file) {
    std::ifstream in(file, std::ios::binary | std::ios::ate);
    std::vector<std::uint8_t> bytes(static_cast<std::size_t>(in.tellg()));
    in.seekg(0);
    check(bool(in.read(reinterpret_cast<char *>(bytes.data()), bytes.size())), "read state for the test");
    return bytes;
}

// The state as engines before the checksum wrote it: without the "sum", its 8 bytes and the second "end" (system.cpp, seal_state).
std::vector<std::uint8_t> unsealed(const std::vector<std::uint8_t> &state) {
    const bool sealed = state.size() > 24 && std::memcmp(state.data() + state.size() - 24, "sum\0\0\0\0", 8) == 0;
    return {state.begin(), state.end() - (sealed ? 24 : 0)};
}

// The same state as a version 11 file: the identity block (tag, then four counted texts) taken out and the version set to 11.
std::vector<std::uint8_t> as_version_11(const std::vector<std::uint8_t> &sealed) {
    const std::vector<std::uint8_t> state = unsealed(sealed);
    std::size_t at = 12 + 8;
    for (int field = 0; field < 4; ++field) {
        std::uint32_t n = 0;
        std::memcpy(&n, state.data() + at, sizeof n);
        at += 4 + n;
    }
    std::vector<std::uint8_t> old(state.begin(), state.begin() + 12);
    const std::uint32_t version = 11;
    std::memcpy(old.data() + 8, &version, sizeof version);
    old.insert(old.end(), state.begin() + static_cast<std::ptrdiff_t>(at), state.end());
    return old;
}

const ps2::StateIdentity kMade{"0.1.0", "0.1.0", "aa11", "Street Team 1.3.0"};

bool load(const std::vector<std::uint8_t> &state, const ps2::StateIdentity &running, std::string &why) {
    ps2::set_state_identity(running);
    why.clear();
    return ps2::load_state(state.data(), state.size(), &why);
}

void parse() {
    const ps2::StateIdentity id = ps2::parse_state_identity("engine=0.2.0-beta.1;game=0.1.0;mods=none;future=x;label=a; b=c");
    check(id.engine == "0.2.0-beta.1" && id.game == "0.1.0" && id.mods == "none", "the identity's fields are read");
    check(id.label == "a; b=c", "the label is the rest of the text");
    check(ps2::parse_state_identity("").game.empty(), "no identity: nothing known");
    check(ps2::state_identity_refusal(kMade, {}).empty(), "a run without an identity checks nothing");
    check(ps2::state_identity_refusal({}, kMade).empty(), "a state without an identity is not refused");
    const std::string none = ps2::state_identity_refusal({"0.1.0", "0.1.0", "aa11", "Street Team 1.3.0"}, {"0.1.0", "0.1.0", "none", ""});
    check(contains(none, "other mods: Street Team 1.3.0 (now: no mods)"), "mods against none: " + none);
    const auto mods = [](const char *saved, const char *running) { return ps2::state_identity_refusal({"0.1.0", "0.1.0", saved, "A"}, {"0.1.0", "0.1.0", running, "A"}); };
    check(mods("aa11+01", "aa11+01").empty(), "the same mods with the same ids");
    check(contains(mods("aa11+01", "aa11+02"), "other ids"), "the same mods with other ids");
    check(mods("aa11", "aa11+02").empty(), "a state from before the ids were recorded is not refused");
    check(contains(mods("aa11+01", "bb22+01"), "other mods"), "other mods with the same ids");
}

void round_trip(const fs::path &dir) {
    const fs::path file = dir / "identity.state";
    const std::string path = ps2::os::utf8(file);
    ps2::set_state_identity(kMade);
    set_marker(0x1234u);
    check(ps2::save_state(path), "save a state");
    const auto state = read_state(file);
    check(version_of(state) == 12, "a state is written as version 12 (got " + std::to_string(version_of(state)) + ")");
    check(contains(state, "Street Team 1.3.0") && contains(state, "aa11"), "the state holds the label and the mod set");

    std::string why;
    set_marker(0x5678u);
    check(load(state, kMade, why), "the same identity loads: " + why);
    check(marker() == 0x1234u, "the load restored the machine");

    set_marker(0x5678u);
    check(!load(state, {"0.1.0", "0.1.0", "bb22", "HD Pitches 2.0"}, why), "other mods are refused");
    check(contains(why, "this quick save was made with other mods: Street Team 1.3.0 (now: HD Pitches 2.0)"), "the refusal says why: " + why);
    check(marker() == 0x5678u, "a refused load leaves the running machine as it was");

    check(!load(state, {"0.1.0", "0.2.0", "aa11", "Street Team 1.3.0"}, why), "another game integration is refused");
    check(contains(why, "with game integration 0.1.0, this is 0.2.0"), "the refusal names both game integrations: " + why);
    check(marker() == 0x5678u, "the machine is still as it was");

    check(load(state, {"0.3.0", "0.1.0", "aa11", "Street Team 1.3.0"}, why), "another engine alone loads: " + why);
    check(marker() == 0x1234u, "the load across engines restored the machine");

    set_marker(0x5678u);
    check(load(state, {}, why), "a run without an identity loads any state: " + why);

    const std::vector<std::uint8_t> old = as_version_11(state);
    set_marker(0x5678u);
    check(load(old, {"0.9.0", "0.9.0", "cc33", "other"}, why), "a version 11 state (no identity) still loads: " + why);
    check(marker() == 0x1234u, "the version 11 state restored the machine");

    // a real version 10 file, by the writer path engines before 11 (and runs without a multitap until 12) took: no identity, no pads 3, 4
    ps2::write_states_as(10);
    set_marker(0x4321u);
    const fs::path file10 = dir / "version10.state";
    check(ps2::save_state(ps2::os::utf8(file10)), "save a version 10 state");
    ps2::write_states_as(0);
    const auto v10 = read_state(file10);
    check(version_of(v10) == 10 && !contains(v10, "aa11"), "the file is version 10, without an identity");
    check(v10.size() < state.size(), "version 10 is shorter (no identity, no pads 3 and 4)");
    set_marker(0x5678u);
    check(load(v10, {"0.9.0", "0.9.0", "cc33", "other"}, why), "a version 10 state still loads: " + why);
    check(marker() == 0x4321u, "the version 10 state restored the machine");
    bool refused = true;
    check(ps2::load_state(ps2::os::utf8(file10), &refused) && !refused, "loaded from its file, not refused");
    check(!ps2::load_state(path, &refused) && refused, "a refused file says so (main.cpp then starts the game from the beginning)");

    std::vector<std::uint8_t> damaged = unsealed(state);
    const std::uint32_t huge = 1u << 30;
    std::memcpy(damaged.data() + 12 + 8, &huge, sizeof huge);
    set_marker(0x5678u);
    check(!load(damaged, kMade, why) && marker() == 0x5678u, "a damaged identity is a failed load, before the machine is touched");
}

// Damaged state files. Every one is refused with a reason, and the running machine is as it was, byte for byte (a save made after the
// failed load is the one made before it). Files without the checksum, as engines before it wrote them, are damaged behind its back: a
// load of those fails in the middle, and swap_state puts the machine back.
void damage(const fs::path &dir) {
    const std::string path = ps2::os::utf8(dir / "damaged.state"), again = ps2::os::utf8(dir / "again.state");
    const auto write = [&](const std::vector<std::uint8_t> &bytes) {
        std::ofstream(ps2::os::path(path), std::ios::binary).write(reinterpret_cast<const char *>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    };
    ps2::set_state_identity(kMade);
    set_marker(0x1111u);
    check(ps2::save_state(path), "damage: save a state");
    auto state = read_state(ps2::os::path(path));
    const auto old = unsealed(state);
    check(old.size() + 24 == state.size(), "damage: a state has a checksum");
    check(std::memcmp(state.data() + state.size() - 8, "end\0\0\0\0", 8) == 0, "damage: the file ends with \"end\", which engines before the checksum look for");
    std::string why;
    set_marker(0x2222u);
    check(load(old, kMade, why) && marker() == 0x1111u, "damage: a state without a checksum still loads: " + why);

    set_marker(0x2222u);
    check(ps2::save_state(again), "damage: save the running machine");
    const std::vector<std::uint8_t> running = read_state(ps2::os::path(again));
    const auto kept = [&](const std::string &what) {
        check(ps2::save_state(again) && read_state(ps2::os::path(again)) == running, what + ": the machine is as it was before the load");
    };
    // where every section begins, in the order of the file
    std::vector<std::pair<std::string, std::size_t>> sections;
    std::size_t from = 12;
    for (const char *name : {"ident", "ee", "eekern", "eehw", "dmac", "vif", "vu", "ipu", "gs", "gif", "iop", "iopkern", "ioplibs", "cdvd", "cdvdfsv", "iophw",
                             "sio2", "spu2", "iopio", "sif", "end"}) {
        std::uint8_t tag[8] = {};
        std::memcpy(tag, name, std::strlen(name));
        const auto at = std::search(state.begin() + static_cast<std::ptrdiff_t>(from), state.end(), tag, tag + 8);
        check(at != state.end(), std::string("damage: section ") + name);
        if (at == state.end()) return;
        from = static_cast<std::size_t>(at - state.begin());
        sections.emplace_back(name, from);
    }
    bool lost = false;
    for (const auto &[name, at] : sections)
        for (const int by : {-1, 0, 1, 8}) {
            const std::size_t size = at + static_cast<std::size_t>(by);
            if (size == old.size()) continue;  // the whole state, only its checksum is missing: it is an old file
            const std::string what = "cut at " + name + (by < 0 ? "" : "+") + std::to_string(by);
            const std::vector<std::uint8_t> cut(state.begin(), state.begin() + static_cast<std::ptrdiff_t>(size));
            check(!load(cut, kMade, why) && !why.empty(), what + ": refused");
            check(marker() == 0x2222u, what + ": nothing was changed");
            // cut, but with the end a whole file has: only the load itself can find it
            if (size == old.size() - 8) continue;  // adding "end" would reconstruct the exact released file
            std::vector<std::uint8_t> joined = cut;
            const char end[8] = {'e', 'n', 'd'};
            joined.insert(joined.end(), end, end + 8);
            check(!load(joined, kMade, why) && !why.empty(), what + ", with an end: refused");
            check(marker() == 0x2222u, what + ", with an end: the memory is as it was");
        }
    kept("cut files");

    std::mt19937 random(20261223u);
    for (int i = 0; i < 200; ++i) {
        auto &flipped = state;
        // the first 40 near a section's begin, where the counts are; not in the last 24 bytes: they are the checksum's own
        const std::size_t at = i < 40 ? std::min(old.size() - 1, sections[random() % sections.size()].second + random() % 64) : random() % old.size();
        const std::uint8_t bit = static_cast<std::uint8_t>(1u << random() % 8);
        flipped[at] ^= bit;
        check(!load(flipped, kMade, why) && !why.empty() && marker() == 0x2222u, "bit flipped at " + std::to_string(at) + ": refused, nothing was changed");
        flipped[at] ^= bit;
    }
    for (std::size_t at = old.size(); at < state.size(); ++at) {
        state[at] ^= 1;
        check(!load(state, kMade, why) && !why.empty() && marker() == 0x2222u, "damage in the trailer is refused");
        state[at] ^= 1;
    }
    state.insert(state.end(), old.end() - 8, old.end());
    check(!load(state, kMade, why) && !why.empty(), "an extra end cannot hide a checksum");
    state.resize(state.size() - 8);
    kept("flipped bits");

    // a damaged count in a file without a checksum: an error, not gigabytes of memory
    std::vector<std::uint8_t> counts = old;
    for (const char *name : {"eekern", "ipu", "ioplibs", "spu2", "iopio"}) {
        const auto section = std::find_if(sections.begin(), sections.end(), [&](const auto &s) { return s.first == name; });
        const std::uint32_t huge = 0xFFFFFFF0u;
        std::memcpy(counts.data() + section->second + 8, &huge, sizeof huge);
        write(counts);
        check(!ps2::swap_state(path, &lost) && !lost, std::string("damaged count in ") + name + ": refused and undone");
        std::memcpy(counts.data() + section->second + 8, old.data() + section->second + 8, sizeof huge);
    }
    const auto offset = [&](const char *name) {
        return std::find_if(sections.begin(), sections.end(), [&](const auto &s) { return s.first == name; })->second;
    };
    const auto spu = offset("spu2");
    std::memset(counts.data() + spu + 8, 0, 4);
    check(!load(counts, kMade, why) && contains(why, "SPU2"), "an empty SPU2 RAM vector cannot be indexed");
    counts = old;
    std::memset(counts.data() + spu - 9, 0xff, 8);
    check(!load(counts, kMade, why) && contains(why, "card position"), "a bad erase position is refused");
    kept("damaged counts");

    // Valid layout, missing HLE server. Only the actual load can discover this, after it has replaced RAM.
    // Five words, a boolean, empty outgoing queue and server count precede the first key.
    counts = old;
    const auto first = offset("sif") + 8 + 5 * 4 + 1 + 4 + 4;
    std::memset(counts.data() + first, 0xff, 4);
    write(counts);
    check(!ps2::swap_state(path, &lost) && !lost && marker() == 0x2222u, "late failure: the memory is put back");
    kept("late load failure");

    write({});
    check(!ps2::swap_state(path, &lost) && !lost, "an empty file: refused");
    write(std::vector<std::uint8_t>(state.size(), 0x5A));
    check(!ps2::swap_state(path, &lost) && !lost, "a file that is not a state: refused");
    kept("foreign files");
    write(state);
    check(ps2::swap_state(path, &lost) && !lost && marker() == 0x1111u, "the whole state still loads after all of this");
}

// A recording made from a state names the state's file; a replay reads its start frame back (quick_keys.inc).
void replay_start() {
    unsigned long long frame = 0;
    check(ps2::parse_replay_start("start state quick_1.state frame 1200\n", frame) && frame == 1200, "start state: the frame");
    frame = 0;
    check(ps2::parse_replay_start("start state quick_1 copy.state frame 1200\r\n", frame) && frame == 1200,
          "start state with a space in the file name (a Finder copy): the frame");
    frame = 0;
    check(ps2::parse_replay_start("start state a frame of mind.state frame 7\n", frame) && frame == 7, "the last ' frame ' is the number's");
    frame = 9;
    check(ps2::parse_replay_start("start power-on frame 0\n", frame) && frame == 0, "start power-on: frame 0");
    check(!ps2::parse_replay_start("start state quick_1.state frame\n", frame), "no number: not a start line");
    check(!ps2::parse_replay_start("start state quick_1.state frame 12x\n", frame), "not a number: not a start line");
    check(!ps2::parse_replay_start("e 1200\n", frame), "another line: not a start line");
}

}

int main() {
    ps2::boot(0x00100000u, {});
    parse();
    replay_start();
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    const fs::path dir = fs::temp_directory_path() / ("ps2-state-identity-" + std::to_string(stamp));
    std::error_code error;
    if (!fs::create_directory(dir, error)) {
        check(false, "create a temporary folder");
    } else {
        round_trip(dir);
        damage(dir);
        fs::remove_all(dir, error);
    }
    std::printf("state identity: %d failed\n", failed);
    return failed ? 1 : 0;
}
