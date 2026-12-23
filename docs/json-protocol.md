# The `restreet` command's JSON lines (for the launcher)

`./restreet COMMAND ... --json` prints one JSON object per line on stdout and nothing else (child output, such as cmake's,
ninja's and eerecomp's, becomes `log` lines). stderr may still carry text; it is not part of the protocol. Tests:
`tests/test_json_protocol.py`.

This is protocol 1 (`version --json` reports it as `protocol`). Fields and events are only ever added, never removed or renamed:
the launcher ignores what it does not know and accepts a missing new field. A change that cannot be made that way is a new protocol number.

Commands: `doctor`, `setup ISO`, `build`, `mods`, `mod-add SOURCE`, `mod-releases list|install`, `mod-switch FOLDER on|off`, `mod-remove FOLDER`, `check-disc ISO`, `version`, `play [options]`,
`status`, `repair`, `lock export [FILE]`, `lock import FILE` (the last four added in protocol 1 with Beta 1; an older `restreet` answers them with `usage`, and `mod-remove` too),
`report [FILE]` (added in protocol 1 later; an older `restreet` answers `usage`).

## Events

```json
{"event": "stage", "name": "translate", "label": "Translating the game", "index": 5, "count": 6}
{"event": "progress", "done": 120, "total": 400}
{"event": "log", "level": "info", "text": "..."}
{"event": "error", "code": "wrong_disc", "text": "..."}
{"event": "result", ...}
{"event": "done", "ok": true}
```

- `stage`: a named step. Setup and build include `index` counting from 1 to `count`. The optional `label` is suitable for display. `"skipped": true` is added when the step was done by an earlier run.
- `progress`: of the current stage (or of the whole command when it has no stages); `total` may change from one line to the next
  (each Ninja run and each downloaded file has its own). Checking, extraction and downloads use bytes, compilation uses build steps and game preparation uses frames.
- `log`: `level` is `info`, `warning` or `error`. Lines of a child process that are not shown (cmake's configuration, eerecomp) come
  as `error` lines when it fails.
- `error`: at most one per run, just before `done`. `code` is one of the codes below; `text` is for people.
- `result`: what the command found or made, at most one per run, before `done` (a command that fails early has none).
- `done`: always the last line, exactly once. `ok` is false when there was an error. The exit code is 0 when `ok` is true
  (`play`: the game's exit code).

Error codes: `missing_requirements`, `no_file` (the ISO is not there), `wrong_disc`, `not_set_up`, `not_found` (a mod source or mod),
`mod_exists`, `mod_error`, `mod_conflict` (two mods would change the same thing; the text names both and it, nothing was changed), `download_failed`, `game_failed`, `failed` (a child process or anything unexpected; the text says what), `cancelled`
(stopped by SIGTERM or Ctrl-C), `usage`.

## Results

`doctor`: `ok` false also sends `missing_requirements`. `fix` is `"xcode-select"` (the Command Line Tools: the compiler on macOS),
`"bundled"` (something the launcher ships), `"download"` (setup downloads it; `ok` is true, it stops nothing) or null. `hints` (speed settings, Linux only for now) has `what`, `why`, `fix` (a command, in words).

```json
{"event": "result", "ok": false, "items": [{"id": "python", "ok": true, "label": "Python 3.11 or newer", "fix": "bundled"},
  {"id": "compiler", "ok": false, "label": "clang++: compiler (also used while playing)", "fix": "xcode-select"}, ...], "hints": []}
```

Item ids: `python`, `compiler`, `cmake`, `ninja`, `curl`, `unzip`, `numpy`, `pillow`, `sdl2`, `platform`. Where setup downloads the compiler
(Windows, and Linux with `RESTREET_TOOLCHAIN=own` or without clang++ or SDL2) there is `wgpu` instead of `curl`, `unzip` and `platform`.

`version`: `commit` is null outside a Git checkout; `version` is `git describe --tags --always --dirty`, else the `VERSION` file, else `"dev"`.
`components` and `formats` are those of `versions.json` (docs/versioning.md); `protocol` is the version of this protocol (the
launcher protocol, `formats.launcher_protocol`). Added in protocol 1: a `restreet` without them is older, and the launcher still works with it.

```json
{"event": "result", "version": "v1.0.0", "commit": "b08b9bd6155efe9c5d7757090172f61b0428b20e", "python": "3.12.8", "platform": "darwin", "machine": "arm64",
  "components": {"runtime": "0.1.0", "launcher": "0.1.0", "engine": "0.1.0", "game": "0.1.0", "sdk": "0.1.0"},
  "formats": {"mod": 2, "launcher_protocol": 1, "online_protocol": 4, "save_state": 12}, "protocol": 1}
```

`check-disc ISO`: `progress` lines (bytes hashed, every 2 %), then the result, or `wrong_disc` / `no_file`.

```json
{"event": "result", "disc": "SLES-53797", "name": "PAL (En,Fr,De,Es,It,Nl)", "sha256": "955bdf0f...", "size": 4423680000}
```

`setup ISO` has six stages, `check_disc`, `extract`, `fetch_wgpu` (or `fetch_tools` for the downloadable toolchain), `tools`, `translate`, `compile`. The disc check and extraction are
skipped once the disc manifest exists, even if the original ISO was moved. Setup skips installed tools and marks translation
`skipped` when its inputs are unchanged. Ninja compiles only changed files. A stopped run can be started again: the disc and wgpu-native are made in a folder beside
the final one and renamed when complete, and the translation's stamp is written last. Ends with the result of `build`.

`build` reports `tools`, `translate`, `compile` (count 3), then

```json
{"event": "result", "exe": "/.../build/game/ps2run"}
```

`mods` lists every folder of DATA/mods and validates enabled packs together. Disabled packs are skipped during validation. `enabled` is false for a folder ending in `.off` or a mod turned off in the game's Mods page
(DATA/mods.list, rows `on<TAB>folder<TAB>title`). `errors` and `warnings` are those of that mod; the top-level ones concern no single mod.
`checked_with_disc` is false before setup (then the game files a mod replaces are not checked). An error in an enabled mod
sends `mod_error` after the result (the game does not start with it). `overlaps` (added in Beta 1) lists each pair of enabled mods that change the
same thing: `level` (`error`, or `warning` for pictures), `mods` (the earlier and the later folder in build order), `kind` (`file`,
`texture`, `cell`, `stadium place`, `memory`, `name`), `resource` (in words) and `text`, which is also among the later mod's `errors` or
`warnings` ([sdk.md, How mods stay apart](sdk.md#how-mods-stay-apart)).

```json
{"event": "result", "mods": [{"folder": "minecraft", "name": "Minecraft", "version": "1.0", "path": "/.../mods/minecraft",
  "enabled": true, "ok": true, "errors": [], "warnings": []}], "errors": [], "warnings": [], "checked_with_disc": true}
```

Each mod includes `compatibility` and `compatibility_reason`. Managed installations also include a `release` receipt.

`mod-releases list OWNER/REPO [prereleases]` returns `repo`, `versions` and `warnings`. Each version has a manifest, status and reason (`why`).
`mod-releases install OWNER/REPO TAG SHA256` returns the folder, path, version and optional setup script path. See [mod releases](mod-releases.md).

`mod-add SOURCE`: a folder, a `.zip` (its top, or its one folder, holds `mod.json`), a name of `game/mods.json`, or a Git address.
Known GitHub mods require an exact catalog tag and checksum. Repository-only entries support discovery in the launcher. Errors include `not_found`, `mod_exists`, `mod_error` (a ZIP without `mod.json`) and `download_failed`. `setup_script` is the mod's own
`setup.py`, which the player is asked to read and run (a `log` line says how), or null.

```json
{"event": "result", "folder": "minecraft", "path": "/.../mods/minecraft", "setup_script": null}
```

`mod-switch FOLDER on|off`: writes DATA/mods.list (counts from the next start); turning on a `NAME.off` folder renames it to NAME.
Turning a mod on that overlaps one that is on is refused with `mod_conflict`, and so is `mod-add` of such a mod (it is not kept) and
`lock import` of a file that turns such a pair on (nothing is switched).

```json
{"event": "result", "folder": "minecraft", "enabled": false}
```

`play [options]` reports unnumbered stages as needed, including menu preparation, save card creation, warm-up, mod application and `game`.
A second warm-up pass gets its own stage and restarts the frame counter. The runner reports whether live compilation finished,
so a successful first pass can skip the replay. Use `--no-mods` for one launch without modifying saved switches.

`mod-remove FOLDER`: uninstalls a mod: the folder is deleted, then its record in DATA/mod-ids.json, so its ids are free for other mods
(the card is copied first). For a folder already deleted by hand, give its name (or its mod id) to free its ids.

```json
{"event": "result", "folder": "minecraft", "mod": "minecraft", "freed_ids": {"player:steve": 616}, "card_backup": "/.../backups/card-....ps2"}
```

Before the game starts with mods, the ids their players, teams and stadiums were given are compared with the last game's
(DATA/mod-ids.json). Ids are made from that record and do not move when mods are turned on or off or reordered. If one changed anyway
(a record edited by hand), the save card is first copied to DATA/backups/card-<UTC time>.ps2
(the newest 10 are kept) and a `warning` log line says so, with `id_changes` (`mod`, `entity` such as `"player:zed"`, `was`, `now`, and
`took_from` when the id belonged to another mod's entity) and `card_backup` (the copy, or null without a card):

```json
{"event": "log", "level": "warning", "text": "The mods' players, teams or stadiums have other ids than at the last game (...)",
  "id_changes": [{"mod": "a", "entity": "player:ann", "was": 616, "now": 617}], "card_backup": "/.../backups/card-20261216T101500123456Z.ps2"}
```

What `tools/restreet_play.py` and the game print comes as `log` lines (stderr as `warning`) and goes to
DATA/logs/last-play.log; `game_log` is the game's own log of this run (DATA/logs/ps2run_DATE_TIME.log) or null. A non-zero exit
also sends `game_failed`, and `./restreet play` exits with the game's code.

```json
{"event": "result", "exit_code": 0, "log": "/.../logs/last-play.log", "game_log": "/.../logs/ps2run_2026-12-06_10-00-00.log"}
```

`status`: what this install was prepared from and what it needs now (tools/install_state.py). `installed` is DATA/install.json's
`components`, `commit` and `prepared_at` (written last, after each successful setup or build), or null: not built yet, or `legacy`.
`bundled` is this `restreet`'s. `operations` is empty when nothing needs doing; each has `op`, `component`, `reason` (for people) and
`when`: `setup` (needs the disc image), `build` (run `build`) or `play` (done on its own before the next game). `playable`: the program and
the extracted disc are there and no operation stops the game. `legacy`: prepared before install records (launcher.json with
`setup_done`, or a build, and no install.json); the next build writes the record, nothing is removed. `fingerprints` are the parts'
SHA-256 now (null where not known yet).

| `op` | `component` | when |
|---|---|---|
| `extract_disc` | `disc` | the extracted disc is missing (`setup`) |
| `repair` | `engine`, `translation` | the program or the translated game code is missing or was stopped half-way (`build`) |
| `compile` | `engine`, `toolchain`, `translation` | engine sources, the compiler or its options, or the game code changed (`build`, incremental) |
| `translate` | `translation` | `game/`, `tools/game_edits.py`, the translator or the game program changed (`build`) |
| `regenerate_layers` | `menu_layers/play`, `menu_layers/setup` | a menu layer's edits changed or it is incomplete (`play`) |
| `reconvert_mods` | `mod_converter` | the mod converters differ from those the last conversion used (DATA/cache/mods/converter, written when a start converts): converted assets are made again (`play`) |
| `rebuild_mod` | `mods/FOLDER` | an enabled mod's version or files differ from the lockfile (`play`) |

A change to the launcher, docs or the SDK's authoring tools is in no fingerprint and needs nothing. `toolchain` covers the compiler's
version line, every CMake option of the build (generator, build type, wgpu-native, compiler, SDL2, the game's flags) and the pinned
third-party versions. The launcher builds again only for `when: "build"`; a `setup` operation sends the player back to choosing the disc.

```json
{"event": "result", "installed": {"components": {"runtime": "0.1.0", ...}, "commit": "53640af...", "prepared_at": "2026-12-16T10:00:00Z"},
  "bundled": {"components": {"runtime": "0.1.0", ...}, "commit": "8c1e2f0..."},
  "operations": [{"op": "compile", "component": "engine", "reason": "the engine's sources changed", "when": "build"}],
  "playable": true, "legacy": false, "fingerprints": {"engine": "5f5d...", "toolchain": "f5ff...", "translation": "...", "mod_converter": "...",
  "menu_layers": "...", "disc": "..."}}
```

`repair`: removes the regenerable parts `status` finds broken (build/generated, the program with CMake's own files in its folder, a menu layer; never anything of
tools/data_layout.py's persistent list: card, saves, settings, mods, disc), then builds. Without the extracted disc: `not_set_up`.
The result has `removed` (paths), `operations` and `playable` as `status` gives them afterwards. Quick saves and reports the engine keeps
beside the program stay; a program folder without CMakeCache.txt, or not below build/, is refused (`failed`) before anything is removed.

`lock export [FILE]`: the lockfile, also kept as DATA/restreet.lock.json after each build, `mod-add`, `mod-releases install`,
`mod-switch`, `mod-remove` and `lock import`: `runtime` (`version`, `commit`, `engine`, `sdk`) and `mods` by folder (`version`, `source`: `owner/repo`, a Git address or
`local`; `sha256` of the folder's files; `enabled`). Managed packs also record `tag` and `archive_sha256`. The result is `{"lock": {...}, "file": FILE or null}`.

`lock import FILE`: turns mods on and off as FILE says (mods it does not name are turned off). Nothing is downloaded yet: `missing`
(`mod`, `version`, `source`) and `mismatched` (`mod`, `want`, `have`, `why`) are reported, each also as a `warning` line; `runtime` says
whether FILE was made with this runtime version. A file that is not a lockfile: `usage`; no file: `no_file`.

```json
{"event": "result", "applied": [{"mod": "minecraft", "enabled": true}], "missing": [], "mismatched": [],
  "runtime": {"want": "0.1.0", "have": "0.1.0", "same": true}}
```

`report [FILE]`: writes one zip for a bug report and sends nothing. FILE may be a folder; without it the zip is
`restreet-report-<UTC time>.zip` in the current folder, and `.zip` is added to a name without it. A file that exists is never replaced
(`failed`). It works without a data folder, a disc or a build, and may run while the game does.
The only file it writes is the requested zip. It leaves the mod hash cache unchanged. `file` is the zip;
`parts` lists what was asked for, in order: `state` is `written`, `missing` (this install has none, such as a log before the first game)
or `failed`, and `why` says why not (null when written). A failed part does not fail the command: `ok` is false only when no zip was written.

```json
{"event": "result", "file": "/.../restreet-report-20261223-211500.zip", "parts": [{"name": "summary.txt", "state": "written", "why": null},
  {"name": "status.json", "state": "failed", "why": "PermissionError: ..."}, {"name": "logs/last-play.log", "state": "missing", "why": "there is none"}]}
```

Parts: `summary.txt`; `version.json`, `doctor.json` and `status.json` (the results of these commands); `restreet.lock.json` (`lock export`);
`mods.json` (enabled mods with their errors and the folder names of disabled mods); the ends of `logs/last-play.log` and the
launcher's newest five logs; `failures.txt` when a part failed.

The report checks only the mod packs (`checked_with_disc` is false). Status may hash the extracted game executable.
Game files, the disc image, card, saves, `reports/` and pictures are never included. In every text the home folder, user and
computer names, IP and MAC addresses, lobby codes, e-mail addresses, tokens and long runs of bytes are replaced.

## The data folder

`RESTREET_DATA` (else `RESTREET_HOME`, else `~/Library/Application Support/ReStreet` on macOS, `%LOCALAPPDATA%\ReStreetData` on Windows, `~/.local/share/restreet` elsewhere)
holds the disc, card, mods, logs. On macOS `~/.local/share/restreet` is moved to the new place once, when the new one does not exist.
With `RESTREET_DATA` set nothing is written in the source folder (it may be inside a read-only app): the build goes to DATA/build
(`RESTREET_BUILD` overrides it), wgpu-native to DATA/third_party/wgpu-native (`RESTREET_WGPU`; `fetch_wgpu.sh` takes `WGPU_DIR`,
the CMake build `PS2_WGPU_DIR`), a wgpu-native zip saved by hand is looked for in DATA/downloads, and Python writes no `__pycache__`.

What is the player's and what can be made again is one list in tools/data_layout.py: card and `card.restreet`, card backups, quick saves (`states/`),
problem reports, keys, controllers, graphics settings, mods, logs, the disc, install.json, restreet.lock.json and mod-ids.json are
persistent; build/, layers/, cache/, live/, online/, third_party/ and downloads/ are regenerable. Repair and updates only remove the second kind.

## Runtime manager

The launcher invokes [tools/runtimes.py](runtime-releases.md) with the same JSON event envelope. The manager runs from the bundled source. The chosen runtime reports its ID in `version` and `status` as `runtime`, which is null outside the launcher. Each downloaded runtime keeps its build record at `DATA/build/<id>/install.json`.

A preview returns `from`, `id`, `target`, `components`, `formats`, `mods`, `build`, `disc`, `save_backup`, `log`, `installable`, `refused`, `choices` and `confirmation`. A switch needs the exact ID, confirmation and choices. A changed review returns `stale_plan`. Other failures include `mod_error`, `checksum_mismatch`, `ci_not_green`, `not_installed` and `not_set_up`. The internal `prepare-runtime` and `mod-validate` commands prepare a candidate and validate staged packs under the manager's installation lock.

## SDK author commands

The [SDK 0.1.0 CLI](sdk/0.1.0.md) uses a single JSON document for author commands. `sdk version` keeps `sdk` and `minimum` as format numbers and adds `sdk_version`, `engine`, `runtime`, `id` and `commit`. `sdk versions` returns `versions` and `warnings`. `sdk compatibility MOD --json` reports `status`, `why`, `target`, declarations and `checked_with_disc`. `sdk check MOD --target ID --json` adds `target` to the check report. Every `sdk check --json` report has `overlaps` (as `mods`), and `sdk check MOD --installed` checks the pack with the installed mods that are on. `sdk pack MOD --release` adds `release`, `sha256`, `checksum` and `manifest` to the packaging result.
