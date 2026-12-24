# Choosing a runtime

Open **Versions** in the launcher to see the running runtime, engine, game, SDK, launcher and source commit. An engine and its SDK ship together. Each keeps its own version in [versions.json](../versions.json). The launcher has its own installer and checks only `launcher-vX.Y.Z` releases.

1. Choose **Latest stable**, **Latest beta** (the default), **Pinned release**, or **Latest commit on main**. **Check for updates** reads GitHub. **Save preference** stores the channel and, for a pin, the selected ID. Neither action runs the candidate.
2. Select a tag, a full commit, or an installed runtime and choose **Review switch**. Inspect the component and format changes, build estimate, disc reuse, save implications and mod list.
3. For each incompatible enabled mod, choose a [compatible replacement](mod-releases.md) or explicitly disable it. Compatible versions stay pinned. Each change refreshes the preview.
4. Choose **Confirm switch**. Preparation, build checks and conversion of the combined selection must succeed before activation. A changed selection invalidates the review. **Cancel** discards the preview.
5. **Roll back** returns to the previous working runtime. It validates the earlier mod choices and stops if restoring them would overwrite edits. A card backup is a separate file. Rolling back leaves the current save card in place.

**Repair active version** checks the current build and rebuilds missing or outdated outputs. **Start without mods** skips the enabled packs for one session. Your saved mod switches stay intact.

## Commands for tools and agents

Run the launcher's copy of `tools/runtimes.py`. Add `--json` for the [event protocol](json-protocol.md). Commands that change an install must use the same data folder as the launcher. A checkout's ordinary `./restreet` commands continue to run that checkout.

```sh
python3 tools/runtimes.py state
python3 tools/runtimes.py list
python3 tools/runtimes.py channel pinned v0.1.0
python3 tools/runtimes.py plan v0.1.0 --json
python3 tools/runtimes.py mod-list owner/repository v0.1.0
python3 tools/runtimes.py plan v0.1.0 '{"old-pack":"disable"}' --json
```

These are illustrative IDs. For a replacement, set the installed folder's value to an object containing the exact `tag` and `sha256` returned by `mod-list`. Omit unchanged folders. For a commit, use the complete `main-<40 lowercase hex digits>` ID from `list`. Show the full SHA, CI results, changes and mod decisions to the player. After confirmation, pass the same ID, the returned `confirmation` and identical choices to `use ID CONFIRM [CHOICES_JSON]`. A token identifies a review, and does not confer consent. Never retry a stale review automatically.

| Command | Effect |
|---|---|
| `state` | Local active, previous, pinned, bundled and installed runtimes |
| `list` | Published releases, main head and the offer for each channel |
| `channel NAME [ID]` | Save `latest-stable`, `latest-beta`, `latest-commit` or `pinned ID` |
| `install ID` | Stage and verify source only |
| `plan ID [CHOICES_JSON]` | Inspect changes and obtain a confirmation token |
| `use ID CONFIRM [CHOICES_JSON]` | Prepare, validate and activate the reviewed configuration |
| `rollback` | Validate and restore the previous working configuration |
| `confirm-start ID` | Launcher bookkeeping after a successful play session |
| `gc` | Remove unneeded sources and regenerable builds after a successful start |

The launcher keeps the active, previous and pinned runtimes. Installed sources have receipts for offline switching. A new mod download still needs GitHub. A missing compiler, library or disc may require setup. Builds live in `DATA/build/<id>` with their own install records. The bundled build retains `DATA/build` and `DATA/install.json`. Matching engine, translation, toolchain and disc inputs allow reuse of the previous build. A fresh compile can take several minutes.

## Publishing a runtime

The official repository is `antpln/ReStreet2`. A public runtime release has a strict SemVer tag prefixed with `v`, a source archive `restreet-runtime-<tag>.tar.gz` and a JSON asset named `restreet-release.json`. The archive contains the runtime source, including `restreet` and `versions.json`, optionally inside one enclosing folder. Exclude all disc files, translations, binaries derived from the disc and user data.

Example metadata uses placeholder hashes. Set `versions` to the complete contents of the archived version file. The runtime component must match the tag. Use the actual commit and SHA-256 of the uploaded archive.

```json
{
  "schema": 1,
  "runtime": "v0.1.0",
  "commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "versions": {
    "schema": 1,
    "components": {"runtime":"0.1.0","launcher":"0.1.0","engine":"0.1.0","game":"0.1.0","sdk":"0.1.0"},
    "formats": {"mod":2,"launcher_protocol":1,"online_protocol":4,"save_state":12}
  },
  "assets": {"restreet-runtime-v0.1.0.tar.gz":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
}
```

The manager checks the release digest and remembers it across cleanup. A missing manifest, changed digest, unsupported launcher protocol or inconsistent version file blocks activation. Main snapshots require membership in the official main history and successful GitHub Actions checks for `test`, `engine`, `launcher-linux` and `launcher-windows` on that SHA. The first download of a main snapshot establishes its archive digest locally. Tagged runtimes require a detached Ed25519 signature in `restreet-release.json.sig` over the exact bytes of `restreet-release.json`. The launcher verifies it against the public key in its bundled runtime before downloading any source. A source checkout needs Python’s `cryptography` package for this operation. See [release packaging](versioning.md#release-packaging).

## Recovery

Downloads resume under `DATA/runtimes/.staging`. Run the same review again after an interrupted build. A build that is still running keeps the installation locked even when the manager was killed (on Windows it ends with the manager), and a command that has to wait says what is running. The manager serializes writes against play and journals mod and lockfile changes under `DATA/mod-versions`. The atomic update of `DATA/runtime.json` determines whether recovery keeps or undoes a pending switch. Use `state` to recover an interrupted switch before inspecting the install. While another command is changing the install, `state` only reports. A `runtime.json` that cannot be read is reported as `damaged`: the bundled runtime runs, and the last built runtime becomes `previous`, so `rollback` returns to it. `restreet lock import` uses the same journal, so its switches all happen or none do. Leave these files in place. The original ISO is unnecessary when the extracted disc is intact.
