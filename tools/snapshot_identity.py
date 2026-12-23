"""What a quick save is made with: the runtime's PS2_STATE_IDENTITY (engine/runtime/include/ps2/system.hpp StateIdentity).

A quick save (state version 12 on, docs/versioning.md) records the engine and game integration versions (versions.json), the id of the
set of mods in play and a label for people. The engine refuses a quick save made with another game integration or another mod set, and
only notes another engine.

The ids their players, teams and stadiums have in this build follow the mod-set id ("SET+IDS"): the same mods can get other ids (one was
removed and added again, DATA/mod-ids.json), and a quick save holds the old ones.

The mod-set id is the sha256 of the enabled packs, each by its folder (its id), its version and the hash of its content; "none" without
mods. The content hash covers every file of the pack but the pictures under textures/ (their index is kept): pictures are only drawn and
change nothing a quick save holds, and a whole-game pack has thousands of them. For the same reason a pack of pictures only (textures/,
no game files and no content.json effects) is not in the set at all: turning it on or off keeps every quick save loadable. The hashes are
kept in DATA/cache/pack-hashes.json while no file of the pack changed size or time (install_state.PackHashes, with the lockfile's).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import versions

NONE = "none"


def pack_hash(directory: Path) -> str:
    """sha256 of a pack's files (path and bytes), pictures under textures/ left out."""
    directory = Path(directory)
    h = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = path.relative_to(directory).as_posix()
        if rel.startswith("textures/") and rel != "textures/textures_index.tsv":
            continue
        h.update(rel.encode("utf-8") + b"\0")
        with open(path, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        h.update(b"\0")
    return h.hexdigest()


def mod_set_id(packs: list[dict]) -> str:
    """The id of a set of mods: [{"id", "version", "sha256"}] in any order; "none" for no mods."""
    if not packs:
        return NONE
    rows = sorted((str(p["id"]), str(p["version"]), str(p["sha256"])) for p in packs)
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()


def label(packs: list[dict]) -> str:
    """The mods for people, as a refused quick save names them: "Street Team 1.3.0, HD Pitches 2.0"."""
    names = sorted(f"{p.get('name') or p['id']} {p['version']}" for p in packs)
    return ", ".join(names)


def changes_saves(pack: dict) -> bool:
    """False for a pack of pictures only: no game files, no content.json with something in it."""
    return bool(pack.get("files")) or bool(pack.get("content"))


def describe(packs, cache: Path | None = None) -> list[dict]:
    """The packs restreet_mods.build used (its packs_out) that change what a quick save holds, as mod_set_id takes them. cache: the
    pack-hashes file (DATA/cache/pack-hashes.json), so an unchanged pack is not read again on every start."""
    import install_state
    hashes = install_state.PackHashes(cache)
    out = [{"id": p["folder"], "name": p.get("name"), "version": p.get("version"), "sha256": hashes.get(p["dir"], "snapshot", pack_hash)}
           for p in packs if changes_saves(p)]
    hashes.save()
    return out


def ids_hash(ids: dict) -> str:
    """The ids of a build ({mod: {entity: id}}) as a short hash; "" when there are none."""
    rows = sorted((str(m), str(e), int(i)) for m, entities in ids.items() for e, i in entities.items())
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()[:16] if rows else ""


def env_value(packs: list[dict], root=versions.ROOT, ids: dict | None = None) -> str:
    """PS2_STATE_IDENTITY: "engine=..;game=..;mods=..;label=.." (the label last: the runtime takes the rest of the text)."""
    c = versions.components(root)
    text = " ".join(label(packs).split())  # no line breaks
    owned = ids_hash(ids or {})
    return f"engine={c['engine']};game={c['game']};mods={mod_set_id(packs)}{'+' + owned if owned else ''};label={text}"
