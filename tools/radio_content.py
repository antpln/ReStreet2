#!/usr/bin/env python3
"""Radio stations mods add (content.json "radios", docs/sdk.md, Radio stations), made the game's own way.

The game plays a station's tracks through its music system: xdbeatrax has a row per track (its station in f1, the text the game
shows while it plays), the music map (DATA/AUDIO/PATHSONG.MPF, tools/pathfinder.py) a song per track, and DATA/AUDIO/PRIME.MUS the
song's streams (tools/ea_audio.py). An added station is the game's station 4 and on; an added track:
  - its streams after PRIME.MUS's own (the file moves past the end of the disc, disc_layer.Layer.extend)
  - a song of the map made of them
  - a row of xdbeatrax: its track id, station, title, artist, album, and three numbers of its own in the table's side section (two
    "drop points", where the next song may come in, in seconds, and its tempo), bars before the DJ may talk, beats per bar
  - its id and the song's first node in memory (game/hooks.inc, radio_head), with how many tracks and stations are added
The Radio Stations screen and the pause menu's Audio Options list the stations after the game's four (tools/apt/edits/radio_stations.py):
the pause menu is in IG.VIV, which this changes; the Radio Stations screen is in FE.VIV, which tools/restreet_play.py builds.
"""
from __future__ import annotations

import struct
from pathlib import Path


import disc_layer
import pathfinder
import refpack

MAP, MUSIC, TABLE = "DATA/AUDIO/PATHSONG.MPF", "DATA/AUDIO/PRIME.MUS", "xdbeatrax"
PAUSE, PAUSE_INDEX, PAUSE_SCREEN = "DATA/APTANIMS/IG.VIV", "DATA/APTANIMS/IG.BH", "f_INGAME_i_AudioOptions"
GAME_STATIONS = 4               # 0..2 the game's, 3 the player's own list (EA Trax)
TRACK_IDS = range(200, 1000)    # the game's tracks are 0..73
ADDED = 0xA0000                 # game/hooks.inc: tracks, stations, then {track id, first node}
MAX_TRACKS = 120                # hooks.inc kRadioMax
ADDED_END = ADDED + 8 + 8 * MAX_TRACKS
MAX_STATION_TRACKS = 25         # the game's playlist holds 25 (0x10b680)
STATION_KEYS = {"name", "description", "tracks"}
TRACK_KEYS = {"file", "title", "artist", "album", "bpm"}
TITLE, SHORT_TITLE, ARTIST, ALBUM, LOAD = 2, 3, 4, 5, 11
DROP1, DROP2, BARS, TEMPO, BEATS = 6, 7, 8, 9, 10


def check(stations: dict, where: str = "radios") -> None:
    """The shape of content.json's radios: {key: {name, description, tracks: [{file, title, artist, album, bpm}]}}."""
    if not isinstance(stations, dict):
        raise ValueError(f"{where} holds {{station: {{name, description, tracks}}}}")
    for key, s in stations.items():
        at = f"{where} {key}"
        if not isinstance(s, dict) or set(s) - STATION_KEYS:
            raise ValueError(f"{at}: possible keys: {', '.join(sorted(STATION_KEYS))}")
        text(f"{at} name", s.get("name", key), 24)
        text(f"{at} description", s.get("description", ""), 120)
        tracks = s.get("tracks")
        if not isinstance(tracks, list) or not 1 <= len(tracks) <= MAX_STATION_TRACKS:
            raise ValueError(f"{at}: tracks is a list of 1 to {MAX_STATION_TRACKS} tracks")
        for n, t in enumerate(tracks, 1):
            if isinstance(t, str):
                t = {"file": t}
            if not isinstance(t, dict) or set(t) - TRACK_KEYS or "file" not in t:
                raise ValueError(f"{at} track {n}: a file name, or {{file, title, artist, album, bpm}}")
            for k, size in (("title", 60), ("artist", 60), ("album", 60)):
                if k in t:
                    text(f"{at} track {n} {k}", t[k], size)
            if "bpm" in t and (type(t["bpm"]) not in (int, float) or not 40 <= t["bpm"] <= 250):
                raise ValueError(f"{at} track {n}: bpm is a number from 40 to 250")


def text(where: str, value, size: int) -> str:
    if not isinstance(value, str) or len(value) > size or value.startswith("~") or any(ord(c) < 32 for c in value):
        raise ValueError(f"{where}: text of up to {size} characters (not starting with ~)")
    try:
        value.encode("latin-1")
    except UnicodeEncodeError:
        raise ValueError(f"{where}: {value!r} has characters the game's fonts do not have") from None
    return value


def tracks_of(station: dict) -> list[dict]:
    return [{"file": t} if isinstance(t, str) else t for t in station["tracks"]]


def encoded(cache, path: Path) -> list[tuple[bytes, int]]:
    """The song's streams (tools/ea_audio.py), once per file content (the mods cache)."""
    def build():
        import ea_audio  # here: it needs numpy, which building and playing without radio mods do not
        streams = ea_audio.encode_song(ea_audio.read_audio(path))
        return {f"{k:05d}": s for k, (s, _) in enumerate(streams)}, [ms for _, ms in streams]
    data, lengths = cache.convert([b"ea_audio 1", path.read_bytes()], build)
    return [(data[k], ms) for k, ms in zip(sorted(data), lengths)]


class Radios:
    """Collects the stations of every pack, then puts them in the layer (finish)."""

    def __init__(self):
        self.stations: list[tuple[str, dict, Path]] = []  # (pack/key, station, the pack's folder)

    def add(self, pack: str, radios: dict, folder: Path, pack_file) -> None:
        check(radios)
        for key, s in radios.items():
            for n, t in enumerate(tracks_of(s), 1):
                pack_file(f"radios {key} track {n}", t["file"])
            self.stations.append((f"{pack}/{key}", s, folder))

    def names(self) -> list[dict]:
        """For the Radio Stations screen: station 5 first."""
        return [{"name": s.get("name", key.rsplit("/", 1)[-1]), "description": s.get("description", "")} for key, s, _ in self.stations]

    def finish(self, layer, db, cache) -> list[str]:
        """Puts the tracks into the layer and the table; returns the memory lines (the runtime's --patches) for game/hooks.inc."""
        if not self.stations:
            return []
        count = sum(len(s["tracks"]) for _, s, _ in self.stations)
        if count > MAX_TRACKS:
            raise ValueError(f"radios: {count} tracks; mods may add {MAX_TRACKS} in all")
        music_map = pathfinder.Map(layer.read(MAP))
        start = (int(layer.rows[MUSIC][1][3]) + 2047) // 2048 * 2048  # where disc_layer.Layer.extend puts what follows the file
        tail = bytearray()
        table = db.table(TABLE)
        template = table.rows[0]
        added = []
        used = {r[0] for r in table.rows}
        ids = iter(i for i in TRACK_IDS if i not in used)
        for station, (key, s, folder) in enumerate(self.stations, GAME_STATIONS):
            for t in tracks_of(s):
                path = folder / t["file"]
                streams = []
                for data, ms in encoded(cache, path):
                    tail += bytes(-len(tail) % 0x80)
                    streams.append(((start + len(tail)) // 0x80, ms))
                    tail += data
                head = music_map.add_song(streams)
                track = next(ids)
                title = t.get("title", Path(t["file"]).stem[:60])
                row = list(template)
                row[0], row[1] = track, station
                for column, value in ((TITLE, title), (SHORT_TITLE, title), (ARTIST, t.get("artist", "")), (ALBUM, t.get("album", "")),
                                      (LOAD, title)):
                    row[column] = db.string(TABLE, value)
                floats = len(table.mid) // 4
                row[DROP1], row[DROP2], row[TEMPO] = floats, floats + 1, floats + 2
                row[BARS], row[BEATS] = 8, 4
                grow(table, struct.pack("<3f", 0.0, 0.0, float(t.get("bpm", 120))))
                table.rows.append(row)
                added.append((track, head))
        db.touched.add(TABLE)
        layer.replace(MAP, music_map.save(), may_move=True)
        layer.extend(MUSIC, bytes(tail))
        if PAUSE in layer.rows:
            pause_menu(layer, self.names())
        words = [len(added), len(self.stations)] + [w for pair in added for w in pair]
        return [f"1 {ADDED + 4 * i:x} 4 {w:x}" for i, w in enumerate(words)]


def grow(table, data: bytes) -> None:
    """More of the table's side section (its numbers), which the header's two section offsets after it follow."""
    header = bytearray(table.header)
    b, c = struct.unpack_from("<II", header, 12)
    struct.pack_into("<II", header, 12, b + len(data), c + len(data))
    table.header, table.mid = bytes(header), table.mid + data


def pause_menu(layer, names: list[dict]) -> None:
    """IG.VIV with the pause menu's radio choice listing the added stations (radio_stations.edit_pause)."""
    import sys
    apt = Path(__file__).resolve().parent / "apt"
    for d in (apt, apt / "edits"):
        if str(d) not in sys.path: sys.path.insert(0, str(d))
    from make_fe_override_layer import pack_big, read_big
    from movie import Movie
    import radio_stations
    viv, index = layer.read(PAUSE), layer.read(PAUSE_INDEX)
    member = f"{PAUSE_SCREEN}.big"
    off, size = next((o, n) for name, o, n in disc_layer.big_index(viv) if name == member)
    inner = refpack.decode(viv[off:off + size])
    members = {r["name"]: inner[r["off"]:r["off"] + r["size"]] for r in read_big(inner)}
    movie = Movie(members[f"{PAUSE_SCREEN}.apt"], members[f"{PAUSE_SCREEN}.const"])
    radio_stations.edit_pause(movie, names)
    members[f"{PAUSE_SCREEN}.apt"] = movie.save()
    unpacked = pack_big(inner, list(members.items()))
    viv, index = disc_layer.big_replace(viv, index, {member: (refpack.encode(unpacked, 128, 1028), len(unpacked))})
    layer.replace(PAUSE, viv, may_move=True)
    layer.replace(PAUSE_INDEX, index, may_move=True)
