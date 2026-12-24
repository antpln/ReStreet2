// The save extension (include/ps2/save_extension.hpp; tools/save_extension.py says the format).
#include "ps2/save_extension.hpp"
#include "ps2/menu_link.hpp"

#include "ps2/os.hpp"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <mutex>
#include <cstring>
#include <set>
#include <sstream>

namespace ps2::saveext {
namespace {

constexpr char kMagic[4] = {'R', 'S', 'X', '1'};
constexpr std::uint16_t kFormat = 1;

std::uint32_t crc32(const std::uint8_t *p, std::size_t n, std::uint32_t crc = 0) {
    static const auto table = [] {
        std::vector<std::uint32_t> t(256);
        for (std::uint32_t i = 0; i < 256; ++i) {
            std::uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = c & 1 ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            t[i] = c;
        }
        return t;
    }();
    crc = ~crc;
    for (std::size_t i = 0; i < n; ++i) crc = table[(crc ^ p[i]) & 0xFF] ^ (crc >> 8);
    return ~crc;
}

void put16(std::vector<std::uint8_t> &out, std::uint16_t v) { out.insert(out.end(), {std::uint8_t(v), std::uint8_t(v >> 8)}); }
void put32(std::vector<std::uint8_t> &out, std::uint32_t v) {
    out.insert(out.end(), {std::uint8_t(v), std::uint8_t(v >> 8), std::uint8_t(v >> 16), std::uint8_t(v >> 24)});
}
void pad(std::vector<std::uint8_t> &out) { out.resize((out.size() + 3) & ~std::size_t(3), 0); }
void put_string(std::vector<std::uint8_t> &out, const std::string &s) {
    put16(out, static_cast<std::uint16_t>(s.size()));
    out.insert(out.end(), s.begin(), s.end());
    pad(out);
}
void put_chunks(std::vector<std::uint8_t> &out, const std::vector<Chunk> &chunks) {
    for (const Chunk &c : chunks) {
        char tag[4] = {' ', ' ', ' ', ' '};
        std::memcpy(tag, c.tag.data(), std::min<std::size_t>(4, c.tag.size()));
        out.insert(out.end(), tag, tag + 4);
        put16(out, c.version);
        put16(out, 0);
        put32(out, static_cast<std::uint32_t>(c.payload.size()));
        out.insert(out.end(), c.payload.begin(), c.payload.end());
        pad(out);
    }
}

// Reads from a byte range; any read past its end makes it bad, and every read after that gives zeros.
struct Reader {
    const std::uint8_t *p;
    std::size_t n, at = 0;
    bool bad = false;
    bool has(std::size_t k) {
        if (!bad && k <= n - at) return true;
        bad = true;
        return false;
    }
    std::uint16_t u16() {
        if (!has(2)) return 0;
        const std::uint16_t v = std::uint16_t(p[at] | p[at + 1] << 8);
        at += 2;
        return v;
    }
    std::uint32_t u32() {
        if (!has(4)) return 0;
        const std::uint32_t v = p[at] | p[at + 1] << 8 | p[at + 2] << 16 | std::uint32_t(p[at + 3]) << 24;
        at += 4;
        return v;
    }
    // never past the end: the padding of the last item may be missing, and what is left is counted from `at`
    void align() { at = std::min(n, (at + 3) & ~std::size_t(3)); }
    std::string string() {
        const std::size_t len = u16();
        if (!has(len)) return {};
        std::string s(reinterpret_cast<const char *>(p + at), len);
        at += len;
        align();
        return s;
    }
    bool chunks(std::vector<Chunk> &out, std::size_t count = SIZE_MAX) {
        while (!bad && (count == SIZE_MAX ? at < n : out.size() < count)) {
            if (!has(12)) break;
            Chunk c;
            c.tag.assign(reinterpret_cast<const char *>(p + at), 4);
            at += 4;
            c.version = u16();
            u16();
            const std::size_t len = u32();
            if (!has(len)) break;
            c.payload.assign(p + at, p + at + len);
            at += len;
            align();
            out.push_back(std::move(c));
        }
        return !bad && at == n;
    }
};

struct Record {
    std::string entity;
    Row row;  // w[0]: the id when it was saved
};

Chunk players_chunk(const std::vector<Record> &records) {
    Chunk c{"PLYR", 1, {}};
    put32(c.payload, static_cast<std::uint32_t>(records.size()));
    for (const Record &r : records) {
        put_string(c.payload, r.entity);
        for (std::uint32_t w : r.row.w) put32(c.payload, w);
    }
    return c;
}

// The records of a block's PLYR v1 sub-chunks; the sub-chunks it does not know go to `kept`.
bool players(const std::vector<Chunk> &subs, std::vector<Record> &records, std::vector<Chunk> &kept) {
    for (const Chunk &s : subs) {
        if (s.tag != "PLYR" || s.version != 1) {
            kept.push_back(s);
            continue;
        }
        Reader r{s.payload.data(), s.payload.size()};
        const std::uint32_t n = r.u32();
        for (std::uint32_t i = 0; i < n && !r.bad; ++i) {
            Record rec;
            rec.entity = r.string();
            for (std::uint32_t &w : rec.row.w) w = r.u32();
            if (!r.bad) records.push_back(std::move(rec));
        }
        if (r.bad) return false;
    }
    return true;
}

// VALS v1, a sub-chunk of a mod's block: u32 count, then a key and a value each. false: damaged.
Chunk values_chunk(const Values &values) {
    Chunk c{"VALS", 1, {}};
    put32(c.payload, static_cast<std::uint32_t>(values.size()));
    for (const auto &[key, value] : values) {
        put_string(c.payload, key);
        put_string(c.payload, value);
    }
    return c;
}
bool is_values(const Chunk &c) { return c.tag == "VALS" && c.version == 1; }
bool read_values(const Chunk &c, Values &values) {
    Reader r{c.payload.data(), c.payload.size()};
    const std::uint32_t n = r.u32();
    Values got;
    for (std::uint32_t i = 0; i < n && !r.bad; ++i) {
        const std::string key = r.string(), value = r.string();
        if (!r.bad) got[key] = value;
    }
    if (!r.bad) values.insert(got.begin(), got.end());
    return !r.bad;
}

struct Game {
    std::uint32_t count = 0, crc = 0;
    std::vector<Record> records;
    std::vector<Chunk> kept;
};
bool read_game(const Chunk &c, Game &g) {
    Reader r{c.payload.data(), c.payload.size()};
    g.count = r.u32();
    g.crc = r.u32();
    std::vector<Chunk> subs;
    Reader rest{c.payload.data() + r.at, r.bad ? 0 : c.payload.size() - r.at};
    return !r.bad && rest.chunks(subs) && players(subs, g.records, g.kept);
}

struct Mod {
    std::string mod, version;
    std::vector<Record> records;
    std::vector<Chunk> kept;
};
bool read_mod(const Chunk &c, Mod &m) {
    Reader r{c.payload.data(), c.payload.size()};
    m.mod = r.string();
    m.version = r.string();
    std::vector<Chunk> subs;
    Reader rest{c.payload.data() + r.at, r.bad ? 0 : c.payload.size() - r.at};
    return !r.bad && rest.chunks(subs) && players(subs, m.records, m.kept);
}

bool is(const Chunk &c, const char *tag) { return c.tag == tag && c.version == 1; }

}

bool parse(const std::vector<std::uint8_t> &file, std::vector<Chunk> &out, std::string &why) {
    out.clear();
    Reader h{file.data(), file.size()};
    if (file.size() < 12 || std::memcmp(file.data(), kMagic, 4) != 0) {
        why = "not a save extension file";
        return false;
    }
    h.at = 4;
    const std::uint16_t format = h.u16(), count = h.u16();
    const std::uint32_t crc = h.u32();
    if (format != kFormat) {
        why = "format version " + std::to_string(format) + ", this engine knows " + std::to_string(kFormat);
        return false;
    }
    if (crc32(file.data() + 12, file.size() - 12) != crc) {
        why = "the CRC does not match (a damaged file)";
        return false;
    }
    Reader body{file.data() + 12, file.size() - 12};
    if (!body.chunks(out, count) || out.size() != count) {
        why = "its chunks do not fit the file";
        out.clear();
        return false;
    }
    return true;
}

std::vector<std::uint8_t> serialize(const std::vector<Chunk> &chunks) {
    std::vector<std::uint8_t> body;
    put_chunks(body, chunks);
    std::vector<std::uint8_t> out(kMagic, kMagic + 4);
    put16(out, kFormat);
    put16(out, static_cast<std::uint16_t>(chunks.size()));
    put32(out, crc32(body.data(), body.size()));
    out.insert(out.end(), body.begin(), body.end());
    return out;
}

Keys parse_keys(const std::string &text, std::string &warnings) {
    Keys keys;
    std::istringstream lines(text);
    std::string line;
    int number = 0;
    while (std::getline(lines, line)) {
        ++number;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        std::istringstream words(line);
        std::string kind, a, b;
        words >> kind;
        if (kind.empty()) continue;
        if (kind == "mod" && (words >> a)) {
            words >> b;
            keys.version[a] = b;
            continue;
        }
        std::string entity;
        if (kind == "value" && (words >> a) && std::getline(words >> std::ws, entity) && !entity.empty()) {
            keys.values[a].push_back(entity);
            continue;
        }
        if (kind == "player" && (words >> a >> b) && std::getline(words >> std::ws, entity) && !entity.empty() &&
            a.find_first_not_of("0123456789") == std::string::npos && a.size() < 10) {
            const std::uint32_t id = static_cast<std::uint32_t>(std::stoul(a));
            if (keys.owner.emplace(id, std::make_pair(b, entity)).second) continue;
            warnings += "line " + std::to_string(number) + ": player " + a + " is named twice; the first is kept\n";
            continue;
        }
        warnings += "line " + std::to_string(number) + " is not understood: " + line + "\n";
    }
    return keys;
}

std::uint32_t rows_crc(const Row *rows, std::size_t n) {
    std::vector<std::uint8_t> bytes;
    bytes.reserve(n * 28);
    for (std::size_t i = 0; i < n; ++i)
        for (std::uint32_t w : rows[i].w) put32(bytes, w);
    return crc32(bytes.data(), bytes.size());
}

std::vector<Chunk> build(const std::vector<Row> &table, std::uint32_t saved_count, const Keys &keys, const std::vector<Chunk> &previous,
                         bool carry, const Values &values) {
    Game game;
    game.count = saved_count;
    game.crc = rows_crc(table.data(), std::min<std::size_t>({table.size(), saved_count, kSaved}));
    std::map<std::string, Mod> mods;
    for (const Row &r : table) {
        const std::uint32_t id = r.w[0];
        const auto owner = keys.owner.find(id);
        if (owner == keys.owner.end()) {
            game.records.push_back({(id < kModIds ? "game:" : "id:") + std::to_string(id), r});
            continue;
        }
        Mod &m = mods[owner->second.first];
        m.mod = owner->second.first;
        const auto v = keys.version.find(m.mod);
        m.version = v == keys.version.end() ? "" : v->second;
        m.records.push_back({owner->second.second, r});
    }
    for (const auto &[name, unused] : keys.values) {  // a mod with values has a block, players or not
        Mod &m = mods[name];
        m.mod = name;
        const auto v = keys.version.find(name);
        m.version = v == keys.version.end() ? "" : v->second;
    }
    std::vector<Chunk> carried, unknown;
    for (const Chunk &c : previous) {
        Game g;
        Mod m;
        if (is(c, "GAME") && read_game(c, g)) {
            game.kept = g.kept;
        } else if (is(c, "MOD ") && read_mod(c, m)) {
            if (mods.count(m.mod)) mods[m.mod].kept = m.kept;
            else if (carry && !keys.version.count(m.mod)) carried.push_back(c);
        } else if (!is(c, "GAME") && !is(c, "MOD ")) {
            unknown.push_back(c);
        }
    }
    const Values before = carry ? saved_values(previous, keys) : Values{};
    for (const auto &[name, wanted] : keys.values) {
        Values mine;
        for (const std::string &key : wanted) {
            if (const auto now = values.find(key); now != values.end()) mine[key] = now->second;
            else if (const auto old = before.find(key); old != before.end()) mine[key] = old->second;
        }
        std::vector<Chunk> &kept = mods[name].kept;
        std::erase_if(kept, is_values);
        if (!mine.empty()) kept.push_back(values_chunk(mine));
    }
    std::vector<Chunk> out;
    Chunk g{"GAME", 1, {}};
    put32(g.payload, game.count);
    put32(g.payload, game.crc);
    std::vector<Chunk> subs{players_chunk(game.records)};
    subs.insert(subs.end(), game.kept.begin(), game.kept.end());
    put_chunks(g.payload, subs);
    out.push_back(std::move(g));
    for (const auto &[name, m] : mods) {
        Chunk c{"MOD ", 1, {}};
        put_string(c.payload, m.mod);
        put_string(c.payload, m.version);
        std::vector<Chunk> s{players_chunk(m.records)};
        s.insert(s.end(), m.kept.begin(), m.kept.end());
        put_chunks(c.payload, s);
        out.push_back(std::move(c));
    }
    out.insert(out.end(), carried.begin(), carried.end());
    out.insert(out.end(), unknown.begin(), unknown.end());
    return out;
}

Values saved_values(const std::vector<Chunk> &chunks, const Keys &keys) {
    Values out;
    for (const Chunk &c : chunks) {
        Mod m;
        if (!is(c, "MOD ") || !read_mod(c, m)) continue;
        const auto wanted = keys.values.find(m.mod);
        if (wanted == keys.values.end()) continue;
        Values all;
        for (const Chunk &s : m.kept)
            if (is_values(s)) read_values(s, all);
        for (const std::string &key : wanted->second)
            if (const auto v = all.find(key); v != all.end()) out.insert(*v);
    }
    return out;
}

Paired rebuild(const std::vector<Chunk> &chunks, const Keys &keys, const Row *loaded, std::uint32_t loaded_count, const std::vector<Row> &built,
               std::vector<Row> &out, std::uint32_t *aside) {
    Game game;
    const Chunk *first = nullptr;
    for (const Chunk &c : chunks)
        if (is(c, "GAME")) {
            first = &c;
            break;
        }
    if (!first || !read_game(*first, game)) return Paired::no_file;
    const std::uint32_t n = std::min(loaded_count, kSaved);
    if (game.count != loaded_count || rows_crc(loaded, n) != game.crc) return Paired::other_save;

    std::map<std::pair<std::string, std::string>, std::uint32_t> id_of;  // {mod, entity} -> its id in this build
    for (const auto &[id, owner] : keys.owner) id_of.emplace(owner, id);
    std::map<std::uint32_t, Row> table;
    std::uint32_t apart = 0;
    auto place = [&](std::uint32_t id, Row row) {
        row.w[0] = id;
        table[id] = row;
    };
    for (const Record &r : game.records) {
        const bool own = r.entity.rfind("game:", 0) == 0, created = r.entity.rfind("id:", 0) == 0;
        const std::string digits = r.entity.substr(own ? 5 : 3);
        if ((!own && !created) || digits.empty() || digits.size() > 9 || digits.find_first_not_of("0123456789") != std::string::npos) {
            ++apart;
            continue;
        }
        const std::uint32_t id = static_cast<std::uint32_t>(std::stoul(digits));
        if (keys.owner.count(id)) ++apart;  // a mod's player has that id now
        else place(id, r.row);
    }
    for (const Chunk &c : chunks) {
        Mod m;
        if (!is(c, "MOD ") || !read_mod(c, m)) continue;
        for (const Record &r : m.records) {
            const auto id = id_of.find({m.mod, r.entity});
            if (id == id_of.end()) ++apart;
            else place(id->second, r.row);
        }
    }
    if (built.empty()) {
        for (std::uint32_t i = 0; i < n; ++i) table.emplace(loaded[i].w[0], loaded[i]);
    } else {
        for (const Row &r : built) table.emplace(r.w[0], r);
    }
    out.clear();
    for (const auto &[id, row] : table) {
        if (out.size() == kTable) break;
        out.push_back(row);
    }
    if (aside) *aside = apart;
    return Paired::yes;
}

std::string path_for(const std::string &card) {
    const std::string ext = ".ps2";
    if (card.size() > ext.size() && card.compare(card.size() - ext.size(), ext.size(), ext) == 0)
        return card.substr(0, card.size() - ext.size()) + ".restreet";
    return card + ".restreet";
}

std::string next_for(const std::string &extension) { return extension + ".next"; }

namespace {
std::mutex g_lock;
std::string g_card;
std::vector<Chunk> g_staged;
bool g_has_staged = false;
// The extension of the card file as it is on the disk, when its own write failed: it is tried again until it is written or a newer one is.
std::vector<std::uint8_t> g_unwritten;
std::string g_unwritten_path;
// The hooks' memory: the chunks of the last load or save (unknown chunks and mods that are off live on in them), and whether
// this run's history is the file's (a paired load, or a file this run wrote), which lets the blocks of mods that are off stay.
std::vector<Chunk> g_previous;
bool g_ours = false;
bool g_known = false;  // g_previous was taken from a load, or from the file (a run that began from a quick save never loads)

// The extension a crash copy of the card gets, ready to be written: the last one the game staged (still that one after the card file was
// written) or loaded. A crash handler takes no lock and builds nothing: it takes the whole buffer out of here. Whoever takes a
// buffer out owns it, so none is freed while another thread reads it.
std::atomic<const std::vector<std::uint8_t> *> g_for_crash{nullptr};
void keep_for_crash(const std::vector<Chunk> *chunks) {
    delete g_for_crash.exchange(chunks ? new std::vector<std::uint8_t>(serialize(*chunks)) : nullptr);
}

bool read_bytes(const std::string &path, std::vector<std::uint8_t> &out) {
    std::ifstream in(os::path(path), std::ios::binary);
    if (!in) return false;
    out.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
    return true;
}

// The extension file's bytes: the one still to be written, if there is one (g_lock is held).
bool newest(const std::string &path, std::vector<std::uint8_t> &out) {
    if (g_unwritten.empty() || g_unwritten_path != path) return read_bytes(path, out);
    out = g_unwritten;
    return true;
}

bool write_out() {
    std::string why;
    static bool complained = false;
    if (!os::replace_file(g_unwritten_path, g_unwritten.data(), g_unwritten.size(), &why)) {
        if (!complained) std::fprintf(stderr, "[save-ext] cannot write %s (%s); it is tried again\n", g_unwritten_path.c_str(), why.c_str());
        complained = true;
        return false;
    }
    if (complained) std::fprintf(stderr, "[save-ext] %s is written now\n", g_unwritten_path.c_str());
    complained = false;
    g_unwritten.clear();
    g_ours = true;
    std::error_code ignored;
    std::filesystem::remove(os::path(next_for(g_unwritten_path)), ignored);  // it is in its place now
    return true;
}
}

void card_will_be_written(const std::string &card) {
    std::lock_guard<std::mutex> hold(g_lock);
    if (!g_has_staged) return;
    const std::vector<std::uint8_t> bytes = serialize(g_staged);
    os::replace_file(next_for(path_for(card)), bytes.data(), bytes.size());  // failed: card_written() says so when it fails too
}

bool load_next(std::vector<Chunk> &out) {
    out.clear();
    std::vector<std::uint8_t> file;
    std::string why;
    std::lock_guard<std::mutex> hold(g_lock);
    return !g_card.empty() && read_bytes(next_for(path_for(g_card)), file) && parse(file, out, why);
}

void use_next(const std::vector<Chunk> &chunks) {
    std::lock_guard<std::mutex> hold(g_lock);
    g_unwritten = serialize(chunks);
    g_unwritten_path = path_for(g_card);
    std::fprintf(stderr, "[save-ext] an earlier run ended before %s was written; what it left in %s belongs to this save and is used\n",
                 g_unwritten_path.c_str(), next_for(g_unwritten_path).c_str());
    write_out();
}

void use_card(const std::string &card) {
    std::lock_guard<std::mutex> hold(g_lock);
    g_card = card;
}

void stage(std::vector<Chunk> chunks) {
    std::lock_guard<std::mutex> hold(g_lock);
    keep_for_crash(&chunks);
    g_staged = std::move(chunks);
    g_has_staged = true;
}

bool load(std::vector<Chunk> &out) {
    out.clear();
    std::string path;
    std::vector<std::uint8_t> file;
    {
        std::lock_guard<std::mutex> hold(g_lock);
        if (g_card.empty()) return false;
        path = path_for(g_card);
        if (!newest(path, file)) return false;
    }
    std::string why;
    if (parse(file, out, why)) return true;
    static bool said = false;
    if (!said) {
        said = true;
        char when[32];
        const std::time_t t = std::time(nullptr);
        std::strftime(when, sizeof when, "%Y%m%dT%H%M%SZ", std::gmtime(&t));
        const std::string aside = path + ".bad-" + when;
        const bool kept = os::replace_file(aside, file.data(), file.size());
        std::fprintf(stderr, "[save-ext] %s is not used: %s%s\n", path.c_str(), why.c_str(), kept ? ("; kept as " + aside).c_str() : "");
    }
    return false;
}

void card_written(const std::string &card) {
    std::lock_guard<std::mutex> hold(g_lock);
    if (!g_has_staged) return;
    g_unwritten = serialize(g_staged);
    g_unwritten_path = path_for(card);
    g_has_staged = false;
    write_out();
}

bool retry(bool now) {
    std::lock_guard<std::mutex> hold(g_lock);
    static int calls = 0;
    if (g_unwritten.empty() || (!now && ++calls % 300)) return false;
    return write_out();
}

bool image(const std::string &card, bool card_changed, std::vector<std::uint8_t> &out) {
    std::lock_guard<std::mutex> hold(g_lock);
    if (card_changed && g_has_staged) {
        out = serialize(g_staged);
        return true;
    }
    return newest(path_for(card), out);
}

bool write_after_crash(const std::string &path) {
    const std::vector<std::uint8_t> *bytes = g_for_crash.exchange(nullptr);  // not freed: the heap may be damaged
    return bytes && os::replace_file(path, bytes->data(), bytes->size());
}

void reset_run() {
    std::lock_guard<std::mutex> hold(g_lock);
    keep_for_crash(nullptr);
    g_staged.clear();
    g_has_staged = false;
    g_unwritten.clear();
    g_previous.clear();
    g_ours = false;
    g_known = false;
}

const Keys &keys() {
    static const Keys k = [] {
        const std::string path = os::env("PS2_SAVE_KEYS");
        std::vector<std::uint8_t> text;
        if (path.empty() || !read_bytes(path, text)) return Keys{};
        std::string warnings;
        Keys parsed = parse_keys(std::string(text.begin(), text.end()), warnings);
        if (!warnings.empty()) std::fprintf(stderr, "[save-ext] %s:\n%s", path.c_str(), warnings.c_str());
        return parsed;
    }();
    return k;
}

}

extern "C" void ps2_saveext_players_saved(const std::uint32_t *rows, std::uint32_t n, std::uint32_t count) {
    using namespace ps2::saveext;
    std::vector<Row> table(std::min(n, kTable));
    for (std::size_t i = 0; i < table.size(); ++i) std::copy(rows + 7 * i, rows + 7 * i + 7, table[i].w);
    std::vector<Chunk> previous;
    bool carry, known;
    {
        std::lock_guard<std::mutex> hold(g_lock);
        previous = g_previous;
        carry = g_ours;
        known = g_known;
    }
    if (!known) {  // before the load (boot), or a run that began from a quick save: the file goes on as it is
        carry = load(previous);
        std::lock_guard<std::mutex> hold(g_lock);
        g_known = true;
        g_ours = carry;
    }
    Values values;
    for (const auto &[mod, wanted] : keys().values)
        for (const std::string &key : wanted)
            if (std::string value; ps2::menu::get_value(key, value)) values[key] = value;
    std::vector<Chunk> chunks = build(table, count, keys(), previous, carry, values);
    {
        std::lock_guard<std::mutex> hold(g_lock);
        g_previous = chunks;
    }
    stage(std::move(chunks));
}

extern "C" std::uint32_t ps2_saveext_players_loaded(const std::uint32_t *loaded, std::uint32_t count, const std::uint32_t *built, std::uint32_t built_n,
                                                    std::uint32_t *out, std::uint32_t *aside) {
    using namespace ps2::saveext;
    std::vector<Chunk> chunks;
    load(chunks);
    std::vector<Row> rows(std::min(count, kSaved)), base(std::min(built_n, kTable)), result;
    for (std::size_t i = 0; i < rows.size(); ++i) std::copy(loaded + 7 * i, loaded + 7 * i + 7, rows[i].w);
    for (std::size_t i = 0; i < base.size(); ++i) std::copy(built + 7 * i, built + 7 * i + 7, base[i].w);
    std::uint32_t apart = 0;
    Paired paired = rebuild(chunks, keys(), rows.data(), count, base, result, &apart);
    if (paired != Paired::yes) {  // a run that was killed after it wrote the card and before its extension left that one beside it
        std::vector<Chunk> next;
        if (load_next(next) && rebuild(next, keys(), rows.data(), count, base, result, &apart) == Paired::yes) {
            chunks = std::move(next);
            use_next(chunks);
            paired = Paired::yes;
        }
    }
    {
        std::lock_guard<std::mutex> hold(g_lock);
        g_previous = chunks;
        g_ours = paired == Paired::yes;
        g_known = true;
        keep_for_crash(paired == Paired::yes ? &chunks : nullptr);
        g_staged.clear();  // the boot serializations staged the table as built: never write that over this save's extension
        g_has_staged = false;
    }
    if (aside) *aside = apart;
    // the menus' values are those of this save: one it does not have starts again as the mod says
    const Values values = paired == Paired::yes ? saved_values(chunks, keys()) : Values{};
    for (const auto &[mod, wanted] : keys().values)
        for (const std::string &key : wanted) {
            const auto v = values.find(key);
            if (v == values.end()) ps2::menu::erase_value(key);
            else if (const std::string why = ps2::menu::set_value(key, v->second); !why.empty())
                std::fprintf(stderr, "[save-ext] %s: %s\n", key.c_str(), why.c_str());
        }
    if (paired != Paired::yes) {
        if (paired == Paired::other_save) std::fprintf(stderr, "[save-ext] the extension beside the card belongs to another save; it is not used\n");
        return 0;
    }
    for (std::size_t i = 0; i < result.size(); ++i) std::copy(result[i].w, result[i].w + 7, out + 7 * i);
    return static_cast<std::uint32_t>(result.size());
}
