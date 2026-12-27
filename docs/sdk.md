# SDK: changing the game

[SDK 0.1.0 release guide](sdk/0.1.0.md) covers exact runtime checks, compatibility reports, packaging and author CI.

For a runnable first project, read [Mod development tools](sdk-tools.md). It covers fitting a rigged player,
building and lighting stadiums, checking a pack from a script or agent, and verifying a match.

```sh
./restreet sdk new team visitors
# Edit the pack in the printed directory.
./restreet sdk check visitors --json
./restreet sdk shot visitors --out /tmp/visitors-run --team visitors --frames 1300
# Read result.json and inspect sheet.png in the output directory.
./restreet play
```

## What to use

| I want to | Use | Template |
|---|---|---|
| add a team, players, numbers, stats, flag | `content.json` players, teams | `new team` |
| add one player to a team | same | `new player` |
| a whole new body | [fit a rigged GLB or glTF](sdk-tools.md#fit-a-player) or use `sdk rig` | `new model`, `sdk import player` |
| a new shirt on a human player | `"shirt"`, a picture | `new shirt` |
| a new stadium | [Blender scenes, collision meshes and cameras](sdk-tools.md#make-a-stadium) | `new stadium`, `sdk import stadium`, `sdk preview` |
| native tracking for one pitch | [per-stadium profiles](sdk-tools.md#tune-tracking-for-one-stadium) | `stadiums.KEY.cameras` |
| a fixed or following view for one pitch | [stadium cameras](sdk-tools.md#set-a-stadium-camera) | `stadiums.KEY.camera`, `venue_cameras` |
| distance, pitch or field of view across venues | [tracking cameras](sdk-tools.md#tune-the-tracking-cameras) | `sdk list cameras`, `content.json` → `cameras` |
| repaint menus, kits, pitches, faces | `textures/` | `new texture` |
| show pictures of yours in your menu screens | [`content.json` menus](menus.md#your-own-pictures) | by hand |
| a radio station with your music | `content.json` radios | below |
| change a number in a game table (rules, stats, prices) | `tables` | `new rules` |
| change a value the running game uses | `memory` | `new memory` |
| replace a whole file of the disc | `files/` | by hand |
| change menus, add rows and screens, start matches from them | [`content.json` menus](menus.md) | `new menu-style`, `menu-entry`, `menu-list`, `menu-match` |
| change what the game's code does | `game/code-edits.json` | below |
| new engine features, graphics, input, pages | `engine/` | below |

Characters: `./restreet sdk rig rig.glb` writes the game's skeleton (56 joints, T pose, metres, facing +z, the character's left at +x) with a
stick figure to delete. Model over it in any 3D program, weight to its joints (up to four per vertex), export a GLB with one texture. The game
moves your vertices about its own joints, so keep them where they are; what bends and what stays rigid is your weighting.

Finding things: `sdk list players|teams|stadiums|cameras|tables|files|textures [WORD]`, `sdk show TABLE`, `sdk find TEXT`, `sdk schema`.

## content.json

`./restreet sdk schema` prints its JSON Schema. `like` names what a new player, team or stadium starts as a copy of; what is not named stays the same.
A team has exactly five players and the fourth keeps goal. Details of every field: [installing-mods.md](installing-mods.md).

```json
{"players": {"ada": {"like": "BECKHAM", "last_name": "ADA", "number": 10, "position": "forward", "height": 70,
                     "stats": {"pace": 88, "shooting": 90, "skill": 92, "defence": 40, "strength": 60}}},
 "teams": {"coders": {"like": "Brazil", "name": "CODERS", "rating": 85, "players": ["ada", "RONALDO", "FERDINAND", "DIDA", "VIEIRA"], "flag": "flag.png"}}}
```

## Models and stadiums without a 3D program

`tools/glb.py` writes both. A character is boxes, each following a bone of the game's skeleton or a pair (top, bottom) shared by height; a scene
is quads and boxes with pictures:

```python
import sys; sys.path.insert(0, "tools"); import glb, rig
from PIL import Image
c = glb.Character()                                                                                      # pixels of 1/16 m
c.box("head", (-4, 28, -4), (8, 8, 8), uv=(0, 0)).box(("chest", "pelvis"), (-4, 17.5, -2), (8, 10.5, 4), uv=(16, 16))
c.box(("thigh.L", "shin.L"), (0, 0, -2), (4, 17.5, 4), uv=(16, 48))    # a leg: top on the hip, sole on the shin
c.save("body.glb", Image.open("body.png"), rig.load())                  # rig.by_name(rig.load())["neck"].glb: where a joint is
s = glb.Scene().material("floor", Image.open("floor.png"))
s.quad("floor", (-20, 0, 12), (20, 0, 12), (20, 0, -12), (-20, 0, -12), repeat=(20, 12))                # metres
s.save("stadium.glb")
```

Limits: a body is at most 14 bones and 30 weightings; a stadium about 10,000 quads, one texture per material; picture sides become powers of two up to 1024
(the game's venues use one 1024x512 ground and mostly 64 to 256 pictures), in 256 colours, and pixel art of 32 or less is enlarged to 64 without blur.
By default a stadium inherits walls, lighting and match cameras from its base venue. Use [collision meshes](sdk-tools.md#author-collision-walls) or supply `"files": {"wall.dat": "...", "lit.dat": "..."}` to replace the walls and lighting.
The venue's crowd is left out with the rest of what it draws; a pack's own `crowds.dat` in `files` brings it back, drawn with the venue's crowd pictures.
A complete example is the Minecraft mod (a repository of its own): it fits Minecraft's boxes onto the skeleton and makes everything from
Mojang's jar on the player's computer. `sdk new model` is a smaller one.

### Moving parts

A stadium can have parts that travel along a path, the way the game's venues have cars and scooters. They use the moving zones of the
venue the stadium is `like`: Westway 3, New York 5, Roma 3, Barra 2, Cameroon 2, Mexico 2, Rio 1, Berlin and Marseille none.
Model each one where it is at the first point of its path, as a GLB node named `mover:NAME` (`glb.Scene().mover("van")` returns a part
to draw into), and give its path:

```json
"stadiums": {"paris": {"like": "westway", "model": "models/stadium.glb",
  "movers": {"van": {"path": [[-29.5, 0, 3.4], [-24.6, 0, 3.4]], "speed": 0.9, "wait": [6, 9]}}}}
```

Points are metres in the GLB's axes, `speed` metres per second, `wait` seconds at each point (one number or one per point). Parts slide
without turning. Seen in game on Westway: a part is drawn moved along its path, a three-point path works, see-through pictures work on a
moving part. Keep paths behind the walls: players and the ball do not collide with moving parts.

## Radio stations

```json
{"radios": {"rooftop": {"name": "Rooftop FM", "description": "Beats from the roof.",
  "tracks": [{"file": "music/intro.wav", "title": "Intro", "artist": "Me", "album": "Roof", "bpm": 96}, "music/second.mp3"]}}}
```

Each station comes after the game's four in Radio Stations and plays the way they do: the game's music system plays its tracks one after
another, and the box in the corner names the track, artist and album. A track is a 16-bit WAV file
(any rate, mono or stereo), or any file [ffmpeg](https://ffmpeg.org) reads if it is installed; a track without a title is named after its
file. Up to 25 tracks a station, 120 tracks in all mods together. A station's `name` has up to 24 characters, its `description` up to 120, a title,
artist or album up to 60. `bpm` (40 to 250, default 120) is the track's tempo, which the game times its
changes of song by. The tracks become the game's own kind of music (EA's ADPCM at 32000 Hz, about 2.3 s a piece), once: it takes a few
seconds a track the first time, and it is kept in the mods cache.

The card saves the chosen station by its place in the list. With its mod off the game's first station plays and shows in the menus; the choice
is kept, and is back with the mod, until another station is picked. With stations from several mods, turning one off moves the later ones up,
so the saved place can then be another mod's station.

Only share music you may share (LEGAL.md).

## Pictures

`sdk list textures WORD` names the pictures of the disc (key, size, where from). `sdk picture MOD KEY` puts one into the mod at twice the size. Repaint it and
keep the size. Pictures put together while playing (kits) appear in `./restreet play --dump-textures`. Some menu pictures are uploaded in pieces and cannot be
replaced this way; change the menu file instead (as `tools/title_art.py` does).

## Memory

```json
{"memory": [{"address": "0x4c1234", "bytes": 4, "value": 1.5, "why": "ball bounce"}]}
```

Written every frame, so it wins over the game. A value with a fraction is stored as a 32-bit float. Data only: code is compiled ahead, so addresses in the
program (0x100000 to 0x47b000) are refused. To find an address: use save states (F5) before and after a change and
compare them, or read the program with a MIPS disassembler.

## Menus

Mods use [the menus section of content.json](menus.md). The rest of this part is about ReStreet's own built-in edits. They stay scripts:
they change the instructions of the game's own screens (what Done does in the Options list), which the menus section leaves alone on purpose, and moving
them would change the menu files of every installation without a mod.

The game's menus are EA's Flash-like APT movies inside `DATA/APTANIMS/FE.VIV`. `tools/apt/make_fe_override_layer.py` gives a screen to an edit script
and puts it back. Edits are small Python files in `tools/apt/edits/` with one function `edit(movie, screen)`; `menu_prompts.py` (a new button prompt) and
`options_list_autosave.py` (bytecode) are examples, and `tools/apt/movie.py` says what a movie offers: its frames, placed clips, code and strings. Rules:
branch offsets are raw bytes, so add code at the end of an action or keep sizes equal; about 2 KB of room is left in FE.VIV.
Add the script to `LAYERS` in `tools/restreet_play.py`. A prompt the engine should answer: see `front_screen` in `game/hooks.inc` and `menu_prompt` in
`engine/host/window.cpp`.

[Menu commands](menu-commands.md) says what every screen is for and what every command it sends to the game does, with the order that sets up a match.
`./restreet sdk menu show SCREEN` prints a screen of your disc as readable text.

## Code

The game's program becomes C++ in `build/generated/unit_XXXX.cpp`, one label per guest address (`L_002E1EAC:`). `game/code-edits.json` changes it: a file,
two labels, and replacements that must match exactly once between them; helper functions go into `game/hooks.inc`. `./restreet build` applies them and compiles
only what changed. Guest memory is `ld32(address)` / `st32(address, value)`, registers are `c.r[n]`. Memory the game never uses for your own state: from
0x8f000 (see `hooks.inc` for what is taken).

Example (the list of teams has as many entries as the mods need):

```json
{"unit": "unit_0078.cpp", "why": "...", "after": "L_002E1EAC:", "before": "L_002E1F40:",
 "edits": [["set32(c.r[2], 0u + 23u);", "set32(c.r[2], code_imm(0x002E1EB4u));"]]}
```

Make new behaviour do nothing by default, and prove that: the same run before and after must give the same pictures.

## Engine

`engine/host/` is the window: input, menu pages (`quickmenu.cpp`), controllers. `engine/runtime/src/gs/gpu/` draws (`gs.wgsl` is the shader).
`engine/runtime/src/iop/` is the second processor (sound, controllers, cards). Switches are `PS2_*` environment variables, documented where they are read.
A run from a script: `build/game/ps2run ELF --disc LAYER --frames N --press FRAME:BUTTON:LENGTH --frames-dir DIR` (players 2 to 4: `p3.cross`).
Runs are deterministic: the same inputs give the same pictures and the same state checks (`h` lines of a recording).

## How mods stay apart

Mods never overlap silently. `./restreet sdk check MOD --installed` checks your pack together with the mods turned on in the data
folder, with the ids they keep, which is what a player who adds it gets. Every way of turning mods on asks the same questions first
(`mod-switch`, `mod-add`, `mod-releases install`, `lock import`, the launcher and the start of a game). A refusal names both mods and
the thing they share.

**Ids are sticky.** A new player, team or added stadium gets an id when the mods are put together. The save card names it by that id,
so the id never moves. `DATA/mod-ids.json` records, for each mod (its `id`, or its folder without an `id`), the id of each entity
(`player:KEY`, `team:KEY`, `stadium:KEY`, and `squad:TEAM:SOURCE` for a team's own copy of a borrowed player). An entity keeps its
recorded id. A new one takes the lowest id of its range that no game row and no recorded entity holds. That includes mods that are
turned off and folders deleted by hand. Turning mods on or off, changing priorities and upgrading a mod therefore change no id. An upgrade
keeps the ids of entities with the same key, and the id of an entity the new version dropped stays reserved. Ranges: players 616 to 799,
teams 320 to 499, added stadiums 101 to 132. There can be at most 40 teams at once, the game's own included. A full range is an error that says how many ids installed mods keep. It never reuses an id.
`./restreet mod-remove FOLDER` uninstalls a mod and frees its ids. The card is copied to `DATA/backups` first. To move a pack that had
no `id` to an `id`, give it one in place: the next game moves its record to the id.

**Saves.** The game's save on the card keeps 362 players' stats; `card.restreet` beside it keeps all of them, a block per mod named by
the mod's `id` (else its folder) and version, each player by its key. A mod's upgraded players therefore keep their stats across saves,
turning the mod off and on again, and other mods coming and going; `mod-remove` drops the mod's block with its ids.

**Resources.** Two packs that are on together may not change the same:

| What | Two packs | Allowed when |
|---|---|---|
| disc file (`files/`, case does not matter) | refused | the later declares the earlier |
| table cell (`tables`: table, row, column) | refused | the later declares the earlier |
| `memory` bytes | refused | the later declares the earlier |
| stadium place (`replaces`) | refused | the later declares the earlier |
| match view (`cameras` `side` or `end`, one pitch of `venue_cameras`) | refused when the mods are put together | never |
| picture (`textures/`, same key) | warning: the later is shown | declared: no warning |
| key in content.json, or shown name of an added player, team or stadium | refused | never |

"Later" is build order: higher `priority`, then folder name. To **declare** the earlier mod, the later one lists its id in
`"overrides": ["other.mod"]` in mod.json, or in `dependencies` (a pack made to go on top of another). A declaration from the pack that
comes first is refused with a request to raise its priority, because the declared pack would otherwise lose. Pictures only warn because they
never reach a save and turning one pack off undoes them. Whole texture packs (HD packs, kits) often share a few keys.

**What the game keeps.** Ids outside those ranges, a recorded id that the disc uses, names equal to one of the game's own teams or players,
names starting with `~` (the game reads those as its own text keys), `tables` edits of rows a pack added (their ids are only known once
the mods are put together; change them with `stat_columns`, `look_columns` or `columns`), and `memory` at 0x8f000 to 0x8f203, 0x8f300 to 0x8ffcf or 0x90000 to 0xa03c7 (ReStreet's
own, `game/hooks.inc`) are refused. Two installed folders that are the same mod (same `id`, or `NAME` and `NAME.off`) are refused too.

## Sharing

Review [the distribution file lists](sdk-tools.md#share-a-pack) before running `./restreet sdk pack MOD --dry-run`.
Run without `--dry-run` to create the ZIP, or add `--source` to share text and rebuild scripts.
A Git repository with `mod.json` at the top also works with `./restreet mod-add URL`. For version selection in the launcher, [publish a mod release](mod-releases.md).
If the mod needs third-party files, document the official source and provide a local setup script that asks for consent
and verifies hashes. Players run that step themselves.
