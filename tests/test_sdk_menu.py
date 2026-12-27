"""tools/sdk_menu.py and tools/apt/archive.py on a small disc made here."""
import struct
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "apt"), str(ROOT / "tests")]
import aptfile as A  # noqa: E402
import archive  # noqa: E402
import disc_layer  # noqa: E402
import refpack  # noqa: E402
import sdk_menu  # noqa: E402
from test_aptfile import I, sample  # noqa: E402

FE, BH, NEXT = "DATA/APTANIMS/FE.VIV", "DATA/APTANIMS/FE.BH", "DATA/NEXT.BIN"


def movie(title):
    m = sample()
    m.frames[1].append(A.Action([I("push_string", title), I("push_one"), I("get_string_variable", "_parent"), I("push_string", "feSetScreenTitle"),
                                 I("call_method_pop"), I("push_string", "audiosfx?sub=playsfx&name=kFOCUS"), I("push_this"), I("command"),
                                 I("push_string", "stadium?sub=setvenuebyid&venueid="), I("push_one"), I("add"), I("push_this"), I("command"), I("end")]))
    return m


def disc(at: Path, names=("f_MAIN_i_0100", "f_MAIN_i_0200", "menu_item"), match=False):
    """An extracted disc with one menu archive, its index, and a file right behind that leaves the archive no room."""
    big = disc_layer.big_pack({f"{n}.big": refpack.encode(archive.Screen(n, movie(n), b"shapes" + n.encode()).pack()) for n in names}, 64)
    rows = disc_layer.big_index(big)
    unpacked = [len(refpack.decode(big[o:o + s])) for _, o, s in rows]
    bh = b"VivF" + struct.pack("<I", 16 + 16 * len(rows)) + struct.pack(">II", len(rows), 16 + 16 * len(rows))
    bh += b"".join(struct.pack(">4I", o, s, u, archive.name_hash(n)) for (n, o, s), u in zip(rows, unpacked)) + struct.pack(">I", len(big)).ljust(16, b"\0")
    files, sector, lines, meta = {BH: bh, FE: big, NEXT: b"next"}, 100, ["TOTAL_SECTORS\t2000\tLAYER1_START\t0"], bytearray(2048)
    if match: files.update({"DATA/APTANIMS/IG.VIV": big, "DATA/APTANIMS/IG.BH": bh})
    for name, data in files.items():
        (at / name).parent.mkdir(parents=True, exist_ok=True); (at / name).write_bytes(data)
        lines.append("\t".join(["FILE", "0", str(sector), str(len(data)), name, name]))
        record = bytearray(33) + name.rsplit("/", 1)[-1].encode() + b";1"
        for offset, value in ((2, sector), (10, len(data))): struct.pack_into("<I", record, offset, value); struct.pack_into(">I", record, offset + 4, value)
        meta += record
        sector += max(4, (len(data) + 2047) // 2048)
    (at / "disc_manifest.tsv").write_text("\n".join(lines) + "\n"); (at / "disc_meta.bin").write_bytes(meta)
    return at


def reads(layer: Path, first: int, size: int) -> bytes:
    """What the runtime gives for these bytes of the disc: the files of the manifest at their sectors."""
    out = bytearray(size)
    for line in (layer / "disc_manifest.tsv").read_text().splitlines():
        f = line.split("\t")
        if f[0] != "FILE": continue
        at, data = int(f[2]) * 2048, (Path(f[5]) if Path(f[5]).is_absolute() else layer / f[5]).read_bytes()
        lo, hi = max(at, first), min(at + len(data), first + size)
        if lo < hi: out[lo - first:hi - first] = data[lo - at:hi - at]
    return bytes(out)


class Menus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.at = Path(tmp.name)
        self.disc = disc(self.at / "disc")

    def test_changed_and_new_screens_are_where_the_index_says(self):
        layer = disc_layer.Layer(self.disc)
        fe = archive.Archive(layer)
        fe.put(archive.Screen("f_MAIN_i_0200", movie("changed " * 4000)))
        fe.put(archive.Screen("f_MINE_i_0001", movie("mine")))
        sizes = fe.save()
        layer.write(self.at / "out")
        self.assertEqual(set(sizes), {"f_MAIN_i_0200", "f_MINE_i_0001"})
        bh = disc_layer.Layer(self.at / "out").read(BH)
        rows = {r[3]: r for r in (struct.unpack_from(">4I", bh, 16 + 16 * k) for k in range(struct.unpack_from(">I", bh, 8)[0]))}
        start = int(layer.rows[FE][1][2]) * 2048
        self.assertEqual(len(rows), 4)
        for name in ("f_MAIN_i_0100", "f_MAIN_i_0200", "menu_item", "f_MINE_i_0001"):
            at, size, unpacked, _ = rows[archive.name_hash(name + ".big")]
            data = refpack.decode(reads(self.at / "out", start + at, size))
            self.assertEqual(len(data), unpacked)
            text = "\n".join(sdk_menu.script(m := archive.Screen.unpack(name, data).movie, m.frames[1][-1].code))
            self.assertIn({"f_MAIN_i_0200": "changed changed", "f_MINE_i_0001": "mine"}.get(name, name), text)
        self.assertEqual(reads(self.at / "out", start, 64), (self.disc / FE).read_bytes()[:64])  # the disc's own archive is not touched
        end = struct.unpack_from(">I", bh, 16 + 16 * 4)[0]
        self.assertTrue(all(at + size <= end for at, size, _, _ in rows.values()))

    def test_a_layer_made_from_a_layer_keeps_its_screens(self):
        """The built-in screens' layer, then the mods' on top of it."""
        first = disc_layer.Layer(self.disc)
        fe = archive.Archive(first); fe.put(archive.Screen("f_MINE_i_0001", movie("mine"))); fe.save(); first.write(self.at / "one")
        second = disc_layer.Layer(self.at / "one")
        fe = archive.Archive(second)
        self.assertIn("f_MINE_i_0001", fe)
        self.assertLessEqual(set(second.patches()), set(first.patches()))  # the first layer's are given to the game too
        fe.put(archive.Screen("f_OTHER_i_0001", movie("other"))); fe.put(archive.Screen("menu_item", movie("changed"))); fe.save(); second.write(self.at / "two")
        layer = disc_layer.Layer(self.at / "two")
        start, whole = int(layer.rows[FE][1][2]) * 2048, archive.Archive(layer)
        for name in ("f_MAIN_i_0100", "menu_item", "f_MINE_i_0001", "f_OTHER_i_0001"):
            at, size, _, _ = whole.rows[whole.names.index(name)]
            self.assertEqual(reads(self.at / "two", start + at, size), whole.stored(name))
            title = {"f_MINE_i_0001": "mine", "f_OTHER_i_0001": "other", "menu_item": "changed"}.get(name, name)
            self.assertIn(title, [i.value for i in whole.read(name).movie.frames[1][-1].code])
        self.assertEqual(reads(self.at / "two", start, len(first.read(FE))), first.read(FE))

    def test_two_archives_added_to_twice_do_not_overwrite_each_other(self):
        layer = disc_layer.Layer(self.disc)
        layer.attach(FE, b"a" * 3000); layer.attach(NEXT, b"b" * 5000); layer.write(self.at / "one")
        layer = disc_layer.Layer(self.at / "one")
        at = layer.attach_at(FE); layer.attach(FE, b"c" * 7000); layer.write(self.at / "two")
        layer = disc_layer.Layer(self.at / "two")
        start = {n: int(layer.rows[n][1][2]) * 2048 for n in (FE, NEXT)}
        self.assertEqual(reads(self.at / "two", start[FE] + at, 7000), b"c" * 7000)
        first, second = layer.attached[FE][0], layer.attached[NEXT][0]
        self.assertEqual(reads(self.at / "two", first[0] * 2048, 3000), b"a" * 3000)
        self.assertEqual(reads(self.at / "two", second[0] * 2048, 5000), b"b" * 5000)

    def test_nothing_changed_leaves_the_layer_alone(self):
        layer = disc_layer.Layer(self.disc)
        self.assertEqual(archive.Archive(layer).save(), {})
        self.assertFalse(layer.changed or layer.attached)

    def test_small_numbers_have_a_sign(self):
        m = movie("Title")
        code = [x for op, v in (("push_byte", 255), ("push_byte", 7), ("push_short", 65356), ("push_short", 200)) for x in (I("push_string", "x"), I(op, v), I("set_variable"))]
        self.assertEqual(sdk_menu.script(m, [*code, I("end")]), ["x = -1;", "x = 7;", "x = -180;", "x = 200;"])

    def test_commands_and_texts(self):
        m = movie("Title")
        self.assertEqual(sdk_menu.commands(m)["stadium?sub=setvenuebyid"], {"venueid"})
        self.assertIn("Title", sdk_menu.texts(m))

    def sent(self, *lines):
        """What `commands` finds in a movie whose script reads like this."""
        with unittest.mock.patch.object(sdk_menu, "script", lambda movie, code: list(lines)):
            return sdk_menu.commands(type("Movie", (), {"streams": lambda self: [None]})())

    def test_commands_are_named_by_what_they_do(self):
        self.assertEqual(self.sent('command("mc?cmd=load&data=gamedata", this);', 'command("mc?cmd=select&option=" + r2, this);',
                                   'command("pause?gameControl=" + buttonId, this);', 'command("Playgame", this);', 'command(r1 + ".swf", clip);'),
                         {"mc?cmd=load": {"data"}, "mc?cmd=select": {"option"}, "pause?gameControl": set(), "Playgame": set()})

    def test_a_command_given_to_a_function_or_put_together_first(self):
        self.assertEqual(self.sent('Load("init", 1);', 'Load("height", 2);', "function Load(what, row) {", '  command("Avatar?sub=" + what + "&cat=" + row, this);', "}"),
                         {"Avatar?sub=init": {"cat"}, "Avatar?sub=height": {"cat"}})
        self.assertEqual(self.sent('  r4 = "Game?sub=setup&users=" + n;', "  while (i < n) {", '    r4 = r4 + "&name" + i + "=" + names[i];', "  }", "  command(r4, this);"),
                         {"Game?sub=setup": {"users", "nameN"}})

    def test_the_reference_is_what_the_notes_say(self):
        known = sdk_menu.notes()
        self.assertEqual(sdk_menu.REFERENCE.read_text(encoding="utf-8"), sdk_menu.reference(known), "run ./restreet sdk menu reference")
        for key, c in known["commands"].items():
            self.assertRegex(key, r"^\w+(\?(sub|cmd|gameControl)(=\w+)?)?$")
            self.assertEqual(set(c), {"does", "arguments", "results", "source", "confirmed"}, key)
            self.assertIn(c["source"], ("script", "program"), key)
        self.assertFalse(set(known["unsent"]) & set(known["commands"]))


if __name__ == "__main__":
    unittest.main()
