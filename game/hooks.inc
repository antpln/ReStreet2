// Pasted into every generated file that game/code-edits.json changes.
// Memory the game never uses: 0x8f000 the pack venue that is chosen (0: none), 0x8f010 how many there are, then {its id, its base venue's id};
// 0x8f200 the front-end screen the engine offers its pages on: 1 Pick Sides, 3 the Options list, 0 another one.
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
