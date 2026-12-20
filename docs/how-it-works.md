# How it works

## From disc to program

1. `./restreet setup` checks the disc image (`game/discs.json`), takes its files with `engine/tools/ps2_disc_toolkit` and keeps them in `RESTREET_HOME/disc`.
2. `engine/recomp` (eerecomp) turns the game's program into C++: 896,481 instructions, 9,015 functions, 222 files, with a check after every store that can start
   DMA (`PS2_TRANSLATED_FBRST_RETURN`). `tools/game_edits.py` applies `game/code-edits.json`.
3. CMake compiles that with `engine/runtime` (kernel, DMA, VIF, vector units, the second processor, GS on the GPU through wgpu) and `engine/host` (window, sound, input).
4. `./restreet play` makes a menu layer (edited FE.VIV screens, the RE Street 2 title), creates an autosave card on first start, prepares vector unit code once, merges the
   installed mods into a layer of their own, and starts the game. The disc files are never changed.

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
  ids and first nodes at 0x8f300 for the two places in the code that knew 47 (`radio_tracks`, `radio_head` in `game/hooks.inc`).
- A file can be longer than its place on the disc: `disc_layer.Layer.extend` moves it past the end of the disc as two spans of the manifest,
  the player's file and the bytes after it, and the game's table says where. A file that must move and finds no gap goes there too.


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
