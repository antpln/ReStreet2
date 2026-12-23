# Versions, tags and releases

Every part of ReStreet has its own number, all kept in one file, `versions.json` at the top of the repository.
`./restreet version` shows them (`--json`: `components`, `formats`, `protocol`, docs/json-protocol.md); `tools/release.py` changes them.
It looks like this (the numbers here are those of the first release):

```json
{"schema": 1,
 "components": {"runtime": "0.1.0", "launcher": "0.1.0", "engine": "0.1.0", "game": "0.1.0", "sdk": "0.1.0"},
 "formats": {"mod": 2, "launcher_protocol": 1, "online_protocol": 4, "save_state": 12}}
```

`schema` is the layout of the file itself.

## Components

Semantic versions (MAJOR.MINOR.PATCH, semver.org 2.0; pre-releases like `0.2.0-beta.1`).

| Component | What it covers |
|---|---|
| `runtime` | a ReStreet release as players install it: the `restreet` command, engine, game integration and SDK together. Its tag is `vX.Y.Z` |
| `launcher` | the app in `launcher/`; released on its own (`launcher-vX.Y.Z`) and may run an older or newer runtime |
| `engine` | `engine/`: recompiler, runtime, renderers, window |
| `game` | `game/` and the translation tools: code edits, hooks, what makes this game run |
| `sdk` | the mod tools (`restreet sdk`, `tools/sdk*.py`, converters). Every runtime release ships exactly one SDK |

- **patch** (0.1.0 → 0.1.1): fixes. Saves, mods and online games keep working with the previous patch.
- **minor** (0.1.1 → 0.2.0): new features. While the major number is 0, a minor release may also change behaviour mods rely on; say so in the release notes.
- **major** (0.x → 1.0.0): reserved for the first stable release, then for breaking changes.

A component changes when its own files changed since its last release; `runtime` changes with every runtime release, since it names the set.
Release candidates are pre-releases of the next number (`0.2.0-rc.1`), never of the current one.

## Formats

Whole numbers, raised by one only when a contract between two programs changes, never for a release on its own:

| Format | Raise it when | Kept in |
|---|---|---|
| `mod` | `mod.json` or `content.json` change so that older tools misread new mods | `tools/mod_content.py` `SDK_VERSION` |
| `launcher_protocol` | a JSON-lines change the launcher cannot ignore (fields are only ever added; docs/json-protocol.md) | `versions.json` |
| `online_protocol` | what two players' computers say to each other changes, or the same presses no longer give the same game | `tools/restreet_online.py` `PROTOCOL` |
| `save_state` | the quick-save layout changes | `engine/runtime/src/system.cpp` `kStateVersion` |

### Quick saves (`save_state`)

A quick save from format 12 on records what it was made with, right after its version: the `engine` and `game` versions, the id of
the mod set and a label naming the mods. `tools/restreet_play.py` hands the engine these in `PS2_STATE_IDENTITY`
(`engine=0.1.0;game=0.1.0;mods=<id>;label=<names>`, label last); the mod-set id is the sha256 of the enabled packs' folders, versions
and content, pictures under `textures/` left out, or `none` (`tools/snapshot_identity.py`). When mods add players, teams or stadiums, `+` and a hash of the ids they have
follow it.

| Loading a quick save | |
|---|---|
| format 4 to 11 | loads as before: it records nothing to check |
| 12, other `game` | refused: "this quick save was made with game integration X, this is Y" |
| 12, other mod set | refused: "this quick save was made with other mods: A 1.0 (now: B 2.0)" |
| 12, same mods, other ids | refused: "this quick save was made when the mods' players, teams or stadiums had other ids" |
| 12, other `engine` only | loads; the log notes it (the format is the contract) |
| a run without `PS2_STATE_IDENTITY` | loads; nothing is compared (a field one side does not know is never compared) |

A refused load changes nothing: the game goes on, the quick menu shows the reason (also in the log). Until format 11 a state made
without a multitap was written as 10, which older engines could still read; every state is written as 12 now, with the pads of
players 3 and 4. `engine/tests/state_identity.cpp` (`ps2stateidtest`) checks all of this.

### The save extension (`card.restreet`)

The game's save on the card keeps 362 player stat records; with mods the table has more. `card.restreet` beside the card holds the
whole table, a block for the game and one per mod (format: `tools/save_extension.py`). Its format version is in its own header,
not in `versions.json` (a new entry there would make tools refuse older runtimes' files). The card's save stays what the game
writes, so an older ReStreet reads it as before and ignores the extension; a newer one keeps blocks it does not know and writes them
back. A ReStreet that finds a format version it does not know leaves the file unused and copies it aside before its next save.

The constants stay where the code needs them (the engine's at compile time); `tests/test_versions.py` fails when one disagrees
with `versions.json`, so change both in the same commit.

## Tags and builds

| Tag | Meaning |
|---|---|
| `vX.Y.Z` | a runtime release; `versions.json` `runtime` is X.Y.Z at that commit |
| `vX.Y.Z-beta.N` | a pre-release of it |
| `launcher-vX.Y.Z` | a launcher release; `launcher` is X.Y.Z |
| `main@<commit>` | a development build: exactly that commit of `main`, no tag. `restreet version` reports `git describe` (`v0.1.0-12-gabc1234`) |

Release CI runs `python3 tools/release.py check-tag "$TAG"` first and stops when the tag and `versions.json` disagree.

## Making a release

```sh
python3 tools/release.py show                       # what versions.json says
python3 tools/release.py bump runtime 0.2.0         # also bump engine, game, sdk if they changed
python3 tools/release.py bump launcher 0.2.0        # versions.json, package.json, Cargo.toml, tauri.conf.json, Cargo.lock
python3 tools/release.py check                      # the launcher's files agree with versions.json
python3 tools/release.py check-tag v0.2.0
```

`bump` refuses a lower version unless `--force` is given, and refuses anything that is not a strict version (`0.2`, `v0.2.0`).
It changes only the number in each file. Commit, then tag (the owner pushes tags).

Version comparisons and ranges (`>=0.1.0 <0.3.0`, `=1.2.3`, `*`) use `tools/semver.py`, and `launcher/src-tauri/src/semver.rs`
in the launcher; `tests/data/semver_vectors.json` holds the cases both must agree on. A pre-release only matches a range that names a
pre-release of the same version. Older mods with versions like `0.1` are read leniently (`semver.legacy`) and stay loadable.
In a mod's `requires`, a bare version (`"engine": "0.1.0"`, what SDK 0.1.0's `sdk new` wrote) also accepts its later patches
(`>=0.1.0 <0.2.0`; from 1.0.0 on, up to the next major); `=0.1.0` is exact.

## Release packaging

Build from a clean Git checkout with Python 3.11 or newer. Use `python3 tools/release.py check` to validate the launcher versions and `python3 tools/release.py check-tag v0.1.0` to validate a proposed runtime tag. Replace the sample versions with the ones in `versions.json`.

```sh
python3 tools/release_package.py build v0.1.0 /tmp/runtime-output
python3 tools/release_package.py build launcher-v0.1.0 /tmp/launcher-output --installers /path/to/installers
```

Use empty output directories. The runtime command reads committed files, audits the source tree and produces a reproducible archive. The installer folder must contain one Linux x64 AppImage, one Windows x64 setup executable and one Apple Silicon DMG for this exact launcher version. These local commands produce unsigned test packages.

**Release order**

1. Select the runtime version, commit the source and verify the corresponding tag. The runtime contains the engine, game integration, SDK, examples and guides.
2. Run **Prepare release** manually for an unsigned rehearsal. This runs the platform builds, installer checks, archive audit and reproducibility comparison. Confirm that all platform jobs passed.
3. For an authorized release, use a runtime tag such as `v0.1.0`. The tag workflow signs only the package selected by the tag. Publish the exact files from the signed output together on the matching GitHub Release. Keep published tags and assets immutable.
4. Set `launcher/restreet-tag.txt` to the runtime tag to bundle. The launcher can be released independently with a tag such as `launcher-v0.1.0`. All three builds must use the same runtime commit. An installed runtime selected separately stays selected across launcher updates.

**Verification**

`release-key.pub` contains the Ed25519 public key in lowercase hexadecimal. The signing seed belongs only in the restricted `release` environment. Signing needs the Python `cryptography` package. Never put a signing credential in a checkout, package, issue or log.

The manifest names each downloadable package and its SHA-256. The detached signature covers the exact bytes of `restreet-release.json`. Upload that file, `restreet-release.json.sig`, `SHA256SUMS` and every listed package. A launcher checks the signature and the GitHub asset digest before offering an installer link. The browser handles the actual download. Compare its SHA-256 with the authenticated digest before opening it. Platform code signing is separate.

The manual workflow and tag workflow leave artifacts for review. Neither creates a public release automatically.
