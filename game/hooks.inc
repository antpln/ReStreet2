// Pasted into every generated file that game/code-edits.json changes.
// Memory the game never uses: 0x8f000 the pack venue that is chosen (0: none), 0x8f010 how many there are, then {its id, its base venue's id};
// 0x8f200 the front-end screen the engine offers its pages on: 1 Pick Sides, 3 the Options list, 0 another one;
// 0x8f300 to 0x8ffcf the stadium cameras (stadium_camera_row);
// 0x90000 to 0x9ffff the disc's file table when mods add files (tools/disc_layer.py);
// 0xa0000 how many tracks mods add, 0xa0004 how many radio stations, then {track id, its first node in the music map} (radio_head).
// 0xb0000 to 0xcffff what mods' menus keep, 0xd0000 to 0xd1fff the answer to their last command (engine/runtime/src/menu_link.cpp).
static inline std::uint32_t code_imm(std::uint32_t at) { return static_cast<std::uint32_t>(static_cast<std::int32_t>(static_cast<std::int16_t>(ld16(at)))); }
// PS2_VENUE_LOG and the others write to stderr with dprintf (no <cstdio> here: the game has functions of those names). Windows' C library
// has no dprintf, and the game would not link: there it is this one.
#ifdef _WIN32
extern "C" int _write(int, const void *, unsigned);
static inline int dprintf(int fd, const char *format, ...) {
    char text[512];
    __builtin_va_list args;
    __builtin_va_start(args, format);
    int n = __builtin_vsnprintf(text, sizeof text, format, args);
    __builtin_va_end(args);
    if (n >= static_cast<int>(sizeof text)) n = sizeof text - 1;
    return n > 0 ? _write(fd, text, static_cast<unsigned>(n)) : n;
}
#else
extern "C" int dprintf(int, const char *, ...);
#endif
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
    st32(0x8F004u, id);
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
// The whole table, past the save's 362, goes into the save extension beside the card (engine/runtime/src/save_extension.cpp) at
// every save (0x12d460, which also runs at boot and when nothing changed: what the next card write takes is the latest), and comes
// back from it after a load of the save it was written with; only without it does the merge below put the built players back.
extern "C" void ps2_saveext_players_saved(const std::uint32_t *rows, std::uint32_t n, std::uint32_t count);
extern "C" std::uint32_t ps2_saveext_players_loaded(const std::uint32_t *loaded, std::uint32_t count, const std::uint32_t *built, std::uint32_t built_n,
                                                    std::uint32_t *out, std::uint32_t *aside);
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
static inline void player_table_saved(std::uint32_t obj) {
    static PlayerRecord table[724];
    const std::uint32_t count = ld32(obj + 0x4F34u), n = count < 724u ? count : 724u;
    for (std::uint32_t i = 0; i < n; ++i)
        for (std::uint32_t k = 0; k < 7u; ++k) table[i].w[k] = ld32(obj + 4u + i * 0x1Cu + 4u * k);
    ps2_saveext_players_saved(&table[0].w[0], n, count);
}
static inline void player_table_loaded(std::uint32_t obj) {
    const std::uint32_t saved = ld32(obj + 0x4F34u), n = saved < 362u ? saved : 362u;
    static PlayerRecord merged[724];
    {
        static PlayerRecord loaded[362];
        for (std::uint32_t i = 0; i < n; ++i)
            for (std::uint32_t k = 0; k < 7u; ++k) loaded[i].w[k] = ld32(obj + 4u + i * 0x1Cu + 4u * k);
        const std::uint32_t built = obj == g_built_table ? g_built_count : 0u;
        std::uint32_t aside = 0;
        const std::uint32_t out = ps2_saveext_players_loaded(&loaded[0].w[0], saved, &g_built_players[0].w[0], built, &merged[0].w[0], &aside);
        if (out) {
            for (std::uint32_t r = 0; r < out; ++r)
                for (std::uint32_t k = 0; k < 7u; ++k) st32(obj + 4u + r * 0x1Cu + 4u * k, merged[r].w[k]);
            st32(obj + 0x4F34u, out);
            dprintf(2, "[players] the save extension has %u players (%u of mods that are not on are kept aside)\n", out, aside);
            return;
        }
    }
    if (obj != g_built_table || !g_built_count) return;  // a run that began from a quick save never saw the table built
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
constexpr std::uint32_t kRadioTracks = 47u, kRadioAdded = 0xA0000u, kRadioMax = 120u;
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

// 0x8f004 holds the picker ID including stock venues. 0x8f300 holds count,
// forced ID, two reserved words, then up to 48 rows of 68 bytes.
static inline std::uint32_t stadium_camera_row() {
    const auto count = ld32(0x8F300u);
    if (!count || count > 48u) return 0;
    const auto forced = ld32(0x8F304u); // sdk shot --stadium redirects every pitch to this venue
    const auto selected = forced ? forced : ld32(0x8F004u);
    for (unsigned i = 0; i < count; ++i) {
        const auto row = 0x8F310u + 68 * i;
        if (ld32(row) == selected) return row;
    }
    return 0;
}

// The PAL loader has resolved each event property to a pointer into this profile
// by 0x24ec18. Edit that private copy so other venues keep their original tracks.
static inline void stadium_tracking(std::uint32_t camera) {
    const auto row = stadium_camera_row();
    if (!row || ld32(row + 4) != 3) return;
    unsigned index;
    switch (ld32(camera)) {
        case 0x0C97658Du: index = 0; break; // SideCameraGame
        case 0x9700C918u: index = 1; break; // LargeSideCameraGame
        case 0x5E02DC3Fu: index = 2; break; // EndCameraGame
        case 0x71B87A6Au: index = 3; break; // LargeEndCameraGame
        case 0xE507B0B5u: index = 4; break; // CloseEndCameraGame
        default: return;
    }
    const auto settings = row + 8 + 12 * index;
    const auto number = [](unsigned at) { return std::bit_cast<float>(ld32(at)); };
    const float distance = number(settings);
    const float original = number(camera + 0x1F0);
    // Positive distances are absolute inches. Negative ones encode a multiplier.
    const float scale = distance > 0 && original != 0 ? distance / (original < 0 ? -original : original)
                      : distance < 0 ? -distance : 1.0f;
    const auto adjust = [&](unsigned field, unsigned value) {
        if (field == 0x1F0 && scale != 1.0f)
            st32(value, std::bit_cast<std::uint32_t>(number(value) * scale));
        if ((field == 0x1F4 || field == 0x1F8) && number(settings + 4) >= 0)
            st32(value, ld32(settings + 4));
        if ((field == 0xE0 || field == 0xE4) && ld32(settings + 8))
            st32(value, ld32(settings + 8));
    };
    for (unsigned field : {0x1F0u, 0x1F4u, 0x1F8u, 0xE0u, 0xE4u})
        adjust(field, camera + field);
    auto event = ld32(camera + 0x218);
    const auto events = ld32(camera + 0x21C);
    if (event && events <= ld32(camera + 0x214)) {
        for (unsigned i = 0; i < events; ++i, event += 0xAC) {
            const auto changes = ld32(event + 0xA8);
            for (unsigned j = 0; j < changes && j < 20; ++j) {
                const auto entry = event + 8 + 8 * j;
                adjust(ld32(entry) - camera, entry + 4);
            }
        }
    }
    if (getenv("PS2_VENUE_LOG"))
        venue_log("[venue] camera %u profile %08X: distance %.2f pitch %.3f fov %.3f (%u events)\n",
                  ld32(row), ld32(camera), number(camera + 0x1F0), number(camera + 0x1F4), number(camera + 0xE0), events);
}

// PAL gameplay profiles only. The first word is the uppercase name id (tools/mod_camera.py).
// Keep replays, Gamebreakers and the menu on their own cameras.
static inline std::uint32_t stadium_view(std::uint32_t camera) {
    const auto row = stadium_camera_row();
    if (!row || ld32(row + 4) == 3) return 0;
    const auto sequence = ld32(camera);
    if (sequence != 0x673B4425u && sequence != 0xDE935673u) return 0; // EndCamera, SideCamera
    const auto active = ld32(camera + 0x288u);
    if (!active) return 0;
    switch (ld32(active)) {
        case 0x5E02DC3Fu: // EndCameraGame
        case 0x71B87A6Au: // LargeEndCameraGame
        case 0xE507B0B5u: // CloseEndCameraGame
        case 0x0C97658Du: // SideCameraGame
        case 0x9700C918u: // LargeSideCameraGame
            break;
        default: return 0;
    }
    return row;
}

// Change only the render copy. Feeding an override back into the smoothing state moves
// the game's tracked target and affects transitions into the next camera.
static inline void stadium_pose(std::uint32_t camera, std::uint32_t stack) {
    const auto row = stadium_view(camera);
    if (!row) return;
    for (unsigned k = 0; k < 12; k += 4) {
        const auto value = ld32(row + 8 + k);
        if (ld32(row + 4) == 1) {
            st32(stack + k, value);
            st32(stack + 16 + k, ld32(row + 20 + k));
        } else {
            const float target = std::bit_cast<float>(ld32(stack + 16 + k));
            st32(stack + k, std::bit_cast<std::uint32_t>(target + std::bit_cast<float>(value)));
        }
    }
}

static inline std::uint32_t stadium_lens(std::uint32_t camera, unsigned offset, std::uint32_t original) {
    const auto row = stadium_view(camera);
    return row ? ld32(row + offset) : original;
}

// The menus' commands (cAptManager::InterpretCommand, 0x2d5bc0): the runtime sees each one, and answers those the game does not know
// (engine/runtime/include/ps2/menu_link.hpp). Its answer waits at 0xd0000 while the game's own allocator, the function's last
// argument, makes room for it. A zero handler (r17) with a length in r16 is how the rest of the function knows the answer is ours.
extern "C" int ps2_menu_command(std::uint32_t at, std::uint32_t answer_at, std::uint32_t room);
extern "C" std::uint32_t ps2_menu_answer_room();
extern "C" void ps2_menu_answered(std::uint32_t at, std::uint32_t length);
extern "C" void ps2_menu_load(std::uint32_t at);
constexpr std::uint32_t kMenuAnswer = 0xD0000u, kMenuAnswerRoom = 0x2000u;
static inline void menu_answer_to(std::uint32_t to) {
    for (std::uint32_t k = 0; k < kMenuAnswerRoom; ++k) {
        const std::uint32_t ch = ld8(kMenuAnswer + k);
        st8(to + k, static_cast<std::uint8_t>(ch));
        if (!ch) break;
    }
}
