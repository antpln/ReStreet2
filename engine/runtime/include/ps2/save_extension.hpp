#pragma once
// The save extension: "<card>.restreet" beside the memory card file, what the game's save has no room for (tools/save_extension.py
// is the reference reader and says the format). The game's save keeps 362 player stat records; with mods the table has more. The
// whole table goes into this file, one block for the game and one per mod, in the same flush as the card.
#include <cstdint>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace ps2::saveext {

struct Chunk {
    std::string tag;  // 4 characters
    std::uint16_t version = 1;
    std::vector<std::uint8_t> payload;
    bool operator==(const Chunk &) const = default;
};

struct Row { std::uint32_t w[7]; };  // a player stats record as the game keeps it: id, position, 5 stats

constexpr std::uint32_t kSaved = 362, kTable = 724;  // records in the game's save; records the table has room for
constexpr std::uint32_t kModIds = 616;               // the first id a mod's player can have (tools/mod_content.py)

// false (why says it) for a file that is not one, of another format version, or damaged
bool parse(const std::vector<std::uint8_t> &file, std::vector<Chunk> &out, std::string &why);
std::vector<std::uint8_t> serialize(const std::vector<Chunk> &chunks);

// Who owns each player id in this build (PS2_SAVE_KEYS, written by tools/restreet_play.py): "mod MOD VERSION" and
// "player ID MOD ENTITY" lines.
struct Keys {
    std::map<std::uint32_t, std::pair<std::string, std::string>> owner;  // id -> {mod, entity}
    std::map<std::string, std::string> version;                          // mod -> its version
    std::map<std::string, std::vector<std::string>> values;              // mod -> the values of its menus that are saved ("value MOD KEY")
};
using Values = std::map<std::string, std::string>;  // key -> value, as the menus keep them (menu_link.hpp)
Keys parse_keys(const std::string &text, std::string &warnings);

std::uint32_t rows_crc(const Row *rows, std::size_t n);

// The chunks for a table the game just saved (saved_count: its count). Unknown chunks of `previous` are kept; with `carry`, so are
// the blocks of mods that are not in this build (turned off), whose players come back when the mod does.
std::vector<Chunk> build(const std::vector<Row> &table, std::uint32_t saved_count, const Keys &keys, const std::vector<Chunk> &previous,
                         bool carry, const Values &values = {});
// The saved values of the mods in this build. build() keeps the ones it was not given from `previous`, with `carry`.
Values saved_values(const std::vector<Chunk> &chunks, const Keys &keys);

enum class Paired { no_file, other_save, yes };
// The table after the game loaded its save (`loaded`: the records it read, loaded_count: the count it read), from the extension
// when it belongs to that save: every player whose current owner has a record gets it, the others the table as built (`built`;
// empty when the run began from a quick save: then the save's own records). out is sorted by id, at most kTable records.
// aside: records of mods not in this build, which stay in the file only.
Paired rebuild(const std::vector<Chunk> &chunks, const Keys &keys, const Row *loaded, std::uint32_t loaded_count, const std::vector<Row> &built,
               std::vector<Row> &out, std::uint32_t *aside = nullptr);

// The file of a card file: "card.ps2" -> "card.restreet".
std::string path_for(const std::string &card);
// Where an extension waits while the card it belongs to is written: "card.restreet.next". The card and its extension are two files, so a
// run can be killed between them; the save on the card then finds its extension here (load_next).
std::string next_for(const std::string &extension);
// The card file this run uses (runtime/src/iop/sio2.cpp, when it loads the card); "" for none.
void use_card(const std::string &card);
// What goes out with the next card write (the hook of the game's save); replaces anything staged before.
void stage(std::vector<Chunk> chunks);
// The extension of the card in use: false when there is none or it cannot be used (a bad one is copied aside first, once).
bool load(std::vector<Chunk> &out);
// The extension a run that was killed left waiting: false when there is none or it is damaged. The caller checks that it pairs.
bool load_next(std::vector<Chunk> &out);
// Puts such an extension in its place.
void use_next(const std::vector<Chunk> &chunks);
// sio2.cpp, right before the card file is written: the staged chunks go to the waiting file.
void card_will_be_written(const std::string &card);
// sio2.cpp, right after the card file was written: the staged chunks go to its extension. A write that fails is said once and
// kept for retry(); until it succeeds, load() and image() give what should have been written.
void card_written(const std::string &card);
// sio2.cpp, every frame: tries a failed write again every 300 calls, or at once with `now` (the end of the run). true when it was
// written by this call.
bool retry(bool now);
// The bytes of the extension that belongs to the card as the game sees it. card_changed: the card file is behind the card, so what the
// next card write takes is meant. false when there is none.
bool image(const std::string &card, bool card_changed, std::vector<std::uint8_t> &out);
// After a crash (sio2.cpp, save_card_after_crash): the extension of the card as the game has it now goes to `path`. No lock, no
// printing, and nothing is built: the bytes were made ready when the game saved or loaded. false when there is none or it cannot
// be written.
bool write_after_crash(const std::string &path);
// Forgets what this run loaded, staged and wrote, as at the start of a run (for tests).
void reset_run();
// The ids' owners in this build, from the file named by PS2_SAVE_KEYS (read once).
const Keys &keys();

}

// For game/hooks.inc, which cannot include this header (it is pasted into generated code): records are 7 words each.
// The game saved its player table (n records, its count `count`): it goes out with the next card write.
extern "C" void ps2_saveext_players_saved(const std::uint32_t *rows, std::uint32_t n, std::uint32_t count);
// The game loaded its save (`loaded`: the first min(count, 362) records it read, `count`: the count it read; `built`: the table as
// built at boot, built_n 0 if the run began from a quick save). Returns the records written to `out` (room for kTable), 0 when the
// extension is missing or belongs to another save; aside: records of mods not in this build.
extern "C" std::uint32_t ps2_saveext_players_loaded(const std::uint32_t *loaded, std::uint32_t count, const std::uint32_t *built, std::uint32_t built_n,
                                                    std::uint32_t *out, std::uint32_t *aside);
