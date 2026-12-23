import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import save_extension as se  # noqa: E402

SAMPLE = Path(__file__).resolve().parent / "data" / "save-extension-sample.json"  # {"hex": the bytes of a file}: also read by engine/tests/save_extension.cpp


def sample_chunks():
    """The chunks of the sample file."""
    game = se.game_chunk(375, 0x1234ABCD, [se.Record("game:1", 1, (1, 2, 3, 4, 5, 6)), se.Record("id:700", 700, (0, 60, 61, 62, 63, 64))])
    mod = se.mod_chunk("pack.a", "1.2.0", [se.Record("player:ADA", 616, (3, 88, 90, 92, 40, 60)),
                                           se.Record("squad:CODERS:RONALDO", 617, (2, 1, 1, 1, 1, 1))],
                       [se.Chunk("FUTR", 1, b"later")])
    return [game, mod, se.Chunk("XTRA", 3, b"abc")]


class SaveExtension(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "card.restreet"

    def tearDown(self):
        self.dir.cleanup()

    def test_round_trip(self):
        game = se.game_chunk(375, 0x1234, [se.Record("game:1", 1, (1, 2, 3, 4, 5, 6))])
        mod = se.mod_chunk("pack.a", "1.2.0", [se.Record("player:ADA", 616, (0,) * 6)])
        se.write(self.path, [game, mod])
        back = se.read(self.path)
        self.assertEqual(back, [game, mod])
        self.assertEqual(se.parse_game(back[0]), (375, 0x1234, [se.Record("game:1", 1, (1, 2, 3, 4, 5, 6))], []))
        self.assertEqual(se.parse_mod(back[1]), ("pack.a", "1.2.0", [se.Record("player:ADA", 616, (0,) * 6)], []))

    def test_unknown_chunk_kept(self):
        se.write(self.path, sample_chunks())
        first = self.path.read_bytes()
        chunks = se.read(self.path)
        self.assertEqual(chunks[2], se.Chunk("XTRA", 3, b"abc"))
        self.assertEqual(se.parse_mod(chunks[1])[3], [se.Chunk("FUTR", 1, b"later")])
        se.write(self.path, chunks)
        self.assertEqual(self.path.read_bytes(), first)

    def test_layout(self):
        se.write(self.path, [se.Chunk("XTRA", 3, b"abc")])
        data = self.path.read_bytes()
        self.assertEqual(data[:4], b"RSX1")
        self.assertEqual(struct.unpack_from("<HHI", data, 4), (1, 1, zlib.crc32(data[12:])))
        self.assertEqual(data[12:], b"XTRA" + struct.pack("<HHI", 3, 0, 3) + b"abc\0")

    def test_bad_crc_refused(self):
        se.write(self.path, sample_chunks())
        data = bytearray(self.path.read_bytes())
        data[-1] ^= 1
        self.path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "CRC"):
            se.read(self.path)

    def test_every_cut_and_flipped_byte_is_a_value_error(self):
        se.write(self.path, sample_chunks())
        data = self.path.read_bytes()
        for n in range(len(data)):
            with self.subTest(cut=n), self.assertRaises(ValueError):
                self.path.write_bytes(data[:n])
                se.read(self.path)
            with self.subTest(flipped=n), self.assertRaises(ValueError):
                self.path.write_bytes(data[:n] + bytes([data[n] ^ 0x10]) + data[n + 1:])
                se.read(self.path)

    def test_a_write_that_fails_keeps_the_old_file(self):
        se.write(self.path, sample_chunks())
        before = self.path.read_bytes()
        for step in ("fsync", "replace"):
            with self.subTest(step), mock.patch.object(se.os, step, side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    se.drop_mod(self.path, "pack.a")
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual([p.name for p in self.path.parent.iterdir()], [self.path.name])

    def test_bad_magic_and_version_refused(self):
        se.write(self.path, [])
        data = bytearray(self.path.read_bytes())
        self.path.write_bytes(b"XXXX" + data[4:])
        with self.assertRaises(ValueError):
            se.read(self.path)
        data[4] = 2
        self.path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "version"):
            se.read(self.path)

    def test_drop_mod(self):
        se.write(self.path, [se.game_chunk(1, 0, []), se.mod_chunk("pack.a", "1", []), se.mod_chunk("pack.b", "2", [])])
        self.assertTrue(se.drop_mod(self.path, "pack.a"))
        chunks = se.read(self.path)
        self.assertEqual([c.tag for c in chunks], ["GAME", "MOD "])
        self.assertEqual(se.parse_mod(chunks[1])[0], "pack.b")
        self.assertFalse(se.drop_mod(self.path, "pack.a"))
        self.assertFalse(se.drop_mod(Path(self.dir.name) / "none.restreet", "pack.a"))

    def test_mods_with_alike_names_stay_apart(self):
        import data_layout
        names = ["Street Team", "Street_Team", "Street  Team", "Street%20Team", "Équipe"]
        self.assertEqual(len({se.mod_name(n) for n in names}), len(names))
        self.assertFalse([n for n in names if len(se.mod_name(n).split()) != 1])
        self.assertEqual(se.mod_name("pack.a"), "pack.a")
        keys = Path(self.dir.name) / "keys.txt"
        data_layout.save_keys(keys, {n: {"player:A B": 616 + i} for i, n in enumerate(names)}, {n: "1" for n in names})
        lines = keys.read_text(encoding="utf-8").splitlines()
        self.assertIn("player 616 Street%20Team player:A B", lines)
        self.assertIn("player 617 Street_Team player:A B", lines)
        se.write(self.path, [se.mod_chunk(se.mod_name(n), "1", []) for n in names])
        self.assertTrue(se.drop_mod(self.path, "Street Team"))
        self.assertEqual([se.parse_mod(c)[0] for c in se.read(self.path)], [se.mod_name(n) for n in names[1:]])

    def test_damaged_file_is_left_alone(self):
        se.write(self.path, sample_chunks())
        data = self.path.read_bytes()
        self.path.write_bytes(data[:-6])  # cut off
        with self.assertRaises(ValueError):
            se.read(self.path)
        self.assertFalse(se.drop_mod(self.path, "pack.a"))
        self.assertEqual(self.path.read_bytes(), data[:-6])
        body = bytearray(data[12:])
        struct.pack_into("<I", body, 12 + 8 + 12, 999)  # the GAME block's PLYR count: more records than there are
        self.path.write_bytes(data[:4] + struct.pack("<HHI", 1, 3, zlib.crc32(body)) + body)
        with self.assertRaises(ValueError):
            se.show(self.path)

    def test_records_crc(self):
        self.assertEqual(se.records_crc([(1, 2, 3, 4, 5, 6, 7)]), zlib.crc32(struct.pack("<7I", 1, 2, 3, 4, 5, 6, 7)))

    def test_sample_file(self):
        self.path.write_bytes(bytes.fromhex(json.loads(SAMPLE.read_text())["hex"]))  # write_sample() makes it
        self.assertEqual(se.read(self.path), sample_chunks())
        sample = self.path.read_bytes()
        se.write(self.path, sample_chunks())
        self.assertEqual(self.path.read_bytes(), sample)

    def test_show(self):
        se.write(self.path, sample_chunks())
        self.assertEqual(se.show(self.path), ["GAME count=375 crc=1234abcd players=2",
                                              "MOD pack.a 1.2.0 players=2 (+1 kept)",
                                              "XTRA v3 3 bytes (kept)"])

    def test_an_online_game_starts_without_the_last_ones_extension(self):
        import restreet_play
        with tempfile.TemporaryDirectory() as d:
            for image in (b"host", None):
                (Path(d) / "card.restreet").write_bytes(b"old")
                (Path(d) / "card.restreet.next").write_bytes(b"left by a game that was killed")
                card = restreet_play.online_card(Path(d), image)
                self.assertEqual({p.name: p.read_bytes() for p in Path(d).iterdir()}, {card.name: image} if image else {})


def write_sample():
    with tempfile.TemporaryDirectory() as d:
        se.write(Path(d) / "sample.restreet", sample_chunks())
        SAMPLE.write_text(json.dumps({"hex": (Path(d) / "sample.restreet").read_bytes().hex()}) + "\n")


if __name__ == "__main__":
    unittest.main()
