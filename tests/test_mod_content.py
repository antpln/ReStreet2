#!/usr/bin/env python3
"""Synthetic tests for disc layers, table edits and packs' content.json."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import disc_layer, game_db, mod_content, refpack, restreet_mods, xdb_codec, xdb_team_index  # noqa: E402


def image(rows, pool=b"", hashes=()):
    nf = len(rows[0])
    body = b"".join(struct.pack(f"<{nf}H", *r) for r in rows)
    body += bytes(-len(body) % 4)
    hdr = 24 + (nf + 15) // 16 * 4
    end = hdr + len(body)
    side = b"".join(struct.pack("<I", h) for h in hashes)
    return struct.pack("<6I", nf, len(rows), end, end, end + len(side), 0) + bytes(hdr - 24) + body + side + pool


def stat(i, last, first, team):
    return [i, last, first, team, 7, 1, 2, 50, 50, 50, 50, 50, 0, 1, 0, 1, 65535, 65535]


class Content(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        pool = b"ALPHA\0ANN\0BETA\0BOB\0"
        tables = {
            "xdbplayer": image([[i] + [0] * 66 for i in (1, 2, 999)]),
            "xdbplayerstat": image([stat(1, 0, 6, 20), stat(2, 10, 15, 20), stat(999, 10, 15, 999)], pool),
            "xdbteams": image([[20, 0, 1, 1, 70, 0, 1, 2, 1, 2, 1, 0, 0, 0, 0, 0, 1, 0]], b"~kCOUNTRY_HOME\0\0",
                              [xdb_team_index.country_hash("~kCOUNTRY_HOME")]),
            "xdbrulesets": image([[4, 1, 2, 3, 4, 5, 6]], hashes=[5]),
        }
        names = [f"{t}.adf" for t in tables]
        head = 16 + sum(9 + len(n) for n in names)
        big, bh, entries = bytearray(head), b"", b""
        for n, data in zip(names, tables.values()):
            big += bytes(-len(big) % 64)
            packed = refpack.encode(data)
            entries += struct.pack(">II", len(big), len(packed)) + n.encode() + b"\0"
            bh += struct.pack(">IIII", len(big), len(packed), len(data), 0)
            big += packed
        big[:head] = b"BIGF" + struct.pack("<I", len(big)) + struct.pack(">II", len(names), head) + entries
        bh = b"VivF" + struct.pack("<I", 0) + struct.pack(">II", len(names), 0) + bh + struct.pack(">IIII", len(big), 0, 0, 0)
        self.base = self.root / "base"; (self.base / "d").mkdir(parents=True)
        (self.base / "d/DB.BIG").write_bytes(big); (self.base / "d/DB.BH").write_bytes(bh)
        rec = lambda name, start, size: bytes(2) + struct.pack("<I", start) + struct.pack(">I", start) + struct.pack("<I", size) + struct.pack(">I", size) + bytes(15) + name
        (self.base / "disc_meta.bin").write_bytes(rec(b"DB.BH;1", 10, len(bh)) + rec(b"DB.BIG;1", 20, len(big)))
        (self.base / "disc_manifest.tsv").write_text(
            f"# x\nFILE\t0\t10\t{len(bh)}\tDATA/DATABASE/DB.BH\td/DB.BH\nFILE\t0\t20\t{len(big)}\tDATA/DATABASE/DB.BIG\td/DB.BIG\n"
            "FILE\t0\t24\t4\tDATA/Z.BIN\td/DB.BH\n")
        self.mods = self.root / "mods"
        self.out = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def pack(self, content, name="m"):
        p = self.mods / name; p.mkdir(parents=True, exist_ok=True)
        (p / "mod.json").write_text(json.dumps({"name": name, "version": "1", "priority": 1}))
        (p / "content.json").write_text(json.dumps(content))

    TEAM = {"players": {"zed": {"like": "ALPHA", "last_name": "ZED", "number": 9, "position": "forward", "stats": {"pace": 99}, "height": 80}},
            "teams": {"t": {"like": "home", "name": "NEW TEAM", "rating": 90, "players": ["zed", "BETA", 1, 2, "BOB BETA"]}},
            "tables": {"xdbrulesets": {"4": {"f1": 120}}}}

    def test_team_players_and_rules(self):
        self.pack(self.TEAM)
        self.assertEqual(restreet_mods.check(self.mods, self.base)["errors"], [])
        restreet_mods.build(self.base, self.mods, self.out)
        db = game_db.GameDB(disc_layer.Layer(self.out))
        self.assertEqual([r[0] for r in db.table("xdbplayerstat").rows], [1, 2, 616, 617, 618, 619, 620, 999])  # in order, the game searches by halves
        self.assertEqual([r[0] for r in db.table("xdbplayer").rows], [1, 2, 616, 617, 618, 619, 620, 999])
        z = db.find("xdbplayerstat", 616)
        self.assertEqual([db.get("xdbplayerstat", z, c) for c in ("last_name", "team_key", "jersey_number", "position_class", "rating_7", "rating_8")],
                         ["ZED", 320, 9, 3, 99, 50])
        self.assertEqual(db.find("xdbplayer", 616)[62], 80)
        t = db.find("xdbteams", 320)
        self.assertEqual((db.get("xdbteams", t, "country_key"), t[4], t[6:11], t[17]), ("NEW TEAM", 90, [616, 617, 618, 619, 620], 1))
        self.assertEqual(t[12:16], [3, 0, 1, 2])
        self.assertEqual([db.find("xdbplayerstat", i)[3] for i in [1,2,616,617,618,619,620]], [20,20,320,320,320,320,320])
        self.assertTrue(xdb_team_index.verify_teams(db.table("xdbteams")))
        self.assertEqual(db.find("xdbrulesets", 4)[1], 120)
        self.assertEqual((self.out / "layer.patches").read_text().split("\n")[:3], ["0 2e1eb4 4 24020002", "0 2e1eb8 4 26c40006", "0 2e1f1c 4 2a440002"])
        size = (self.out / "files/DATA/DATABASE/DB.BIG").stat().st_size
        self.assertIn(f"\t20\t{size}\tDATA/DATABASE/DB.BIG\t", (self.out / "disc_manifest.tsv").read_text())
        meta = (self.out / "disc_meta.bin").read_bytes(); at = meta.find(b"DB.BIG;1") - 33
        self.assertEqual((struct.unpack_from("<I", meta, at + 10)[0], struct.unpack_from(">I", meta, at + 14)[0]), (size, size))
        big = (self.out / "files/DATA/DATABASE/DB.BIG").read_bytes(); bh = (self.out / "files/DATA/DATABASE/DB.BH").read_bytes()
        for i, (_, off, n) in enumerate(disc_layer.big_index(big)):
            self.assertEqual(struct.unpack_from(">III", bh, 16 + 16 * i), (off, n, len(refpack.decode(big[off:off + n]))))

    def test_teams_reserve_each_others_substitutes(self):
        data = json.loads(json.dumps(self.TEAM))
        data["players"].update({key: {"like": 1} for key in ("spare", "captain", "reserve")})
        data["teams"]["second"] = {"like": "home", "players": ["captain", "zed", 2, 1, 2], "bench": ["reserve"]}
        self.pack(data)
        metrics = {}
        self.assertFalse(restreet_mods.check(self.mods, self.base, metrics=metrics)["errors"])
        first, second = metrics["teams"].values()
        self.assertEqual(set(first["squad"]) - set(first["players"]), {617})
        self.assertEqual(set(second["squad"]) - set(second["players"]), {619})
        self.assertEqual(second["players"][0], 618)
        self.assertTrue(set(first["squad"]).isdisjoint(second["squad"]))
        data["teams"]["t"]["bench"] = []
        self.pack(data)
        self.assertFalse(restreet_mods.check(self.mods, self.base, metrics=metrics)["errors"])
        self.assertEqual(len(metrics["teams"]["t"]["squad"]), 5)

    def test_rows_keep_word_alignment(self):
        for n in (1, 2):
            t = xdb_codec.parse(image([[i] + [0] * 66 for i in range(n)]), "xdbplayer")
            t.rows.append([9] + [0] * 66)
            data = xdb_codec.build(t)
            self.assertEqual(struct.unpack_from("<I", data, 8)[0] % 4, 0)
            self.assertEqual(xdb_codec.parse(data, "xdbplayer").rows, t.rows)

    def test_problems_are_explained_and_collected(self):
        for change, word in ((("players", "zed", {"like": "NOBODY"}), "names 0 players"), (("players", "zed", {"like": 1, "stats": {"flair": 1}}), "unknown flair"),
                             (("players", "zed", {"like": 1, "stats": None}), "stats must be an object"),
                             (("players", "zed", {"like": 1, "look_columns": []}), "look_columns must be an object"),
                             (("teams", "t", {**self.TEAM["teams"]["t"], "bench": "zed"}), "bench must be a list"),
                             (("teams", "t", {**self.TEAM["teams"]["t"], "rating": 0}), "from 1 to 99"),
                             (("players", "zed", {"like": 1, "stats": {"pace": 100}}), "from 0 to 99"), (("players", "zed", {"like": 1, "position": "libero"}), "goalkeeper"),
                             (("players", "zed", {"like": 1, "last_name": "中"}), "fonts"), (("teams", "t", {"like": "home", "players": ["zed"]}), "five players"),
                             (("teams", "t", {"like": "nowhere", "players": [1, 1, 1, 1, 1]}), "no team"), (("tables", "xdbrulesets", {"9": {"f1": 1}}), "no row"),
                             (("tables", "xdbrulesets", {"4": {"speed": 1}}), "no column")):
            content = json.loads(json.dumps(self.TEAM)); content[change[0]][change[1]] = change[2]
            self.pack(content)
            errors = restreet_mods.check(self.mods, self.base)["errors"]
            self.assertTrue(errors and word in errors[0], (word, errors))
            with self.assertRaises(restreet_mods.PackErrors):
                restreet_mods.build(self.base, self.mods, self.out)
        self.pack(self.TEAM); self.pack(self.TEAM, "second")
        self.assertIn("the player zed (its key in content.json) is also used by m", "\n".join(restreet_mods.check(self.mods, self.base)["errors"]))

    def test_legacy_outfit_keeps_player_and_reports_fallback(self):
        outfit = {"like": "ALPHA", "top": {"model": 1}, "bottom": {"model": 2}, "face": "face.png"}
        self.pack({"players": {"zed": outfit}})
        report = restreet_mods.build(self.base, self.mods, self.out)
        self.assertIn("player zed", report["warnings"][0])
        db = game_db.GameDB(disc_layer.Layer(self.out))
        self.assertEqual(db.find("xdbplayer", 616)[1:], db.find("xdbplayer", 1)[1:])
        self.pack({"players": {"zed": {**outfit, "typo": 7}}})
        self.assertIn("unknown typo", restreet_mods.check(self.mods, self.base)["errors"][0])

    def test_added_and_replacing_stadiums(self):
        from unittest import mock
        import stadium_model
        pool = b"\0kV_A\0~kCITY\0~kLAND\0ABC\0stadium/aa.big\0~kBIO\0stadium/bb.big\0kV_B\0"
        at = lambda s: pool.index(b"\0" + s + b"\0") + 1
        row = lambda i, v, n, f, vis: [i, v, at(n), 0, at(b"~kCITY"), at(b"~kLAND"), at(b"ABC"), at(f), 1, 40, 25, 12, 7, 2, 9, vis, at(b"~kBIO"), 500, 0]
        rows = [row(1, 3, b"kV_A", b"stadium/aa.big", 1), row(2, 2, b"kV_B", b"stadium/bb.big", 1), row(3, 999, b"kV_B", b"stadium/bb.big", 0)]
        table = xdb_codec.parse(image(rows, pool, [xdb_team_index.country_hash(k) for k in ("kV_A", "kV_B")]), "xdbvenues")
        layer = disc_layer.Layer(self.base)
        content = mod_content.Content(layer)
        content.db.tables["xdbvenues"] = table
        inner = refpack.encode(b"scene")
        big = disc_layer.big_pack({"stadium.big": inner}); offset = disc_layer.big_index(big)[0][1]
        bh = b"VivF" + bytes(4) + struct.pack(">II", 1, 0) + struct.pack(">IIII", offset, len(inner), 5, 0) + struct.pack(">I", len(big))
        real = layer.read
        (self.root / "m.glb").write_bytes(b"x")
        with mock.patch.object(layer, "read", lambda n: (big if n.endswith(".BIG") else bh) if "STADIUM" in n else real(n)), \
                mock.patch.object(stadium_model, "package", lambda *a: b"new scene"), \
                mock.patch.object(stadium_model, "budget", lambda *a: {"archive_bytes": 9}), mock.patch.object(layer, "hole", lambda size: 5000):
            from PIL import Image
            Image.new("RGB", (400, 300), (0, 200, 0)).save(self.root / "view.png")
            content.apply("p", {"stadiums": {"one": {"like": "bb", "name": "ONE", "model": "m.glb", "preview": "view.png"},
                                             "two": {"replaces": "bb", "name": "TWO", "model": "m.glb"}}}, self.root)
            content.apply("q", {"stadiums": {"three": {"like": "bb", "name": "THREE", "model": "m.glb"}}}, self.root)
            for bad, word in (({"model": "m.glb"}, "either like"), ({"like": "zz", "model": "m.glb"}, "like must be one of aa"), ({"like": "aa", "model": "no.glb"}, "no file")):
                with self.assertRaisesRegex(ValueError, word):
                    content.add_stadium("p", "bad", bad)
        names = [(r[1], content.db.get("xdbvenues", r, "city_key"), content.db.get("xdbvenues", r, "file"), r[17]) for r in table.rows]
        self.assertEqual(names[1:3], [(2, "TWO", "stadium/custom2.big", 500), (101, "ONE", "stadium/custom1.big", 0)])  # visible ones stay first
        self.assertEqual(names[3], (102, "THREE", "stadium/custom3.big", 0))
        self.assertEqual(content.venues, {101: 2, 102: 2})
        self.assertEqual([r[18] for r in table.rows if r[1] > 100 and r[1] < 999], [1, 2])  # own places in the picker after the game's
        self.assertEqual([(v, p.size, g) for v, (p, g) in content.previews.items()], [(101, (256, 256), None)])
        again = xdb_codec.parse(content.db.image("xdbvenues"), "xdbvenues")
        self.assertEqual(len(again.mid), 16)
        self.assertEqual(len(again.rows), 5)
        with mock.patch.object(content.db, "save"), mock.patch.object(layer, "patches", return_value=[]):
            patches = content.finish(only_stadium="one")
            self.assertEqual({content.db.get("xdbvenues", r, "file") for r in table.rows}, {"stadium/custom1.big"})
            self.assertIn("1 8f010 4 2", patches)
            self.assertIn("1 8f01c 4 66", patches)
            with self.assertRaisesRegex(ValueError, "is not a stadium"):
                content.finish(only_stadium="missing")

    def test_moved_file_and_memory_table(self):
        lines = (self.base / "disc_manifest.tsv").read_text() + "FILE\t0\t900\t4\tDATA/FAR.BIN\td/DB.BH\n"
        (self.base / "disc_manifest.tsv").write_text(lines)
        layer = disc_layer.Layer(self.base)
        layer.replace("DATA/DATABASE/DB.BIG", bytes(20000), may_move=True)
        start = layer.moved["DATA/DATABASE/DB.BIG"]
        self.assertTrue(24 < start < 900 - 10)
        layer.write(self.out)
        self.assertIn(f"FILE\t0\t{start}\t20000\tDATA/DATABASE/DB.BIG\t", (self.out / "disc_manifest.tsv").read_text())
        meta = (self.out / "disc_meta.bin").read_bytes(); at = meta.find(b"DB.BIG;1") - 33
        self.assertEqual(struct.unpack_from("<II", meta, at + 2)[0], start)
        self.assertEqual([p.split()[0] + p.split()[3] for p in layer.patches()], [f"1{start:x}", f"1{20000:x}"])
        layer.replace("DATA/DATABASE/DB.BH", bytes(4 << 20), may_move=True)  # no stretch is that long: after the last file
        self.assertEqual(layer.moved["DATA/DATABASE/DB.BH"], 912)

    def test_archive_keeps_its_kind_and_order(self):
        files = {"ball1.ssh": b"b", "star1.big": b"one", "star3.big": b"three"}
        big = disc_layer.big_pack(files, 32, b"BIG4", b"L272abcd")
        self.assertEqual(disc_layer.big_add(big, {}), big)
        out = disc_layer.big_add(big, {"star2.big": b"two", "ball1.ssh": b"longer"})
        rows = disc_layer.big_index(out)
        self.assertEqual([r[0] for r in rows], ["ball1.ssh", "star1.big", "star2.big", "star3.big"])
        self.assertEqual([out[o:o + n] for _, o, n in rows], [b"longer", b"one", b"two", b"three"])
        self.assertEqual((out[:4], struct.unpack_from("<I", out, 4)[0]), (b"BIG4", len(out)))

    def test_growth_stops_at_the_next_file(self):
        layer = disc_layer.Layer(self.base)
        self.assertEqual(layer.room("DATA/DATABASE/DB.BIG"), 4 * 2048)
        layer.replace("DATA/DATABASE/DB.BIG", bytes(8192))
        with self.assertRaisesRegex(ValueError, "fit"):
            layer.replace("DATA/DATABASE/DB.BIG", bytes(8193))

    def test_bad_json(self):
        for text in ("{", "[]", '{"kits": {}}', '{"players": []}', '{"players": {"a": 1}}'):
            self.pack({}); (self.mods / "m/content.json").write_text(text)
            self.assertIn("content.json", restreet_mods.check(self.mods, self.base)["errors"][0])


def frame_piece():
    """An object laid out like a one-material piece of the game."""
    data = bytearray(512)
    put = lambda at, *v: struct.pack_into(f"<{len(v)}I", data, at, *v)
    put(0x0C, 0x0E000000); put(0x14, 0x0B000006, 0, 1, 0x100)  # bone list: reloc at 0x18, count, list
    put(0x18 + 32, 0x6C044027)
    put(0x80, 0x50000000, 0x90)
    floats = lambda at, *v: struct.pack_into(f"<{len(v)}f", data, at, *v)
    floats(0xA0, -1, -2, -3, 2, 4, 5)
    floats(0xC0, -1, -2, -3, 1, 2, 4, 5, 1, 0.5, 1, 1, 9)
    floats(0x100, 8, 16, 20, 1, 4, 8, 10, 0)
    names = b"\0EAGLAnimationBuffer\0__BBOX:::m\0"
    symbols = struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0) + struct.pack("<IIIBBH", 0, 0, 0, 3, 0, 1)
    symbols += struct.pack("<IIIBBH", 1, 0, 0, 16, 0, 0) + struct.pack("<IIIBBH", 21, 0xA0, 4, 17, 0, 1)
    relocs = struct.pack("<IIIIII", 0x18, 2 << 8 | 2, 0x20, 1 << 8 | 2, 0x84, 1 << 8 | 2)
    titles = b"\0.data\0.rel.data\0.symtab\0.strtab\0.shstrtab\0"
    out, heads = bytearray(64) + data, [(0,) * 10]
    for title, blob, kind in ((b".data", None, 1), (b".rel.data", relocs, 9), (b".symtab", symbols, 2), (b".strtab", names, 3), (b".shstrtab", titles, 3)):
        at, size = (64, len(data)) if blob is None else (len(out), len(blob))
        heads.append((titles.index(title + b"\0"), kind, 0, 0, at, size, 0, 0, 4, 0))
        out += blob or b""
    out += bytes(-len(out) % 4)
    struct.pack_into("<I", out, 32, len(out)); struct.pack_into("<HH", out, 48, len(heads), 5)
    out += b"".join(struct.pack("<10I", *h) for h in heads)
    return bytes(out[:64 + len(data)]), bytes(out[64 + len(data):])


class Models(unittest.TestCase):
    def test_rebuilt_piece_holds_the_mesh(self):
        import eagl_model as E
        mesh = E.Mesh()
        v = lambda x, y, bone: E.Vertex((x, y, 2.0), (0, 0, 1), (x / 10, y / 10), ((bone, 1.0),))
        for i in range(15):  # more than one batch
            mesh.quad(v(0, i, 4), v(10, i, 4), v(10, i + 1, 6), v(0, i + 1, 6))
        p = E.Piece(*E.rebuild(E.Piece(*frame_piece()), mesh))
        self.assertEqual((p.word(0x1C), p.word(0x38)), (2, 0x6C084027))
        self.assertEqual(struct.unpack_from("<2I", p.data, p.word(0x20)), (4, 6))
        self.assertEqual(struct.unpack_from("<8f", p.data, 0x100), (40, 60, 8, 1, 20, 30, 4, 0))
        self.assertEqual(struct.unpack_from("<6f", p.data, 0xA0), (0, 0, 2, 10, 15, 2))
        chain, refs, got = p.word(0x84), [], []
        while p.word(chain) >> 28 == 3:
            self.assertEqual(p.relocs[chain + 4], p.local)
            refs.append((p.word(chain + 4), (p.word(chain) & 0xFFFF) * 16)); chain += 16
        self.assertEqual(len(refs), 4)
        for at, _ in refs[::2]:
            k = p.data[at + 26]
            self.assertEqual(p.word(at + 24), 0x6D00C004 | k << 16)
            for i in range(k):
                x, y, z, lane = struct.unpack_from("<4H", p.data, at + 28 + 8 * i)
                got.append((round((x - 32768) / 16384 * 10), round((y - 32768) / 16384 * 15), lane // 7))
        self.assertEqual(got, [(round(a.pos[0]), round(a.pos[1]), {4: 0, 6: 1}[a.weights[0][0]]) for s in mesh.strips for a in s])
        with self.assertRaisesRegex(ValueError, "no faces"):
            E.rebuild(E.Piece(*frame_piece()), E.Mesh())

    def test_pictures_added_to_a_texture_file(self):
        from PIL import Image
        import ssh_decode, ssh_pack
        red, blue = Image.new("RGBA", (16, 16), (255, 0, 0, 255)), Image.new("RGBA", (32, 8), (0, 0, 255, 128))
        ssh = ssh_pack.add(b"SHPS" + struct.pack("<II", 32 + 0, 1) + b"G359" + b"old0" + struct.pack("<I", 32) + b"Buy ERTS"
                           + ssh_pack.chunk("old_0", red), {"flag_320": blue, "flag_r_320": red})
        self.assertEqual(ssh_pack.names(ssh), ["old_0", "flag_320", "flag_r_320"])
        for e, (size, colour) in zip(ssh_decode.images(ssh), (((16, 16), (255, 0, 0, 255)), ((32, 8), (0, 0, 255, 128)), ((16, 16), (255, 0, 0, 255)))):
            w, h, pixels = ssh_decode.decode_indexed8(ssh, e)
            self.assertEqual(((w, h), tuple(pixels[:4])), (size, colour))

    def test_flags_worn_like_the_games(self):
        from PIL import Image
        import numpy as np
        y, x = np.mgrid[0:32, 0:32]
        edge = np.minimum(np.minimum(x, 31 - x), np.minimum(y, 31 - y))
        game = [Image.fromarray(np.dstack([np.clip(80 + 30 * edge, 0, 230)] * 3).astype(np.uint8)) for _ in range(3)]
        wear = mod_content.Content.worn(game, (32, 32))
        out = np.asarray(wear(Image.new("RGB", (64, 64), (255, 255, 255))), np.float32)
        self.assertEqual(out.shape, (32, 32, 4))
        self.assertLess(out[0, 0, 0], out[16, 16, 0] * .7)  # darker edges, as the game's flags have
        self.assertGreater(out[16, 16, 0], out[16, 16, 2])  # yellowed paper

    def test_picker_keeps_both_ends_of_a_wide_photo(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "view.png"
            picture = Image.new("RGB", (800, 450), "black")
            picture.paste("red", (0, 0, 100, 450))
            picture.paste("blue", (700, 0, 800, 450))
            picture.save(path)
            packed = mod_content.venue_picture(path)
            self.assertEqual(packed.size, (256, 256))
            self.assertEqual(packed.getpixel((16, 128)), (255, 0, 0))
            self.assertEqual(packed.getpixel((240, 128)), (0, 0, 255))

    def test_venue_pictures_by_id(self):
        from PIL import Image
        import ssh_decode, ssh_pack
        frame = Image.new("RGBA", (8, 8), (9, 9, 9, 0)); frame.paste((9, 9, 9, 128), (1, 1, 7, 7))
        globe = Image.new("RGBA", (4, 4), (0, 0, 200, 128))
        highlighted = globe.copy()
        highlighted.paste((225, 0, 0, 128), (1, 1, 3, 3))
        files = {"venuelg.ssh": ssh_pack.build({"venuelg_0": frame}),
                 "venue.ssh": ssh_pack.build({"venue_0": globe, "venue_3": globe, "venue_7": highlighted, "venue_99": globe})}
        content, stored = object.__new__(mod_content.Content), {}
        content.layer = type("L", (), {"read": lambda s, n: disc_layer.big_pack(files),
                                        "replace": lambda s, n, data, may_move: stored.update(name=n, data=data)})()
        content.previews = {101: (Image.new("RGB", (256, 256), (250, 0, 0)), 3), 102: (Image.new("RGB", (256, 256), (0, 250, 0)), None)}
        content.add_previews()
        self.assertEqual(stored["name"], "DATA/APTANIMS/FEART.BIG")
        big = stored["data"]
        for member, want in (("venuelg.ssh", {"venuelg_101": ((250, 0, 0, 0), (250, 0, 0, 128)), "venuelg_102": ((0, 250, 0, 0), (0, 250, 0, 128))}),
                             ("venue.ssh", {"venue_101": ((0, 0, 200, 128),) * 2, "venue_102": ((0, 250, 0, 128),) * 2,
                                            "venue_7": ((0, 0, 200, 128), (225, 0, 0, 128)),
                                            "venue_99": ((0, 0, 200, 128), (149, 122, 85, 128))})):
            at, size = {n: (o, s) for n, o, s in disc_layer.big_index(big)}[member]
            ssh = big[at:at + size]
            names, entries = ssh_pack.names(ssh), ssh_decode.images(ssh)
            for name, (corner, middle) in want.items():
                w, h, px = ssh_decode.decode_indexed8(ssh, entries[names.index(name)])
                picture = Image.frombytes("RGBA", (w, h), px)
                self.assertEqual((picture.getpixel((0, 0)), picture.getpixel((w // 2, h // 2))), (corner, middle), name)

    def test_legacy_rigid_blocks(self):
        import numpy as np, mod_model as M
        def block(joint, low, high):
            pos = np.array([[0, low, 0], [1, high, 0], [0, high, 1]], float)
            return pos, np.ones((3, 3)), np.zeros((3, 2)), [[joint]] * 3, np.ones((3, 1)), [[0, 1, 2]]
        parts = [block("head", 1.5, 2), block("chest", .75, 1.5), block("thigh.R", 0, .75), block("upper_arm.L", .75, 1.5)]
        mesh = M.block_mesh(parts)
        self.assertEqual([strip[0].weights[0][0] for strip in mesh.strips], [6, 1, 48, 17])
        self.assertEqual(mesh.strips[2][1].weights, ((1, 1.0),))
        with self.assertRaisesRegex(ValueError, "single joint"):
            M.block_mesh([(*parts[0][:3], [["head"], ["chest"], ["head"]], *parts[0][4:])])

    def test_rigged_model_in_game_axes(self):
        import numpy as np, mod_model as M, rig
        from tests import fake_skeleton
        bones = fake_skeleton.bones()
        glb_at = {b.name: b.glb for b in bones}
        def part(joints, weights, pos):
            n = len(pos)
            return (np.array(pos, float), np.tile([1.0, 0, 0], (n, 1)), np.zeros((n, 2)), [joints] * n, np.tile(weights, (n, 1)), np.array([[0, 1, 2]]))
        parts = [part(["shin.R", "pelvis", "head", "chest"], [.5, .3, .2, .004], [(-.1, 0, 0), (-.1, .5, 0), (-.1, .5, .1)])]
        mesh = M.to_mesh(parts, bones)
        v = mesh.strips[0][0]
        self.assertAlmostEqual(v.pos[0], .1 * rig.METRE); self.assertEqual(v.normal, (-1.0, 0.0, 0.0))  # a GLB's -x is the game's right, +x
        self.assertEqual([b for b, _ in v.weights], [48, 1, 6]); self.assertAlmostEqual(sum(w for _, w in v.weights), 1)  # tiny weights left out
        used = M.used_joints(parts)
        M.check_bind({n: glb_at[n] for n in used}, bones, used)
        with self.assertRaisesRegex(ValueError, "joint pelvis is at"):
            M.check_bind({**{n: glb_at[n] for n in used}, "pelvis": (0, 1.5, 0)}, bones, used)
        with self.assertRaisesRegex(ValueError, "tail"):
            M.to_mesh([part(["tail", "head", "head", "head"], [1, 0, 0, 0], [(0, 0, 0)] * 3)], bones)

    def test_stadium_draw_lists_are_replaced(self):
        import numpy as np, stadium_model as S, eagl_model as E
        from PIL import Image
        data = bytearray(0x200)
        put = lambda at, *v: struct.pack_into(f"<{len(v)}I", data, at, *v)
        data[0x40:0x40 + 24] = struct.pack("<6f", -1, -2, -3, 1, 2, 3)
        put(0x80, *range(1, 9))  # geometry: two quadwords
        put(0xA0, 0x01000000, 0, 0x14000004, 0x30000002, 0x80, 0, 0, 0)
        put(0xC0, 0xA0, 0xC0, 77)  # header, then something kept
        names = ["", "MVPClipTextureBlend0__EAGLMicroCode", "__EAGL::GeoPrimState:::FIFASTBehindCameraState", "x::gpModelViewProjectionMatrix",
                 "FifastClipTextureTranslucent1Bit0__EAGLMicroCode", "__EAGL::GeoPrimState:::FIFASTBehindPS2TransCameraStateAlphaTest",
                 "__COORD4:::FIFASTBehindCameraAlphaFix", "__EAGL::TAR:::RUNTIME_ALLOC::UID=1;SHAPENAME=aaaa,1;", "__EAGL::TAR:::RUNTIME_ALLOC::UID=2;SHAPENAME=aaab,1;"]
        strtab, symtab = b"", struct.pack("<IIIBBH", 0, 0, 0, 0, 0, 0) + struct.pack("<IIIBBH", 0, 0, 0, 3, 0, 1)
        at = {}
        for n in names + ["__BBOX:::Zone_x_b_compile", "__Model:::Zone_x_b_compile"]:
            at[n] = len(strtab); strtab += n.encode() + b"\0"
        for n in names[1:]:
            symtab += struct.pack("<IIIBBH", at[n], 0, 0, 16, 0, 0)
        symtab += struct.pack("<IIIBBH", at["__BBOX:::Zone_x_b_compile"], 0x40, 4, 17, 0, 1) + struct.pack("<IIIBBH", at["__Model:::Zone_x_b_compile"], 0xE0, 4, 17, 0, 1)
        relocs = struct.pack("<8I", 0xA4, 2 << 8 | 2, 0xB0, 1 << 8 | 2, 0xC0, 1 << 8 | 2, 0xC4, 1 << 8 | 2)
        titles = b"\0.data\0.rel.data\0.symtab\0.strtab\0.shstrtab\0"
        out, heads = bytearray(64) + data, [(0,) * 10]
        for title, blob, kind in ((b".data", None, 1), (b".rel.data", relocs, 9), (b".symtab", symtab, 2), (b".strtab", strtab, 3), (b".shstrtab", titles, 3)):
            o, size = (64, len(data)) if blob is None else (len(out), len(blob))
            heads.append((titles.index(title + b"\0"), kind, 0, 0, o, size, 0, 0, 4, 0)); out += blob or b""
        out += bytes(-len(out) % 4)
        struct.pack_into("<I", out, 32, len(out)); struct.pack_into("<HH", out, 48, len(heads), 5)
        out += b"".join(struct.pack("<10I", *h) for h in heads)
        solid, glass = Image.new("RGBA", (16, 16), (9, 9, 9, 255)), Image.new("RGBA", (16, 16), (9, 9, 9, 0))
        part = (np.array([[0, 0, 0], [9, 0, 0], [9, 5, 0], [0, 5, 0]], float), np.zeros((4, 2)), np.full((4, 4), 128.0), np.array([[0, 1, 2], [0, 2, 3]]))
        o, l, images = S.rebuild(bytes(out[:64 + len(data)]), bytes(out[64 + len(data):]), [(glass, [part]), (solid, [part])])
        p = E.Piece(o, l)
        self.assertEqual(sorted(images), ["aaaa", "aaab"])
        (head, begin), = S.lists(p).items()
        self.assertEqual((head, p.word(head + 8)), (0x80, 77))  # 0x80-0xc0 went; what followed moved down
        programs = [p.symbols[p.relocs[a + 4] >> 8][0] for a in range(begin, len(p.data) - 4, 4) if p.word(a) == 0x01000000]
        self.assertEqual(programs, [names[1], names[4]])  # solid first, see-through after
        self.assertEqual(p.word(len(p.data) - 16) if len(p.data) % 16 else 0, 0)
        with self.assertRaisesRegex(ValueError, "empty"):
            S.rebuild(bytes(out[:64 + len(data)]), bytes(out[64 + len(data):]), [])

    def test_new_files_get_a_table_of_their_own(self):
        self.assertEqual(disc_layer.table_hash("/DATA/MODELS.BIG"), 0x39DCE821)
        self.assertEqual(disc_layer.table_hash("/DATA/DATABASE/DB.BIG"), 0x2AE05E07)


if __name__ == "__main__":
    unittest.main()
