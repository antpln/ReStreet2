#pragma once
// The game's menus and what mods add to them. A menu asks the game for things by commands, texts like "stadium?sub=getcount" that
// cAptManager::InterpretCommand (0x2d5bc0) hands to the game's own code, and gets variables back ("count=9&..."). game/hooks.inc shows
// every one of them to this file, which answers the ones the game does not know:
//
//   mod?sub=get&key=K                    value=V&has=1            a value a mod keeps (kValues below)
//   mod?sub=set&key=K&value=V            ok=1, or error=why       V is the rest of the text and may hold no '&'
//   mod?sub=seed&key=K&value=N           ok=1                     starts a row of random numbers named K
//   mod?sub=random&key=K&n=N             value=0 to N-1           the next number of that row
//   mod?sub=version                      version=1
//   NavTo?sub=navTo&currentId=..._bgo:SECTION:SUB:BACKGROUND:CONTEXT_...    leads to any screen without a row in the game's own table
//
// Everything it keeps is in the console's memory at kBase, which the game never uses (zero in dumps from the title through a match,
// 2026-12-24). So save states hold it, two computers of an online game have the same, and the check that they do covers it.
// With no menu of a mod nothing sends these commands, and that memory stays zero.
#include <cstdint>
#include <string>
#include <vector>

namespace ps2::menu {

inline constexpr std::uint32_t kBase = 0xB0000u, kEnd = 0xD0000u;
inline constexpr std::uint32_t kValues = kBase + 0x10u;  // bytes used (u32), then key '\0' value '\0' one after another
inline constexpr std::uint32_t kMaxKey = 96, kMaxValue = 1024, kMaxValues = kEnd - kValues - 4u;
inline constexpr int kVersion = 1;

// Settings use the host's own controls. The hook is installed before starting emulation.
// step = 0 reads a page; +/-1 changes a row (or does what it says) and reads the resulting page.
enum class SettingsPage { graphics, mods, keys, controllers, online, game };
struct SettingsRow {
    std::string label, value, note;
};
using SettingsRows = std::vector<SettingsRow>;
using SettingsHandler = bool (*)(SettingsPage page, int row, int step, SettingsRows &rows);
void set_settings_handler(SettingsHandler handler);

// true: the command is one of ours, and answer is what the menu gets
bool command(const std::string &text, std::string &answer);

bool get_value(const std::string &key, std::string &value);
// why it was refused, or empty
std::string set_value(const std::string &key, const std::string &value);
void erase_value(const std::string &key);

// PS2_MENU_SCRIPT=file: steps for a menu test, one a line (docs/menus.md, Testing). Called once a frame, before the pads are read.
void frame();

}
