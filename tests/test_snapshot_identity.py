"""What a quick save is made with (tools/snapshot_identity.py): the mod-set id, the label and PS2_STATE_IDENTITY, from the packs
restreet_mods.build merged. The engine's side, refusing a quick save made with other mods, is engine/tests/state_identity.cpp."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import restreet_mods, snapshot_identity, versions  # noqa: E402


class SnapshotIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.base = self.root / "base"
        self.base.mkdir()
        (self.base / "disc_manifest.tsv").write_text(
            "# ps2-disc-manifest v1\nTOTAL_SECTORS\t42\tLAYER1_START\t0\n"
            "FILE\t0\t10\t4\tDATA/A.BIN\t/immutable/base/A.BIN\n"
            "FILE\t0\t11\t3\tDATA/B.BIN\t/immutable/base/B.BIN\n")
        self.mods = self.root / "mods"
        self.mods.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def pack(self, folder, name, version, files):
        p = self.mods / folder
        (p / "files").mkdir(parents=True)
        (p / "mod.json").write_text(json.dumps({"name": name, "version": version, "priority": 1}))
        for rel, data in files.items():
            dest = p / "files" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return p

    def merged(self):
        packs = []
        restreet_mods.build(self.base, self.mods, self.root / "merged", packs_out=packs)
        return snapshot_identity.describe(packs)

    def test_no_mods(self):
        self.assertEqual(snapshot_identity.mod_set_id([]), "none")
        self.assertEqual(self.merged(), [])
        c = versions.components()
        self.assertEqual(snapshot_identity.env_value([]), f"engine={c['engine']};game={c['game']};mods=none;label=")

    def test_id_follows_ids_versions_and_content(self):
        p = self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        self.pack("pitches", "HD Pitches", "2.0", {"DATA/B.BIN": b"ok"})
        first = self.merged()
        self.assertEqual([d["id"] for d in sorted(first, key=lambda d: d["id"])], ["pitches", "street-team"])
        one = snapshot_identity.mod_set_id(first)
        self.assertRegex(one, r"^[0-9a-f]{64}$")
        self.assertEqual(snapshot_identity.mod_set_id(list(reversed(first))), one, "the order of the packs does not matter")
        self.assertEqual(snapshot_identity.mod_set_id(self.merged()), one, "the same packs give the same id")

        (p / "files/DATA/A.BIN").write_bytes(b"yo")  # same size, other bytes
        changed = snapshot_identity.mod_set_id(self.merged())
        self.assertNotEqual(changed, one, "a pack's content is part of the id")

        (p / "mod.json").write_text(json.dumps({"name": "Street Team", "version": "1.4.0", "priority": 1}))
        self.assertNotEqual(snapshot_identity.mod_set_id(self.merged()), changed, "a pack's version is part of the id")

        rows = [{"id": "a", "version": "1.0", "sha256": "0" * 64}]
        self.assertNotEqual(snapshot_identity.mod_set_id(rows), snapshot_identity.mod_set_id([dict(rows[0], id="b")]),
                            "a pack's id is part of the id")

    def test_pictures_are_left_out_of_the_content_hash(self):
        p = self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        before = snapshot_identity.pack_hash(p)
        (p / "textures").mkdir()
        (p / "textures/ball.png").write_bytes(b"picture")
        self.assertEqual(snapshot_identity.pack_hash(p), before, "pictures change nothing a quick save holds")
        (p / "textures/textures_index.tsv").write_text("# key_hex\twidth\theight\tmtime_ns\tsize_bytes\trel_path\n")
        self.assertNotEqual(snapshot_identity.pack_hash(p), before, "the picture index is kept")

    def test_switched_off_pack_is_not_in_the_set(self):
        self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        self.pack("pitches", "HD Pitches", "2.0", {"DATA/B.BIN": b"ok"})
        both = snapshot_identity.mod_set_id(self.merged())
        packs = []
        restreet_mods.build(self.base, self.mods, self.root / "merged", {"pitches"}, packs_out=packs)
        one = snapshot_identity.describe(packs)
        self.assertEqual([d["id"] for d in one], ["street-team"])
        self.assertNotEqual(snapshot_identity.mod_set_id(one), both)

    def test_picture_packs_are_not_in_the_set(self):
        game = self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        pictures = self.mods / "hd"; (pictures / "textures").mkdir(parents=True)
        rows = [{"folder": "street-team", "dir": game, "name": "Street Team", "version": "1.3.0", "files": {"DATA/A.BIN": game / "files/DATA/A.BIN"}, "content": None},
                {"folder": "hd", "dir": pictures, "name": "HD", "version": "2.0", "files": {}, "content": None, "rows": {1: ()}}]
        self.assertEqual([d["id"] for d in snapshot_identity.describe(rows)], ["street-team"])
        self.assertEqual(snapshot_identity.mod_set_id(snapshot_identity.describe(rows)), snapshot_identity.mod_set_id(snapshot_identity.describe(rows[:1])))
        rows[1]["content"] = {"players": {"zed": {}}}  # a content.json with something in it does change saves
        self.assertEqual([d["id"] for d in snapshot_identity.describe(rows)], ["street-team", "hd"])
        rows[1]["content"] = {}
        self.assertEqual(len(snapshot_identity.describe(rows)), 1)

    def test_hashes_are_kept_while_the_pack_is_unchanged(self):
        from unittest import mock
        p = self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        rows = [{"folder": "street-team", "dir": p, "name": "Street Team", "version": "1.3.0", "files": {"DATA/A.BIN": 1}, "content": None}]
        cache = self.root / "cache/pack-hashes.json"
        first = snapshot_identity.describe(rows, cache)
        self.assertEqual(json.loads(cache.read_text())["street-team"]["snapshot"], first[0]["sha256"])
        with mock.patch.object(snapshot_identity, "pack_hash", side_effect=AssertionError("read again")):
            self.assertEqual(snapshot_identity.describe(rows, cache), first)
        (p / "files/DATA/A.BIN").write_bytes(b"other bytes")
        self.assertNotEqual(snapshot_identity.describe(rows, cache), first)

    def test_env_value(self):
        self.pack("street-team", "Street Team", "1.3.0", {"DATA/A.BIN": b"hi"})
        self.pack("pitches", "HD\nPitches", "2.0", {"DATA/B.BIN": b"ok"})
        packs = self.merged()
        value = snapshot_identity.env_value(packs)
        m = re.fullmatch(r"engine=([^;]+);game=([^;]+);mods=([0-9a-f]{64});label=(.*)", value)
        self.assertIsNotNone(m, value)
        c = versions.components()
        self.assertEqual((m[1], m[2]), (c["engine"], c["game"]))
        self.assertEqual(m[3], snapshot_identity.mod_set_id(packs))
        self.assertEqual(m[4], "HD Pitches 2.0, Street Team 1.3.0", "the label is one line, for the engine's message")

    def test_the_ids_are_part_of_it(self):
        self.pack("a", "A", "1", {"DATA/A.BIN": b"hi"})
        packs = self.merged()
        mods = lambda ids: re.search(r"mods=([^;]*);", snapshot_identity.env_value(packs, ids=ids))[1]
        one = mods({"a": {"player:ANN": 616, "stadium:S": 101}})
        self.assertRegex(one, r"^[0-9a-f]{64}\+[0-9a-f]{16}$")
        self.assertEqual(mods({"a": {"stadium:S": 101, "player:ANN": 616}}), one, "their order does not matter")
        self.assertNotEqual(mods({"a": {"player:ANN": 617, "stadium:S": 101}}), one)
        self.assertEqual(mods({"a": {}}), snapshot_identity.mod_set_id(packs), "mods that add nobody")


if __name__ == "__main__":
    unittest.main()
