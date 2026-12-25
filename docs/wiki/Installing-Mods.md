# Installing Mods

A mod is a folder (or ZIP) that adds or replaces teams, players, stadiums, match cameras, radio stations, pictures or game tables. Mods never change your disc files. For online play, everyone needs the same mods.

## Add, switch, disable

- **Launcher:** in **Mods**, add a mod from a folder, a ZIP or the list. Toggle each mod on or off.
- **Command line:**

```sh
./restreet mod-add ./path/to/pack            # local folder or ZIP (also a catalog name or a Git URL)
./restreet mod-switch FOLDER on|off          # turn an installed mod on or off
./restreet mods                              # check all installed mods
./restreet mod-remove FOLDER                 # uninstall a mod and free the ids of its players, teams and stadiums
```

- In the game: **Options > ReStreet > Mods** (also in the pause menu of a match, or F1), turn a mod off; it counts from the next start.
- Add `.off` to a mod folder's name to disable it by hand. `./restreet play --no-mods` starts without any.
- Installed mods live in the `mods` folder of the [data folder](Getting-Started.md#where-your-data-lives). The game does not start while a mod has an error; warnings do not block it.

## Choosing a version of a mod

Any public GitHub repository can publish mods. In **Mods**, open **Choose a GitHub mod release**, enter `owner/repository` or its URL and select **Find releases**. Prereleases appear only if you opt in. Compatible versions (including older ones) are offered; other versions are listed with the reason. **Versions** on an installed mod opens the same picker. Changing one mod's version leaves the other mods' versions alone.

Command line (the first call shows metadata and warnings; review before installing):

```sh
./restreet mod-releases list owner/repository
./restreet mod-releases install owner/repository TAG SHA256
```

## Compatibility states

| State | Meaning |
|---|---|
| Verified | The catalog records a test of this repository, tag and archive digest on this exact runtime commit |
| Compatible | The declared engine and SDK ranges and the mod format match |
| Locally validated | An older pack without release metadata passed conversion against your disc |
| Incompatible | A declaration or conversion check failed; the reason is shown |

Enabled mods also need distinct IDs, satisfied dependencies and no declared conflicts. If a mod needs another mod, install and enable that one first.

## When two mods change the same thing

Two mods that are on together may not replace the same game file, edit the same game table value, write the same memory or take the
same stadium's place. Turning on the second one is refused, and the message names both mods and what they share. Turn one of them off,
or use a mod made to go on top of the other: its author declares that, and the mod with the higher priority wins. Two mods may not add
teams, players or stadiums with the same name. When two mods repaint the same picture, the one with the higher priority is shown and
`./restreet mods` warns. That never affects your saves.

Only one mod may set each match camera view. A second one can be turned on without a refusal, but `./restreet mods` and the launcher then show an error,
and the game starts only once one of the two is off.

## Radio stations

Stations from mods come after the game's four in **Radio Stations**. Songs that are not 16-bit WAV files need [ffmpeg](https://ffmpeg.org) on your
computer. The first start with a new station takes a few seconds a song. If you turn its mod off, the game's first station plays
until the mod is back or you pick another.

## Local and edited packs

Older local packs may keep short versions such as `0.1`. If an installed pack contains edits, the launcher refuses to replace it. Copy your edited files elsewhere before changing versions.

## Setup scripts

The launcher never runs a mod's setup script. A pack that ships `setup.py` is installed **disabled**, and its release notes should explain the manual steps.

## Save card backups

The save card refers to players, teams and stadiums from mods by ID. A mod's new player, team or stadium keeps the ID it first got
for as long as the mod is installed. Turning mods on or off, changing their order or updating a mod does not move it, and another mod never
takes it. The IDs are recorded in `mod-ids.json` in the data folder. Deleting a mod's folder by hand keeps its IDs reserved.
`./restreet mod-remove FOLDER` frees them, and your card is copied to `backups` first (the newest 10 are kept). If IDs ever change, for
example after `mod-ids.json` was edited, the card is copied the same way before the game starts. See [Saves and Quick Saves](Saves-and-Quick-Saves.md).

## Share your setup

`./restreet lock export FILE` records the exact runtime and mods of your install. `./restreet lock import FILE` turns mods on and off to match it and reports mods that are missing or a different version; it does not download anything.

Reference for the pack format: [installing-mods.md](https://github.com/antpln/ReStreet2/blob/main/docs/installing-mods.md), [mod-releases.md](https://github.com/antpln/ReStreet2/blob/main/docs/mod-releases.md).
