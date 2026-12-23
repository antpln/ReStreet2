# Versions and Updates

The 0.1.x releases are Beta 1. Every part has its own version, all recorded in [versions.json](https://github.com/antpln/ReStreet2/blob/main/versions.json). `./restreet version` shows the ones you have, and [Compatibility](Compatibility.md) lists them for each release.

| Component | Covers |
|---|---|
| runtime | a release as players install it: the `restreet` command, engine, game integration and SDK together. Tag `vX.Y.Z` |
| engine | recompiler, runtime, renderers, window |
| game | game-specific code changes, hooks, translation tools |
| sdk | the mod tools (`restreet sdk`). Each runtime ships exactly one SDK |
| launcher | the app. Released separately (`launcher-vX.Y.Z`); can run an older or newer runtime |

Versions are semantic (MAJOR.MINOR.PATCH). A patch fixes bugs and keeps saves, mods and online games working with the previous patch. While the major number is 0, a minor release may also change behaviour mods rely on; the release notes say so. Details: [versioning.md](https://github.com/antpln/ReStreet2/blob/main/docs/versioning.md).

## Channels

Open **Versions** in the launcher. Choose one:

- **Latest stable**
- **Latest beta** (the default in Beta 1)
- **Pinned release** (a tag you pick)
- **Latest commit on main** (a development build; only commits that passed the required CI checks can be activated)

**Check for updates** reads GitHub. **Save preference** stores the channel. Neither runs the new version.

## Switching with a preview

1. Select a tag, a full commit or an already installed runtime and choose **Review switch**.
2. The preview shows component and format changes, a build estimate, disc reuse, save implications and your mod list.
3. For each enabled mod that is incompatible, choose a compatible version of it or disable it. Mods with a compatible version stay pinned. Each change refreshes the preview.
4. **Confirm switch**. The new build and the conversion of your mod selection must succeed before it becomes active. If the selection changes, the review is invalidated. **Cancel** discards it.

## Rollback, repair, no mods

- **Roll back** returns to the previous working runtime and validates the earlier mod choices. It stops if restoring them would overwrite edits. It leaves the current save card in place.
- **Repair active version** checks the build and rebuilds anything missing or outdated. The CLI equivalent is `./restreet repair`; `./restreet status` shows what is out of date.
- **Start without mods** skips all enabled mods for one session. Your saved choices stay.

The launcher keeps the active, previous and pinned runtimes. Installed sources can be switched to offline, but downloading a new mod still needs GitHub. Interrupted downloads resume, and re-running the review after an interrupted build is safe. The original ISO is not needed again while the extracted disc is intact.

## What updates never touch

Your save card, installed mods (including edited ones: the launcher refuses to replace a modified pack), and your disc files. Repair never touches your card, saves or mods. Builds and caches are separate from this data.

## Launcher updates

The launcher updates independently, from `launcher-vX.Y.Z` releases. It shows a banner with a download link. After an update, a rebuild may be needed; the launcher offers it.

Command-line details for scripts: [runtime-releases.md](https://github.com/antpln/ReStreet2/blob/main/docs/runtime-releases.md).
