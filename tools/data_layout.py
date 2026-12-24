"""What the data folder holds, and which of it is the player's.

PERSISTENT is never removed or rewritten by repair, update or a rebuild: saves, settings, mods, the extracted disc (making it again
needs the ISO), records of this install. REGENERABLE is made again from the source and the disc: builds, layers, caches, downloads.
Every name the code writes at the top of the data folder is in one of the two (tests/test_install_state.py checks the writers).
Anything else there (a folder the player made) is left alone like the persistent list.

Also here: the save card's backups, and the ids the mods' players, teams and stadiums were given (DATA/mod-ids.json): the card
names them by id. The record is what the mods' ids are made from (tools/mod_content.py, Content): an entity keeps its id while its mod
is installed, on or off, and only ./restreet mod-remove frees them (forget_mod). Should an id still change (a record edited by hand,
the first game after an update), the card is copied to DATA/backups first.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os
import ntpath
import shutil
from pathlib import Path

import save_extension

PERSISTENT = {
    "card.ps2": "the save card (engine --memcard)",
    "card.ps2.lock": "the engine's lock on the card while a game runs",
    "card.backups": "the engine's copies of the card before it replaces it (engine/runtime/src/iop/sio2.cpp)",
    "card.restreet": "what the card's save has no room for: every player's stats, a block per mod (tools/save_extension.py)",
    "card.restreet.next": "the same while the card is written; a run that was killed leaves it for the next one (engine save_extension.cpp)",
    "backups": "card copies made before mods' ids change (below)",
    "states": "quick saves (engine quick_keys.inc)",
    "reports": "problem reports and their input recordings (F9)",
    "keys.ini": "keyboard and mouse mapping",
    "controllers.ini": "controller seats",
    "graphics.ini": "the Graphics page's choices",
    "mods": "installed mods",
    "mod-versions": "previous mod versions and recovery records",
    "install-operation.lock": "serializes play and installation changes",
    "mods.list": "mods turned on or off in the game's Mods page",
    "launcher.json": "the launcher's settings", "launcher.json.new": "the launcher's settings, while saved",
    "logs": "logs of the launcher, restreet and the game",
    "disc": "the extracted disc (again only from the ISO)",
    "game": "the game folder the engine is given (--game-dir)",
    "texture-dump": "textures recorded with --dump-textures",
    "bench": "results of restreet bench",
    "install.json": "what was prepared, from which fingerprints (tools/install_state.py)",
    "restreet.lock.json": "the exact runtime and mods of this install (restreet lock)",
    "mod-ids.json": "the ids mods' players, teams and stadiums were given",
    "runtime.json": "the runtime chosen in the launcher, its channel and pin, and archives' first-download hashes (tools/runtimes.py)",
}
REGENERABLE = {
    "build": "the translator, the translated game and the program (restreet build)",
    "layers": "menu layers and the modded layer (made before each game)",
    "cache": "converted mod assets and pack hashes",
    "live": "code compiled while playing, and the warm-up's record",
    "online": "the card copy of an online game (not kept)",
    "third_party": "downloaded compiler and libraries", "downloads": "downloaded archives",
    "texture-catalog": "restreet remaster's catalog", "texture-catalog-menus": "restreet remaster's catalog of the menus",
    "disc.new": "an extraction stopped half-way",
    "runtimes": "downloaded runtimes (releases and main commits, tools/runtimes.py) and their .staging; their builds are build/<id>",
}
BACKUPS_KEPT = 10


TEMPORARY = "tmp"  # tempfile folders of restreet sdk (shot, try), removed when it ends: regenerable


def reserved_name(name):
    """Match Windows device names on every host and supported Python version."""
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(name)
    from pathlib import PureWindowsPath
    return PureWindowsPath(name).is_reserved()


def kind(name: str) -> str | None:
    """"persistent", "regenerable", or None for a name no code writes."""
    if name in PERSISTENT: return "persistent"
    return "regenerable" if name in REGENERABLE or name.startswith(TEMPORARY) else None


def remove_regenerable(data: Path, rel: str) -> bool:
    """Deletes DATA/rel, only below a regenerable top-level name; True when something was removed."""
    top = Path(rel).parts[0]
    if kind(top) != "regenerable":
        raise ValueError(f"{rel} is not regenerable data; it is never removed")
    at = data / rel
    if at.is_dir() and not at.is_symlink(): shutil.rmtree(at); return True
    if at.exists() or at.is_symlink(): at.unlink(); return True
    return False


@contextlib.contextmanager
def install_operation(data: Path):
    """Serialize writes to the installation and hold the lock while a game uses it."""
    data.mkdir(parents=True, exist_ok=True)
    with (data / "install-operation.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise ValueError("ReStreet is playing, preparing a runtime, or changing mods. Finish that operation first.") from e
        yield


def write_json(path: Path, value) -> None:
    """Whole or not at all: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path):
    try: return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError): return None  # RecursionError: nested too deep


# --- the card and the mods' ids ---

def backup_card(data: Path, card: Path, now=None) -> Path | None:
    """Copies the card to DATA/backups/card-<UTC time>.ps2 and keeps the newest BACKUPS_KEPT; None without a card."""
    if not card.is_file(): return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    folder = data / "backups"; folder.mkdir(parents=True, exist_ok=True)
    at = folder / f"card-{now.strftime('%Y%m%dT%H%M%S%fZ')}.ps2"
    tmp = at.with_name(at.name + ".tmp")
    shutil.copyfile(card, tmp); os.replace(tmp, at)
    extension = card.with_suffix(".restreet")  # the save extension goes with its card
    if extension.is_file():
        shutil.copyfile(extension, tmp); os.replace(tmp, at.with_suffix(".restreet"))
    for old in sorted(folder.glob("card-*.ps2"))[:-BACKUPS_KEPT]:
        old.unlink(); old.with_suffix(".restreet").unlink(missing_ok=True)
    return at


def id_space(entity: str) -> str:
    """Which ids an entity's id is one of: a team's copy of a borrowed player ("squad:TEAM:SOURCE") is a player."""
    kind = entity.split(":")[0]
    return "player" if kind == "squad" else kind


def recorded_ids(data: Path) -> dict:
    """DATA/mod-ids.json's {mod: {"player:NAME": id, ...}}, by mod id (else folder): what mods' ids are made from."""
    value = read_json(data / "mod-ids.json")
    mods = value.get("mods") if isinstance(value, dict) else None
    return {m: v for m, v in mods.items() if isinstance(v, dict)} if isinstance(mods, dict) else {}


def id_changes(old: dict, new: dict) -> list[dict]:
    """{mod: {"player:NAME": id, ...}} before and now: each entity whose id moved, and each id that now names another entity."""
    changes, owner = [], {}
    for folder, ids in old.items():
        for entity, i in ids.items(): owner[(id_space(entity), i)] = (folder, entity)
    for folder, ids in sorted(new.items()):
        for entity, i in sorted(ids.items()):
            was = old.get(folder, {}).get(entity)
            if was is not None and was != i:
                changes.append({"mod": folder, "entity": entity, "was": was, "now": i})
            elif was is None and owner.get((id_space(entity), i), (folder, entity)) != (folder, entity):
                o = owner[(id_space(entity), i)]
                changes.append({"mod": folder, "entity": entity, "was": None, "now": i, "took_from": f"{o[0]}/{o[1]}"})
    return changes


def guard_card(data: Path, ids: dict, card: Path, aliases: dict | None = None) -> tuple[list[dict], Path | None]:
    """Before a game with mods: compares their ids with DATA/mod-ids.json, backs the card up when one changed, records the new ones.
    A mod keeps the ids of entities it no longer has (an older version's: a save may name them), and mods not in this build keep
    theirs (turned off, or their folder deleted by hand: only forget_mod frees them). aliases: {mod id: the folder its ids were
    recorded under before it had an id}; that record moves to the id."""
    path = data / "mod-ids.json"
    old = recorded_ids(data)
    aliases = {m: f for m, f in (aliases or {}).items() if f != m and f in old and m not in old}
    before = {**old, **{m: old[f] for m, f in aliases.items()}}
    changes = id_changes(before, ids)
    backup = backup_card(data, card) if changes else None
    taken = {(id_space(e), i) for v in ids.values() for e, i in v.items()}  # only a record edited by hand lets that happen
    mods = {f: {e: i for e, i in v.items() if f in ids or (id_space(e), i) not in taken} for f, v in old.items() if f not in aliases.values()}
    mods = {f: v for f, v in mods.items() if v}
    for m, v in ids.items():
        mods[m] = {**before.get(m, {}), **v}
    record = {"schema": 1, "mods": mods}
    if mods != old or not path.exists(): write_json(path, record)
    return changes, backup


def forget_mod(data: Path, mod: str, card: Path) -> tuple[dict, Path | None]:
    """An uninstalled mod's ids are free again: its record goes (the card is copied first, a save may still name them)."""
    old = recorded_ids(data)
    if mod not in old: return {}, None
    backup = backup_card(data, card)
    write_json(data / "mod-ids.json", {"schema": 1, "mods": {m: v for m, v in old.items() if m != mod}})
    save_extension.drop_mod(card.with_suffix(".restreet"), mod)  # its players' stats go with its ids
    return old[mod], backup


def save_keys(path: Path, ids: dict, versions: dict, values: dict | None = None) -> None:
    """PS2_SAVE_KEYS for the engine (engine/runtime/src/save_extension.cpp): who owns each player id in this build, so the save
    extension keeps a mod's players in the mod's block. ids: {mod: {"player:NAME": id, ...}}, versions: {mod: its version}, values: {mod: the keys of
    its menus' values that are saved}."""
    lines = [f"mod {save_extension.mod_name(m)} {v or ''}".rstrip() for m, v in sorted(versions.items())]
    for mod, entities in sorted(ids.items()):
        for entity, i in sorted(entities.items(), key=lambda e: e[1]):
            if id_space(entity) == "player": lines.append(f"player {i} {save_extension.mod_name(mod)} {entity}")
    for mod, keys in sorted((values or {}).items()): lines += [f"value {save_extension.mod_name(mod)} {key}" for key in keys]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(("\n".join(lines) + "\n").encode("utf-8")); os.replace(tmp, path)


def describe(changes: list[dict], backup: Path | None) -> str:
    first = changes[0]
    what = f"{first['mod']} {first['entity']} was id {first['was']}, now {first['now']}" if first["was"] is not None \
        else f"{first['mod']} {first['entity']} now has id {first['now']}, which was {first['took_from']}'s"
    more = f" (and {len(changes) - 1} more)" if len(changes) > 1 else ""
    saved = f"Your save card was copied to {backup} first" if backup else "There was no save card to copy"
    return (f"The mods' players, teams or stadiums have other ids than at the last game ({what}{more}): saved squads or seasons that use "
            f"them may now show other ones. {saved}; to go back, put that copy in place of card.ps2, and the .restreet file beside it in place of card.restreet.")
