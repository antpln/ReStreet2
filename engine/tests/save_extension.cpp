// No game data: the save extension's format and its player rules (runtime/src/save_extension.cpp). The sample file is the one the
// Python reader writes (tests/data/save-extension-sample.json), so both read and write the same bytes.
// Build: ninja ps2saveexttest, run build/.../ps2saveexttest [tests/data/save-extension-sample.json] (prints "save extension: 0 failed").
#include "ps2/save_extension.hpp"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <random>
#include <string>
#include <vector>

namespace {
using namespace ps2::saveext;
int failed = 0, checks = 0;
void check(bool ok, const std::string &message) {
    ++checks;
    if (!ok) {
        ++failed;
        std::fprintf(stderr, "FAIL: %s\n", message.c_str());
    }
}

Row row(std::uint32_t id, std::uint32_t stat) { return Row{{id, 1, stat, stat, stat, stat, stat}}; }
bool same(const Row &a, const Row &b) {
    for (int k = 0; k < 7; ++k)
        if (a.w[k] != b.w[k]) return false;
    return true;
}
const Row *find(const std::vector<Row> &rows, std::uint32_t id) {
    for (const Row &r : rows)
        if (r.w[0] == id) return &r;
    return nullptr;
}
Keys keys(const std::string &text) {
    std::string warnings;
    return parse_keys(text, warnings);
}

void sample(const char *path) {
    std::ifstream in(path);
    const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    const std::size_t at = text.find("\"hex\": \"");
    check(at != std::string::npos, std::string("the sample is in ") + path);
    if (at == std::string::npos) return;
    std::vector<std::uint8_t> file;
    for (std::size_t i = at + 8; i + 1 < text.size() && text[i] != '"'; i += 2) file.push_back(static_cast<std::uint8_t>(std::stoul(text.substr(i, 2), nullptr, 16)));
    std::vector<Chunk> chunks;
    std::string why;
    check(parse(file, chunks, why), "the sample parses: " + why);
    check(chunks.size() == 3 && chunks[0].tag == "GAME" && chunks[1].tag == "MOD " && chunks[2].tag == "XTRA" && chunks[2].version == 3, "the sample's chunks");
    check(serialize(chunks) == file, "the sample written again is the same bytes");
    std::vector<std::uint8_t> bad = file;
    bad.back() ^= 1;
    check(!parse(bad, chunks, why) && why.find("CRC") != std::string::npos, "a damaged file is refused: " + why);
}

// Files cut at every byte and with every kind of flipped bit are refused; blocks that end without their padding (another writer's), whose
// checksum is right, are read to their end and no further.
void damaged_files() {
    const Keys k = keys("mod pack.a 1.0\nplayer 616 pack.a player:ADA\n");
    std::vector<Chunk> chunks = build({row(1, 10), row(616, 90)}, 2, k, {}, true), got;
    chunks.push_back(Chunk{"XTRA", 3, {1, 2, 3}});
    const std::vector<std::uint8_t> file = serialize(chunks);
    std::string why;
    check(parse(file, got, why) && got == chunks, "damage: the whole file parses: " + why);
    for (std::size_t n = 0; n < file.size(); ++n) {
        const std::vector<std::uint8_t> cut(file.begin(), file.begin() + static_cast<std::ptrdiff_t>(n));
        why.clear();
        check(!parse(cut, got, why) && !why.empty() && got.empty(), "damage: cut after " + std::to_string(n) + " bytes: refused");
    }
    for (std::size_t bit = 0; bit < file.size() * 8; ++bit) {
        std::vector<std::uint8_t> flipped = file;
        flipped[bit / 8] ^= static_cast<std::uint8_t>(1u << bit % 8);
        why.clear();
        check(!parse(flipped, got, why) && !why.empty(), "damage: bit " + std::to_string(bit) + " flipped: refused");
    }
    // the same inside a file whose checksum is right: every block cut and flipped, then paired
    std::mt19937 random(20261223u);
    const Row loaded[] = {row(1, 10), row(616, 90)};
    std::vector<Row> out;
    for (std::size_t c = 0; c < chunks.size(); ++c)
        for (std::size_t n = 0; n <= chunks[c].payload.size(); ++n) {
            std::vector<Chunk> odd = chunks;
            odd[c].payload.resize(n);
            odd[c].payload.shrink_to_fit();
            rebuild(odd, k, loaded, 2, {}, out);
            build({row(1, 10)}, 1, k, odd, true);
            check(parse(serialize(odd), got, why) && got == odd, "damage: a short block is kept as it is");
            odd = chunks;
            odd[c].payload[random() % odd[c].payload.size()] ^= static_cast<std::uint8_t>(1u << random() % 8);
            rebuild(odd, k, loaded, 2, {}, out);
            check(out.size() <= kTable, "damage: never more than the table");
        }
    // "a" and "b" without the padding after the second: 7 bytes, where the next item would begin at 8
    std::vector<Chunk> unpadded = {chunks[0], Chunk{"MOD ", 1, {1, 0, 'a', 0, 1, 0, 'b'}}};
    unpadded[1].payload.shrink_to_fit();
    check(rebuild(unpadded, k, loaded, 2, {}, out) == Paired::yes, "damage: a block without its last padding");
}

void crc() {
    const Row r{{1, 2, 3, 4, 5, 6, 7}};
    check(rows_crc(&r, 1) == 0xE07D0198u, "rows_crc is zlib's CRC-32 of the record's 7 little-endian words");
}

void keys_win_inside_the_save() {
    // id 620 was old's player X with raised stats; old was removed and new took 620 for its player Y
    const Keys before = keys("mod old 1.0\nplayer 620 old player:X\n");
    const std::vector<Row> table{row(1, 10), row(620, 99)};
    const std::vector<Chunk> saved = build(table, 2, before, {}, true);
    const Keys now = keys("mod new 2.0\nplayer 620 new player:Y\n");
    std::vector<Row> out;
    std::uint32_t aside = 0;
    const Paired p = rebuild(saved, now, table.data(), 2, {row(1, 10), row(620, 50)}, out, &aside);
    check(p == Paired::yes, "the extension of that save pairs");
    check(find(out, 620) && find(out, 620)->w[2] == 50, "new's player Y starts at its base stats, not X's");
    check(aside == 1, "X's record stays aside");
}

void mod_off_then_on() {
    const Keys on = keys("mod pack.a 1.0\nplayer 616 pack.a player:ADA\n");
    const Keys off = keys("");
    const std::vector<Chunk> first = build({row(1, 10), row(616, 90)}, 2, on, {}, true);
    std::vector<Chunk> second = build({row(1, 11)}, 1, off, first, true);
    bool kept = false;
    for (const Chunk &c : second) kept = kept || c.tag == "MOD ";
    check(kept, "a mod that is off keeps its block");
    std::vector<Row> out;
    const Row loaded[] = {row(1, 11)};
    check(rebuild(second, on, loaded, 1, {row(1, 10), row(616, 70)}, out) == Paired::yes, "pairs after the mod is back");
    check(find(out, 616) && find(out, 616)->w[2] == 90, "the mod's player has its raised stats back");
    check(find(out, 1) && find(out, 1)->w[2] == 11, "the game's player has the save's stats");
    second = build({row(1, 11)}, 1, off, first, false);
    kept = false;
    for (const Chunk &c : second) kept = kept || c.tag == "MOD ";
    check(!kept, "without carry (a new save history) the block of a mod that is off goes");
}

// Values of a mod's menus: they go with the save, survive an update and being off, and are refused with a damaged block.
void menu_values() {
    const Keys on = keys("mod club 1.0\nmod cup 1\nvalue club club:wins\nvalue club club:the name\n");
    const std::vector<Row> table{row(1, 10)};
    const std::vector<Chunk> first = build(table, 1, on, {}, true, {{"club:wins", "3"}, {"club:the name", "Zo\xc3\xab = 1"}, {"cup:x", "9"}});
    check(saved_values(first, on) == Values{{"club:wins", "3"}, {"club:the name", "Zo\xc3\xab = 1"}}, "values: only the declared ones are saved, whole");
    std::vector<Chunk> read;
    std::string why;
    check(parse(serialize(first), read, why) && saved_values(read, on) == saved_values(first, on), "values: read back from the file");
    std::vector<Row> out;
    check(rebuild(first, on, table.data(), 1, {}, out) == Paired::yes, "values: the save still pairs");

    const Keys off = keys("mod cup 1\n"), update = keys("mod club 2.0\nvalue club club:wins\nvalue club club:new\n");
    const std::vector<Chunk> without = build(table, 1, off, first, true);
    check(saved_values(without, on) == saved_values(first, on), "values: kept while the mod is off");
    const std::vector<Chunk> later = build(table, 1, update, without, true, {{"club:new", "1"}});
    check(saved_values(later, on) == Values{{"club:wins", "3"}} && saved_values(later, update) == Values{{"club:new", "1"}, {"club:wins", "3"}},
          "values: an update keeps what it still has, unset ones included");
    check(saved_values(build(table, 1, on, first, false), on).empty(), "values: a new save history starts without them");

    // cut inside the block at every length: nothing read past the end, and never half of the values
    for (std::size_t c = 0; c < first.size(); ++c)
        for (std::size_t n = 0; first[c].tag == "MOD " && n < first[c].payload.size(); ++n) {
            std::vector<Chunk> cut = first;
            cut[c].payload.resize(n);
            const Values v = saved_values(cut, on);
            check(v.empty() || v == saved_values(first, on), "values: a cut block gives all or nothing");
        }
}

// An update of a mod adds a player (a new id) and drops one: the others keep their records, the new one starts as built, and the
// dropped one leaves the mod's block at the next save.
void mod_update_adds_players() {
    const Keys v1 = keys("mod pack.a 1.0\nplayer 616 pack.a player:ADA\nplayer 617 pack.a player:BOB\n");
    const Keys v2 = keys("mod pack.a 2.0\nplayer 616 pack.a player:ADA\nplayer 633 pack.a player:NEW\n");
    const std::vector<Row> saved{row(1, 10), row(616, 95), row(617, 80)};
    const std::vector<Chunk> file = build(saved, 3, v1, {}, true);
    std::vector<Row> out;
    check(rebuild(file, v2, saved.data(), 3, {row(1, 10), row(616, 60), row(633, 70)}, out) == Paired::yes, "update: pairs");
    check(out.size() == 3 && find(out, 616) && find(out, 616)->w[2] == 95, "update: ADA keeps her stats");
    check(find(out, 633) && find(out, 633)->w[2] == 70, "update: the new player starts as built");
    check(!find(out, 617), "update: the dropped player is not in the table");
    const std::vector<Chunk> next = build(out, 3, v2, file, true);
    std::vector<Row> again;
    check(rebuild(next, v2, out.data(), 3, {row(1, 10), row(616, 60), row(633, 70)}, again) == Paired::yes && again.size() == 3,
          "update: the next save holds the mod's players of the new version");
}

void created_player_deleted() {
    const std::vector<Chunk> first = build({row(1, 10), row(700, 60)}, 2, keys(""), {}, true);
    const std::vector<Chunk> second = build({row(1, 10)}, 1, keys(""), first, true);
    std::vector<Row> out;
    const Row loaded[] = {row(1, 10)};
    rebuild(second, keys(""), loaded, 1, {row(1, 10)}, out);
    check(!find(out, 700), "a created player deleted in the game does not come back");
}

void unknown_chunks_kept() {
    std::vector<Chunk> previous = build({row(1, 10)}, 1, keys(""), {}, true);
    previous.push_back(Chunk{"XTRA", 3, {1, 2, 3}});
    const std::vector<Chunk> next = build({row(1, 12)}, 1, keys(""), previous, false);
    check(next.back() == previous.back(), "an unknown chunk is written back as it was");
}

void pairing() {
    const std::vector<Chunk> saved = build({row(1, 10), row(2, 20)}, 2, keys(""), {}, true);
    std::vector<Row> out{row(9, 9)};
    const Row other[] = {row(1, 10), row(2, 21)};
    check(rebuild(saved, keys(""), other, 2, {row(1, 1), row(2, 2)}, out) == Paired::other_save, "other records: another save");
    check(rebuild(saved, keys(""), other, 3, {row(1, 1), row(2, 2)}, out) == Paired::other_save, "another count: another save");
    check(out.size() == 1 && out[0].w[0] == 9, "out is left as it was");
    check(rebuild({}, keys(""), other, 2, {}, out) == Paired::no_file, "no chunks: no file");
}

void quick_save_start() {
    const Keys k = keys("mod pack.a 1.0\nplayer 616 pack.a player:ADA\nplayer 617 pack.a player:BOB\n");
    std::vector<Row> table{row(1, 10), row(617, 77)};
    const std::vector<Chunk> saved = build(table, 2, k, {}, true);
    std::vector<Row> out;
    check(rebuild(saved, k, table.data(), 2, {}, out) == Paired::yes, "pairs without a table as built");
    check(out.size() == 2 && find(out, 617) && find(out, 617)->w[2] == 77, "the saved records make the table");
}

void bad_key_lines() {
    std::string warnings;
    const Keys k = parse_keys("mod pack.a 1.0\nplayer x pack.a player:A\nplayer 616 pack.a player:B\nplayer 616 pack.a player:C\nnonsense\n", warnings);
    check(k.owner.size() == 1 && k.owner.at(616).second == "player:B", "bad and repeated lines are skipped");
    check(!warnings.empty(), "and said");
    check(k.version.at("pack.a") == "1.0", "the mod's version");
}

void at_most_the_table() {
    std::vector<Row> big;
    for (std::uint32_t i = 0; i < 800; ++i) big.push_back(row(i + 1, i));
    const std::vector<Chunk> saved = build(big, 800, keys(""), {}, true);
    std::vector<Row> out;
    check(rebuild(saved, keys(""), big.data(), 800, {}, out) == Paired::yes, "a big file pairs");
    check(out.size() == kTable && out.back().w[0] == kTable, "never more than the table holds, in id order");
}

// The functions game/hooks.inc calls: a save stages the table, the card write puts it beside the card, a load of that save gets
// every record back; a load of another save gets nothing.
void hooks() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string();
    use_card(card);
    std::vector<std::uint32_t> table;
    for (std::uint32_t id = 1; id <= 400; ++id)
        for (std::uint32_t k = 0; k < 7; ++k) table.push_back(k ? id + k : id);
    ps2_saveext_players_saved(table.data(), 400, 400);
    check(!fs::exists(path_for(card)), "hooks: nothing is written before the card");
    card_written(card);
    check(fs::exists(path_for(card)), "hooks: the card write wrote the extension");
    std::vector<std::uint32_t> out(kTable * 7);
    std::uint32_t aside = 9;
    check(ps2_saveext_players_loaded(table.data(), 400, table.data(), 400, out.data(), &aside) == 400 && aside == 0, "hooks: the 400 come back");
    check(out[399 * 7] == 400 && out[399 * 7 + 6] == 406, "hooks: with their stats");
    std::vector<std::uint32_t> other = table;
    other[3] = 0;
    check(ps2_saveext_players_loaded(other.data(), 400, table.data(), 400, out.data(), &aside) == 0, "hooks: another save gets nothing");
    use_card("");
    fs::remove_all(dir);
}

// A load clears what the boot serializations staged: a card write before the next save must not put the table as built at boot
// over the extension of the save just loaded.
void load_clears_the_boot_copy() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest-boot";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string();
    reset_run();
    use_card(card);
    const std::uint32_t saved[] = {1, 1, 9, 9, 9, 9, 9};
    ps2_saveext_players_saved(saved, 1, 1);
    card_written(card);  // the extension of the save on the card
    std::ifstream before_in(path_for(card), std::ios::binary);
    const std::vector<char> before((std::istreambuf_iterator<char>(before_in)), std::istreambuf_iterator<char>());
    reset_run();  // the next run: boots, stages the table as built, then loads the save
    const std::uint32_t boot[] = {1, 1, 5, 5, 5, 5, 5};
    ps2_saveext_players_saved(boot, 1, 1);
    std::vector<std::uint32_t> out(kTable * 7);
    check(ps2_saveext_players_loaded(saved, 1, boot, 1, out.data(), nullptr) == 1, "boot copy: the save pairs");
    card_written(card);  // a card write before any save
    std::ifstream after_in(path_for(card), std::ios::binary);
    const std::vector<char> after((std::istreambuf_iterator<char>(after_in)), std::istreambuf_iterator<char>());
    check(after == before, "boot copy: the extension of the loaded save is left as it is");
    use_card("");
    fs::remove_all(dir);
}

// An extension that cannot be written is kept, given to loads and quick saves in the meantime, and written when it can be.
void failed_write_is_tried_again() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest-retry";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string();
    reset_run();
    use_card(card);
    const std::vector<Chunk> old = {Chunk{"XTRA", 1, {1, 0, 0, 0}}}, saved = {Chunk{"XTRA", 1, {2, 0, 0, 0}}}, next = {Chunk{"XTRA", 1, {3, 0, 0, 0}}};
    stage(old);
    card_written(card);
    fs::create_directories(path_for(card) + ".tmp");  // nothing can be written
    stage(saved);
    card_written(card);
    std::vector<Chunk> got;
    check(load(got) && got == saved, "failed write: a load gets what belongs to the card");
    stage(next);  // the game saved again; the card file is not written yet
    std::vector<std::uint8_t> bytes;
    check(image(card, false, bytes) && bytes == serialize(saved), "failed write: a copy of the card as it is on the disk gets it too");
    check(image(card, true, bytes) && bytes == serialize(next), "failed write: a copy of a card that changed gets the staged one");
    check(!retry(true), "failed write: still not possible");
    fs::remove_all(path_for(card) + ".tmp");
    check(retry(true) && !retry(true), "failed write: written once");
    std::ifstream in(path_for(card), std::ios::binary);
    const std::vector<std::uint8_t> file((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    check(file == serialize(saved), "failed write: it is written when it can be, not the save the card does not have yet");
    card_written(card);
    check(load(got) && got == next, "failed write: the next card write goes on as usual");
    use_card("");
    reset_run();
    fs::remove_all(dir);
}

// The card and its extension are two files. A run killed after it wrote the first leaves the second waiting beside it, and the next run
// that loads that save uses it. One left by a run that was killed before it wrote the card belongs to no save there is, and is not used.
void killed_between_the_card_and_its_extension() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest-killed";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string(), file = path_for(card);
    const std::uint32_t before[] = {1, 1, 10, 10, 10, 10, 10}, after[] = {1, 1, 20, 20, 20, 20, 20}, boot[] = {1, 1, 5, 5, 5, 5, 5};
    std::vector<std::uint32_t> out(kTable * 7);
    reset_run();
    use_card(card);
    ps2_saveext_players_saved(before, 1, 1);
    card_will_be_written(card);
    check(fs::exists(next_for(file)) && !fs::exists(file), "killed: the extension waits while the card is written");
    card_written(card);
    check(!fs::exists(next_for(file)) && fs::exists(file), "killed: it is in its place after the card, nothing is left");
    ps2_saveext_players_saved(after, 1, 1);
    card_will_be_written(card);
    // killed here. The card write may have happened or not: the game loads one save or the other.
    reset_run();
    use_card(card);
    check(ps2_saveext_players_loaded(before, 1, boot, 1, out.data(), nullptr) == 1 && out[2] == 10, "killed before the card: the old save has its extension");
    check(fs::exists(next_for(file)), "killed before the card: the waiting one is not taken");
    reset_run();
    use_card(card);
    check(ps2_saveext_players_loaded(after, 1, boot, 1, out.data(), nullptr) == 1 && out[2] == 20, "killed after the card: the new save finds the waiting one");
    check(!fs::exists(next_for(file)), "killed after the card: it was put in its place");
    reset_run();
    use_card(card);
    check(ps2_saveext_players_loaded(after, 1, boot, 1, out.data(), nullptr) == 1, "killed after the card: the run after that loads it as usual");
    // the waiting one is damaged: as if there were none
    std::ofstream(next_for(file), std::ios::binary) << "RSX1 cut";
    check(ps2_saveext_players_loaded(before, 1, boot, 1, out.data(), nullptr) == 0, "killed: a damaged waiting one is not used");
    use_card("");
    reset_run();
    fs::remove_all(dir);
}

// A run that began from a quick save never loads the card; its first save still keeps the blocks of mods that are off.
void quick_save_run_keeps_mods_that_are_off() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest-quick";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string();
    std::vector<Chunk> file = build({row(1, 10), row(616, 90)}, 2, keys("mod pack.x 1.0\nplayer 616 pack.x player:X\n"), {}, true);
    const std::vector<std::uint8_t> bytes = serialize(file);
    std::ofstream(path_for(card), std::ios::binary).write(reinterpret_cast<const char *>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    reset_run();
    use_card(card);
    const std::uint32_t table[] = {1, 1, 11, 11, 11, 11, 11};  // pack.x is off in this run (keys() names no mod)
    ps2_saveext_players_saved(table, 1, 1);
    card_written(card);
    std::vector<Chunk> now;
    check(load(now), "quick save run: the extension is written");
    bool kept = false;
    for (const Chunk &c : now) kept = kept || c.tag == "MOD ";
    check(kept, "quick save run: the block of the mod that is off is kept");
    use_card("");
    fs::remove_all(dir);
}

// What a crash handler writes: the last staged extension, also once the card file has it, or the one that was loaded; never the copy
// the boot staged before a load.
void crash_copy() {
    namespace fs = std::filesystem;
    const fs::path dir = fs::temp_directory_path() / "ps2saveexttest-crash";
    fs::remove_all(dir);
    fs::create_directories(dir);
    const std::string card = (dir / "card.ps2").string(), copy = (dir / "card.crash.restreet").string();
    const auto bytes = [&] {
        std::ifstream in(copy, std::ios::binary);
        return std::vector<std::uint8_t>((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    };
    reset_run();
    use_card(card);
    check(!write_after_crash(copy) && !fs::exists(copy), "crash: nothing to write, no file");
    const std::uint32_t saved[] = {1, 1, 10, 10, 10, 10, 10}, boot[] = {1, 1, 5, 5, 5, 5, 5};
    ps2_saveext_players_saved(saved, 1, 1);
    std::vector<std::uint8_t> staged;
    check(image(card, true, staged) && write_after_crash(copy) && bytes() == staged, "crash: the staged extension is written");
    check(!write_after_crash(copy), "crash: once");
    ps2_saveext_players_saved(saved, 1, 1);
    card_written(card);
    check(write_after_crash(copy) && bytes() == staged, "crash: also after the card file was written");
    ps2_saveext_players_saved(boot, 1, 1);
    std::vector<std::uint32_t> out(7 * kTable);
    check(ps2_saveext_players_loaded(saved, 1, boot, 1, out.data(), nullptr) == 1, "crash: the save pairs");
    check(write_after_crash(copy) && bytes() == staged, "crash: after a load it is the loaded one, not the boot's");
    ps2_saveext_players_saved(boot, 1, 1);
    const std::uint32_t other[] = {1, 1, 7, 7, 7, 7, 7};
    check(ps2_saveext_players_loaded(other, 1, boot, 1, out.data(), nullptr) == 0 && !write_after_crash(copy), "crash: another save's is not written");
    use_card("");
    reset_run();
    fs::remove_all(dir);
}

}

int main(int argc, char **argv) {
    sample(argc > 1 ? argv[1] : "tests/data/save-extension-sample.json");
    crc();
    keys_win_inside_the_save();
    mod_off_then_on();
    menu_values();
    mod_update_adds_players();
    created_player_deleted();
    unknown_chunks_kept();
    pairing();
    quick_save_start();
    bad_key_lines();
    at_most_the_table();
    hooks();
    load_clears_the_boot_copy();
    quick_save_run_keeps_mods_that_are_off();
    failed_write_is_tried_again();
    crash_copy();
    damaged_files();
    killed_between_the_card_and_its_extension();
    std::printf("save extension: %d of %d checks passed, %d failed\n", checks - failed, checks, failed);
    return failed ? 1 : 0;
}
