# How it works

## From disc to program

1. `./restreet setup` checks the disc image (`game/discs.json`), takes its files with `engine/tools/ps2_disc_toolkit` and keeps them in `disc` in the data folder.
2. `engine/recomp` (eerecomp) turns the game's program into C++: 896,481 instructions, 9,015 functions, 222 files, with a check after every store that can start
   DMA (`PS2_TRANSLATED_FBRST_RETURN`). `tools/game_edits.py` applies `game/code-edits.json`.
3. CMake compiles that with `engine/runtime` (kernel, DMA, VIF, vector units, the second processor, GS on the GPU through wgpu) and `engine/host` (window, sound, input).
4. `./restreet play` makes a menu layer (edited FE.VIV screens, the RE Street 2 title), creates an autosave card on first start, prepares vector unit code once, merges the
   installed mods into a layer of their own, and starts the game. The disc files are never changed.

Only the title picture and converting what mods add need numpy and Pillow; `build` and `play` load without them (`tests/test_imports.py`).

The program is the PAL release; its code addresses are used throughout. Code the analysis cannot see ahead is compiled while playing, which needs clang then too.

## Vector unit programs

VU1 programs are turned into C++ by `engine/recomp/vurecomp_gen.cpp` and compiled while playing. The hottest loop, the vertex loop of
the EAGL skinning program (key C1245A2613AA7924), also has a hand-written kernel in `ps2/vu_kernels.hpp`: eight vertices per AVX2
register, the same float operations lane by lane, so the results are the same bits. The generated code calls it at the loop head and
finishes the last vertex itself. `PS2_VU_KERNELS=0` turns it off. Checks: `ninja ps2vukernelstest` (no game data) and
`tools/vu1_native.py` on calls captured with `PS2_VU1_DUMP` (400 of 400 the same; 2.06 against 2.72 us per call on a Core Ultra 7 155H on battery).

## Frame timing and resolution

In threaded play the clock waits before handing the frame to the window. Drawing can continue during the wait.
Use `--env PS2_PACE_BEFORE_PRESENT=0` to compare the previous order. Audio pacing keeps its original order.
On Linux the clock sleeps until about a quarter millisecond before the deadline, then yields.

`./restreet bench` measures emulation intervals and the gaps between successful WebGPU present calls returning.
The JSON has a separate `present` section with its own frame count. A frame can be skipped or still queued at exit.
Set `RESTREET_BENCH_FRAMES=/tmp/{renderer}.log` to keep both logs, with surface intervals in the adjacent `.present` file.

Texture replacement runs before the renderer chooses between the card and the compute shader. The card samples replacements directly
from the decoded buffer. It scales fixed UVs and clamp bounds for HD images and skips the original picture's write-back for those reads.
Changing resolution moves graphics memory on the GPU and preserves the sample the game reads. It also rebuilds the scale-dependent
pipelines, which can stall a frame. Optional adaptive scaling checks two seconds' worth of frames at a time, caps each sample at
two frame periods and keeps any reduction until the match ends or the requested scale changes.

## Picture effects

Before the score is drawn the game tints the finished 3D picture with one full-screen sprite that reads the frame onto itself. That sprite gets its own draw program
(`g_raster_scene` in `gpu.cpp`, `SCENE` in `gs.wgsl`) with colour, glow and contact shadows, so menus and score are never touched. Costs at 2x on an Arc
iGPU: colour and glow 0.3 ms, contact shadows 0.7 ms, distant detail 4 ms per frame.

## Controllers

MTAPMAN drives a multitap in port 2: device 0x21 on SIO2 ports 2 and 3, `12` asks whether it is there, `21 n` chooses a socket, pads are then read on port 1.

## What the game needs (shown in game, 2026-12-03)

- Table rows are padded to 4 bytes before the next section. Five added `xdbplayer` rows (134 bytes each) without padding made every
  player invisible; with it they load. `xdb_codec` had read the padding as header bytes.
- Tables in id order are searched by halves: appended ids fell back to row 0 (five players named FOXE). Rows are inserted in order.
- `xdbteams` ids must be below 500 (from 500: teams the player creates). Names that are not `~kKEY` are shown as they are.
- `DB.BIG` may grow into the free sectors after it (21 KB); `.BH` holds offset, size, unpacked size and hash per member, and the ISO
  directory record holds the size. Only FE.VIV is in the executable.
- The Select Team list is built at 0x2e1e80 with 23 teams in three instructions. The precompiled code ignores edited game code, so
  `game/code-edits.json` makes generated unit 0x78 read these three constants from the game's memory, where
  `layer.patches` sets them. The unedited unit recompiles byte-identical first; without mods the edited build gave the same pictures.
- Stat columns (from known players, e.g. Zidane 77/91/98/45/88, Terry 50/22/45/98/90): pace, shooting, skill, defence, strength.

## Models, shirts, flags (shown in game, 2026-12-03)

- A player is 17 parts, each with an id from `xdbplayer` (0 leaves the part out): shirt f3, shorts f18, legs f29, head f1, hair, split hair f2,
  extras, shoes f37, gloves f41. Second and third kits: f7/f8, f10/f11. Texture ids follow (f4); f5/f6/f9/f12 tint, 17 is neutral. Height f62.
- EAGL player pieces: format in the head of `tools/eagl_model.py`. Bones are record numbers of `skel0000.ord` (in DATA/INITSTAZ.BIG; names
  and bind positions: `tools/rig.py`), T pose, +z forward, right hand at +x, inches. Normals, positions and scales follow the bounding box.
- The split piece is never drawn without a hat, so a whole-body model goes in as a shirt (`topsNNNN`) built on that one-material frame,
  with its texture name changed to `tops` in both places; the shirt texture's `detl` picture covers everything. A head of the game stays
  hidden inside a big enough head.
- Flags are pictures named by team id (`teamflag_N`, `hudflag_N`, `team_N`, `team_r_N`); plain 8-bit pictures work beside the game's GST ones.
- Archives: kind (BIGF/BIG4), marker after the index and alignment must be kept. The game unpacks a table of 129 files (hash, sector, size,
  name) from its executable to 0xc2a5b8 at boot (`tools/disc_table.json`); moved or grown archives need it edited (place 1 of `--patches`).
  Without that edit moved archives are not found (every player loses head and textures).

## Stadiums (shown in game, 2026-12-03)

- Archive `stadium/X.big`: pitch.ord/.orl (zones), pitch.ssh, text files (wall.dat collision, lit.dat light, ...). Units are inches. Batch and list
  format in the head of `tools/stadium_model.py`. A list ends with a zero word; its header is {begin, own address}. One zone has several lists
  (visibility groups) and only the first is marked `TATR`, so headers are found by their self pointer.
- New files: the game's table is {pointer 0x527c00, count 0x527bc4}, sorted by a backwards DJB2 hash of "/DATA/..."; a longer table at 0x90000
  (memory the game never uses) is set every frame. Shown with a stadium under a new name.
- A venue with a new id plays black (the engine indexes many tables by id). So an added venue has its own row and id (101 and up; from 999 the
  game means created pitches), but the match runs under its base venue's id: the engine (`venue_pick`/`venue_row` in `game/hooks.inc`) remembers the pick at all five places that store it and gives the added row when the base's is asked for.
  Random draw between London and the added one, 9 runs: 5 London, 4 OVERWORLD, each with its own name and scene.
  The venue count's 13 rows (0x135bb8) is a patched constant.
- Minecraft stadium: 10,097 quads, 52 textures.

## Music (shown in game, 2026-12-20)

- Radio tracks are rows of `xdbeatrax` (f0 track id, f1 station: 0 to 2 the game's, 3 the player's list; f2 to f5 title, short title, artist,
  album; f6, f7, f9 index three floats in the table's side section: two drop points in seconds and the tempo; f8 bars before the DJ may talk;
  f10 beats per bar; f11 the loading screen's line). SetRadioStation (0x10b6f0) puts a station's track ids into a playlist of 25 and looks at 47
  rows; a table at 0x4b51d0 gives each id the node its song starts at.
- `DATA/AUDIO/PATHSONG.MPF` is EA PathFinder 5.1 (`tools/pathfinder.py`): one track, 47 songs, each a head node, an end node, about 2.3 s
  segments and two DJ marker nodes. `PRIME.MUS` holds the segments as SCHl streams of EA-XA R2, 32000 Hz stereo (`tools/ea_audio.py`).
- Mods' stations are the game's own (`tools/radio_content.py`): songs added to the map, streams after PRIME.MUS, rows after the 47, and their
  ids and first nodes at 0xa0000 for the two places in the code that knew 47 (`radio_tracks`, `radio_head` in `game/hooks.inc`).
- A file can be longer than its place on the disc: `disc_layer.Layer.extend` moves it past the end of the disc as two spans of the manifest,
  the player's file and the bytes after it, and the game's table says where. A file that must move and finds no gap goes there too.


### Collision and camera data

Counting the lines of `wall.dat` in the ten PAL venue archives gives one triangle count followed by three
`x,y,z,surface` rows per face. The largest is Roma with 156 faces. Westway's long wall at positive z faces
towards negative z. The GLB conversion reflects x, so the wall writer reverses winding to keep the normal.

The court's half length and half width are separate numbers in the court object (+0x14, +0x18: 662.6 and 368.11 inches on Westway).
The ball's path is worked out ahead a step at a time (loop at 0x199368) and 0x15c3d8 says whether a step is inside the court. If it is,
the walls are not looked at. Seen on 2026-12-23 by logging every write to the ball's position (`PS2_WATCH`) on a Westway-based stadium:
with side walls at 5 m a loose ball kept its speed through them and rolled to 25 m, at the original 9.35 m it turned at 9.24 m, and at
10.5 m it turned at 10.39 m, each time the wall less the ball's radius.

Match camera data lives outside the stadium. Decode the RefPack members `initstay.big` in `DATA/INITSTAZ.BIG`
and then `cameras.viv`. Each of the 11 PAL `*Ct.bin` tracks has two side profiles
(`SideCameraGame`, `LargeSideCameraGame`) and three end profiles
(`EndCameraGame`, `LargeEndCameraGame`, `CloseEndCameraGame`). The game computes name IDs
at 0x246658 and 0x42c668. Start with 5381 and for each uppercase ASCII letter multiply by 33
and add the byte, keeping the low 32 bits.

`tools/mod_camera.py` reads these little-endian fields. Offsets are in bytes.

- A profile starts with 768 and its name ID. The `SideCamera` or `EndCamera` label is at +104.
- Relative to the label, +116 and +120 hold horizontal FOV in radians. The SDK converts vertical degrees using 4:3.
  The event count is at +156. From +164 each event has an ID, a count and that many 16-byte updates
  (property ID, index, component, value).
- Relative to the end of the events, +8 holds 513 and +12 gives the number of tracking subjects.
  Initial settings start at +68 plus 20 bytes per subject. Signed distance in inches comes first,
  then current and desired pitch in radians. Heading is 16 bytes into the settings.
  The converter updates the starting values and scalar event assignments for `BaseDistance`,
  `PitchCurrent` and `PitchDesired`. It keeps all other properties and special profiles intact.

For per-pitch overrides, `venue_pick` saves the selected ID at 0x8f004 before substituting the base venue.
0x8f300 holds the camera count and 0x8f304 the optional forced venue for SDK shots. Up to 48 rows at
0x8f310 contain the ID, mode and 15 floats (68 bytes per row). Modes 1 and 2 use the first eight floats
for eye or offset, target, FOV and roll. Mode 3 stores distance, pitch and FOV for each profile in
`mod_camera.PROFILES` order. Positive distance means inches, negative means a multiplier, zero inherits.
Pitch −1 and FOV zero inherit. At 0x24ec18 the loader has populated each profile and resolved its event
properties into destination pointers. The hook changes the initial values and matching event values in this
instance. It scales signed distances relative to the loaded profile, leaving the shared archive unchanged.

The render hooks check the sequence ID and active profile at +0x288. For a matching gameplay profile
they change the temporary look-at vectors at 0x251620, roll at 0x251740 and 0x25288c, and FOV at
0x252594. The tracking state keeps updating underneath the override.

## Menus

Read from the program and the screens' scripts. [Menu commands](menu-commands.md) lists every command, and says which were confirmed in the running game: sent by a screen,
and answered with what is written there.

- **Commands.** A screen's `command("name?sub=x&a=b", clip)` reaches `cAptManager::InterpretCommand` (0x2d5bc0). 0x2d3208 finds the handler by the name before `?`;
  the handlers lie between 0x2dcc00 and 0x2f9600. Each hashes `sub` and compares it with the ones it knows, and reads arguments with 0x470c78.
  The answer is put together with 0x2d24e8 (text), 0x2d2740 (whole number) and 0x2d2be0 (fraction). Names of handlers come from the log texts that are left in them.
- **What a match is made of.** One object at `[0x4779b4]` holds the choices: +24 pitch (10 for a created one, with +28 its data), +32 the side of each of four pads
  (0 home, 1 away, 2 none), +64 the two teams, +72 four players for each side (16 bytes a side), +0x158 difficulty, +0x160 how to save, +200 a pointer to the rules
  in use. In the rules: +4 how the match ends, +8 its length in seconds, +12 target, +16 ball, +20 and +24 head starts, +28, +32 and +36 the targets for gamebreaker
  points, trick points and goal difference. Found through `teaminfo` (0x2e16f0), `playerinfo` (0x2e4d88), `controller` (0x2e24c0), `stadium` (0x2e32f8) and
  `rules` (0x2e2b08, 0x2e2c88), which write and read them.
- **The match itself.** `[[0x4779b0]+12]` holds the kind of match at +88 (0 Play Now, 1 friendly, 2 first match of Rule the Street, 3 its other matches, 4 juggling; the names are
  in the restart screen's script) and the goals at +104 (home) and +0x130 (away). `gamestats` (0x2dc678) reads them.
- **From screen to screen.** `NavTo` (0x2ddd50, 0x2de1e8) looks the hash of `SCREEN_bCLICK_CONTEXT` up in the table xdbnavto. Eight rows have a condition (column 5) and a second row
  to use instead (column 9). A row whose section is EXIT leaves the menus: GAMEON writes fixed rules (0x2de5ec: goals, target 5, no head start), FRIENDLY keeps the player's.
  Then `Playgame` (0x2e02a0), sent by the loading screen, moves the game's state on. [Setting up a match](menu-commands.md#setting-up-a-match-from-a-menu) has the whole order.
- **Numbers have a sign.** The byte and short that scripts push are signed: a byte of 255 is -1. The menus store positive numbers from 128 on
  as shorts, and the few larger bytes only make sense as negative ones: the colour picker's smallest saturation is 156, which is -100. Pick Sides uses 255 for
  home, and the program compares that with -1 (0x2e24c0).
- **Pictures of a package.** A shape's number in the movie leads to an object in the `.o` member, whose symbols name a picture of the `.ssh` member (`SHAPENAME=1,1`). In a package
  of one shape `.data` begins with a 4x4 matrix from places in the shape to pixels of the picture, scales on the diagonal and the start in the last row. Compared in six
  packages, and shown by giving the arrow's shape pictures of other sizes in game (2026-12-27, `tools/menu_pictures.py`).
- **Late packages.** A package a screen imports that is not loaded yet can end up in a clip that does not exist, with writes to address 0. A file loaded into a named clip
  (`command("ps2_Cross.swf", clip)`, as the button icons do) does not: with mods' pictures loaded so, the first 256 bytes of memory stayed the same over 16 openings (2026-12-27).
- **Left over.** Screens send `profile?...` and `ingame?sub=forfeit`, but the program has no such names. `mc?cmd=savegameexists` and the `eatrax` commands `chyronpos` and
  `chyronstate` are known and do nothing.

### Memory of the menus

Read from memory dumps of the running game (`PS2_DUMP_EVERY`, see [the heaps](#checking-the-games-heaps)). The table of heaps is at 0x52cee0.

- **Screens.** A movie is unpacked whole into one block of the heap `AptLoader`: 2,406 KB in the menus, 1,126 KB during a match. Without room there the block comes from the main
  heap (26,994 KB, of which the largest free piece was 2,100 to 5,100 KB in the menus and 3,600 to 3,900 KB in a match). Without room in either, the screen never appears; nothing crashes.
- **During a change** the old screen, the new one, both backgrounds and `CommonComponents` (356 KB) are in memory together, so the most is used then: 1,653 to 1,890 KB of `AptLoader`
  between the game's own screens.
- **Scripts.** Objects of the scripts live in the heap `APT` (1,331 KB; 825 to 1,063 KB used by the game's own screens), and take from the main heap when it is full. A list with 1,380 rows did that
  and worked. Letters are in `FontFusion` (409 KB); it was full with 200 texts on a screen, without a visible fault.
- **Counting references.** An object of a script counts who uses it in 12 bits of its header (bits 6 to 17; added at 0x397aa8, taken away at 0x397ae8), and the count stays at 4,095.
  Each function a script makes adds two to one shared object. Past 4,095 the count is too low when the screen is left, the object is freed too early, and the game crashes. Dumps of lists of
  different length showed two for each function, over about 100 the game uses itself.
- **Pictures** are clips with the component `ThumbNail` (0x2fb7a8), and their files go to the main heap until the screen is left. On a screen with 21 of them the
  scripts stop, while the game goes on drawing. What was tried: it also happens when no picture is asked for (`thumb?sub=setthumb`), when one is asked for in each frame, when the clips
  are made over three frames, and when a frame's script sets `_type` instead of the clip's own action. 40 of the same clips without any `_type` work. So making the components does it,
  not loading the pictures; no heap was damaged with 21, and the words at address 0 stayed 0. Which table or count runs out was not found.

## Checking custom squads and venues in game

On a fresh card, Play Now reached a match with one fitted player and four players borrowed from the game.
The original players keep their teams. Each borrowed squad member has separate rows in `xdbplayer` and
`xdbplayerstat`. In Friendly, the Starting Four screen showed the keeper first, followed by the other
three starters for a team of five equal-rated players. With mixed ratings the lineup can differ from Play Now.

The SDK's Friendly route reached Select Venue through Game Modes. From Marseille, four right presses passed
Amsterdam, Mexico City and London to reach the first added venue. With a custom Westway-based stadium,
the venue log recorded ID 101 stored as 2 and the disc trace showed the corresponding CUSTOM1.BIG read.
The match was visible in the final capture. See [the reproduction commands](sdk-tools.md#first-run).

## Checking the game's heaps

A mod whose data does not fit what the game expects can make it write past a block of its heap, and the damage shows only later
(2026-12-19: a crowd table of a custom stadium, then a match load stuck in the allocator three matches on). `tools/heap_check.py`
walks every heap of a memory dump: each block header, the chain of blocks and the free list, and names the first broken one.
For a running game, `PS2_DUMP_EVERY=300 PS2_DUMP_DIR=dir` writes main memory every 300 frames and
`python3 tools/heap_check.py --watch dir --keep` checks each dump as it comes and stops at the first bad one. With the crowd table
overrun it reports the broken block 250 frames into the match that caused it.

## The save extension

The game's save keeps 362 player stat records (0x2798 bytes) and its count; with mods the table holds more (375 with every mod of
2026-12), and a save dropped the players with the highest ids: the newest mod players and created players, with their upgrades.
`card.restreet` beside the card (`card.ps2`) keeps the whole table, written in the same flush as the card:

- `game/hooks.inc` copies the table at the end of the game's save routine (0x12d460, which also runs at boot and when nothing
  changed; the latest copy goes out with the next card write) and hands it to `engine/runtime/src/save_extension.cpp`.
- Each player goes into the block of its owner: `GAME` for the disc's players (`game:<id>`) and any id with no known owner
  (`id:<n>`), one `MOD` block per mod with the mod's id and version (`player:<KEY>`, `squad:<TEAM>:<SOURCE>`). The launcher says who
  owns each id in `PS2_SAVE_KEYS` (`DATA/layers/save-keys.txt`, from `DATA/mod-ids.json`).
- After a load (0x12d3d8) the extension is used only when it belongs to that save: the count and the CRC of the 362 records the game
  read must be the ones written with it. Then every player whose current owner has a record gets it, a new mod's players start at
  their base stats, and the blocks of mods that are off stay in the file until the mod is back. Without it, the players the save does
  not have get their stats as built.
- After a crash less than a second after a save, the newest card goes to `card.crash.ps2` and its extension to `card.crash.restreet`. To
  use them, copy both over `card.ps2` and `card.restreet`. The bytes are made ready when the game saves or loads and handed over by one
  atomic pointer, so the crash handler takes no lock for them and builds nothing.
- Card backups (`card.backups`, `DATA/backups`) copy the extension with the card, and so does a quick save (`<state>.ps2`, `<state>.restreet`);
  `mod-remove` drops the mod's block. An extension that cannot be written is tried again every few seconds and when the game ends.
  `python3 tools/save_extension.py show DATA/card.restreet` lists the blocks.

