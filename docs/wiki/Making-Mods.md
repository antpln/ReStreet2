# Making Mods

A mod can add teams, players, shirts, flags, stadiums, radio stations and rigged player models, set the match cameras, repaint menus, kits and pitches, edit game tables, or replace disc files. Prefer a mod to changing the engine.

## Quickstart

Run these from a ReStreet checkout that has been set up with your disc:

```sh
./restreet sdk new team visitors                 # templates: team, player, model, shirt, stadium, texture, rules, memory
./restreet sdk check visitors --json             # validate (needs the extracted disc)
./restreet sdk shot visitors --out /tmp/visitors-run --team visitors --frames 1300
./restreet play
```

`sdk shot` plays a match without a window; look at `sheet.png` and `game.log` in the output folder. A passing check does not prove something is visible or playable, so look at the result.

Finding names and IDs: `sdk list players|teams|stadiums|cameras|tables|files|textures [WORD]`, `sdk show TABLE`, `sdk find TEXT`, `sdk schema` (JSON Schema of `content.json`).

## Importing assets

- `sdk import player` fits a rigged GLB or glTF to the game's skeleton (`sdk rig OUT.glb` writes the skeleton to model over).
- `sdk import stadium` and `sdk preview` build and view a stadium offline.

## Cameras and radio

- A stadium can have its own match view: [tune the game's following cameras](https://github.com/antpln/ReStreet2/blob/main/docs/sdk-tools.md#tune-tracking-for-one-stadium) so they stay clear of your stands, or [set one fixed or following camera](https://github.com/antpln/ReStreet2/blob/main/docs/sdk-tools.md#set-a-stadium-camera). A mod can also change the views of the game's own pitches.
- `radios` in `content.json` adds [radio stations with your music](https://github.com/antpln/ReStreet2/blob/main/docs/sdk.md#radio-stations): 16-bit WAV files, or anything ffmpeg reads if it is installed. Only share music you may share.

## Checking against a release

```sh
./restreet sdk version
./restreet sdk versions --remote
./restreet sdk compatibility MOD --target v0.1.0 --json   # metadata only, no disc
./restreet sdk check MOD --target v0.1.0 --strict --json  # runs that release's own SDK
```

`--target bundled` uses the SDK of the checkout you are running. Your active runtime and mods are not changed by a targeted check.

## Living with other mods

```sh
./restreet sdk check MOD --installed --json      # your pack together with the mods that are on, as a player would have them
```

Two mods that are on together may not change the same disc file, table value, memory or stadium place. If your mod is meant to go on top of
another one, list that mod's id in `"overrides": ["other.mod"]` (or in `dependencies`) in `mod.json` and give yours a higher `priority`.
Shared pictures only warn. Names of added players, teams and stadiums must be your own, and so must their keys in `content.json`. Ids of
added players, teams and stadiums are sticky: keep an entity's key in `content.json` across versions and players keep the same one in their
saves. Do not edit table rows of added entities by id; use their own columns. Details: [How mods stay apart](https://github.com/antpln/ReStreet2/blob/main/docs/sdk.md#how-mods-stay-apart).

## Documentation

- SDK 0.1.0 release guide: https://github.com/antpln/ReStreet2/blob/main/docs/sdk/0.1.0.md
- Mod development tools (players, stadiums, scripts and agents): https://github.com/antpln/ReStreet2/blob/main/docs/sdk-tools.md
- SDK overview and `content.json`: https://github.com/antpln/ReStreet2/blob/main/docs/sdk.md
- Pack file reference: https://github.com/antpln/ReStreet2/blob/main/docs/installing-mods.md
- Example pack with generated, redistributable assets: https://github.com/antpln/ReStreet2/tree/main/examples/harbour

## Rules

Share only your own work. `sdk pack` refuses game files and unchanged game pictures. If a mod needs someone else's files, let the player's computer fetch them from the official source. Do not share texture dumps or disc extractions. See [Publishing a Mod](Publishing-a-Mod.md).
