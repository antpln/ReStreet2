// No game data: the save extension's format and its player rules (runtime/src/save_extension.cpp). The sample file is the one the
// Python reader writes (tests/data/save-extension-sample.json), so both read and write the same bytes.
// Build: ninja ps2saveexttest, run build/.../ps2saveexttest [tests/data/save-extension-sample.json] (prints "save extension: 0 failed").
#include "ps2/save_extension.hpp"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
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

}

int main(int argc, char **argv) {
    sample(argc > 1 ? argv[1] : "tests/data/save-extension-sample.json");
    crc();
    keys_win_inside_the_save();
    mod_off_then_on();
    created_player_deleted();
    unknown_chunks_kept();
    pairing();
    quick_save_start();
    bad_key_lines();
    at_most_the_table();
    hooks();
    std::printf("save extension: %d of %d checks passed, %d failed\n", checks - failed, checks, failed);
    return failed ? 1 : 0;
}
