// Pasted into every generated file that game/code-edits.json changes.
// Memory the game never uses: 0x8f000 the pack venue that is chosen (0: none), 0x8f010 how many there are, then {its id, its base venue's id};
// 0x8f200 the front-end screen the engine offers its pages on: 1 Pick Sides, 3 the Options list, 0 another one;
// 0x8f300 how many tracks mods add, 0x8f304 how many radio stations, then {track id, its first node in the music map} (radio_head).
static inline std::uint32_t code_imm(std::uint32_t at) { return static_cast<std::uint32_t>(static_cast<std::int32_t>(static_cast<std::int16_t>(ld16(at)))); }
extern "C" int dprintf(int, const char *, ...);  // PS2_VENUE_LOG: the venue stores, on stderr (no <cstdio> here: the game has functions of those names)
extern "C" char *getenv(const char *);  // no <cstdlib> either: llvm-mingw does not put getenv in the global namespace without it. This lands in namespace gen, so call it unqualified, never ::getenv
#define venue_log(...) dprintf(2, __VA_ARGS__)
static inline std::uint32_t venue_pick(std::uint32_t id, std::uint32_t at) {
    static const bool log = getenv("PS2_VENUE_LOG") != nullptr;
    // Friendly seeds the picker with a random venue when the teams are
    // confirmed. Give scripted SDK captures a repeatable starting slot.
    // The following store is the player's real selection.
    static bool first = true;
    if (at == 0x2E3368u && first) {
        first = false;
        if (getenv("PS2_SDK_PICKER_START")) id = 0;
    }
    for (std::uint32_t k = 0, n = ld32(0x8F010u); k < n && k < 32u; ++k)
        if (ld32(0x8F014u + 8u * k) == id) {
            if (log) venue_log("[venue] %06X: pack venue %u chosen, stored as %u\n", at, id, ld32(0x8F018u + 8u * k));
            st32(0x8F000u, id);
            return ld32(0x8F018u + 8u * k);
        }
    if (log) venue_log("[venue] %06X: venue %u stored (pack pick was %u)\n", at, id, ld32(0x8F000u));
    st32(0x8F000u, 0u);
    return id;
}
static inline std::uint32_t venue_row(std::uint32_t id) {
    const std::uint32_t now = ld32(0x8F000u);
    if (now)
        for (std::uint32_t k = 0, n = ld32(0x8F010u); k < n && k < 32u; ++k)
            if (ld32(0x8F014u + 8u * k) == now && ld32(0x8F018u + 8u * k) == id) return now;
    return id;
}
static inline void front_screen(std::uint32_t screen) { st32(0x8F200u, screen); }
// cMoviePlayer::PlayMovie (0x2bb510), its name argument: true skips the film as if it could not be opened (the game goes on to the next
// screen). PS2_SKIP_INTRO=1 (restreet play sets it unless --intro) skips the EA BIG logo and the intro film the first time each is asked
// for, so the game starts at its title; later plays (the title's idle loop) are kept. PS2_MOVIE_LOG: each film asked for, on stderr.
static inline bool movie_skip(std::uint32_t name) {
    static const bool on = [] { const char *v = getenv("PS2_SKIP_INTRO"); return v && v[0] == '1'; }();
    static const bool log = getenv("PS2_MOVIE_LOG") != nullptr;
    static unsigned skipped = 0;  // 1: the logo, 2: the intro film
    char s[64];
    unsigned n = 0;
    for (; name && n < 63; ++n) {
        const char ch = static_cast<char>(ld8(name + n));
        if (!ch) break;
        s[n] = (ch >= 'a' && ch <= 'z') ? static_cast<char>(ch - 32) : ch;
    }
    s[n] = 0;
    const auto has = [&](const char *w) {
        for (unsigned i = 0; s[i]; ++i) {
            unsigned k = 0;
            while (w[k] && s[i + k] == w[k]) ++k;
            if (!w[k]) return true;
        }
        return false;
    };
    const unsigned kind = has("EABIG") ? 1u : has("INTRO") ? 2u : 0u;
    const bool skip = on && kind && !(skipped & kind);
    if (skip) skipped |= kind;
    if (log) venue_log("[movie] %s%s\n", s, skip ? " (skipped)" : "");
    return skip;
}
// The player stats table: 0x12d208 builds it from the database at boot, 0x12d3d8 loads it from a save. Records of 0x1c bytes from
// obj+4 ({id, position, 5 stats}, in id order), their count at obj+0x4f34. A save holds its count and its first 362 records (0x2798
// bytes), so the players added since it was written (a mod installed later) are not in it: the load zeroes their rows and Starting
// Four shows them at 0. The table as built goes aside, and after a load every player the save does not have goes back in, in id
// order; the save's own records (a created player, Rule The Street upgrades) stay as they are.
struct PlayerRecord { std::uint32_t w[7]; };
static PlayerRecord g_built_players[724];  // 0x4f30 bytes between the records and the count
static std::uint32_t g_built_count = 0, g_built_table = 0;
static inline void player_table_built(std::uint32_t obj) {
    const std::uint32_t n = ld32(obj + 0x4F34u);
    g_built_count = n < 724u ? n : 724u;
    g_built_table = obj;
    for (std::uint32_t i = 0; i < g_built_count; ++i)
        for (std::uint32_t k = 0; k < 7u; ++k) g_built_players[i].w[k] = ld32(obj + 4u + i * 0x1Cu + 4u * k);
}
static inline void player_table_loaded(std::uint32_t obj) {
    if (obj != g_built_table || !g_built_count) return;  // a run that began from a quick save never saw the table built
    const std::uint32_t saved = ld32(obj + 0x4F34u), n = saved < 362u ? saved : 362u;
    static PlayerRecord merged[724];
    std::uint32_t out = 0, i = 0, j = 0, added = 0;
    while ((i < n || j < g_built_count) && out < 724u) {
        const std::uint32_t at = obj + 4u + i * 0x1Cu, id = i < n ? ld32(at) : 0xFFFFFFFFu;
        if (j < g_built_count && g_built_players[j].w[0] < id) {
            merged[out++] = g_built_players[j++];
            ++added;
            continue;
        }
        if (j < g_built_count && g_built_players[j].w[0] == id) ++j;
        for (std::uint32_t k = 0; k < 7u; ++k) merged[out].w[k] = ld32(at + 4u * k);
        ++out, ++i;
    }
    if (!added && out == saved) return;
    for (std::uint32_t r = 0; r < out; ++r)
        for (std::uint32_t k = 0; k < 7u; ++k) st32(obj + 4u + r * 0x1Cu + 4u * k, merged[r].w[k]);
    st32(obj + 0x4F34u, out);
    dprintf(2, "[players] the save has %u players; %u of the game's own were not in it and are back (%u in all)\n", n, added, out);
}


// Radio stations mods add (tools/radio_content.py, docs/sdk.md, Radio stations) are the game's own: their tracks are rows of xdbeatrax
// after its 47, songs of the music map and streams of PRIME.MUS, and the station a row names (f1) is 4 and on. The game knows its 47
// tracks in two places: SetRadioStation looks through that many rows, and a table (0x4b51d0) gives each track's first node.
constexpr std::uint32_t kRadioTracks = 47u, kRadioAdded = 0x8F300u, kRadioMax = 120u;
static inline std::uint32_t radio_tracks() {
    const std::uint32_t n = ld32(kRadioAdded);
    return kRadioTracks + (n < kRadioMax ? n : kRadioMax);
}
// A station the save holds that no mod adds any more (the mod is off) is the game's first.
static inline std::uint32_t radio_station(std::uint32_t id) { return id >= 4u && id - 4u >= ld32(kRadioAdded + 4u) ? 0u : id; }
// The track's first node: its place in the map the game starts the song at; 0 for a track it does not know (as the game).
static inline std::uint32_t radio_head(std::uint32_t track) {
    for (std::uint32_t k = 0; k < kRadioTracks; ++k)
        if (ld32(0x4B51D0u + 8u * k) == track) return ld32(0x4B51D4u + 8u * k);
    for (std::uint32_t k = 0, n = radio_tracks() - kRadioTracks; k < n; ++k)
        if (ld32(kRadioAdded + 8u + 8u * k) == track) return ld32(kRadioAdded + 12u + 8u * k);
    return 0u;
}
