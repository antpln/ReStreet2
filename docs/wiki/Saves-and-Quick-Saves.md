# Saves and Quick Saves

## Memory card

The game saves to a virtual PS2 memory card, `card.ps2`, in the [data folder](Getting-Started.md#where-your-data-lives). Updates, repair and rollback leave it alone. The engine also keeps copies of the card in `card.backups` before replacing it: one per session and then at most one every 15 minutes, the newest 10.

The game's own save has room for the stats of 362 players. With mods there can be more, so `card.restreet` beside the card keeps everyone's, each mod's players apart: they are still there when you turn the mod off and on again. `./restreet mod-remove` drops the ones of that mod. The file belongs to the card: when you copy or restore `card.ps2`, do the same with the `.restreet` file next to it. A `card.restreet.next` is there while the card is being written; if the game is killed at that moment, the next start uses it when it belongs to the save on the card.

A damaged card is replaced by the newest good copy in `card.backups` and kept as `card.damaged-<date>.ps2`, with its `.restreet` file. A damaged `card.restreet` is not used and is kept as `card.restreet.bad-<date>`.

The card refers to mod players, teams and stadiums by ID. [A mod keeps its IDs](Installing-Mods.md#save-card-backups) while it is installed, whatever else is on. Before `./restreet mod-remove` frees them, and if they ever change, ReStreet copies the card to `backups` (newest 10 kept) and says so. To go back, put the backup in place of `card.ps2` (and its `.restreet` file in place of `card.restreet`).

If the game crashes right after a save, that save may be in `card.crash.ps2`, with `card.crash.restreet`. To use it, close the game and copy both over `card.ps2` and `card.restreet`.

## Quick saves

In a window run, **F5** saves a state and **F8** loads the newest one (also in the pause menu). They are stored in `states` in the data folder; the newest 20 are kept. A quick save is a snapshot of the whole machine and is not the same as saving to the memory card. Copies of the card and `card.restreet` at that moment are kept beside it (`.state.ps2`, `.state.restreet`); loading a quick save does not put them back. Quick saves are off during online games.

## Why a quick save may be refused

Since save-state format 12, a quick save records the engine version, game version and a fingerprint of the enabled mods.

| Loading a quick save | Result |
|---|---|
| format 4 to 11 | loads; nothing to check |
| format 12, different game version | refused: "this quick save was made with game integration X, this is Y" |
| format 12, different mod set | refused: lists the mods it was made with and the current ones |
| format 12, same mods whose players, teams or stadiums have other IDs now | refused: the quick save holds the old IDs |
| format 12, different engine version only | loads; noted in the log |
| cut short, or its checksum does not match | refused as damaged |

A refused load changes nothing: the game continues and the quick menu shows the reason. Quick saves made before the checksum was added still load; if one of those turns out to be damaged half way through, the game is put back to where it was. Texture-only changes do not change the mod fingerprint. To load such a state, enable the same mods and game version it was made with.

Format 12 is the current format, and every quick save is written in it, so older engines cannot read new quick saves. Details: [versioning.md](https://github.com/antpln/ReStreet2/blob/main/docs/versioning.md).
