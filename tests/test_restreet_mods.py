#!/usr/bin/env python3
"""Synthetic tests for the ReStreet loose mod layer builder."""
import json
import struct
import sys
import zlib
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import restreet_mods  # noqa: E402


def png(w=8, h=8, depth=8, colour=6, interlace=0):
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = (b"\0" + bytes(w * 4)) * h
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colour, 0, 0, interlace))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


LOW, HIGH = png(), png(16, 16)


class ModLayerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "disc_manifest.tsv").write_text(
            "# ps2-disc-manifest v1\nTOTAL_SECTORS\t42\tLAYER1_START\t0\n"
            "FILE\t0\t10\t4\tDATA/A.BIN\t/immutable/base/A.BIN\n"
            "FILE\t0\t11\t3\tDATA/B.BIN\t/immutable/base/B.BIN\n"
            "FILE\t0\t12\t5\tDATA/C.BIN\t/immutable/base/C.BIN\n")
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.out = self.root / "merged"

    def tearDown(self):
        self.tmp.cleanup()

    def pack(self, folder, name, priority, files, textures=None):
        p = self.mods / folder
        (p / "files").mkdir(parents=True)
        (p / "mod.json").write_text(json.dumps({"name": name, "version": "1.0", "priority": priority}))
        for rel, data in files.items():
            dest = p / "files" / rel
            dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(data)
        for rel, data in (textures or {}).items():
            dest = p / "textures" / rel
            dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(data)
        return p

    def test_a_mods_name_never_damages_the_list_of_switches(self):
        """The list is one line per mod; before, a lone surrogate in a name emptied it and a line separator cut a row in two."""
        listing = self.root / "mods.list"
        for title in ("\ud800", "one\u2028two", "one\rtwo", "one\x85two", "one\ttwo\nthree"):
            with self.subTest(title=title):
                for folder in ("a", "b"):
                    if not (self.mods / folder).exists(): self.pack(folder, title, 1, {"DATA/A.BIN": b"hi"})
                (self.mods / "a/mod.json").write_text(json.dumps({"name": title, "version": "1.0", "priority": 1}))
                listing.write_text("0\tb\tB\n")
                self.assertEqual(restreet_mods.switches(self.mods, listing), {"b"})
                rows = [l.split("\t") for l in listing.read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r[:2] for r in rows], [["1", "a"], ["0", "b"]])
                self.assertEqual({len(r) for r in rows}, {3})
        self.assertEqual([p.name for p in self.root.glob("mods.list*")], ["mods.list"])

    def test_a_number_too_long_to_read_is_that_packs_error(self):
        self.pack("good", "Good", 1, {"DATA/A.BIN": b"hi"})
        p = self.pack("bad", "Bad", 1, {"DATA/B.BIN": b"hi"})
        (p / "mod.json").write_text('{"priority": ' + "9" * 5000 + "}")
        r = restreet_mods.check(self.mods, None)
        self.assertEqual([x["folder"] for x in r["packs"]], ["good"])
        self.assertTrue(any(e.startswith("bad: mod.json is not valid JSON") for e in r["errors"]), r["errors"])

    def test_size_limit_padding_and_launcher_files(self):
        p = self.pack("m", "M", 1, {"DATA/A.BIN": b"hi"})
        restreet_mods.build(self.base, self.mods, self.out)
        self.assertEqual((self.out / "files/DATA/A.BIN").read_bytes(), b"hi\0\0")
        (p / "files/DATA/A.BIN").write_bytes(b"too long")
        with self.assertRaisesRegex(ValueError, "limit"):
            restreet_mods.build(self.base, self.mods, self.out)
        (p / "files/DATA/A.BIN").write_bytes(b"hi")
        m = self.base / "disc_manifest.tsv"
        m.write_text(m.read_text().replace("/immutable/base/A.BIN", str(self.base.resolve() / "A.BIN")))
        with self.assertRaisesRegex(ValueError, "launcher"):
            restreet_mods.build(self.base, self.mods, self.out)

    def test_priority_conflict_and_texture_directory(self):
        self.pack("low", "Low", 1, {"DATA/A.BIN": b"low", "DATA/B.BIN": b"bee"}, {"shirt.png": LOW, "textures_index.tsv": b"# c\n00000000000000ab\t8\t8\t5\t6\tshirt.png\n"})
        high = self.pack("high", "High", 9, {"DATA/A.BIN": b"high"}, {"shirt.png": HIGH, "textures_index.tsv": b"ab\t8\t8\t5\t6\tshirt.png\n"})
        with self.assertRaisesRegex(ValueError, "files/DATA/A.BIN is also changed by low"):  # tests/test_mod_overlap.py
            restreet_mods.build(self.base, self.mods, self.out)
        (high / "mod.json").write_text(json.dumps({"name": "High", "version": "1.0", "priority": 9, "overrides": ["low"]}))
        report = restreet_mods.build(self.base, self.mods, self.out)
        self.assertEqual(report["game_overrides"], 2)
        self.assertEqual((self.out / "files/DATA/A.BIN").read_bytes(), b"high")
        self.assertEqual((self.out / "files/DATA/B.BIN").read_bytes(), b"bee")
        self.assertEqual((self.out / "textures/high/shirt.png").read_bytes(), HIGH)
        self.assertFalse((self.out / "textures/low").exists())
        self.assertIn(f"00000000000000ab\t8\t8\t0\t{len(HIGH)}\thigh/shirt.png", (self.out / "textures/textures_index.tsv").read_text())
        manifest = (self.out / "disc_manifest.tsv").read_text()
        self.assertIn(str(self.out / "files/DATA/A.BIN"), manifest)
        self.assertIn("/immutable/base/C.BIN", manifest)

    def test_traversal_rejected(self):
        self.assertFalse(restreet_mods.safe_rel("../escape.bin"))
        self.assertFalse(restreet_mods.safe_rel("DATA/../../escape.bin"))
        self.assertFalse(restreet_mods.safe_rel("/absolute.bin"))

    def test_missing_game_file_rejected(self):
        self.pack("bad", "Bad", 1, {"DATA/MISSING.BIN": b"x"})
        with self.assertRaisesRegex(ValueError, "absent from base layer"):
            restreet_mods.build(self.base, self.mods, self.out)

    def test_symlink_rejected(self):
        p = self.pack("link", "Link", 1, {})
        outside = self.root / "outside"; outside.write_bytes(b"x")
        (p / "files" / "linked").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlink"):
            restreet_mods.build(self.base, self.mods, self.out)

    def test_rebuild_is_idempotent(self):
        self.pack("one", "One", 2, {"DATA/A.BIN": b"same"}, {"a.png": LOW, "textures_index.tsv": b"cd\t8\t8\t0\t1\t" + "a.png".encode()})
        first = restreet_mods.build(self.base, self.mods, self.out)
        content1 = {p.relative_to(self.out).as_posix(): p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        second = restreet_mods.build(self.base, self.mods, self.out)
        content2 = {p.relative_to(self.out).as_posix(): p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(first, second)
        self.assertEqual(content1, content2)

    def check(self):
        return restreet_mods.check(self.mods, self.base)

    def test_pictures_the_game_would_ignore(self):
        row = b"ab\t8\t8\t0\t0\ta.png"
        p = self.pack("t", "T", 1, {}, {"a.png": LOW, restreet_mods.INDEX: row})
        for good in (LOW, HIGH, png(32, 32), png(64, 64), png(8, 8, colour=3)):
            (p / "textures/a.png").write_bytes(good)
            self.assertEqual(self.check()["errors"], [])
        for bad, word in ((png(8, 16), "2, 4 or 8 times"), (png(24, 24), "2, 4 or 8"), (png(depth=16), "8-bit"),
                          (png(interlace=1), "interlac"), (b"GIF89a" + bytes(40), "not a PNG"), (b"", "not a PNG"), (LOW[:-5], "cut short")):
            (p / "textures/a.png").write_bytes(bad)
            errors = self.check()["errors"]
            self.assertEqual(len(errors), 1); self.assertIn(word, errors[0])
        (p / "textures/a.png").write_bytes(LOW)
        for line, word in ((b"ab\t8\t8", "malformed"), (b"zz\t8\t8\t0\t0\ta.png", "malformed"), (b"0\t8\t8\t0\t0\ta.png", "not a texture key"),
                           (b"ab\t9\t8\t0\t0\ta.png", "not a texture size"), (b"ab\t8\t8\t0\t0\t../a.png", "unsafe"),
                           (b"ab\t8\t8\t0\t0\tother.png", "no picture of textures/")):
            (p / "textures" / restreet_mods.INDEX).write_bytes(line)
            errors = self.check()["errors"]
            self.assertEqual(len(errors), 1); self.assertIn(word, errors[0])

    def test_whole_dump_index_and_unlisted_pictures_only_warn(self):
        index = b"\xef\xbb\xbf# c\r\nab\t8\t8\t0\t0\ta.png\r\ncd\t8\t8\t0\t0\tnot-mine.png\r\n"
        self.pack("t", "T", 1, {}, {"a.png": LOW, "extra.png": LOW, restreet_mods.INDEX: index})
        r = restreet_mods.build(self.base, self.mods, self.out)
        self.assertEqual(r["texture_overrides"], 1)
        self.assertEqual(len(r["warnings"]), 2)

    def test_every_error_is_reported_and_nothing_is_built(self):
        self.pack("bad", "", 1, {"DATA/NOPE.BIN": b"x", "DATA/A.BIN": b"longer"})
        p = self.pack("quoted", "Q", "5", {"DATA/B.BIN": b"b", "DATA/b.bin": b"b"})
        self.pack("fine", "F", 1, {"DATA/C.BIN": b"c"})
        r = self.check()
        self.assertEqual([x["folder"] for x in r["packs"]], ["fine"])
        text = "\n".join(r["errors"])
        # On a case-insensitive file system (macOS by default) B.BIN and b.bin are one file, so there is no duplicate to report.
        both = len(list((p / "files/DATA").iterdir())) == 2
        for word in ("name must be", "absent from base", "limit", "without quotes", *(["same game file"] if both else [])):
            self.assertIn(word, text)
        with self.assertRaises(restreet_mods.PackErrors) as e:
            restreet_mods.build(self.base, self.mods, self.out)
        self.assertEqual(e.exception.errors, r["errors"]); self.assertFalse(self.out.exists())
        (p / "mod.json").write_text("{oops")
        self.assertIn("not valid JSON", "\n".join(self.check()["errors"]))

    def test_stray_entries_and_disabled_packs(self):
        self.pack("off.off", "", "x", {"DATA/NOPE.BIN": b"x"})
        self.pack("on", "On", 1, {"DATA/A.BIN": b"a", "DATA/.directory": b"k", "DATA/Thumbs.db": b"k"})
        (self.mods / ".directory").write_bytes(b"k"); (self.mods / "pack.zip").write_bytes(b"k")
        r = self.check()
        self.assertEqual(r["errors"], []); self.assertEqual(len(r["warnings"]), 1); self.assertIn("unpack", r["warnings"][0])
        (self.mods / "nested" / "inner").mkdir(parents=True); (self.mods / "nested/inner/mod.json").write_text("{}")
        self.assertIn("move that folder up", self.check()["errors"][0])

    def test_single_pack_header_warning_and_command(self):
        orig = self.root / "ORIG.BIN"; orig.write_bytes(b"BIGF")
        m = self.base / "disc_manifest.tsv"; m.write_text(m.read_text().replace("/immutable/base/A.BIN", str(orig)))
        p = self.pack("one", "One", 2, {"DATA/A.BIN": b"zip!"})
        r = restreet_mods.check(p, self.base)
        self.assertEqual(r["errors"], []); self.assertIn("same kind", r["warnings"][0])
        self.assertEqual(restreet_mods.main([str(p), "--check", "--base-layer", str(self.base)]), 0)
        (p / "files/DATA/A.BIN").write_bytes(b"too long")
        self.assertEqual(restreet_mods.main([str(p), "--check", "--base-layer", str(self.base)]), 1)


class Switches(unittest.TestCase):
    def test_switched_off_in_the_game(self):
        with tempfile.TemporaryDirectory() as td:
            mods, listing = Path(td, "mods"), Path(td, "mods.list")
            for n in ("a", "b", "c.off"):
                (mods / n).mkdir(parents=True); (mods / n / "mod.json").write_text(json.dumps({"name": f"Mod {n}", "version": "1", "priority": 1}))
            self.assertEqual(restreet_mods.switches(mods, listing), set())
            self.assertEqual(listing.read_text(), "1\ta\tMod a\n1\tb\tMod b\n")
            listing.write_text("1\ta\tMod a\n0\tb\tMod b\n0\tgone\tx\n")
            self.assertEqual(restreet_mods.switches(mods, listing), {"b", "gone"})
            self.assertEqual(listing.read_text(), "1\ta\tMod a\n0\tb\tMod b\n")
            errors = restreet_mods.load_packs(mods, None, None, {"b"})[1]  # (both are empty packs: an error each, if they are looked at)
            self.assertEqual([e.split(":")[0] for e in errors], ["a"])

if __name__ == "__main__":
    unittest.main()
