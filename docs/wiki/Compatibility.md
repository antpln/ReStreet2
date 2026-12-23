# Compatibility

Which versions belong together. This table gains a row for each release.

| ReStreet | Engine | Game | SDK | Launcher | Mod format | Launcher protocol | Online protocol | Save state |
|---|---|---|---|---|---|---|---|---|
| 0.1.0 (Beta 1) | 0.1.0 | 0.1.0 | 0.1.0 | 0.1.0 | 1-2 | 1 | 3 | 12 |
| 0.1.1 (Beta 1) | 0.1.1 | 0.1.1 | 0.1.1 | 0.1.1 | 1-2 | 1 | 3 | 12 |
| 0.1.2 (Beta 1) | 0.1.2 | 0.1.2 | 0.1.2 | 0.1.2 | 1-2 | 1 | 3 | 12 |
| 0.1.2 (latest commit on main) | 0.1.2 | 0.1.2 | 0.1.2 | 0.1.2 | 1-2 | 1 | 4 | 12 |

Stadium cameras, radio stations from mods and `card.restreet` came after 0.1.2: they are in the latest commit on main, not in a release in this table.

- **Mod format:** SDK 0.1.x reads pack formats 1 and 2. New packs declare `"sdk": 2`.
- **Online protocol:** players must run the same protocol (and the same disc and mods). The latest commit on main cannot play online with a released version.
- **Save state:** see [Saves and Quick Saves](Saves-and-Quick-Saves.md).
- The launcher can be newer or older than the runtime as long as the launcher protocol is supported.

Source of truth: [versions.json](https://github.com/antpln/ReStreet2/blob/main/versions.json) and [versioning.md](https://github.com/antpln/ReStreet2/blob/main/docs/versioning.md). `./restreet version` prints the numbers of your install.
