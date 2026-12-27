#!/usr/bin/env python3
"""Synthetic tests for radio stations mods add: the music streams, the music map and a pack's radios on a made-up disc."""
import json
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import disc_layer, ea_audio, game_db, pathfinder, radio_content, refpack, restreet_mods  # noqa: E402

HEAD, END, SEGMENT = pathfinder.HEAD_FLAGS, pathfinder.END_FLAGS, pathfinder.SEGMENT_FLAGS


def music_map(songs: list[int]) -> bytes:
    """A map laid out as the game's, with songs of this many segments (samples 0x100 apart, 2285 ms each)."""
    nodes, samples, parts = [], [], 0
    for count in songs:
        head = len(nodes)
        nodes.append(struct.pack("<IIIIHH", 0, HEAD, parts, 0, 0x7F00, head + 2))
        nodes.append(struct.pack("<IIII", 0xFFFF, END, parts + 1, 0))
        for k in range(count):
            samples.append((2 + 0x100 * len(samples), 2285))
            nodes.append(struct.pack("<IIIIHH", len(samples), SEGMENT, head | 0x04000000, 0, 0x7F00, head + 3 + k if k + 1 < count else head + 1))
        parts += 2
    index_at = 0x48
    data_at = index_at + (2 * len(nodes) + 3) // 4 * 4
    offsets, data = [], b""
    for n in nodes:
        offsets.append(data_at + len(data)); data += n
    event_index = data_at + len(data)
    events = event_index + 4
    routers = events + 32
    tracks = routers + 40
    track, info, sample_at = tracks + 8, tracks + 12, tracks + 32
    body = b"".join(struct.pack("<H", o // 4) for o in offsets).ljust(data_at - index_at, b"\0") + data
    body += struct.pack("<HH", events // 4, 0) + bytes(28) + struct.pack("<HH", 0, 0xFF) + b"waitnode".ljust(40, b"\0")
    body += struct.pack("<3I", track // 4, info // 4, info // 4) + bytes(20) + b"".join(struct.pack("<2I", *s) for s in samples)
    end = 0x48 + len(body)
    header = b"xDFP\x05\x01" + bytes(6) + bytes([0, 1, 1, 1, 0, 2]) + struct.pack("<H", len(nodes))
    header += struct.pack("<13I", index_at, data_at, event_index, events, routers, tracks, track, info, sample_at, end, 0, 0, 0)
    return header + body


def tone(path: Path, seconds: float, rate=44100, freq=440.0) -> None:
    t = np.arange(int(rate * seconds)) / rate
    x = (8000 * np.sin(2 * np.pi * freq * t)).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(x.tobytes())


class Streams(unittest.TestCase):
    def test_round_trip(self):
        t = np.arange(10000) / ea_audio.RATE
        pcm = np.stack([8000 * np.sin(2 * np.pi * 440 * t), 6000 * np.sin(2 * np.pi * 660 * t)], axis=1).astype(np.int16)
        stream = ea_audio.encode_stream(pcm)
        self.assertEqual(stream[:4], b"SCHl")
        self.assertEqual(stream[-8:], b"SCEl" + struct.pack("<I", 8))
        out = ea_audio.decode_stream(stream)[:len(pcm)].astype(float)
        noise = ((out - pcm) ** 2).sum()
        self.assertGreater(10 * np.log10((pcm.astype(float) ** 2).sum() / noise), 25)

    def test_song_is_split_like_the_games(self):
        pcm = np.zeros((ea_audio.STREAM_SAMPLES * 2 + 1000, 2), np.int16)
        self.assertEqual([ms for _, ms in ea_audio.encode_song(pcm)], [2286, 2286, 31])


class Map(unittest.TestCase):
    def test_unchanged_map_is_the_same_bytes(self):
        data = music_map([3, 2])
        m = pathfinder.Map(data)
        self.assertEqual(m.save(), data)
        self.assertEqual([(s.head, s.segments, s.ms) for s in m.songs()], [(0, [2, 3, 4], 6855), (5, [7, 8], 4570)])

    def test_added_song_and_moved_sections(self):
        m = pathfinder.Map(music_map([3, 2]))
        head = m.add_song([(0x5000, 1000), (0x5100, 500)])
        n = pathfinder.Map(m.save())
        self.assertEqual(head, 9)
        self.assertEqual([(s.head, s.segments, s.ms) for s in n.songs()][-1], (9, [11, 12], 1500))
        self.assertEqual(n.samples[-2:], [(0x5000, 1000), (0x5100, 500)])
        self.assertEqual(struct.unpack_from("<I", n.nodes[9], 8)[0], 4)  # the next part numbers
        self.assertEqual(struct.unpack_from("<I", n.nodes[10], 8)[0], 5)
        u = lambda at, f="<I": struct.unpack_from(f, n.d, at)[0]
        self.assertEqual(u(n.at[pathfinder.EVENT_INDEX], "<H") * 4, n.at[pathfinder.EVENTS])
        self.assertEqual([u(n.at[pathfinder.TRACKS] + 4 * k) * 4 for k in range(2)], [n.at[pathfinder.TRACK], n.at[pathfinder.TRACK_INFO]])
        self.assertEqual(u(n.at[pathfinder.TRACK]) * 4, n.at[pathfinder.TRACK_INFO])


def table(rows, floats):
    nf = len(rows[0])
    body = b"".join(struct.pack(f"<{nf}H", *r) for r in rows)
    body += bytes(-len(body) % 4)
    hdr = 24 + (nf + 15) // 16 * 4
    end = hdr + len(body)
    side = struct.pack(f"<{len(floats)}f", *floats)
    pool = b"Song\0Artist\0Album\0"
    return struct.pack("<6I", nf, len(rows), end, end + len(side), end + len(side), 0) + bytes(hdr - 24) + body + side + pool


class Screen(unittest.TestCase):
    def test_names_are_written_as_utf8(self):
        """What the game reads: a Latin-1 accent made it drop that letter and the ones after it."""
        apt = Path(__file__).resolve().parent.parent / "tools" / "apt"
        sys.path[:0] = [str(apt), str(apt / "edits")]
        import radio_stations

        class Movie:
            strings = []
            def append_string(self, s): self.strings.append(s.encode("latin-1")); return 0  # as movie.py writes it
        radio_stations.entries(Movie(), 0, 1, [{"name": "Caf\u00e9 FM", "description": "\u00c9t\u00e9"}])
        self.assertEqual([b.decode("utf-8") for b in Movie.strings], ["Caf\u00e9 FM", "\u00c9t\u00e9"])


class Pack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        data = table([[69, 2, 0, 0, 5, 12, 0, 1, 13, 2, 4, 0]], [4.8, 4.8, 148.0])
        packed = refpack.encode(data)
        name = b"xdbeatrax.adf"
        head = 16 + 9 + len(name)
        big = bytearray(head) + bytes(-head % 64)
        at = len(big)
        big += packed
        big[:head] = b"BIGF" + struct.pack("<I", len(big)) + struct.pack(">II", 1, head) + struct.pack(">II", at, len(packed)) + name + b"\0"
        bh = b"VivF" + struct.pack("<I", 0) + struct.pack(">II", 1, 0) + struct.pack(">IIII", at, len(packed), len(data), 0)
        bh += struct.pack(">IIII", len(big), 0, 0, 0)
        mpf = music_map([2])
        self.base = root / "base"; (self.base / "d").mkdir(parents=True)
        files = {"DATA/DATABASE/DB.BH": (10, bh), "DATA/DATABASE/DB.BIG": (20, bytes(big)), "DATA/AUDIO/PATHSONG.MPF": (40, mpf),
                 "DATA/AUDIO/PRIME.MUS": (60, bytes(3000))}
        rec = lambda name, start, size: bytes(2) + struct.pack("<I", start) + struct.pack(">I", start) + struct.pack("<I", size) \
            + struct.pack(">I", size) + bytes(15) + name
        meta, lines = b"", ["# x", "TOTAL_SECTORS\t100\tLAYER1_START\t0"]
        for path, (sector, blob) in files.items():
            short = path.rsplit("/", 1)[-1]
            (self.base / "d" / short).write_bytes(blob)
            meta += rec(short.encode() + b";1", sector, len(blob))
            lines.append(f"FILE\t0\t{sector}\t{len(blob)}\t{path}\td/{short}")
        (self.base / "disc_meta.bin").write_bytes(meta)
        (self.base / "disc_manifest.tsv").write_text("\n".join(lines) + "\n")
        self.mods = root / "mods"
        pack = self.mods / "r"; (pack / "music").mkdir(parents=True)
        (pack / "mod.json").write_text(json.dumps({"name": "r", "version": "1", "priority": 1}))
        tone(pack / "music" / "a.wav", 3.0)
        tone(pack / "music" / "b.wav", 1.0, rate=32000, freq=660)
        self.content = {"radios": {"one": {"name": "Radio One", "description": "Two tones.",
                                           "tracks": [{"file": "music/a.wav", "title": "A", "artist": "Tones", "album": "Sines", "bpm": 90},
                                                      "music/b.wav"]}}}
        (pack / "content.json").write_text(json.dumps(self.content))
        self.out = root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_station_is_the_games_own(self):
        report = restreet_mods.build(self.base, self.mods, self.out)
        self.assertEqual(report["radios"], [{"name": "Radio One", "description": "Two tones."}])
        layer = disc_layer.Layer(self.out)
        db = game_db.GameDB(layer)
        t = db.table("xdbeatrax")
        self.assertEqual([r[:2] for r in t.rows], [[69, 2], [200, 4], [201, 4]])
        self.assertEqual([t.string_at(t.rows[1][c]) for c in (2, 4, 5)], ["A", "Tones", "Sines"])
        self.assertEqual(t.string_at(t.rows[2][2]), "b")
        floats = struct.unpack(f"<{len(t.mid) // 4}f", t.mid)
        self.assertEqual([floats[t.rows[1][c]] for c in (6, 7, 9)], [0.0, 0.0, 90.0])
        self.assertEqual(floats[t.rows[2][9]], 120.0)

        rows = {l.split("\t")[4]: l.split("\t") for l in (self.out / "disc_manifest.tsv").read_text().splitlines() if l.startswith("FILE")}
        music, more = rows["DATA/AUDIO/PRIME.MUS"], rows["DATA/AUDIO/PRIME.MUS+"]
        self.assertGreaterEqual(int(music[2]), 100)  # past the end of the disc, its own bytes where they were
        self.assertEqual(int(more[2]), int(music[2]) + 2)  # the next sector after its 3000 bytes
        tail = Path(more[5]).read_bytes()
        songs = pathfinder.Map(layer.read("DATA/AUDIO/PATHSONG.MPF")).songs()
        self.assertEqual(len(songs), 3)
        m = pathfinder.Map(layer.read("DATA/AUDIO/PATHSONG.MPF"))
        first = m.samples[struct.unpack_from("<H", m.nodes[songs[1].segments[0]])[0] - 1]
        self.assertEqual(tail[first[0] * 0x80 - 4096:][:4], b"SCHl")
        self.assertEqual(sum(1 for _ in songs[1].segments), 2)  # 3 s: a whole stream and a short one

        patches = (self.out / "layer.patches").read_text().splitlines()
        heads = [s.head for s in songs[1:]]
        self.assertEqual(patches[-6:], [f"1 a0000 4 2", "1 a0004 4 1", "1 a0008 4 c8", f"1 a000c 4 {heads[0]:x}", "1 a0010 4 c9",
                                         f"1 a0014 4 {heads[1]:x}"])

    def test_bad_radios(self):
        for radios, words in (({"x": {"tracks": []}}, "1 to 25"), ({"x": {"tracks": ["music/a.wav"], "name": "~kX"}}, "not starting"),
                              ({"x": {"tracks": [{"file": "music/a.wav", "bpm": 900}]}}, "bpm"),
                              ({"x": {"tracks": ["music/none.wav"]}}, "no file")):
            (self.mods / "r" / "content.json").write_text(json.dumps({"radios": radios}))
            errors = restreet_mods.check(self.mods, self.base)["errors"]
            self.assertTrue(any(words in e for e in errors), (radios, errors))


if __name__ == "__main__":
    unittest.main()
