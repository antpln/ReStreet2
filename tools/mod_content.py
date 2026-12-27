#!/usr/bin/env python3
"""Teams, players and table edits that packs add to the game (content.json of a pack; docs/installing-mods.md).

{"players": {"steve": {"like": "RONALDO", "last_name": "STEVE", "number": 4, "position": "midfielder",
                       "stats": {"pace": 80, "shooting": 75, "skill": 70, "defence": 60, "strength": 65}, "height": 72,
                       "model": "models/steve.glb"}},
 "teams":   {"minecraft": {"like": "Brazil", "name": "MINECRAFT", "rating": 85, "players": ["steve", ... five], "flag": "flag.png"}},
 "stadiums": {"blocks": {"like": "westway", "name": "OVERWORLD", "country": "MINECRAFT", "model": "models/stadium.glb"}},
 "tables":  {"xdbrulesets": {"4": {"f1": 120}}}}

A new player or team starts as a copy of an existing one (`like`) and changes what it names. `tables` edits existing rows directly.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import mod_cache
import mod_camera

import disc_layer
import game_db
import menu_content
import radio_content
import refpack

SDK_VERSION = 2
STATS = {"pace": "rating_7", "shooting": "rating_8", "skill": "rating_9", "defence": "rating_10", "strength": "rating_11"}
POSITIONS = {"goalkeeper": 0, "defender": 1, "midfielder": 2, "forward": 3}
PLAYER_KEYS = {"like", "last_name", "first_name", "number", "position", "stats", "height", "stat_columns", "look_columns", "model", "shirt"}
TEAM_KEYS = {"like", "name", "rating", "players", "columns", "flag", "bench"}
STADIUM_KEYS = {"like", "replaces", "name", "country", "model", "files", "columns", "movers", "preview", "camera", "cameras"}
PLAYER_IDS = range(616, 800)  # free on the disc, below the game's own placeholder ids
TEAM_IDS = range(320, 500)  # from 500 the game means teams created by the player; up to 310 there are pictures by team id
VENUE_IDS = range(101, 133)  # from 999: pitches the player creates
VENUE_ROWS = (0x135BB8, 0x2A220000)  # how many venue rows the game looks at
VENUE_MAP = 0x8F010  # the runtime's list of added venues: how many, then {id, the venue whose place in the engine it takes}
MAX_TEAMS = 40
MENU_MEMORY = (0xB0000, 0xD2000)  # engine/runtime/include/ps2/menu_link.hpp and game/hooks.inc
RUNTIME_MEMORY = (0x8F000, 0x8F204)  # game/hooks.inc: the chosen pack venue, the list of added venues, the front-end screen
# Entities whose ids a save names: their kind in DATA/mod-ids.json ("squad:TEAM:SOURCE" is a team's own copy of a borrowed player)
ID_KINDS = {"player": "player", "squad": "player", "team": "team", "stadium": "stadium"}
ID_RANGES = {"player": PLAYER_IDS, "team": TEAM_IDS, "stadium": VENUE_IDS}


def id_kind(entity: str) -> str | None:
    return ID_KINDS.get(entity.split(":")[0])


def plain(text) -> str:
    """A name as the game's lists compare it: letters and digits, lowercase, without the "kCOUNTRY" of a text key."""
    return "".join(c for c in str(text).lower() if c.isalnum()).removeprefix("kcountry")
# Pictures named by team id: archive, member, names, shape taken from
FLAGS = (("DATA/APTANIMS/FEART.BIG", "teamflag.ssh", ("teamflag_",)), ("DATA/HUD/INGAME.BIG", "hudflags.ssh", ("hudflag_",)),
         ("DATA/HUD/INGAME.BIG", "pmflags.ssh", ("teamflag_",)), ("DATA/HUD/INGAME.BIG", "pgflags.ssh", ("team_r_", "team_")))
# The venue picker's pictures, named by venue id: the large view and the small globe (an added venue without them shows its base's view
# and the globe venue_99, a placeholder)
PREVIEWS = ("DATA/APTANIMS/FEART.BIG", (("venuelg.ssh", "venuelg_"), ("venue.ssh", "venue_")))
MODELS = "DATA/MODELS.BIG"
MODEL_IDS = range(4100, 9999)  # shirt numbers no table uses
PLAIN_LOOK = 40  # a player whose clothes are drawn in their own colours
# xdbplayer: models and textures of the three shirts (a model replaces the whole body), and the parts that are then left out
SHIRTS = {"f3": "f4", "f7": "f8", "f10": "f11"}
SHIRT_COLOURS = {"f5": 17, "f6": 17, "f9": 17, "f12": 17}
LEFT_OUT = ("f18", "f19", "f20", "f21", "f22", "f23", "f24", "f25", "f29", "f30", "f37", "f38", "f41", "f42")
SHIRT_MODEL = 370  # the shape custom shirts have; its picture covers the whole shirt
# Where the executable says how many teams the list has (tools/runtime/code-immediates.json makes the runtime read these words).
TEAM_LIST = {0x2E1EB4: 0x24020000, 0x2E1EB8: 0x26C40004, 0x2E1F1C: 0x2A440000}


def read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as e:  # also a number too long to read, or nested too deep
        raise ValueError(f"content.json is not valid JSON: {e}") from e
    if not isinstance(data, dict) or set(data) - {"players", "teams", "stadiums", "tables", "memory", "cameras", "venue_cameras", "radios", "menus"}:
        raise ValueError("content.json may have only players, teams, stadiums, cameras, venue_cameras, tables, memory, radios and menus")
    for name, part in data.items():
        if name == "memory":
            if not isinstance(part, list) or any(not isinstance(v, dict) for v in part):
                raise ValueError("content.json: memory holds a list of {address, bytes, value}")
            continue
        if name == "menus" and isinstance(part, dict):
            continue  # menu_content.Pack says what is wrong with it
        if not isinstance(part, dict) or any(not isinstance(v, dict) for v in part.values()):
            raise ValueError("content.json: players, teams, stadiums, cameras, venue_cameras, tables and radios each hold {name: {...}}")
    return data


CODE = (0x100000, 0x47B000)  # the game's program: compiled ahead, so changing it in memory does nothing


def memory_lines(entries: list) -> list[str]:
    """Lines for the engine's --patches: each value is written every frame."""
    out = []
    for n, m in enumerate(entries, 1):
        where = f"memory entry {n}"
        known(where, m, {"address", "bytes", "value", "why"})
        try:
            at = int(m["address"], 0) if isinstance(m.get("address"), str) else m["address"]
        except (KeyError, ValueError):
            raise ValueError(f"{where}: address is a number such as \"0x4c1234\"") from None
        size = m.get("bytes", 4)
        if type(size) is not int or size not in (1, 2, 4):
            raise ValueError(f"{where}: bytes is 1, 2 or 4")
        whole(f"{where} address", at, 0x80000, 0x1FFFFFC)
        if CODE[0] <= at < CODE[1]:
            raise ValueError(f"{where}: {at:#x} is program code; change game/code-edits.json instead (docs/sdk.md, Code)")
        if RUNTIME_MEMORY[0] <= at + size - 1 and at < RUNTIME_MEMORY[1]:
            raise ValueError(f"{where}: {at:#x} is memory ReStreet itself uses ({RUNTIME_MEMORY[0]:#x} to {RUNTIME_MEMORY[1] - 1:#x}, game/hooks.inc)")
        if MENU_MEMORY[0] <= at + size - 1 and at < MENU_MEMORY[1]:
            raise ValueError(f"{where}: {at:#x} is where mods' menus keep their values ({MENU_MEMORY[0]:#x} to {MENU_MEMORY[1] - 1:#x})")
        if CAMERA_TABLE <= at + size - 1 and at < CAMERA_TABLE + 16 + CAMERA_LIMIT * CAMERA_ROW.size:
            raise ValueError(f"{where}: {at:#x} is reserved for stadium cameras")
        if disc_layer.SPARE[0] <= at + size - 1 and at < disc_layer.SPARE[1]:
            raise ValueError(f"{where}: {at:#x} is reserved for the disc's file table")
        if radio_content.ADDED <= at + size - 1 and at < radio_content.ADDED_END:
            raise ValueError(f"{where}: {at:#x} is reserved for radio stations")
        if at % size:
            raise ValueError(f"{where}: {at:#x} is not a multiple of {size}")
        value = m.get("value")
        if isinstance(value, float):
            if not math.isfinite(value) or abs(value) > 3.402823466e38:
                raise ValueError(f"{where}: value must be a finite 32-bit float")
            value = struct.unpack("<I", struct.pack("<f", value))[0]
        out.append(f"1 {at:x} {size} {whole(f'{where} value', value, 0, (1 << 8 * size) - 1):x}")
    return out


def safe_name(name: str) -> bool:
    return bool(name) and "\\" not in name and not name.startswith("/") and all(x not in ("", ".", "..") for x in name.split("/"))


def whole(where: str, value, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{where}: {value!r} is not a whole number from {low} to {high}")
    return value


def known(where: str, entry: dict, keys: set[str]) -> None:
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be an object")
    for field in ("stat_columns", "look_columns", "columns", "movers"):
        if field in keys and field in entry and not isinstance(entry[field], dict):
            raise ValueError(f"{where}: {field} must be an object")
    if set(entry) - keys:
        raise ValueError(f"{where}: unknown {', '.join(sorted(set(entry) - keys))}; possible: {', '.join(sorted(keys))}")


# 0x8f300: count and SDK forced venue, followed at 0x8f310 by up to 48 seventeen-word rows.
# The runtime selects by picker id, before it substitutes the base venue for gameplay.
CAMERA_TABLE = 0x8F300
CAMERA_LIMIT = 48
CAMERA_ROW = struct.Struct("<II15f")
TRACKING_LIMITS = {"distance": (0.1, 1000), "distance_scale": (0.5, 2), "pitch": (0, 89), "fov": (1, 178)}


def tracking_camera(config):
    """Expand side/end defaults in the order used by stadium_tracking in hooks.inc."""
    import stadium_model

    names = {name for profiles in mod_camera.PROFILES.values() for name in profiles}
    known("stadium cameras", config, names | set(mod_camera.PROFILES))
    if not config:
        raise ValueError("stadium cameras: specify a view or profile")
    for name, options in config.items():
        where = f"stadium cameras.{name}"
        known(where, options, set(TRACKING_LIMITS))
        if not options or {"distance", "distance_scale"} <= options.keys():
            raise ValueError(f"{where}: supply settings with at most one of distance and distance_scale")
        for field, value in options.items():
            low, high = TRACKING_LIMITS[field]
            if type(value) not in (float, int) or not low <= value <= high:
                raise ValueError(f"{where}.{field} must be between {low} and {high}")

    params = [3]
    for view, profiles in mod_camera.PROFILES.items():
        for name in profiles:
            overrides = config.get(name, {})
            settings = config.get(view, {}) | overrides
            if "distance_scale" in overrides:
                settings.pop("distance", None)
            distance = (settings["distance"] * stadium_model.INCHES if "distance" in settings
                        else -settings.get("distance_scale", 0))
            pitch = math.radians(settings["pitch"]) if "pitch" in settings else -1
            params.extend((distance, pitch, mod_camera.game_fov(settings.get("fov", 0))))
    return tuple(params)


def stadium_camera(config, model):
    """Compile a named GLB view, fixed eye/target or tracking offset into the game's coordinate system."""
    import numpy as np
    import stadium_model

    def vector(value):
        if not isinstance(value, list) or len(value) != 3 or any(type(x) not in (int, float) for x in value):
            raise ValueError("camera vectors must be [x, y, z] in metres")
        if any(not -1e6 <= x <= 1e6 for x in value):
            raise ValueError("camera coordinates out of range")
        return np.asarray(value, float)

    if isinstance(config, str) and model is not None:
        from sdk_gltf import Gltf
        from sdk_stadium import camera_views
        cameras = camera_views(Gltf(model, load_buffers=False))
        if config not in cameras:
            raise ValueError(f"unknown camera {config!r}, available: {', '.join(cameras) or 'none'}")
        view = cameras[config]
        if view.projection["type"] != "perspective":
            raise ValueError("match cameras must be perspective, use orthographic for previews only")
        fov = math.degrees(view.projection["perspective"]["yfov"])
        eye, direction = view.eye, view.forward
        # The game's look-at calculation needs a nonzero horizontal direction.
        # At a pole the image up axis determines the heading.
        if np.linalg.norm(direction[[0, 2]]) < 1e-5:
            direction = direction - direction[1] * view.up * 1e-4
        right = np.cross(direction, [0, 1, 0])
        right /= np.linalg.norm(right)
        # Reflect the roll with the GLB X axis, just like the camera position.
        roll = -math.degrees(math.atan2(view.up @ right, view.up @ np.cross(right, direction)))
        target = eye + 10 * direction
        fixed = True
    else:
        fixed = isinstance(config, dict) and "offset" not in config
        known("camera", config, {"fov", "roll"} | ({"eye", "target"} if fixed else {"offset"}))
        eye = vector(config.get("eye" if fixed else "offset"))
        target = vector(config.get("target")) if fixed else np.zeros(3)
        fov = config.get("fov", 50)
        roll = config.get("roll", 0)

    if not np.isfinite([eye, target]).all() or np.max(np.abs([eye, target])) > 1e6:
        raise ValueError("camera coordinates out of range")
    if np.linalg.norm(eye - target) < 1e-5:
        raise ValueError("camera position and target must differ")
    if np.linalg.norm((eye - target)[[0, 2]]) < 1e-5:
        # Exactly vertical manual views have no heading. Use -Z as image up.
        eye[2] += abs(eye[1] - target[1]) * 1e-4
    if type(fov) not in (int, float) or not 1 <= fov <= 178:
        raise ValueError("camera fov must be in [1, 178] degrees")
    if type(roll) not in (int, float) or not -180 <= roll <= 180:
        raise ValueError("camera roll must be between -180 and 180 degrees")
    units = np.array([-1, 1, 1]) * stadium_model.INCHES
    return (1 if fixed else 2, *(eye * units), *(target * units), mod_camera.game_fov(fov), math.radians(roll))


def camera_patches(views, forced=0):
    """Encode the per-venue cameras as ordinary layer patches, also used by SDK shots."""
    if not views:
        return []
    if len(views) > CAMERA_LIMIT:
        raise ValueError(f"at most {CAMERA_LIMIT} stadium cameras")
    blob = struct.pack("<4I", len(views), forced, 0, 0)
    for venue, params in sorted(views.items()):
        blob += CAMERA_ROW.pack(venue, *params, *([0] * (16 - len(params))))
    return [f"1 {CAMERA_TABLE + i:x} 4 {struct.unpack_from('<I', blob, i)[0]:x}" for i in range(0, len(blob), 4)]


def venue_picture(path: Path):
    """The picker stretches its square texture across a landscape photo."""
    from PIL import Image, ImageOps
    with Image.open(path) as source:
        wide = ImageOps.fit(source.convert("RGB"), (456, 256), Image.Resampling.LANCZOS)
        return wide.resize((256, 256), Image.Resampling.LANCZOS)


class Content:
    """Applies packs' content.json to the tables, lowest priority first; a later pack may name an earlier one's players.

    Ids are sticky: record is DATA/mod-ids.json's {mod: {"player:NAME": id, ...}}. An entity keeps the id recorded for it; a new one
    takes the lowest id of its range that no table row and no recorded entity (of any mod, on or off) holds, so the order or choice of
    packs never moves an id. A range that is full is an error, never a reuse."""

    def __init__(self, layer, record: dict | None = None):
        self.layer, self.db = layer, game_db.GameDB(layer)
        self.record = {m: v for m, v in (record or {}).items() if isinstance(v, dict)}
        self.owner, self.aliases = "", {}  # the mod applied now (its id, else its folder), and {mod id: folder it was recorded under}
        self.given: dict[str, dict[int, str]] = {k: {} for k in ID_RANGES}  # ids given in this build: kind -> id -> "mod/entity"
        self.names: dict[tuple[str, str], str] = {}  # display names of added teams, players, stadiums -> "mod/entity"
        self.added: set[tuple[str, int]] = set()  # rows packs added (table, key): tables edits are for the game's own rows
        self.cache = mod_cache.Cache(layer.base)
        self.metrics = {"players": {}, "stadiums": {}}
        self.model_players = set()
        self.bones = None  # the game's skeleton, read when a model needs it
        self.players: dict[str, int] = {}
        self.pack_players: dict[str, list[int]] = {}  # new players by pack, in order
        self.teams: dict[str, int] = {}
        self.models: dict[str, bytes] = {}
        self.flags: dict[int, object] = {}
        self.cameras = {}
        self.stadium_cameras = {}
        self.base_cameras = {}
        self.previews: dict[int, object] = {}
        self.shirts: dict[Path, dict[str, int]] = {}
        self.stadiums: dict[str, int] = {}
        self.venue_bases = None
        self.warnings: list[str] = []
        self.venues: dict[int, int] = {}
        self.memory: list[str] = []
        self.player_owner: dict[str, str] = {}
        self.stadium_owner: dict[str, str] = {}
        self.replaced: dict[str, str] = {}  # base venue -> "mod/stadium:NAME" that took its place
        self.base_venues = None
        self.declared: set[str] = set()  # mods the mod applied now overrides or depends on (restreet_mods: overlaps)
        self.team_owner: dict[str, str] = {}
        self.base_players = self.base_teams = None
        self.folder = Path()
        self.radios = radio_content.Radios()
        self.menus, self.saved = menu_content.Menus(layer), {}  # saved: {mod: the keys of its menus' values that go with the save}
        self.ids: dict[str, dict[str, int]] = {}  # by mod (id, else folder): "player:NAME", "team:NAME", "stadium:NAME", "squad:TEAM:SOURCE" -> its id (saves name it)

    def existing_player(self, where: str, like) -> int:
        if type(like) not in (str, int):
            raise ValueError(f"{where}: expected a player name or id")
        if like in self.players:
            return self.players[like]
        db, stat = self.db, "xdbplayerstat"
        hits = [r[0] for r in db.table(stat).rows if like in (r[0], db.get(stat, r, "last_name"),
                f"{db.get(stat, r, 'first_name')} {db.get(stat, r, 'last_name')}")
                and r[0] < 800 and (type(like) is int or r[0] not in PLAYER_IDS) and db.find("xdbplayer", r[0])]  # from 800: placeholders
        if len(hits) != 1:
            raise ValueError(f"{where}: {like!r} names {len(hits)} players; use a last name, \"FIRST LAST\" or an id"
                             + (f" ({', '.join(map(str, hits))})" if hits else ""))
        return hits[0]

    def existing_team(self, where: str, like) -> int:
        if type(like) not in (str, int):
            raise ValueError(f"{where}: expected a team name or id")
        if like in self.teams:
            return self.teams[like]
        hits = [r[0] for r in self.db.table("xdbteams").rows if like == r[0] or plain(like) == plain(self.db.get("xdbteams", r, "country_key"))]
        if len(hits) != 1:
            raise ValueError(f"{where}: no team {like!r}")
        return hits[0]

    def named(self, kind: str, where: str, name) -> int:
        """The number menus call a team, stadium or player by."""
        if kind == "team": return self.existing_team(where, name)
        if kind == "player": return self.existing_player(where, name)
        if name in self.stadiums: return self.stadiums[name]
        hits = [r[1] for r in self.db.table("xdbvenues").rows if r[15] and r[1] < 100 and name in (r[1], self.db.get("xdbvenues", r, "file").removeprefix("stadium/").removesuffix(".big"))]
        if len(hits) != 1: raise ValueError(f"{where}: no stadium {name!r} (sdk list stadiums)")
        return hits[0]

    def recorded(self, entity: str):
        own = self.record.get(self.owner)
        if own is None and self.owner in self.aliases:
            own = self.record.get(self.aliases[self.owner])
        return (own or {}).get(entity)

    def allocate(self, entity: str, used: set[int]) -> int:
        """The id of entity ("player:NAME", ...) of the mod applied now: the recorded one, else the lowest free one (class doc)."""
        kind = id_kind(entity); ids = ID_RANGES[kind]
        where, said = f"{self.owner}/{entity}", entity.replace(":", " ", 1)
        if entity in self.ids.get(self.owner, {}):
            raise ValueError(f"{said}: the mod adds it twice")
        mine = self.recorded(entity)
        if kind == "stadium" and type(mine) is int and mine < ids[0]:
            mine = None  # it replaced one of the game's venues before: that id was never an added one
        if mine is not None:
            if type(mine) is not int or mine not in ids:
                raise ValueError(f"{said}: mod-ids.json gives it {mine!r}, outside the {kind} ids {ids[0]} to {ids[-1]}")
            if mine in self.given[kind]:
                raise ValueError(f"{said}: its id {mine} is also {self.given[kind][mine]}'s in mod-ids.json; remove one of the two mods")
            if mine in used:
                raise ValueError(f"{said}: its id {mine} (mod-ids.json) is one of the game's own {kind}s on this disc")
        else:
            held = {i for o, m in self.record.items() for e, i in m.items() if id_kind(e) == kind and type(i) is int}
            mine = next((i for i in ids if i not in used and i not in held and i not in self.given[kind]), None)
            if mine is None:
                raise ValueError(f"{said}: no free {kind} id is left ({ids[0]} to {ids[-1]}): {len(held & set(ids))} are kept for "
                                 f"installed mods (DATA/mod-ids.json, also mods turned off) and {len(self.given[kind])} are used now. "
                                 "Uninstall a mod you no longer use with ./restreet mod-remove FOLDER to free its ids")
        self.given[kind][mine] = where
        self.ids.setdefault(self.owner, {})[entity] = mine
        return mine

    def free(self, entity: str, table: str) -> int:
        return self.allocate(entity, {r[0] for r in self.db.table(table).rows})

    def add_row(self, table: str, like: int, key: int) -> list[int]:
        self.added.add((table.lower(), key))
        return self.db.add(table, like, key)

    def display_name(self, kind: str, text: str, where: str, base: set[str]) -> None:
        """Names the game shows are text keys when they start with ~; an added team, player or stadium has a name of its own."""
        if text.startswith("~"):
            raise ValueError(f"{where}: a name may not start with ~ (the game reads it as one of its own text keys)")
        key = (kind, plain(text))
        if key[1] in base:
            raise ValueError(f"{where}: the game already has a {kind} called {text}; choose another name")
        if key in self.names:
            raise ValueError(f"{where}: {self.names[key]} is also called {text}; choose another name")
        self.names[key] = f"{self.owner}/{where}"

    def add_player(self, pack: str, name: str, p: dict) -> None:
        where, db = f"player {name}", self.db
        # Older mixed packs supplied outfit and face overrides together. Keep the
        # player's inherited appearance when those assets cannot be imported.
        if {"top", "bottom"} <= p.keys() and all(isinstance(p[k], dict) and "model" in p[k] for k in ("top", "bottom")):
            legacy = {"top", "bottom", "face", "hair", "skin"} & p.keys()
            self.warnings.append(f"{pack}: {where} uses the base player's appearance for unsupported fields {', '.join(sorted(legacy))}")
            p = {k: v for k, v in p.items() if k not in legacy}
        known(where, p, PLAYER_KEYS)
        if name in self.players:
            raise ValueError(f"{where}: {self.player_owner[name]} already adds a player called {name}; rename one")
        like = self.existing_player(where, p.get("like"))
        key = self.free(f"player:{name}", "xdbplayerstat")
        row, look = self.add_row("xdbplayerstat", like, key), self.add_row("xdbplayer", like, key)
        if like in self.model_players:
            self.model_players.add(key)
        put = lambda column, value: db.set("xdbplayerstat", row, column, value)
        for column in ("last_name", "first_name"):
            text = p.get(column, p.get("last_name", name.upper()))
            if not isinstance(text, str) or not 0 < len(text) <= 20:
                raise ValueError(f"{where}: {column} must be 1 to 20 letters")
            put(column, text)
        stat = "xdbplayerstat"
        if self.base_players is None:
            self.base_players = {plain(f"{db.get(stat, r, 'first_name')} {db.get(stat, r, 'last_name')}") for r in db.table(stat).rows
                                 if r[0] < 800 and (stat.lower(), r[0]) not in self.added}
        self.display_name("player", f"{db.get(stat, row, 'first_name')} {db.get(stat, row, 'last_name')}", where, self.base_players)
        put("team_key", 999)
        if "number" in p:
            put("jersey_number", whole(f"{where} number", p["number"], 1, 99))
        if "position" in p:
            if not isinstance(p["position"], str) or p["position"] not in POSITIONS:
                raise ValueError(f"{where}: position is one of {', '.join(POSITIONS)}")
            put("position_class", POSITIONS[p["position"]])
        stats = p.get("stats", {})
        known(f"{where} stats", stats, set(STATS))
        for stat, value in stats.items():
            put(STATS[stat], whole(f"{where} {stat}", value, 0, 99))
        if "model" in p and "shirt" in p:
            raise ValueError(f"{where}: a player has a model or a shirt, not both")
        if "model" in p:
            self.model_players.add(key)
            self.add_model(where, key, look, p["model"], p.get("height", 72))
        if "shirt" in p:
            self.add_shirt(where, look, p["shirt"])
        if "height" in p:
            db.set("xdbplayer", look, "f62", whole(f"{where} height (inches)", p["height"], 30, 120))
        for column, value in p.get("stat_columns", {}).items():
            put(column, value)
        for column, value in p.get("look_columns", {}).items():
            db.set("xdbplayer", look, column, value)
        self.players[name] = key
        self.player_owner[name] = self.owner
        self.pack_players.setdefault(pack, []).append(key)

    def model_member(self, name: str) -> bytes:
        if not hasattr(self, "index"):
            self.big = self.layer.read(MODELS)
            self.index = {n: (o, s) for n, o, s in disc_layer.big_index(self.big)}
        at, size = self.index[name]
        data = self.big[at:at + size]
        return refpack.decode(data) if data[:2] == b"\x10\xfb" else data

    def pack_file(self, where: str, name) -> Path:
        if not isinstance(name, str) or not safe_name(name):
            raise ValueError(f"{where}: {name!r} must be a path inside the pack")
        path = self.folder / name
        if path.is_symlink() or not path.resolve().is_relative_to(self.folder.resolve()):
            raise ValueError(f"{where}: symlink is not allowed")
        if not path.is_file():
            raise ValueError(f"{where}: no file {name}")
        return path

    def add_previews(self) -> None:
        """Venue pictures for the picker, cut to the frayed edge of the game's own (number 0). The globe is the game's one of the same
        country, or else the picture itself."""
        from PIL import Image
        import ssh_decode
        import ssh_pack
        archive, members = PREVIEWS
        big = self.layer.read(archive)
        index = {n: (o, s) for n, o, s in disc_layer.big_index(big)}
        changed = {}
        for member, prefix in members:
            at, size = index[member]
            stored = big[at:at + size]
            packed = stored[:2] == b"\x10\xfb"
            ssh = refpack.decode(stored) if packed else stored
            names, entries = ssh_pack.names(ssh), ssh_decode.images(ssh)
            def picture_of(name):
                w, h, pixels = ssh_decode.decode_indexed8(ssh, entries[names.index(name)])
                return Image.frombytes("RGBA", (w, h), pixels)
            shape = picture_of(f"{prefix}0")
            w, h = shape.size
            new = {}
            if prefix == "venue_" and "venue_99" in names and any(v in VENUE_IDS for v in self.previews):
                # The small card uses a shared slot even for known countries.
                # Retain the game's graticule and paper texture, removing the
                # red country highlight so the card works for every venue.
                if "venue_7" in names:
                    import numpy as np
                    globe = np.array(picture_of("venue_7"))
                    red, green, _ = globe[..., :3].astype(int).transpose(2, 0, 1)
                    globe[red - green > 55, :3] = (149, 122, 85)
                    new["venue_99"] = Image.fromarray(globe)
                else:
                    new["venue_99"] = shape
            for venue, (picture, globe) in self.previews.items():
                if globe is not None and prefix == "venue_" and f"{prefix}{globe}" in names:
                    new[f"{prefix}{venue}"] = picture_of(f"{prefix}{globe}")
                    continue
                picture = picture.resize((w, h), Image.LANCZOS)
                picture.putalpha(shape.getchannel("A"))
                new[f"{prefix}{venue}"] = picture
            ssh = ssh_pack.add(ssh, new)
            changed[member] = refpack.encode(ssh) if packed else ssh
        self.layer.replace(archive, disc_layer.big_add(big, changed), may_move=True)

    @staticmethod
    def worn(pictures: list, size: tuple[int, int]):
        """The look the game's flags share, taken from them: paper creases and grain (each flag over its blur) and darker edges
        (the median of their blurred brightness). Returns a function that gives a picture that look: colours faded and yellowed too."""
        import numpy as np
        from PIL import Image
        w, h = size
        def blur(x, r):
            r = max(r, .5)
            k = np.exp(-.5 * (np.arange(-int(3 * r), int(3 * r) + 1) / r) ** 2); k /= k.sum()
            x = np.pad(x, len(k) // 2, mode="edge")
            x = np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 0, x)
            return np.apply_along_axis(lambda v: np.convolve(v, k, "valid"), 1, x)
        light = lambda a: a[..., :3] @ np.array([.299, .587, .114], np.float32)
        middle = (slice(h // 4, h - h // 4), slice(w // 4, w - w // 4))
        greys = [light(np.asarray(p.convert("RGB"), np.float32) / 255) for p in pictures]
        grain = np.mean([np.clip(g / np.maximum(blur(g, w / 40), .03), 0, 2) for g in greys], 0)
        edges = np.median([blur(g, w / 12) / max(float(np.median(g[middle])), .05) for g in greys], 0)
        edges = np.clip(edges / np.median(edges[middle]), 0, 1.2)
        def wear(picture):
            a = np.asarray(picture.convert("RGB").resize((w, h), Image.LANCZOS), np.float32) / 255
            g = light(a)[..., None]
            a = (g + (a - g) * .8) * .88 + .06
            a = a * np.array([1, .97, .9], np.float32) * (grain * edges)[..., None]
            return Image.fromarray((np.clip(a, 0, 1) * 255).round().astype(np.uint8), "RGB").convert("RGBA")
        return wear

    def add_flags(self) -> None:
        from PIL import Image
        import ssh_decode
        import ssh_pack
        changed: dict[str, dict] = {}
        for archive, member, prefixes in FLAGS:
            big = self.layer.read(archive)
            at, size = {n: (o, s) for n, o, s in disc_layer.big_index(big)}[member]
            stored = big[at:at + size]
            packed = stored[:2] == b"\x10\xfb"
            ssh = refpack.decode(stored) if packed else stored
            names, entries = ssh_pack.names(ssh), ssh_decode.images(ssh)
            new = {}
            for prefix in prefixes:
                w, h, pixels = ssh_decode.decode_indexed8(ssh, entries[names.index(f"{prefix}0")])
                shape = Image.frombytes("RGBA", (w, h), pixels).getchannel("A")  # rounded or frayed like the game's flags
                own = [ssh_decode.decode_indexed8(ssh, entries[i]) for i, n in enumerate(names)
                       if n.startswith(prefix) and n[len(prefix):].isdigit() and int(n[len(prefix):]) < TEAM_IDS[0]]
                wear = self.worn([Image.frombytes("RGBA", (w, h), p) for fw, fh, p in own if (fw, fh) == (w, h)], (w, h))
                for key, flag in self.flags.items():
                    if isinstance(flag, int):  # the flag of the team it is like
                        flag = f"{prefix}{flag}" if f"{prefix}{flag}" in names else f"{prefix}0"
                        picture = Image.frombytes("RGBA", (w, h), ssh_decode.decode_indexed8(ssh, entries[names.index(flag)])[2])
                    else:
                        picture = wear(flag)
                        picture.putalpha(shape)
                    new[f"{prefix}{key}"] = picture
            ssh = ssh_pack.add(ssh, new)
            changed.setdefault(archive, {})[member] = refpack.encode(ssh) if packed else ssh
        for archive, members in changed.items():
            self.layer.replace(archive, disc_layer.big_add(self.layer.read(archive), members), may_move=True)

    def shirt_number(self) -> int:
        return next(n for n in MODEL_IDS if f"tops{n:04d}.ssh" not in self.models)

    def add_shirt(self, where: str, look: list[int], name) -> None:
        path = self.pack_file(f"{where} shirt", name)
        from PIL import Image
        import mod_model
        try:
            picture = Image.open(path).convert("RGBA")
        except (OSError, ValueError) as e:
            raise ValueError(f"{where} shirt: {name} is not a picture ({e})") from e
        if name not in (known := self.shirts.setdefault(self.folder, {})):
            known[name] = number = self.shirt_number()
            frame = self.model_member(f"tops{SHIRT_MODEL:04d}.ssh")
            self.models[f"tops{number:04d}.ssh"] = refpack.encode(mod_model.texture_into(frame, b"detl", picture, Image.LANCZOS))
        for model, texture in SHIRTS.items():
            self.db.set("xdbplayer", look, model, SHIRT_MODEL)
            self.db.set("xdbplayer", look, texture, known[name])
        for column, value in SHIRT_COLOURS.items():
            self.db.set("xdbplayer", look, column, value)

    def add_model(self, where: str, key: int, look: list[int], name, height=72) -> None:
        """The player's whole body becomes one model, drawn as the shirt."""
        path = self.pack_file(f"{where} model", name)
        import mod_model
        number = self.shirt_number()
        try:
            if self.bones is None:
                import rig
                self.bones = rig.from_layer(self.layer)
            whole(f"{where} height (inches)", height, 30, 120)
            def convert():
                info = {}
                return mod_model.package(path, number, self.model_member, self.bones, height, metrics=info), info
            inputs = [b"body", path.read_bytes(), repr((self.bones, number, height)).encode(),
                      self.model_member(f"{mod_model.FRAME_STAR}.big"), self.model_member(f"{mod_model.FRAME_TOP}.ssh")]
            files, info = self.cache.convert(inputs, convert)
            self.models.update(files)
            self.metrics["players"][where.removeprefix("player ")] = info
        except (ValueError, KeyError, IndexError, TypeError, OSError, AttributeError, struct.error, OverflowError, ArithmeticError, RecursionError) as e:
            raise ValueError(f"{where}: {name}: {e}") from e
        look[1:] = self.db.find("xdbplayer", PLAIN_LOOK)[1:]
        for column in LEFT_OUT:
            self.db.set("xdbplayer", look, column, 0)
        for model, texture in SHIRTS.items():
            self.db.set("xdbplayer", look, model, number)
            self.db.set("xdbplayer", look, texture, number)
        for column, value in {**SHIRT_COLOURS, "f1": 0, "f2": 0}.items():
            self.db.set("xdbplayer", look, column, value)

    def add_team(self, pack: str, name: str, t: dict, *, auto_bench=()) -> None:
        where, db = f"team {name}", self.db
        known(where, t, TEAM_KEYS)
        if name in self.teams:
            raise ValueError(f"{where}: {self.team_owner[name]} already adds a team called {name}; rename one")
        if len(db.table("xdbteams").rows) >= MAX_TEAMS:
            raise ValueError(f"{where}: more than {MAX_TEAMS} teams")
        players = t.get("players")
        if not isinstance(players, list) or len(players) != 5:
            raise ValueError(f"{where}: players must list five players")
        keys = [self.existing_player(where, p) for p in players]
        like = self.existing_team(where, t.get("like"))
        if self.base_teams is None:
            self.base_teams = {plain(db.get("xdbteams", r, "country_key")) for r in db.table("xdbteams").rows if ("xdbteams", r[0]) not in self.added}
        key = self.free(f"team:{name}", "xdbteams")
        row = self.add_row("xdbteams", like, key)
        self.flags[key] = self.flags.get(like, like)
        put = lambda column, value: db.set("xdbteams", row, column, value)
        text = t.get("name", name.upper())
        if not isinstance(text, str) or not 0 < len(text) <= 20:
            raise ValueError(f"{where}: name must be 1 to 20 letters")
        self.display_name("team", text, where, self.base_teams)
        put("country_key", text)
        put("team_index", len(db.table("xdbteams").rows) - 1)
        if "rating" in t:
            put("f4", whole(f"{where} rating", t["rating"], 1, 99))
        bench = t.get("bench", [])
        if not isinstance(bench, list):
            raise ValueError(f"{where}: bench must be a list of player keys")
        roster = keys + [self.existing_player(where, p) for p in bench]
        # Squad places are local to a team. Borrowed players need their own rows
        # so their original team and any earlier packs keep their lineups.
        for i, source in enumerate(roster):
            player = db.find("xdbplayerstat", source)
            k = source
            if source not in self.players.values() or db.get("xdbplayerstat", player, "team_key") != 999:
                copy, n = f"squad:{name}:{source}", 2  # named by the player copied, so a roster's order does not move ids
                while copy in self.ids.get(self.owner, {}):
                    copy, n = f"squad:{name}:{source}#{n}", n + 1
                k = self.free(copy, "xdbplayerstat")
                player = self.add_row("xdbplayerstat", source, k)
                self.add_row("xdbplayer", source, k)
                if source in self.model_players:
                    self.model_players.add(k)
            db.set("xdbplayerstat", player, "team_key", key)
            if i < 5:
                keys[i] = k
                put(f"player_{i + 1}", k)
        for k in auto_bench:
            sub = db.find("xdbplayerstat", k)
            if db.get("xdbplayerstat", sub, "team_key") == 999:
                db.set("xdbplayerstat", sub, "team_key", key)
        # f12 to f15: the starting four (keeper first) as places in the squad, the players of this team in table order (England:
        # Robinson, Gerrard, Beckham, Rooney). Copied from the team it is like they point past a small squad: the menu shows
        # "undefined" and the match plays player 0 there.
        squad = [r[0] for r in db.table("xdbplayerstat").rows if db.get("xdbplayerstat", r, "team_key") == key]
        self.metrics.setdefault("teams", {})[name] = {"id": key, "players": keys, "squad": squad,
                                                    "custom_bodies": len(set(squad) & self.model_players)}

        for column, k in zip(("f12", "f13", "f14", "f15"), (keys[3], keys[0], keys[1], keys[2])):
            put(column, squad.index(k))
        if "flag" in t:
            path = self.pack_file(f"{where} flag", t["flag"])
            from PIL import Image
            try:
                self.flags[key] = Image.open(path).convert("RGBA")
            except (OSError, ValueError) as e:
                raise ValueError(f"{where} flag: {t['flag']} is not a picture ({e})") from e
        for column, value in t.get("columns", {}).items():
            put(column, value)
        self.teams[name] = key
        self.team_owner[name] = self.owner

    def load_venue_bases(self):
        # A replacement changes the file column. Keep the original template for
        # subsequent additions and the live row for higher-priority replacements.
        if self.venue_bases is None:
            rows = self.db.table("xdbvenues").rows
            file_of = lambda r: self.db.get("xdbvenues", r, "file").removeprefix("stadium/").removesuffix(".big")
            self.venue_bases = {file_of(r): (r.copy(), r) for r in rows if r[15] and r[1] < 100 and not file_of(r).startswith("custom")}

    def add_stadium(self, pack: str, name: str, t: dict) -> None:
        """A venue with its own archive: the scene (GLB) and name, and the light, walls and cameras of the venue it is like. It is added
        to the game's venues (like) or takes one's place (replaces)."""
        where, db = f"stadium {name}", self.db
        known(where, t, STADIUM_KEYS)
        if name in self.stadiums:
            raise ValueError(f"{where}: {self.stadium_owner[name]} already adds a stadium called {name}; rename one")
        if ("like" in t) == ("replaces" in t):
            raise ValueError(f"{where}: give either like (adds a stadium) or replaces")
        table = db.table("xdbvenues")
        self.load_venue_bases()
        kind = "like" if "like" in t else "replaces"
        if not isinstance(t[kind], str) or t[kind] not in self.venue_bases:
            raise ValueError(f"{where}: {kind} must be one of {', '.join(sorted(self.venue_bases))}")
        template, target = self.venue_bases[t[kind]]
        row = template if kind == "like" else target
        if kind == "replaces" and t[kind] in self.replaced:
            other = self.replaced[t[kind]].split("/")[0]
            if other == self.owner or other not in self.declared:
                raise ValueError(f"{where}: {self.replaced[t[kind]]} already replaces the stadium {t[kind]}; one stadium per place"
                                 + ("" if other == self.owner else f' (or declare "overrides": ["{other}"] in mod.json)'))
        base = f"DATA/STADIUM/{t[kind].upper()}"
        big, bh = self.layer.read(f"{base}.BIG"), self.layer.read(f"{base}.BH")
        (member, at, size), = disc_layer.big_index(big)
        files = t.get("files", {})
        if not isinstance(files, dict):
            raise ValueError(f"{where}: files holds {{name in the archive: path in the pack}}")
        extra = {n: self.pack_file(f"{where} files", p).read_bytes() for n, p in files.items()}
        path = self.pack_file(f"{where} model", t.get("model"))
        import stadium_model
        try:
            if "camera" in t and "cameras" in t:
                raise ValueError("choose either camera or cameras")
            camera = stadium_camera(t["camera"], path) if "camera" in t else None
            if "cameras" in t:
                camera = tracking_camera(t["cameras"])
            source = big[at:at + size]
            def convert():
                archive = refpack.decode(source)
                scene = stadium_model.package(archive, path, extra, *([t["movers"]] if "movers" in t else []))
                info = stadium_model.budget(archive, scene, path)
                return {"scene": refpack.encode(scene)}, info
            inputs = [b"stadium", source, path.read_bytes(), json.dumps([t.get("movers"), list(extra)]).encode(), *extra.values()]
            packed, info = self.cache.convert(inputs, convert)
            self.metrics["stadiums"][name] = dict(info, base=t[kind])
            for message in info.get("warnings", []):
                self.warnings.append(f"{pack}: {where}: {message}")
        except (ValueError, KeyError, IndexError, TypeError, OSError, AttributeError, struct.error, OverflowError, ArithmeticError, RecursionError) as e:
            raise ValueError(f"{where}: {t.get('model')}: {e}") from e
        number = len(self.stadiums) + 1
        new_big, new_bh = disc_layer.big_replace(big, bh, {member: (packed["scene"], info["archive_bytes"])})
        self.layer.add(f"DATA/STADIUM/CUSTOM{number}.BIG", new_big)
        self.layer.add(f"DATA/STADIUM/CUSTOM{number}.BH", new_bh)
        if kind == "like":
            venue = self.allocate(f"stadium:{name}", {r[1] for r in table.rows})
            self.venues[venue] = row[1]
            row = [max(r[0] for r in table.rows) + 1, venue, *row[2:]]
            # the game takes the first rows, as many as are visible
            table.rows.insert(max(i for i, r in enumerate(table.rows) if r[15]) + 1, row)
            db.set("xdbvenues", row, "name_key", f"kRTS_VENUE_MOD_{number}")
            db.set("xdbvenues", row, "price", 0)
            db.set("xdbvenues", row, "f14", 0)
            # f18: its place in the venue picker. Copied from the base, two venues share a place and the picker gives the base's row
            # for both (an added venue then plays as its base, or is missing from the list).
            db.set("xdbvenues", row, "f18", max(r[18] for r in table.rows if r is not row) + 1)
        put = lambda column, value: db.set("xdbvenues", row, column, value)
        for column, text in (("city_key", t.get("name", name.upper())), ("country_key", t.get("country", pack.upper()))):
            if not isinstance(text, str) or not 0 < len(text) <= 24:
                raise ValueError(f"{where}: name and country must be 1 to 24 letters")
            if text.startswith("~"):
                raise ValueError(f"{where}: a name may not start with ~ (the game reads it as one of its own text keys)")
            put(column, text)
        if kind == "like":
            if self.base_venues is None:
                self.base_venues = {plain(db.get("xdbvenues", r, "city_key")) for r in table.rows if r[1] not in self.venues}
            self.display_name("stadium", db.get("xdbvenues", row, "city_key"), where, self.base_venues)
        put("file", f"stadium/custom{number}.big")
        if "preview" in t:
            path = self.pack_file(f"{where} preview", t["preview"])
            try:
                picture = venue_picture(path)
            except (OSError, ValueError) as e:
                raise ValueError(f"{where} preview: {t['preview']} is not a picture ({e})") from e
            country = db.get("xdbvenues", row, "country_key").removeprefix("~kCOUNTRY_").replace("_", " ").upper()
            globes = {db.get("xdbvenues", r, "country_key").removeprefix("~kCOUNTRY_").replace("_", " ").upper(): r[1]
                      for r in table.rows if r[15] and r[1] < 100}
            self.previews[row[1]] = (picture, globes.get(country))
        for column, value in t.get("columns", {}).items():
            put(column, value)
        self.stadium_cameras.pop(row[1], None)
        if camera:
            self.stadium_cameras[row[1]] = camera
        self.stadiums[name] = number
        self.stadium_owner[name] = self.owner
        self.metrics["stadiums"][name].update(id=row[1], archive=number, added=kind == "like")
        if kind == "replaces":  # the game's own venue id: kept for the record, never given to an added stadium
            self.replaced[t[kind]] = f"{self.owner}/stadium:{name}"
            self.ids.setdefault(self.owner, {})[f"stadium:{name}"] = row[1]

    def apply(self, pack: str, data: dict, folder: Path = Path(), *, owner: str | None = None, declared=(), alias: str | None = None) -> None:
        """pack: the folder's name; owner: the mod's id (else the folder), under which its ids are recorded; declared: the mods it
        overrides or depends on; alias: the folder its ids were recorded under before it had an id."""
        self.folder, self.owner, self.declared = folder, owner or pack, set(declared)
        if alias and alias != self.owner and self.owner not in self.record:
            self.aliases[self.owner] = alias
        for name, p in data.get("players", {}).items():
            self.add_player(pack, name, p)
        teams = data.get("teams", {})
        # Preserve implicit substitutes on the first team without taking a later team's players.
        auto_bench = set()
        if teams and "bench" not in next(iter(teams.values())):
            auto_bench.update(self.pack_players.get(pack, ()))
            for t in teams.values():
                for field in ("players", "bench"):
                    if isinstance(t.get(field), list):
                        for ref in t[field]:
                            if type(ref) in (str, int):
                                auto_bench.discard(self.players.get(ref, ref))
        for name, t in teams.items():
            self.add_team(pack, name, t, auto_bench=auto_bench)
            auto_bench.clear()
        for name, t in data.get("stadiums", {}).items():
            self.add_stadium(pack, name, t)
        for name, config in data.get("venue_cameras", {}).items():
            self.load_venue_bases()
            if name not in self.venue_bases:
                raise ValueError(f"unknown venue {name}, choose from {', '.join(sorted(self.venue_bases))}")
            venue = self.venue_bases[name][0][1]
            if venue in self.base_cameras:
                raise ValueError(f"another pack already sets the camera for {name}")
            self.base_cameras[venue] = stadium_camera(config, None)
        cameras = data.get("cameras", {})
        known("cameras", cameras, {"side", "end"})
        for view, settings in cameras.items():
            limits = {"distance_scale": (0.5, 2), "pitch": (0, 89), "fov": (1, 178)}
            known(f"cameras.{view}", settings, set(limits))
            if not settings:
                raise ValueError(f"cameras.{view}: supply distance_scale, pitch or fov")
            for prop, value in settings.items():
                low, high = limits[prop]
                if type(value) not in (float, int) or not low <= value <= high:
                    raise ValueError(f"cameras.{view}.{prop} must be between {low} and {high}")
            if view in self.cameras:
                raise ValueError(f"another pack already sets the {view} camera")
            self.cameras[view] = settings
        self.memory += memory_lines(data.get("memory", []))
        if "radios" in data:
            self.radios.add(pack, data["radios"], folder, self.pack_file)
        if "menus" in data:
            self.menus.apply(owner or pack, data["menus"], declared, self.pack_file)
        for table, rows in data.get("tables", {}).items():
            for key, edits in rows.items():
                row = self.db.find(table, int(key)) if key.isdigit() else None
                if row is None or not isinstance(edits, dict):
                    raise ValueError(f"{table}: no row {key}")
                if (table.lower(), int(key)) in self.added:
                    raise ValueError(f"{table}: row {key} was added by a pack, and its id is given when the mods are put together; "
                                     "change an added player, team or stadium with its own columns in players, teams or stadiums")
                for column, value in edits.items():
                    self.db.set(table, row, column, value)

    def finish(self, only_stadium: str | None = None) -> list[str]:
        """Store the tables in the layer; returns executable edits ("place address bytes value", the runtime's --patches format)."""
        if self.cameras:
            self.layer.replace(mod_camera.ARCHIVE, mod_camera.camera_archive(self.layer.read(mod_camera.ARCHIVE), self.cameras))
        # SDK shots redirect the whole table only after every pack has resolved its base.
        if only_stadium:
            if only_stadium not in self.stadiums:
                raise ValueError(f"{only_stadium} is not a stadium of these mods ({', '.join(self.stadiums)})")
            for row in self.db.table("xdbvenues").rows:
                self.db.set("xdbvenues", row, "file", f"stadium/custom{self.stadiums[only_stadium]}.big")
        for i, r in enumerate(self.db.table("xdbteams").rows if self.teams else []):  # sticky ids need not come in table order: team_index is the row's place
            if r[0] in TEAM_IDS:
                self.db.set("xdbteams", r, "team_index", i)
        self.memory += self.radios.finish(self.layer, self.db, self.cache)
        self.db.save()
        self.menus.finish(self.named, lambda: [(r[0], self.db.get("xdbteams", r, "country_key")) for r in self.db.table("xdbteams").rows if r[0] < 500])
        if self.menus.sizes:
            self.metrics["menus"] = self.menus.sizes
        self.saved = self.menus.saved()
        if self.flags and all(archive in self.layer.rows for archive, _, _ in FLAGS):
            self.add_flags()
        if self.previews and PREVIEWS[0] in self.layer.rows:
            self.add_previews()
        if self.models:
            self.layer.replace(MODELS, disc_layer.big_add(self.big, self.models), may_move=True)
        teams = [f"0 {at:x} 4 {word + len(self.db.table('xdbteams').rows):x}" for at, word in TEAM_LIST.items()] if self.teams else []
        if self.venues:
            rows = len(self.db.table("xdbvenues").rows)
            words = [len(self.venues), *(w for pair in self.venues.items() for w in pair)]
            teams.append(f"0 {VENUE_ROWS[0]:x} 4 {VENUE_ROWS[1] + rows:x}")
            teams += [f"1 {VENUE_MAP + 4 * i:x} 4 {w:x}" for i, w in enumerate(words)]
        forced = self.metrics["stadiums"][only_stadium]["id"] if only_stadium else 0
        views = self.base_cameras.copy()
        for venue, params in self.stadium_cameras.items():
            if venue in views:
                raise ValueError(f"venue {venue} has both a replacement camera and a venue_cameras entry")
            views[venue] = params
        return teams + self.layer.patches() + self.layer.boot_patches() + camera_patches(views, forced) + self.memory


def main(argv=None):
    """Write the picture custom shirts start from (the game's own art: do not share it)."""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("out", type=Path, help="PNG to write")
    import paths
    ap.add_argument("--layer", type=Path, default=paths.HOME / "layers" / "play")
    a = ap.parse_args(argv)
    from PIL import Image
    import ssh_decode
    ssh = Content(disc_layer.Layer(a.layer.expanduser())).model_member(f"tops{SHIRT_MODEL:04d}.ssh")
    w, h, pixels = ssh_decode.decode_indexed8(ssh, next(e for e in ssh_decode.images(ssh) if e["name"] == "detl"))
    Image.frombytes("RGBA", (w, h), pixels).save(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
