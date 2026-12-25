#!/usr/bin/env python3
"""Merge validated loose-file mod packs into a ReStreet disc override layer.

Each mods/NAME contains mod.json (name, version, integer priority), files/ (game
paths relative to that root), and optionally textures/ (relative override names).
The output is a copy-on-write manifest layer: base files remain referenced in
place; only mod bytes are copied (pictures: linked where possible) into the new layer.
Names starting with a dot and folders ending in .off are skipped. Guide: docs/installing-mods.md.
Packs never overlap silently (overlaps(), docs/sdk.md "How mods stay apart"): two packs that change the same disc file, table cell,
memory or stadium place are refused unless the later one declares the earlier in "overrides" or "dependencies".

  restreet_mods.py MODS --check            say what is wrong with the packs, and what to do about it
  restreet_mods.py MODS --out LAYER        build the merged layer (the launcher does this)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disc_layer, menu_content, mod_content  # noqa: E402


INDEX = "textures_index.tsv"
OS_FILES = {"thumbs.db", "desktop.ini"}  # left behind by file managers, like names that start with a dot
ARCHIVES = {".zip", ".7z", ".rar", ".gz", ".xz", ".tar"}
EXAMPLES = {"name": "My pack", "version": "1.0"}
TEXTURE_SIZES = {1 << n for n in range(11)}
MAX_PNG_BYTES = 64 << 20  # gpu.cpp: decode_png_rgba_ps2
MAX_PICTURE_PIXELS = (28 - 4) << 20  # gpu.cpp: kDecodedOverrideWords - kTextWords
MAX_REL_BYTES = 700  # gpu.cpp reads 1023 bytes; the pack's folder name comes in front


def safe_rel(value: str) -> bool:
    if not value or "\\" in value or value.startswith("/") or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return False
    p = PurePosixPath(value)
    return all(x not in ("", ".", "..") for x in value.split("/")) and not re.match(r"^[A-Za-z]:", value)


def files_below(tree: Path, problem) -> dict[str, Path]:
    result = {}
    if tree.is_symlink() or (tree.exists() and not tree.is_dir()):
        problem(f"{tree.name} must be a real folder, not a file or symlink")
        return result
    for parent, dirs, names in os.walk(tree, followlinks=False):
        here = Path(parent)
        for name in sorted(dirs):
            if (here / name).is_symlink():
                problem(f"{(here / name).relative_to(tree.parent)}: symlink is not allowed; copy the folder itself into the pack")
        for name in sorted(names):
            q = here / name
            rel = q.relative_to(tree).as_posix()
            if name.startswith(".") or name.casefold() in OS_FILES:
                continue
            if q.is_symlink():
                problem(f"{tree.name}/{rel}: symlink is not allowed; copy the file itself into the pack")
            elif not q.is_file():
                problem(f"{tree.name}/{rel}: not a regular file")
            elif not safe_rel(rel):
                problem(f"{tree.name}/{rel!r}: unsafe file name (no backslashes or control characters)")
            else:
                result[rel] = q
    return result


def picture_problem(path: Path, width: int, height: int) -> str | None:
    """Why the runtime would ignore this picture (decode_png_rgba_ps2 and resolve_tex_override in gpu.cpp), or None."""
    with open(path, "rb") as f:
        head = f.read(33)
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - 12))
        tail = f.read(12)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR" or len(head) < 33:
        return "is not a PNG picture; export it as PNG (renaming another format is not enough)"
    if tail[4:8] != b"IEND":
        return "is cut short; export or copy it again"
    if size > MAX_PNG_BYTES:
        return f"is {size >> 20} MiB; the limit is {MAX_PNG_BYTES >> 20} MiB"
    w, h, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", head[16:29])
    if depth != 8 or colour not in (0, 2, 3, 4, 6):
        return f"has {depth} bits per channel; export it as 8-bit PNG"
    if interlace:
        return "is interlaced; export it without interlacing"
    if (w, h) not in [(width * k, height * k) for k in (1, 2, 4, 8)]:
        return f"is {w}x{h}; the texture is {width}x{height}, so use that size or exactly 2, 4 or 8 times it"
    if w * h > MAX_PICTURE_PIXELS:
        return f"is {w}x{h}, too large for the texture memory; use a smaller scale"
    return None


def texture_rows(textures: dict[str, Path], problem, warn) -> dict[int, tuple[int, int, str, Path]]:
    """Rows of textures/textures_index.tsv (the format PS2_TEX_DUMP writes): key -> width, height, path, file."""
    rows = {}
    pictures = {r for r in textures if r.lower().endswith(".png")}
    if not textures:
        return rows
    index = textures.get(INDEX)
    if index is None:
        problem(f"textures/ needs {INDEX}; copy it from the texture dump the pictures came from")
        return rows
    try:
        lines = index.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeError:
        problem(f"textures/{INDEX}: not UTF-8 text")
        return rows
    missing = 0
    for n, line in enumerate(lines, 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        where = f"textures/{INDEX} line {n}"
        try:
            key, width, height, rel = int(fields[0], 16), int(fields[1]), int(fields[2]), fields[5]
        except (ValueError, IndexError):
            problem(f"{where} is malformed: it needs six fields separated by tabs (key, width, height, time, size, picture)")
            continue
        if not safe_rel(rel):
            problem(f"{where}: unsafe picture path {rel!r}; use a path inside textures/ with forward slashes")
            continue
        if not 1 < key < 1 << 64:
            problem(f"{where}: {fields[0]} is not a texture key")
            continue
        if width not in TEXTURE_SIZES or height not in TEXTURE_SIZES:
            problem(f"{where}: {width}x{height} is not a texture size; keep the size from the dump, not the new picture's")
            continue
        if rel not in textures:
            missing += 1  # the dump's whole index is fine; only the pictures the pack has are used
            continue
        pictures.discard(rel)
        if key in rows and rows[key][2] != rel:
            problem(f"{where}: texture {key:016x} already has the picture {rows[key][2]}; keep one")
            continue
        if len(rel.encode()) > MAX_REL_BYTES:
            problem(f"{where}: the picture path is too long")
            continue
        why = picture_problem(textures[rel], width, height)
        if why:
            problem(f"textures/{rel} {why}")
            continue
        rows[key] = (width, height, rel, textures[rel])
    if missing:
        warn(f"textures/{INDEX} lists {missing} picture(s) the pack does not have; those textures stay as they are")
    if pictures:
        some = ", ".join(sorted(pictures)[:3])
        warn(f"{len(pictures)} picture(s) are not listed in {INDEX} and will not be used ({some}{', ...' if len(pictures) > 3 else ''})")
    return rows


def write_listing(listing: Path, rows: list[str]) -> None:
    """DATA/mods.list, whole or not at all: an empty list would turn every mod on."""
    tmp = listing.with_name(listing.name + ".tmp")
    tmp.write_text("".join(r + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, listing)


def switches(mods: Path, listing: Path) -> set[str]:
    """Folders of the mods that are switched off in the game's Mods page; the list (on, folder, title) is written again for it."""
    off = set()
    if listing.is_file():
        for line in listing.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) == 3 and parts[0] == "0":
                off.add(parts[1])
    rows = []
    for d in sorted(p for p in mods.iterdir() if (p / "mod.json").is_file() and not p.name.startswith(".") and not p.name.casefold().endswith(".off")):
        try:
            title = str(json.loads((d / "mod.json").read_text(encoding="utf-8-sig")).get("name", d.name))
        except (OSError, ValueError, AttributeError, RecursionError):
            title = d.name
        title = " ".join(title.encode("utf-8", "replace").decode("utf-8").split())  # one line, whatever the name holds
        rows.append(f"{0 if d.name in off else 1}\t{d.name}\t{title}")
    write_listing(listing, rows)
    return off


def identity(folder: str, meta) -> str:
    """The name a mod's ids are recorded under (DATA/mod-ids.json) and others declare it by: its id, else its folder without .off."""
    ident = meta.get("id") if isinstance(meta, dict) else None
    if isinstance(ident, str) and ident:
        return ident
    return folder[:-4] if folder.casefold().endswith(".off") else folder


def installed(mods: Path) -> dict[str, list[str]]:
    """Every installed mod, on or off: identity -> folders."""
    out = {}
    if mods.is_dir():
        for d in sorted(mods.iterdir()):
            if d.is_dir() and not d.name.startswith(".") and (d / "mod.json").is_file():
                try:
                    meta = json.loads((d / "mod.json").read_text(encoding="utf-8-sig"))
                except (OSError, ValueError, RecursionError):
                    meta = {}
                out.setdefault(identity(d.name, meta), []).append(d.name)
    return out


def declarations(meta: dict, problem) -> set[str]:
    """The mods this one may overlap: those it lists in overrides (a list of mod ids) or in dependencies."""
    over = meta.get("overrides", [])
    import mod_releases
    if not isinstance(over, list) or not all(mod_releases.valid_id(x) for x in over):
        problem('mod.json: overrides must list mod ids, such as "overrides": ["other.mod"]')
        over = []
    deps = meta.get("dependencies", {})
    return set(over) | (set(deps) if isinstance(deps, dict) else set())


def resources(p: dict) -> dict[str, dict]:
    """What a pack changes that another pack could change too: kind -> {resource: how to name it}."""
    c = p["content"] or {}
    out = {"file": {r.casefold(): f"files/{r}" for r in p["files"]},
           "texture": {k: f"texture {k:016x}" for k in p["rows"]},
           "cell": {}, "stadium place": {}, "memory": {}, "name": {}, "camera": {}, "place camera": {}}
    for view in (c.get("cameras") or {}):
        out["camera"][("view", view)] = f"the {view} camera"
    for venue in (c.get("venue_cameras") or {}):
        out["camera"][("stadium", venue)] = f"the camera of the stadium {venue}"
    out["menu"] = menu_content.resources(p["key"], c.get("menus"))
    for table, rows in (c.get("tables") or {}).items():
        for key, edits in (rows or {}).items():
            for column in (edits if isinstance(edits, dict) else {}):
                out["cell"][(table.casefold(), str(key), column)] = f"table {table} row {key} column {column}"
    for name, t in (c.get("stadiums") or {}).items():
        if isinstance(t.get("replaces"), str):
            if "camera" in t or "cameras" in t:
                out["place camera"][("stadium", t["replaces"])] = f"the camera of the stadium {t['replaces']}"
            out["stadium place"][t["replaces"]] = f"the stadium {t['replaces']} (replaces)"
        elif isinstance(t.get("name", name.upper()), str):
            out["name"][("stadium", mod_content.plain(t.get("name", name.upper())))] = f"the stadium name {t.get('name', name.upper())}"
    for name, t in (c.get("teams") or {}).items():
        if isinstance(t.get("name", name.upper()), str):
            out["name"][("team", mod_content.plain(t.get("name", name.upper())))] = f"the team name {t.get('name', name.upper())}"
    for name, q in (c.get("players") or {}).items():
        last = q.get("last_name", name.upper()); first = q.get("first_name", last)
        if isinstance(last, str) and isinstance(first, str):
            out["name"][("player", mod_content.plain(f"{first} {last}"))] = f"the player name {first} {last}"
    for kind in ("players", "teams", "stadiums"):
        for name in (c.get(kind) or {}):
            out["name"][(kind, "key", name)] = f"the {kind[:-1]} {name} (its key in content.json)"
    for m in c.get("memory") or []:
        try:
            at = int(m["address"], 0) if isinstance(m.get("address"), str) else m.get("address")
            size = m.get("bytes", 4)
            if type(at) is int and type(size) is int and size in (1, 2, 4):
                for a in range(at, at + size):
                    out["memory"][a] = f"memory {at:#x}"
        except (ValueError, TypeError):
            continue  # memory_lines says what is wrong with it
    return out


ALWAYS_APART = {"name"}  # two mods never add things of the same name, declared or not
WARN_ONLY = {"texture"}  # pictures do not reach saves: the later pack's picture is shown, and the overlap is a warning


def overlaps(packs: list[dict]) -> list[dict]:
    """Every pair of packs (in build order, lowest priority first) that change the same thing: {"level": "error"|"warning",
    "mods": [earlier folder, later folder], "kind", "resource", "text"}. Allowed without a word when the later pack names the earlier
    one in overrides or dependencies (it is made to go on top of it); never for names (ALWAYS_APART)."""
    out, res = [], [resources(p) for p in packs]
    for i, low in enumerate(packs):
        for j in range(i + 1, len(packs)):
            high = packs[j]
            declared = low["key"] in high["declares"]
            backwards = high["key"] in low["declares"] and not declared
            a, b = res[i], res[j]
            cameras = {**a["camera"], **a["place camera"]}.keys() & {**b["camera"], **b["place camera"]}.keys()
            for key in sorted(cameras & (a["camera"].keys() | b["camera"].keys())):  # mod_content takes one, declared or not
                what = (b["camera"].get(key) or b["place camera"][key])
                out.append({"level": "error", "mods": [low["folder"], high["folder"]], "kind": "camera", "resource": what,
                            "text": f"{high['folder']}: {what} is also set by {low['folder']}, and only one mod can; turn one of them off"})
            for kind in (k for k in a if k not in ("camera", "place camera")):
                shared = res[i][kind].keys() & res[j][kind].keys()
                if not shared or declared and kind not in ALWAYS_APART:
                    continue
                if kind in ALWAYS_APART:
                    for name in sorted(shared, key=str):
                        what = res[j][kind][name]
                        out.append({"level": "error", "mods": [low["folder"], high["folder"]], "kind": kind, "resource": what,
                                    "text": f"{high['folder']}: {what} is also used by {low['folder']}; rename it in one of them"})
                    continue
                first = sorted(shared, key=str)[0]
                what = res[j][kind][first] + (f" and {len(shared) - 1} more" if len(shared) > 1 else "")
                if kind == "memory":
                    what = f"memory {min(shared):#x}" + (f" to {max(shared):#x}" if len(shared) > 1 else "")
                if backwards:
                    hint = (f"{low['folder']} declares it goes on top of {high['folder']}, but {high['folder']} comes later (priority "
                            f"{high['priority']} against {low['priority']}); give {low['folder']} the higher priority")
                else:
                    hint = (f"{high['folder']} would win (priority {high['priority']} against {low['priority']}); if that is meant, "
                            f"its mod.json declares \"overrides\": [\"{low['key']}\"], otherwise turn one of them off")
                level = "warning" if kind in WARN_ONLY and not backwards else "error"
                out.append({"level": level, "mods": [low["folder"], high["folder"]], "kind": kind, "resource": what,
                            "text": f"{high['folder']}: {what} is also changed by {low['folder']}; {hint}"})
    return out


def enabled(mods: Path, listing: Path) -> list[str]:
    """The folders of the mods that are on (not .off, not switched off in DATA/mods.list), without writing anything."""
    off = set()
    if listing.is_file():
        off = {p[1] for p in (l.split("\t") for l in listing.read_text(encoding="utf-8", errors="replace").splitlines()) if len(p) == 3 and p[0] == "0"}
    return sorted(d.name for d in mods.iterdir() if (d / "mod.json").is_file() and not d.name.startswith(".")
                  and not d.name.casefold().endswith(".off") and d.name not in off) if mods.is_dir() else []


def conflicts(mods: Path, folders, focus) -> list[str]:
    """Why these installed folders cannot be on together, as far as it concerns one of focus: the overlaps refused and mods that are
    the same mod. Read from the packs alone (no disc): every way of turning mods on asks this first (restreet mod-switch, mod-add,
    lock import); play and validation with the disc find the rest (ids, names of the game's own)."""
    plain = lambda f: f[:-4] if f.casefold().endswith(".off") else f  # a folder turned off by its name is turned on as plain(f)
    focus = {plain(f) for f in focus}
    where = lambda f: mods / f if (mods / f).is_dir() or not (mods / f"{f}.off").is_dir() else mods / f"{f}.off"
    packs = load_packs(mods, None, None, selected=[where(plain(f)) for f in sorted(set(folders))])[0]
    out = [o["text"] for o in overlaps(packs) if o["level"] == "error" and focus & {plain(m) for m in o["mods"]}]
    for ident, same in installed(mods).items():
        if len(same) > 1 and focus & {plain(f) for f in same}:
            out.append(f"{same[1]}: it is the same mod as {same[0]} ({ident}); keep one of the two folders")
    return out


def load_packs(mods: Path, rows: dict | None, base: Path | None, skip=frozenset(), *, selected=None, standalone=False) -> tuple[list[dict], list[str], list[str]]:
    """Read every pack of a folder (or the one pack the folder is); returns packs, errors and warnings, none of them fatal here."""
    packs, errors, warnings = [], [], []
    if selected is not None:
        entries = list(selected)
        if len(set(d.name.casefold() for d in entries)) != len(entries):
            return [], ["selected packs must have distinct folder names"], []
    else:
        if not mods.is_dir():
            return packs, [f"mods folder does not exist: {mods}"], warnings
        entries = [mods] if (mods / "mod.json").exists() else sorted(mods.iterdir(), key=lambda p: p.name)
    import mod_releases
    import versions
    target = versions.load()
    mod_ids, manifests = {}, {}
    for directory in entries:
        label = directory.resolve().name
        problem = lambda text, label=label: errors.append(f"{label}: {text}")
        warn = lambda text, label=label: warnings.append(f"{label}: {text}")
        if selected is None and (label.startswith(".") or label.casefold().endswith(".off") or directory.name.casefold() in OS_FILES or label in skip):
            continue
        if directory.is_symlink():
            problem("symlink is not allowed; copy the pack folder itself")
            continue
        if not directory.is_dir():
            if selected is not None:
                problem(f"expected a pack folder at {directory}")
            else:
                warn("ignored: a pack is a folder" + ("; unpack this archive first" if directory.suffix.lower() in ARCHIVES else ""))
            continue
        before = len(errors)
        manifest = directory / "mod.json"
        meta = {}
        if manifest.is_symlink() or not manifest.is_file():
            inner = [d.name for d in directory.iterdir() if (d / "mod.json").is_file()]
            problem(f"missing mod.json; it is in the folder {inner[0]!r} inside, move that folder up" if inner else "missing mod.json")
        else:
            try:
                meta = json.loads(manifest.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError, RecursionError) as e:
                problem(f"mod.json is not valid JSON: {e}")
            else:
                if not isinstance(meta, dict):
                    problem("mod.json must be one {...} object")
                    meta = {}
                version = meta.get("sdk", 1)
                if type(version) is not int or not 1 <= version <= mod_content.SDK_VERSION:
                    problem(f"mod.json: sdk must be a supported integer version (1..{mod_content.SDK_VERSION}), got {version!r}")
                if "requires" in meta:
                    verdict, why = mod_releases.compatibility(meta, target)
                    if verdict == "incompatible":
                        problem(f"mod.json: {why}")
                if "id" in meta and not mod_releases.valid_id(meta["id"]):
                    problem("mod.json: id must be a portable lowercase identifier")
                ident = identity(label, meta)
                if ident in mod_ids:
                    problem(f"mod.json: {'id' if 'id' in meta else 'the mod'} {ident} already belongs to {mod_ids[ident]}; two packs are never the same mod")
                else:
                    mod_ids[ident] = label
                for field in ("name", "version"):
                    if not isinstance(meta.get(field), str) or not meta[field].strip():
                        problem(f'mod.json: {field} must be a non-empty string, such as "{field}": "{EXAMPLES[field]}"')
                if type(meta.get("priority")) is not int:
                    problem('mod.json: priority must be an integer without quotes, such as "priority": 50')
        manifests[label] = meta
        game = files_below(directory / "files", problem)
        textures = files_below(directory / "textures", problem)
        content = None
        if (directory / "content.json").is_symlink():
            problem("content.json: symlink is not allowed")
        elif (directory / "content.json").is_file():
            try:
                content = mod_content.read(directory / "content.json")
            except ValueError as e:
                problem(str(e))
        if not game and not textures and content is None and len(errors) == before:
            problem("pack contains no files; game files go in files/, pictures in textures/, teams and players in content.json")
        seen = {}
        for rel, src in game.items():
            key = rel.casefold()
            if key in seen:
                problem(f"files/{rel} and files/{seen[key]} are the same game file; keep one")
            seen[key] = rel
            if rows is None:
                continue
            if key not in rows:
                problem(f"files/{rel}: game path is absent from base layer manifest; use the same folders and name as on the disc")
                continue
            fields = rows[key][1]
            if Path(fields[5]).is_relative_to(base):
                problem(f"files/{rel} is already edited by the launcher and cannot be replaced whole")
            # The game's own tables hold each file's sector and size, so a file keeps both.
            elif src.stat().st_size > int(fields[3]):
                problem(f"files/{rel} is {src.stat().st_size} bytes, the original's {fields[3]} is the limit")
            elif os.path.isfile(fields[5]):
                with open(src, "rb") as new, open(fields[5], "rb") as old:
                    if new.read(4) != old.read(4):
                        warn(f"files/{rel} does not start like the original; check that it is the same kind of file")
        pictures = texture_rows(textures, problem, warn)
        if textures and not pictures and len(errors) == before:
            problem(f"no picture of textures/ is listed in {INDEX}")
        declares = declarations(meta, problem)
        packs.append({"dir": directory, "folder": label, "name": meta.get("name"), "version": meta.get("version"),
                      "priority": meta.get("priority"), "files": game, "rows": pictures, "content": content, "ok": len(errors) == before,
                      "key": identity(label, meta), "declares": declares})
    if selected is None and mods.is_dir() and not (mods / "mod.json").exists():  # also the mods turned off: their ids stay theirs
        for ident, folders in installed(mods).items():
            if len(folders) > 1 and sum(f in mod_ids.values() for f in folders) < 2:  # two loaded ones: said above
                errors.append(f"{folders[1]}: it is the same mod as {folders[0]} ({ident}); keep one of the two folders")
    errors.extend(mod_releases.check_links(manifests, standalone=standalone))
    good = [p for p in packs if p["ok"]]
    # Equal priority resolves by pack directory name: stable and reproducible.
    good.sort(key=lambda p: (p["priority"], p["folder"]))
    for o in overlaps(good):
        (errors if o["level"] == "error" else warnings).append(o["text"])
    return good, errors, warnings


def apply_content(base: Path, packs: list[dict], *, only_stadium=None, warnings=None, metrics=None, ids=None, record=None,
                  radios=None, saved=None, native_settings=False) -> tuple[disc_layer.Layer | None, list[str], list[str]]:
    """The layer with every pack's teams, players and table edits; its executable edits; what is wrong. ids gets the ids given to
    each mod's players, teams and stadiums (mod_content.Content.ids, by mod id or else folder); record is DATA/mod-ids.json's
    "mods", the ids they keep. radios gets the radio stations added, for the Radio Stations screen (radio_content.Radios.names); saved, the values of
    their menus that go with the save (menu_content.Menus.saved)."""
    if not any(p["content"] for p in packs):
        if not native_settings: return None, [], []
        layer = disc_layer.Layer(base)
        menus = menu_content.Menus(layer)
        menus.settings()
        menus.finish()
        return layer, layer.patches() + layer.boot_patches(), []
    layer, errors = disc_layer.Layer(base), []
    content = mod_content.Content(layer, record)
    if native_settings: content.menus.settings()
    for p in packs:
        if p["content"]:
            try:
                content.apply(p["folder"], p["content"], p["dir"], owner=p.get("key"), declared=p.get("declares", ()), alias=p["folder"])
            except ValueError as e:
                errors.append(f"{p['folder']}: content.json: {e}")
    if errors:
        return None, [], errors
    try:
        patches = content.finish(only_stadium)
        if metrics is not None:
            metrics.update(content.metrics, cache={"hits": content.cache.hits, "misses": content.cache.misses})
        if warnings is not None:
            warnings.extend(content.warnings)
        if ids is not None:
            ids.update(content.ids)
            if saved is not None: saved.update(content.saved)
        if radios is not None:
            radios.extend(content.radios.names())
    except ValueError as e:
        return None, [], [f"content.json: {e}"]
    for p in packs:
        clash = {r.upper() for r in p["files"]} & set(layer.changed)
        if clash:
            errors.append(f"{p['folder']}: files/{sorted(clash)[0]} is edited by a pack's content.json and cannot be replaced whole")
    return layer, patches, errors


def base_rows(base: Path) -> tuple[list[str], dict]:
    manifest_path = base / "disc_manifest.tsv"
    if not manifest_path.is_file():
        raise ValueError(f"base layer has no disc_manifest.tsv: {base}; start the game once first")
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    rows = {}
    for i, line in enumerate(lines):
        fields = line.split("\t")
        if fields[0] == "FILE":
            if len(fields) != 6:
                raise ValueError(f"invalid FILE row {i + 1} in base manifest")
            rows[fields[4].casefold()] = (i, fields)
    return lines, rows


def check(mods: Path, base: Path | None, *, skip=frozenset(), metrics=None, selected=None, standalone=False, record=None) -> dict:
    """Everything wrong with the packs, without building anything. record: as apply_content's."""
    rows = None
    if base:
        base = base.expanduser().resolve()
        rows = base_rows(base)[1]
    packs, errors, warnings = load_packs(mods.expanduser(), rows, base, skip, selected=selected, standalone=standalone)
    if base:
        errors += apply_content(base, packs, warnings=warnings, metrics=metrics, record=record)[2]
    return {"overlaps": overlaps(packs), "packs": [{"folder": p["folder"], "name": p["name"], "version": p["version"], "files": len(p["files"]),
                       "textures": len(p["rows"]),
                       "players": len((p["content"] or {}).get("players", {})), "teams": len((p["content"] or {}).get("teams", {})), "stadiums": len((p["content"] or {}).get("stadiums", {}))} for p in packs], "errors": errors, "warnings": warnings}


class PackErrors(ValueError):
    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


def build(base: Path, mods: Path, output: Path, skip=frozenset(), *, only_stadium=None, selected=None, metrics=None, packs_out=None, record=None, native_settings=False) -> dict:
    """Merge the packs into the layer `output`; returns the report. `packs_out`, a list, gets the packs merged (tools/snapshot_identity.py).
    record: DATA/mod-ids.json's "mods", the ids each mod's players, teams and stadiums keep (apply_content)."""
    base = base.resolve(); output = output.expanduser().absolute()
    if output.resolve() == base:
        raise ValueError("output must not be the base layer")
    lines, rows = base_rows(base)
    packs, errors, warnings = load_packs(mods, rows, base, skip, selected=selected)
    ids, radios, saved = {}, [], {}
    if not errors:
        layer, patches, errors = apply_content(base, packs, only_stadium=only_stadium if selected is not None else only_stadium or os.environ.get("RESTREET_ONLY_STADIUM"), warnings=warnings, metrics=metrics, ids=ids, record=record, radios=radios, saved=saved, native_settings=native_settings)
    if errors:
        raise PackErrors(errors)
    if packs_out is not None:
        packs_out.extend(packs)
    winners = {}
    texture_winners = {}
    for pack in packs:  # lowest priority first
        for rel, src in pack["files"].items():
            winners[rel.casefold()] = src
        for key, row in pack["rows"].items():
            texture_winners[key] = (pack["folder"], row)

    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{output.name}.stage-", dir=output.parent))
    try:
        (stage / "textures").mkdir()
        if layer:
            layer.write(stage, output)
            lines = (stage / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines()
        elif (base / "disc_meta.bin").is_file():
            shutil.copyfile(base / "disc_meta.bin", stage / "disc_meta.bin")
        if patches:
            (stage / "layer.patches").write_text("\n".join(patches) + "\n", encoding="ascii")
        for key, src in winners.items():
            idx, base_fields = rows[key]
            target_rel = base_fields[4]
            dest = stage / "files" / PurePosixPath(target_rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            with open(dest, "r+b") as f:
                f.truncate(int(base_fields[3]))  # zero padding up to the original size
            fields = list(base_fields); fields[5] = str(output / "files" / PurePosixPath(target_rel))
            lines[idx] = "\t".join(fields)
        index = ["# key_hex\twidth\theight\tmtime_ns\tsize_bytes\trel_path"]
        for key, (pack_dir, (width, height, rel, src)) in sorted(texture_winners.items()):
            dest = stage / "textures" / pack_dir / PurePosixPath(rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src, dest)  # a whole-game pack has thousands of pictures and is merged on every start
            except OSError:
                shutil.copyfile(src, dest)
            # A zero time makes the runtime treat the file as changed, so it is used.
            index.append(f"{key:016x}\t{width}\t{height}\t0\t{dest.stat().st_size}\t{pack_dir}/{rel}")
        if texture_winners:
            (stage / "textures" / INDEX).write_text("\n".join(index) + "\n", encoding="utf-8")
        (stage / "disc_manifest.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        report = {"packs": [{"name": p["name"], "version": p["version"], "priority": p["priority"]} for p in packs],
                  "game_overrides": len(winners), "texture_overrides": len(texture_winners), "warnings": warnings, "ids": ids, "radios": radios, "saved": saved,
                  "id_folders": {p["key"]: p["folder"] for p in packs if p["key"] in ids}}
        (stage / "mod-layer.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            if output.is_symlink() or not output.is_dir():
                raise ValueError(f"output exists and is not a directory: {output}")
            old = output.with_name(output.name + ".old")
            if old.exists():
                shutil.rmtree(old)
            os.replace(output, old)
            try:
                os.replace(stage, output)
            except BaseException:
                os.replace(old, output)
                raise
            shutil.rmtree(old)
        else:
            os.replace(stage, output)
        return report
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mods", type=Path, help="folder containing NAME/mod.json packs (with --check, one pack also works)")
    ap.add_argument("--base-layer", type=Path, help="existing layer directory (default: the launcher's)")
    ap.add_argument("--out", type=Path, help="merged output layer directory")
    ap.add_argument("--check", action="store_true", help="only report what is wrong with the packs, in words")
    args = ap.parse_args(argv)
    if args.base_layer is None:
        import paths  # the data folder, read only when needed: importing it may move the old one
        args.base_layer = paths.HOME / "layers" / "play"
    if bool(args.out) == args.check:
        ap.error("give either --out or --check")
    try:
        if args.check:
            r = check(args.mods, args.base_layer)
            for p in r["packs"]:
                print(f"ok       {p['folder']}: {p['name']} {p['version']}, {p['files']} file(s), {p['textures']} texture(s), "
                      f"{p['players']} player(s), {p['teams']} team(s), {p['stadiums']} stadium(s)")
            for text in r["warnings"]:
                print(f"warning  {text}")
            for text in r["errors"]:
                print(f"error    {text}")
            print(f"{len(r['packs'])} pack(s) ok, {len(r['errors'])} error(s), {len(r['warnings'])} warning(s)")
            return 1 if r["errors"] else 0
        print(json.dumps(build(args.base_layer.expanduser(), args.mods, args.out), sort_keys=True))
        return 0
    except (OSError, ValueError) as e:
        print(f"restreet_mods: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
