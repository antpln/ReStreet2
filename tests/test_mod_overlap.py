"""Mods never overlap (docs/sdk.md, "How mods stay apart"): ids are sticky (DATA/mod-ids.json), two packs that change the same thing are
refused unless the later declares the earlier, names are never shared, and what the game keeps for itself is refused. Synthetic game
tables (tests/test_mod_content.py) and a temporary data folder only."""
import json, os, shutil, struct, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import data_layout, disc_layer, game_db, mod_content, refpack, restreet_mods, xdb_codec, xdb_team_index  # noqa: E402
from tests import test_mod_content  # noqa: E402  (its synthetic game tables)


class Ids(unittest.TestCase):
    """Players, teams and stadiums keep their ids whatever else is on, in whatever order."""
    setUp = test_mod_content.Content.setUp
    tearDown = test_mod_content.Content.tearDown

    def pack(self, folder, priority=1, players=(), teams=None, **meta):
        p = self.mods / folder; p.mkdir(parents=True, exist_ok=True)
        (p / "mod.json").write_text(json.dumps({"name": folder, "version": "1", "priority": priority, **meta}))
        content = {"players": {n: {"like": "ALPHA", "last_name": n.upper()} for n in players}}
        if teams:
            content["teams"] = teams
        (p / "content.json").write_text(json.dumps(content))
        return p

    def play(self, off=()):
        """What a game start does: build with the record, then record (restreet_play.py)."""
        data = self.root / "data"; data.mkdir(exist_ok=True)
        report = restreet_mods.build(self.base, self.mods, self.out, set(off), record=data_layout.recorded_ids(data))
        changes, _ = data_layout.guard_card(data, report["ids"], data / "card.ps2", report["id_folders"])
        self.assertEqual(changes, [], "a sticky id moved")
        return report["ids"]

    def test_disable_then_enable_another_keeps_ids_apart(self):
        self.pack("a", 1, ["ann"]); self.pack("b", 2, ["bob"])
        self.assertEqual(self.play(), {"a": {"player:ann": 616}, "b": {"player:bob": 617}})
        self.pack("c", 3, ["cy"])
        ids = self.play(off={"a"})
        self.assertEqual(ids["b"], {"player:bob": 617})
        self.assertEqual(ids["c"], {"player:cy": 618})  # not a's 616: a is off, not uninstalled
        self.assertEqual(data_layout.recorded_ids(self.root / "data")["a"], {"player:ann": 616})
        self.assertEqual(self.play()["a"], {"player:ann": 616})  # a back on: the same player

    def test_reorder_moves_no_id(self):
        self.pack("a", 1, ["ann"]); self.pack("b", 2, ["bob"])
        before = self.play()
        self.pack("a", 9, ["ann"])  # a now goes after b
        self.assertEqual(self.play(), before)
        db = game_db.GameDB(disc_layer.Layer(self.out))
        self.assertEqual([r[0] for r in db.table("xdbplayerstat").rows], [1, 2, 616, 617, 999])  # still in key order

    def test_teams_and_their_squad_copies_are_sticky(self):
        team = {"t": {"like": "home", "name": "TEAM A", "players": ["ann", 1, 2, "BOB BETA", 1]}}
        self.pack("a", 1, ["ann"], team); self.pack("b", 2, ["bob"])
        first = self.play()
        self.assertEqual(first["a"]["team:t"], 320)
        self.assertEqual(sorted(e for e in first["a"] if e.startswith("squad:")), ["squad:t:1", "squad:t:1#2", "squad:t:2", "squad:t:2#2"])
        self.pack("b", 0, ["bob"])  # b first now
        self.assertEqual(self.play(), first)
        db = game_db.GameDB(disc_layer.Layer(self.out))
        self.assertEqual([db.get("xdbteams", r, "team_index") for r in db.table("xdbteams").rows], [0, 1])

    def test_upgrade_keeps_ids_of_the_same_entities(self):
        self.pack("a", 1, ["ann", "al"], id="a.mod"); self.pack("b", 2, ["bob"])
        first = self.play()
        self.assertEqual(first["a.mod"], {"player:ann": 616, "player:al": 617})
        self.pack("a", 1, ["al", "ari"], id="a.mod")  # version 2: ann gone, ari new
        ids = self.play()
        self.assertEqual(ids["a.mod"], {"player:al": 617, "player:ari": 619})  # 616 stays ann's: a save may still name ann
        self.assertEqual(data_layout.recorded_ids(self.root / "data")["a.mod"]["player:ann"], 616)
        self.assertEqual(ids["b"], {"player:bob": 618})

    def test_record_under_the_folder_moves_to_the_mod_id(self):
        self.pack("a", 1, ["ann"]); self.pack("b", 2, ["bob"])
        self.play()
        self.pack("a", 3, ["ann"], id="a.mod")  # the next version has an id and comes last
        self.assertEqual(self.play(), {"a.mod": {"player:ann": 616}, "b": {"player:bob": 617}})
        self.assertNotIn("a", data_layout.recorded_ids(self.root / "data"))

    def test_full_range_is_an_error_not_a_reuse(self):
        data = self.root / "data"; data.mkdir()
        data_layout.write_json(data / "mod-ids.json", {"schema": 1, "mods": {
            "old": {f"player:p{i}": i for i in mod_content.PLAYER_IDS if i != 700}}})
        self.pack("a", 1, ["ann"])
        self.assertEqual(self.play()["a"], {"player:ann": 700})  # the one id nobody holds
        self.pack("b", 2, ["bob"])
        with self.assertRaisesRegex(ValueError, r"b: content.json: player bob: no free player id is left \(616 to 799\).*mod-remove"):
            restreet_mods.build(self.base, self.mods, self.out, record=data_layout.recorded_ids(data))

    def test_uninstall_frees_ids(self):
        data = self.root / "data"
        self.pack("a", 1, ["ann"]); self.play()
        import shutil; shutil.rmtree(self.mods / "a")  # deleted by hand: still kept
        self.pack("c", 1, ["cy"])
        self.assertEqual(self.play()["c"], {"player:cy": 617})
        (data / "card.ps2").write_bytes(b"card")
        freed, backup = data_layout.forget_mod(data, "a", data / "card.ps2")
        self.assertEqual((freed, backup.read_bytes()), ({"player:ann": 616}, b"card"))
        self.pack("d", 2, ["dee"])
        self.assertEqual(self.play()["d"], {"player:dee": 616})

    def test_recorded_ids_that_cannot_hold_are_errors(self):
        data = self.root / "data"; data.mkdir()
        self.pack("a", 1, ["ann"]); self.pack("b", 2, ["bob"])
        for record, word in (({"a": {"player:ann": 2}}, "outside the player ids"),
                             ({"a": {"player:ann": 650}, "b": {"player:bob": 650}}, "also a/player:ann's")):
            data_layout.write_json(data / "mod-ids.json", {"schema": 1, "mods": record})
            with self.assertRaisesRegex(ValueError, word):
                restreet_mods.build(self.base, self.mods, self.out, record=data_layout.recorded_ids(data))

    def test_table_edits_of_added_rows_are_refused(self):
        self.pack("a", 1, ["ann"])
        p = self.pack("b", 2)
        (p / "content.json").write_text(json.dumps({"tables": {"xdbplayerstat": {"616": {"jersey_number": 9}}}}))
        with self.assertRaisesRegex(ValueError, "row 616 was added by a pack"):
            restreet_mods.build(self.base, self.mods, self.out)

    def test_names_are_never_shared(self):
        team = lambda name, key="t": {key: {"like": "home", "name": name, "players": [1, 2, 1, 2, 1]}}
        self.pack("a", 1, ["ann"], team("REDS"))
        for teams, word in ((team("HOME", "u"), "the game already has a team called HOME"), (team("~kCOUNTRY_HOME", "u"), "may not start with ~")):
            p = self.pack("b", 2, [], teams)
            errors = restreet_mods.check(self.mods, self.base)["errors"]
            self.assertTrue(any(word in e for e in errors), errors)
        (p / "content.json").write_text(json.dumps({"players": {"ann2": {"like": "ALPHA", "last_name": "ANN"}},
                                                    "teams": {"u": {"like": "home", "name": "Reds", "players": [1, 2, 1, 2, 1]}}}))
        errors = restreet_mods.check(self.mods, self.base)["errors"]
        self.assertIn("b: the player name ANN ANN is also used by a; rename it in one of them", errors)
        self.assertIn("b: the team name Reds is also used by a; rename it in one of them", errors)
        (p / "content.json").write_text(json.dumps({"players": {"ann": {"like": "ALPHA", "last_name": "OTHER"}}}))
        errors = restreet_mods.check(self.mods, self.base)["errors"]
        self.assertIn("b: the player ann (its key in content.json) is also used by a; rename it in one of them", errors)


class Resources(unittest.TestCase):
    """Two packs that change the same thing: refused, unless the later one declares the earlier."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.mods = Path(self.td.name) / "mods"

    def tearDown(self):
        self.td.cleanup()

    def pack(self, folder, priority, files=(), content=None, textures=None, **meta):
        p = self.mods / folder; (p / "files").mkdir(parents=True, exist_ok=True)
        (p / "mod.json").write_text(json.dumps({"name": folder, "version": "1.0.0", "priority": priority, **meta}))
        for rel in files:
            (p / "files" / rel).parent.mkdir(parents=True, exist_ok=True); (p / "files" / rel).write_bytes(folder.encode())
        if content is not None:
            (p / "content.json").write_text(json.dumps(content))
        for rel, data in (textures or {}).items():
            (p / "textures").mkdir(exist_ok=True); (p / "textures" / rel).write_bytes(data)
        return p

    def errors(self, skip=()):
        return restreet_mods.check(self.mods, None, skip=set(skip))

    def test_same_file(self):
        self.pack("a", 1, ["DATA/X.BIN"]); self.pack("b", 2, ["data/x.bin", "DATA/Y.BIN"])
        r = self.errors()
        self.assertEqual(r["errors"], ['b: files/data/x.bin is also changed by a; b would win (priority 2 against 1); if that is meant, '
                                       'its mod.json declares "overrides": ["a"], otherwise turn one of them off'])
        self.assertEqual([(o["level"], o["mods"], o["kind"]) for o in r["overlaps"]], [("error", ["a", "b"], "file")])
        self.assertEqual(self.errors(skip={"a"})["errors"], [])  # one of them off: fine
        self.pack("b", 2, ["data/x.bin"], overrides=["a"])
        self.assertEqual(self.errors()["errors"], [])
        self.pack("b", 0, ["data/x.bin"], overrides=["a"])  # declared, but b comes first: it would lose
        self.assertIn("b declares it goes on top of a, but a comes later", self.errors()["errors"][0])

    def test_dependency_is_a_declaration(self):
        self.pack("a", 1, ["DATA/X.BIN"], id="base.pack", version="1.2.0")
        self.pack("b", 2, ["DATA/X.BIN"], id="addon", dependencies={"base.pack": ">=1.0.0 <2.0.0"})
        self.assertEqual(self.errors()["errors"], [])
        self.pack("b", 2, ["DATA/X.BIN"], id="addon", overrides=["base.pack"])
        self.assertEqual(self.errors()["errors"], [])
        self.pack("b", 2, ["DATA/X.BIN"], id="addon", overrides="base.pack")
        self.assertTrue(self.errors()["errors"][0].startswith("b: mod.json: overrides must list mod ids"))

    def test_same_stadium_place_cell_and_memory(self):
        stadium = lambda n: {"stadiums": {n: {"replaces": "westway", "model": "m.glb"}}}
        self.pack("a", 1, content={**stadium("one"), "tables": {"xdbrulesets": {"4": {"f1": 1, "f2": 2}}},
                                   "memory": [{"address": "0x4c1234", "bytes": 4, "value": 1}]})
        self.pack("b", 2, content={**stadium("two"), "tables": {"xdbrulesets": {"4": {"f2": 3}, "5": {"f1": 1}}},
                                   "memory": [{"address": "0x4c1236", "bytes": 2, "value": 1}]})
        errors = self.errors()["errors"]
        self.assertEqual(len(errors), 3, errors)
        self.assertTrue(errors[0].startswith("b: table xdbrulesets row 4 column f2 is also changed by a;"), errors)
        self.assertTrue(errors[1].startswith("b: the stadium westway (replaces) is also changed by a;"), errors)
        self.assertTrue(errors[2].startswith("b: memory 0x4c1236 to 0x4c1237 is also changed by a;"), errors)
        self.pack("b", 2, content=stadium("two"), overrides=["a"])
        self.assertEqual(self.errors()["errors"], [])

    def test_textures_only_warn(self):
        index = b"00000000000000ab\t8\t8\t5\t6\tshirt.png\n"
        self.pack("a", 1, textures={"shirt.png": test_restreet_png(), "textures_index.tsv": index})
        self.pack("b", 2, textures={"shirt.png": test_restreet_png(), "textures_index.tsv": index})
        r = self.errors()
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warnings"], ['b: texture 00000000000000ab is also changed by a; b would win (priority 2 against 1); if that is '
                                         'meant, its mod.json declares "overrides": ["a"], otherwise turn one of them off'])
        self.pack("b", 2, textures={"shirt.png": test_restreet_png(), "textures_index.tsv": index}, overrides=["a"])
        self.assertEqual(self.errors()["warnings"], [])

    def test_same_mod_twice(self):
        self.pack("a", 1, ["DATA/X.BIN"], id="same"); self.pack("b", 2, ["DATA/Y.BIN"], id="same")
        self.assertIn("b: mod.json: id same already belongs to a; two packs are never the same mod", self.errors()["errors"])
        self.pack("b", 2, ["DATA/Y.BIN"], id="other"); self.pack("other.off", 2, ["DATA/Z.BIN"])  # a folder turned off: still installed
        self.assertIn("other.off: it is the same mod as b (other); keep one of the two folders", self.errors()["errors"])
        self.assertEqual(restreet_mods.conflicts(self.mods, ["a", "b"], ["a"]), [])
        self.assertEqual(len(restreet_mods.conflicts(self.mods, ["a", "b"], ["b"])), 1)

    def test_a_huge_memory_size_is_refused_not_walked(self):
        """Every byte of an entry is compared; before, "bytes": 4000000000 made the Mods page hang and fill the memory."""
        self.pack("a", 1, content={"memory": [{"address": "0x4c1234", "bytes": 4000000000, "value": 1}]})
        packs = restreet_mods.load_packs(self.mods, None, None)[0]
        self.assertEqual(restreet_mods.resources(packs[0])["memory"], {})
        with self.assertRaisesRegex(ValueError, "bytes is 1, 2 or 4"):
            mod_content.memory_lines(packs[0]["content"]["memory"])

    def test_reserved_memory(self):
        self.pack("a", 1, content={"memory": [{"address": "0x8f010", "bytes": 4, "value": 1}]})
        with self.assertRaisesRegex(ValueError, "memory ReStreet itself uses"):
            mod_content.memory_lines(json.loads((self.mods / "a/content.json").read_text())["memory"])
        for at in (0x8F300, 0x8FFCC, 0x90000, 0x9FFFC, 0xA0000, 0xA03C4):
            with self.assertRaisesRegex(ValueError, "reserved for"): mod_content.memory_lines([{"address": hex(at), "value": 1}])
        self.assertEqual(mod_content.memory_lines([{"address": "0xa03c8", "value": 1}]), ["1 a03c8 4 1"])

    def test_the_runtimes_own_memory_does_not_overlap(self):
        """Stadium cameras, the disc's file table and radio stations each keep a table there; full, they must not reach into one another."""
        cameras = mod_content.camera_patches({i: (1, *[0.0] * 8) for i in range(mod_content.CAMERA_LIMIT)})
        camera_end = int(cameras[-1].split()[1], 16) + 4
        spans = [mod_content.RUNTIME_MEMORY, (mod_content.CAMERA_TABLE, camera_end), mod_content.disc_layer.SPARE, (mod_content.radio_content.ADDED, mod_content.radio_content.ADDED_END)]
        self.assertEqual(json.loads(mod_content.disc_layer.TABLE.read_text())["spare"], mod_content.disc_layer.SPARE[0])
        self.assertTrue(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), spans)

    def test_cameras_that_play_refuses_are_conflicts(self):
        """One value each in the game, whatever the mods declare (mod_content: "another pack already sets")."""
        view, venue = {"cameras": {"side": {"fov": 40}}}, {"venue_cameras": {"bb": {"offset": [0, 5, 6]}}}
        place = {"stadiums": {"s": {"replaces": "bb", "model": "m.glb", "camera": {"offset": [1, 2, 3]}}}}
        self.pack("a", 1, content=view)
        for content, other, words in ((view, view, "side camera"), (venue, venue, "camera of the stadium bb"),
                                      (venue, place, "camera of the stadium bb"), (place, venue, "camera of the stadium bb")):
            self.pack("a", 1, content=content); self.pack("b", 2, content=other, overrides=["a"])
            found = restreet_mods.conflicts(self.mods, ["a", "b"], ["b"])
            self.assertEqual(len(found), 1, (content, other))
            self.assertIn(words, found[0]); self.assertIn("turn one of them off", found[0])
        self.pack("a", 1, content=place)
        self.pack("b", 2, content={"stadiums": {"t": place["stadiums"]["s"]}}, overrides=["a"])
        self.assertEqual(restreet_mods.conflicts(self.mods, ["a", "b"], ["b"]), [])  # the later stadium takes the place and its camera
        self.pack("a", 1, content=view); self.pack("b", 2, content={"cameras": {"end": {"fov": 40}}, **venue})
        self.assertEqual(restreet_mods.conflicts(self.mods, ["a", "b"], ["b"]), [])

    def test_conflicts_name_only_what_concerns_the_switched_mod(self):
        self.pack("a", 1, ["DATA/X.BIN"]); self.pack("b", 2, ["DATA/X.BIN"]); self.pack("c.off", 3, ["DATA/X.BIN"])
        self.assertEqual(restreet_mods.conflicts(self.mods, ["a"], ["a"]), [])
        self.assertEqual(len(restreet_mods.conflicts(self.mods, ["a", "c"], ["c.off"])), 1)  # turned on by its name: c.off becomes c


def test_restreet_png():
    from tests.test_restreet_mods import LOW
    return LOW


class Venues(unittest.TestCase):
    """Added stadiums keep their venue ids; two stadiums never take the same place."""
    setUp = test_mod_content.Content.setUp
    tearDown = test_mod_content.Content.tearDown

    def content(self, record=None):
        """Content over a venue table of two of the game's venues (aa, bb), as test_mod_content's stadium test."""
        from tests.test_mod_content import image
        import stadium_model
        pool = b"\0kV_A\0~kCITY\0~kLAND\0ABC\0stadium/aa.big\0~kBIO\0stadium/bb.big\0kV_B\0"
        at = lambda s: pool.index(b"\0" + s + b"\0") + 1
        row = lambda i, v, n, f, vis: [i, v, at(n), 0, at(b"~kCITY"), at(b"~kLAND"), at(b"ABC"), at(f), 1, 40, 25, 12, 7, 2, 9, vis, at(b"~kBIO"), 500, 0]
        rows = [row(1, 3, b"kV_A", b"stadium/aa.big", 1), row(2, 2, b"kV_B", b"stadium/bb.big", 1)]
        table = xdb_codec.parse(image(rows, pool, [xdb_team_index.country_hash(k) for k in ("kV_A", "kV_B")]), "xdbvenues")
        layer = disc_layer.Layer(self.base)
        content = mod_content.Content(layer, record)
        content.db.tables["xdbvenues"] = table
        inner = refpack.encode(b"scene")
        big = disc_layer.big_pack({"stadium.big": inner}); offset = disc_layer.big_index(big)[0][1]
        bh = b"VivF" + bytes(4) + struct.pack(">II", 1, 0) + struct.pack(">IIII", offset, len(inner), 5, 0) + struct.pack(">I", len(big))
        real = layer.read
        (self.root / "m.glb").write_bytes(b"x")
        patches = [mock.patch.object(layer, "read", lambda n: (big if n.endswith(".BIG") else bh) if "STADIUM" in n else real(n)),
                   mock.patch.object(stadium_model, "package", lambda *a: b"new scene"),
                   mock.patch.object(stadium_model, "budget", lambda *a: {"archive_bytes": 9}), mock.patch.object(layer, "hole", lambda size: 5000)]
        for p in patches:
            p.start(); self.addCleanup(p.stop)
        return content

    def test_two_camera_stadiums_with_the_same_base(self):
        c = self.content()
        c.apply("stadiums", {"stadiums": {
            "first": {"like": "bb", "model": "m.glb", "camera": {"offset": [3, 10, 4]}},
            "second": {"like": "bb", "model": "m.glb", "camera": {"eye": [0, 4, 10], "target": [0, 1, 0]}},
        }}, self.root)
        c.apply("base", {"venue_cameras": {"bb": {"offset": [0, 5, 6]}}}, self.root)
        self.assertEqual(set(c.stadium_cameras), {101, 102})
        self.assertEqual(set(c.base_cameras), {2})
        self.assertEqual(c.venues, {101: 2, 102: 2})
        with mock.patch.object(c.db, "save"), mock.patch.object(c.layer, "patches", return_value=[]):
            patches = c.finish("second")
        words = {int(a, 16): int(v, 16) for _, a, _, v in (line.split() for line in patches)}
        table = mod_content.CAMERA_TABLE
        self.assertEqual(words[table], 3)
        self.assertEqual(words[table + 4], 102)
        self.assertEqual([words[table + 16 + 68 * i] for i in range(3)], [2, 101, 102])
        self.assertEqual([words[table + 20 + 68 * i] for i in range(3)], [2, 2, 1])

    def test_native_stadium_profiles(self):
        c = self.content()
        base = {"like": "bb", "model": "m.glb"}
        c.apply("stadiums", {"stadiums": {
            "first": {**base, "cameras": {"side": {"distance_scale": 0.75}}},
            "second": {**base, "cameras": {"side": {"distance_scale": 1.25}}},
        }}, self.root)
        self.assertEqual(c.stadium_cameras[101][:2], (3, -0.75))
        self.assertEqual(c.stadium_cameras[102][:2], (3, -1.25))
        self.assertFalse(c.cameras or c.base_cameras)
        with self.assertRaisesRegex(ValueError, "either camera or cameras"):
            c.apply("bad", {"stadiums": {"bad": {**base, "camera": "Corner", "cameras": {"end": {"pitch": 22}}}}}, self.root)

    def test_camera_conflicts_and_replacements(self):
        c = self.content()
        cfg = {"venue_cameras": {"aa": {"offset": [1, 2, 3]}}}
        c.apply("first", cfg)
        with self.assertRaisesRegex(ValueError, "already sets"):
            c.apply("second", cfg)
        with self.assertRaisesRegex(ValueError, "unknown venue"):
            c.apply("third", {"venue_cameras": {"unknown": {"offset": [1, 2, 3]}}})
        c.apply("a", {"stadiums": {"one": {"replaces": "bb", "model": "m.glb",
                                          "camera": {"offset": [1, 2, 3]}}}}, self.root)
        self.assertIn(2, c.stadium_cameras)
        c.apply("b", {"stadiums": {"two": {"replaces": "bb", "model": "m.glb"}}}, self.root, declared={"a"})
        self.assertNotIn(2, c.stadium_cameras)

    def test_venue_ids_are_sticky_and_places_single(self):
        add = lambda n: {"stadiums": {n: {"like": "bb", "name": n.upper(), "model": "m.glb"}}}
        c = self.content()
        c.apply("a", add("one"), self.root); c.apply("b", add("two"), self.root)
        self.assertEqual(c.ids, {"a": {"stadium:one": 101}, "b": {"stadium:two": 102}})
        c = self.content(c.ids)
        c.apply("b", add("two"), self.root); c.apply("c", add("three"), self.root)  # a off, c new, b first
        self.assertEqual(c.ids, {"b": {"stadium:two": 102}, "c": {"stadium:three": 103}})
        replace = lambda n: {"stadiums": {n: {"replaces": "bb", "name": n.upper(), "model": "m.glb"}}}
        c = self.content()
        c.apply("a", replace("one"), self.root)
        with self.assertRaisesRegex(ValueError, r'a/stadium:one already replaces the stadium bb; .*"overrides": \["a"\]'):
            c.apply("b", replace("two"), self.root)
        c.apply("b", replace("two"), self.root, declared={"a"})
        with self.assertRaisesRegex(ValueError, "already replaces the stadium bb; one stadium per place$"):
            c.apply("b", replace("three"), self.root, declared={"a"})


class Commands(unittest.TestCase):
    """Every way of turning mods on asks the same question first: mod-switch, mod-add, lock import; mod-remove frees ids."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.tmp = Path(self.td.name)
        self.data = self.tmp / "data"
        self.env = {k: v for k, v in os.environ.items() if k not in ("RESTREET_HOME", "RESTREET_BUILD", "RESTREET_EXE", "RESTREET_WGPU")}
        self.env.update(RESTREET_DATA=str(self.data), HOME=str(self.tmp / "home"))
        for name in ("a", "b.off"):
            self.pack(self.data / "mods" / name)

    def tearDown(self):
        self.td.cleanup()

    def pack(self, p, **meta):
        p.mkdir(parents=True)
        (p / "mod.json").write_text(json.dumps({"name": p.name, "version": "1", "priority": 1, **meta}))
        (p / "content.json").write_text(json.dumps({"tables": {"xdbrulesets": {"4": {"f1": 1}}}}))
        return p

    def restreet(self, *args):
        p = subprocess.run([sys.executable, str(ROOT / "restreet"), *map(str, args), "--json"], capture_output=True, text=True, env=self.env, timeout=120)
        events = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual(events[-1]["event"], "done", p.stdout + p.stderr)
        return events

    def refused(self, *args):
        events = self.restreet(*args)
        self.assertFalse(events[-1]["ok"], events)
        error = next(e for e in events if e["event"] == "error")
        self.assertEqual(error["code"], "mod_conflict", error)
        return error["text"]

    def test_switch_add_lock_and_remove(self):
        self.assertIn("table xdbrulesets row 4 column f1 is also changed by a", self.refused("mod-switch", "b.off", "on"))
        self.assertTrue((self.data / "mods/b.off").is_dir())  # nothing changed
        self.refused("mod-add", self.pack(self.tmp / "c"))
        self.assertFalse((self.data / "mods/c").exists())
        lock = self.tmp / "lock.json"; lock.write_text(json.dumps({"mods": {"a": {"enabled": True}, "b": {"enabled": True}}}))
        self.refused("lock", "import", lock)
        self.assertTrue((self.data / "mods/b.off").is_dir())
        lock.write_text(json.dumps({"mods": {"b": {"enabled": True}}}))  # a off, b on: fine
        self.assertTrue(self.restreet("lock", "import", lock)[-1]["ok"])
        self.assertTrue((self.data / "mods/b").is_dir())
        data_layout.write_json(self.data / "mod-ids.json", {"schema": 1, "mods": {"a": {"player:ann": 616}, "b": {"player:bob": 617}}})
        result = next(e for e in self.restreet("mod-remove", "a") if e["event"] == "result")
        self.assertEqual((result["mod"], result["freed_ids"]), ("a", {"player:ann": 616}))
        self.assertFalse((self.data / "mods/a").exists())
        self.assertEqual(data_layout.recorded_ids(self.data), {"b": {"player:bob": 617}})

    def cli(self):
        """./restreet's functions, on this test's data folder."""
        import paths, runpy
        cli = runpy.run_path(str(ROOT / "restreet"), run_name="cli")
        for p in (mock.patch.object(paths, "HOME", self.data), mock.patch.dict(cli["mod_remove"].__globals__, emit=lambda *a, **k: None, JSON=True)):
            p.start(); self.addCleanup(p.stop)
        return cli

    def test_a_removal_stopped_half_way_leaves_no_half_mod(self):
        """Killed while the files go: the mod is gone from the list, whole; asked again, its ids (under its id) are freed."""
        cli = self.cli()
        mods = self.data / "mods"
        self.pack(mods / "c", id="c.mod")
        data_layout.write_json(self.data / "mod-ids.json", {"schema": 1, "mods": {"c.mod": {"player:cy": 616}}})
        with mock.patch.object(shutil, "rmtree", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            cli["mod_remove"]("c")
        self.assertFalse((mods / "c").exists())
        self.assertEqual(sorted(restreet_mods.installed(mods)), ["a", "b"])
        with mock.patch.object(data_layout, "forget_mod", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            data_layout.write_json(self.data / "mod-ids.json", {"schema": 1, "mods": {"c.mod": {"player:cy": 616}}})
            cli["mod_remove"]("c")
        cli["mod_remove"]("c")
        self.assertEqual(data_layout.recorded_ids(self.data), {})
        self.assertEqual(sorted(p.name for p in mods.iterdir()), ["a", "b.off"])

    def test_adding_a_zip_checks_its_entries(self):
        """mod-add of a local ZIP has the checks of a release: names Windows cannot open, encryption, two names for one file."""
        def add(*names, encrypted=False):
            at = self.tmp / "pack.zip"
            with zipfile.ZipFile(at, "w") as z:
                for n in names: z.writestr(n, json.dumps({"name": "P", "version": "1", "priority": 1}))
            if encrypted:
                body = bytearray(at.read_bytes())
                for flags in (6, body.find(b"PK\1\2") + 8): body[flags] |= 1
                at.write_bytes(body)
            events = self.restreet("mod-add", at)
            return next(e for e in events if e["event"] in ("error", "result"))
        for names in (["mod.json", "files/CON"], ["mod.json", "files/A", "files/a"], ["mod.json", "../out"]):
            r = add(*names)
            self.assertEqual(r.get("code"), "mod_error", r)
            self.assertIn("unsafe or duplicate", r["text"])
        r = add("mod.json", encrypted=True)
        self.assertEqual(r.get("code"), "mod_error", r)
        self.assertIn("encrypted", r["text"])
        self.assertEqual(sorted(p.name for p in (self.data / "mods").iterdir()), ["a", "b.off"])
        self.assertEqual(add("kit/mod.json", "kit/.git/HEAD")["folder"], "kit")  # an author's folder, zipped with its repository
        self.assertFalse((self.data / "mods/kit/.git").exists())
        self.assertEqual(add(".hidden/mod.json")["folder"], "pack")  # a folder with a dot would never be loaded

    def test_a_switch_writes_the_list_whole(self):
        cli = self.cli()
        cli["switch_mod"]("a", False)
        before = (self.data / "mods.list").read_bytes()
        real = Path.write_text

        def stopped(path, text, *args, **kw):  # the disk is full after the file was emptied
            real(path, "", *args, **kw)
            raise OSError("No space left on device")
        with mock.patch.object(Path, "write_text", stopped), self.assertRaises(OSError):
            cli["switch_mod"]("a", True)
        self.assertEqual((self.data / "mods.list").read_bytes(), before)
        with mock.patch.object(restreet_mods, "switches"), mock.patch.object(Path, "write_text", stopped), self.assertRaises(OSError):
            cli["switch_mod"]("a", True)
        self.assertEqual((self.data / "mods.list").read_bytes(), before)

    def test_json_nested_too_deep_is_that_mods_error(self):
        for name, text in (("mod.json", "[" * 200000), ("content.json", '{"players":' * 200000)):
            p = self.pack(self.data / "mods/deep")
            (p / name).write_text(text)
            r = next(e for e in self.restreet("mods") if e["event"] == "result")
            deep = next(m for m in r["mods"] if m["folder"] == "deep")
            self.assertTrue(any("not valid JSON" in e for e in deep["errors"]), deep)
            self.assertEqual(next(m for m in r["mods"] if m["folder"] == "a")["errors"], [])
            self.assertTrue(self.restreet("mod-switch", "deep", "off")[-1]["ok"])
            shutil.rmtree(p); (self.data / "mods.list").unlink()


if __name__ == "__main__":
    unittest.main()
