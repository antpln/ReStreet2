"""A mod's own pictures in its menus (tools/menu_pictures.py and what menu_content.py does with them), on made-up pictures and packages."""
import os
import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "apt"), str(ROOT / "tests")]
import aptfile as A  # noqa: E402
import archive  # noqa: E402
import decompile  # noqa: E402
import menu_content as M  # noqa: E402
import menu_pictures as P  # noqa: E402
import mod_content  # noqa: E402
import ssh_decode  # noqa: E402
from apt_machine import Clip, run  # noqa: E402
from test_aptfile import sample  # noqa: E402
from test_menu_content import Game  # noqa: E402

BOUNDS = (-10.0, -20.0, 30.0, 20.0)


def object_file(bounds=BOUNDS):
    """As much of a shape's object file as is read: the sections, and .data with the matrix and the corner behind it."""
    data = struct.pack("<16f", *[7.0] * 16) + struct.pack("<8f", bounds[0], bounds[1], 0, bounds[2], bounds[3], 0, 0, 0)
    head = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF", 1, 8, 1, 0, 0, 64 + len(data), 0, 52, 0, 0, 40, 2, 0).ljust(64, b"\0")
    return head + data + bytes(40) + struct.pack("<10I", 0, 1, 3, 0, 64, len(data), 0, 0, 16, 0)


class Front:
    """An archive in which every package has shape 2, one texture and a frame."""
    def __init__(self): self.put_ = {}

    def __contains__(self, name): return True

    def read(self, name):
        if name in self.put_: return self.put_[name]
        if name not in (P.DONOR, P.DONOR_BACK): return archive.Screen(name, sample(), b"")
        m = A.Movie(26, 26, 16, [[A.Place(6, 1, 2)]], [None, A.Image(1), A.Shape(BOUNDS, 2)], [], [], [])
        return archive.Screen(name, m, object_file(), b"")

    def put(self, s): self.put_[s.name] = s


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.at = Path(t.name); self.mod = self.folder("mod")

    def folder(self, name):
        (self.at / name / "pictures").mkdir(parents=True)
        return self.at / name

    def find(self, folder=None):
        content = mod_content.Content.__new__(mod_content.Content); content.folder = folder or self.mod
        return content.pack_file

    def picture(self, name="pictures/logo.png", size=(64, 32), ink=(200, 30, 30, 255), folder=None):
        im = Image.new("RGBA", size, ink); im.save((folder or self.mod) / name, "PNG"); return im

    def pack(self, owner="a", folder=None, *parts, **screen):
        return M.Pack(owner, {"values": {"on": True}, "screens": {"s": {"title": "t", "parts": list(parts) or [{"image": "pictures/logo.png", "x": 10, "y": 20}], **screen}}}, self.find(folder))


class Loading(Base):
    def refused(self, message, name="pictures/logo.png", background=False):
        if background: call = lambda: self.pack("a", None, {"text": "a", "x": 1, "y": 1}, background={"image": name})
        else: call = lambda: self.pack("a", None, {"image": name, "x": 1, "y": 1})
        with self.assertRaisesRegex(M.MenuError, message) as e: call()
        self.assertIn("menus.screens.s." + ("background.image" if background else "parts[0].image"), str(e.exception))

    def test_only_files_of_the_folder(self):
        self.picture(); self.picture("secret.png", folder=self.at)
        for name in ("../secret.png", "pictures/../../secret.png", str(self.at / "secret.png"), "C:/secret.png", "pictures\\logo.png", "~/secret.png", "pictures//logo.png", "./pictures/logo.png", "a\n.png"):
            self.refused("is not inside the mod's folder; put the picture there", name)
            self.refused("is not inside the mod's folder", name, background=True)
        for name in (3, None, "", ["pictures/logo.png"], {}): self.refused("must be the path of a PNG file", name)
        self.refused(r"no file pictures/other\.png\. .*check its name", "pictures/other.png")
        self.refused("no file pictures", "pictures")

    @unittest.skipIf(os.name == "nt", "links need rights there")
    def test_no_links(self):
        self.picture("secret.png", folder=self.at)
        (self.mod / "pictures/link.png").symlink_to(self.at / "secret.png")
        (self.mod / "out").symlink_to(self.at, target_is_directory=True)
        for name in ("pictures/link.png", "out/secret.png"): self.refused("symlink is not allowed", name)

    def test_what_is_wrong_with_a_file_is_said(self):
        file = self.mod / "pictures/logo.png"
        file.write_bytes(b"GIF89a" + bytes(60)); self.refused(r"pictures/logo\.png is not a PNG picture; export it as PNG")
        file.write_bytes(b""); self.refused("is not a PNG picture")
        self.picture(size=(257, 20)); self.refused("is 257x20; the largest is 256x256, so make it smaller")
        self.picture(size=(641, 480)); self.refused("is 641x480; the largest is 640x480", background=True)
        self.picture(size=(8, 7)); self.refused("the smallest is 8x8")
        Image.new("I;16", (16, 16)).save(file); self.refused("has 16 bits per channel; export it as an 8-bit PNG")
        self.picture(); whole = file.read_bytes()
        file.write_bytes(whole[:60]); self.refused("is damaged .*; export or copy it again")
        file.write_bytes(whole + bytes(P.MAX_BYTES)); self.refused("the limit is 4096 KB")
        file.write_bytes(whole[:16] + struct.pack(">II", 60000, 60000) + whole[24:]); self.refused("is 60000x60000")  # never unpacked

    def test_every_kind_of_png(self):
        for mode in ("1", "L", "LA", "P", "RGB", "RGBA"):
            Image.new(mode, (16, 16)).save(self.mod / "pictures/logo.png"); self.pack()

    def test_a_screen_has_a_limit(self):
        parts = []
        for k in range(P.MAX_PICTURES + 1): self.picture(f"pictures/{k}.png", (16, 16)); parts.append({"image": f"pictures/{k}.png", "x": 1, "y": 1})
        self.pack("a", None, *parts[:-1], *parts[:-1])  # the same ones again are not more
        with self.assertRaisesRegex(M.MenuError, r"parts\[16\]\.image: a screen can show 16 different"): self.pack("a", None, *parts)
        for k in range(5): self.picture(f"pictures/{k}.png", (256, 256))
        self.pack("a", None, *parts[:4])
        with self.assertRaisesRegex(M.MenuError, r"parts\[4\]\.image: with pictures/4.png .* more than 262144 pixels"): self.pack("a", None, *parts[:5])


class Building(Base):
    def decoded(self, screen):
        entry, = ssh_decode.images(screen.pictures)
        w, h, pixels = ssh_decode.decode_indexed8(screen.pictures, entry)
        return Image.frombytes("RGBA", (w, h), pixels)

    def test_a_picture_becomes_a_package(self):
        im = Image.new("RGBA", (101, 63), (0, 0, 0, 0)); im.paste((250, 200, 0, 255), (20, 10, 60, 50)); im.save(self.mod / "pictures/logo.png")
        pack = self.pack(); s = P.package(Front(), "p", pack.images["pictures/logo.png", P.PART])
        out = self.decoded(s); self.assertEqual(out.size, (104, 64))
        self.assertEqual((out.getpixel((40, 30))[:3], out.getpixel((40, 30))[3] >= 254, out.getpixel((2, 2))[3]), ((250, 200, 0), True, 0))
        corner = s.movie.frames[0][0]; self.assertEqual((corner.x + BOUNDS[0], corner.y + BOUNDS[1]), (0, 0))
        x, _, _, _, _, y, *_, tx, ty, _, _ = struct.unpack_from("<16f", s.shapes, 64)  # the quad's corners lead to those of the texture
        self.assertEqual([round(v, 3) for v in (x * -10 + tx, y * -20 + ty, x * 30 + tx, y * 20 + ty)], [0, 0, 104, 64])
        self.assertEqual(s.shapes[128:], object_file()[128:])
        A.read(*A.write(s.movie))

    def test_colours(self):
        few = Image.new("RGBA", (16, 16)); few.putdata([(n, 255 - n, 7, 255) for n in range(256)])
        pixels, _ = P.reduced(few); self.assertEqual(len(set(pixels)), 256)  # none is lost
        many = Image.new("RGBA", (64, 64)); many.putdata([(x * 4, y * 4, 9, 255) for y in range(64) for x in range(64)])
        clear = many.copy(); clear.putalpha(Image.linear_gradient("L").resize((64, 64)))
        for im in (few, many, clear):
            pixels, palette = P.reduced(im); self.assertEqual((len(pixels), len(palette)), (im.width * im.height, 1024))
        rim = Image.new("RGBA", (16, 16)); rim.paste((255, 255, 255, 255), (8, 0, 16, 16))
        self.assertEqual(P.spread(rim).getpixel((7, 8)), (255, 255, 255, 0))  # clear still, and no black to mix in
        self.assertEqual(P.spread(rim).getpixel((8, 8)), (255, 255, 255, 255))

    def test_a_screen_shows_it_where_it_says(self):
        self.picture()
        parts = [{"image": "pictures/logo.png", "x": 100, "y": 50}, {"image": "pictures/logo.png", "x": 100, "y": 50, "width": 128}, {"image": "pictures/logo.png", "x": 100, "y": 50, "height": 8}, {"image": "pictures/logo.png", "x": 0, "y": 0, "width": 640, "height": 480}]
        pack = self.pack("a", None, *parts); s = M.new_screen(Front(), pack, "s", pack.screens["s"])
        name = pack.image_name("pictures/logo.png")
        self.assertFalse([i for i in s.movie.imports if i[0] == name])  # an import that arrives late is written to address 0
        script = "\n".join(x for i in s.movie.frames[1] if isinstance(i, A.Action) for x in decompile.script(s.movie, i.code))
        for k in range(4): self.assertIn(f'command("{name}.swf", modImage{k}.image);', script)
        placed = [i for i in s.movie.frames[0] if isinstance(i, A.Place) and (i.name or "").startswith("modImage")]
        def box(i): return [round(v, 3) for v in (i.x, i.y, i.matrix[0] * 40, i.matrix[3] * 40)]
        self.assertEqual([box(i) for i in placed], [[100, 50, 64, 32], [100, 50, 128, 64], [100, 50, 16, 8], [0, 0, 640, 480]])

    def test_two_mods_have_a_picture_of_the_same_name(self):
        fe, other = Front(), self.folder("other"); self.picture(); self.picture(ink=(0, 0, 255, 255), folder=other)
        menus = M.Menus(None); menus.archives = lambda packs: {"FE": fe}; fe.save = lambda: {}
        for owner, folder in (("a", self.mod), ("b", other)):
            data = {"screens": {"s": {"title": "t", "background": {"image": "pictures/logo.png"}, "parts": [{"image": "pictures/logo.png", "x": 1, "y": 1}]}}}
            menus.apply(owner, data, file=self.find(folder))
        menus.finish()
        inks = [self.decoded(fe.put_[p.image_name("pictures/logo.png")]).getpixel((5, 5))[:3] for p in menus.packs]
        self.assertEqual(inks, [(200, 30, 30), (0, 0, 255)])
        self.assertEqual(len({p.background("s") for p in menus.packs} & fe.put_.keys()), 2)

    def test_it_comes_and_goes(self):
        self.picture(); part = {"image": "pictures/logo.png", "x": 1, "y": 1}
        pack = self.pack("a", None, part, {**part, "if": "on"}, items=[{"text": "On", "toggle": "on"}])
        g = Game(pack, "s"); g.clip["modImage1"] = Clip(); seen = []
        for _ in range(2): g.press("next"); seen.append(g.clip["modImage1"]["_visible"])
        self.assertEqual([bool(v) for v in seen], [False, True])
        self.assertNotIn("modImages =", self.pack().screen("s", self.pack().screens["s"]))  # one that is always there needs no script

    def test_a_background(self):
        self.picture(size=(320, 240)); pack = self.pack("a", None, {"text": "a", "x": 1, "y": 1}, background={"image": "pictures/logo.png"})
        name = pack.background("s"); self.assertRegex(name, r"\Af_bg_mod_[0-9a-f]{12}\Z")
        self.assertTrue(pack.target("w", {"open": "s"}).endswith(f":s:{name}:MAIN"))
        self.assertIn("f_bg_default", pack.target("w", {"open": "s", "background": "f_bg_default"}))
        s = P.background(Front(), name, pack.images["pictures/logo.png", P.BACKGROUND]); held = s.movie.frames[0][0]; place = s.movie.characters[held.character].frames[0][0]
        self.assertEqual((held.name, held.x, held.y, held.matrix), ("back", 0, 0, (1, 0, 0, 1)))
        self.assertEqual([round(v) for v in (place.x + place.matrix[0] * BOUNDS[0], place.y + place.matrix[3] * BOUNDS[1], place.matrix[0] * 40, place.matrix[3] * 40)], [0, 0, 640, 480])
        for wide, at in (("0", (106.5, None)), ("1", (0, 133.4375))):  # the manager's clip is only moved, as by the game's own: a scale would stay on it
            clip = Clip({"_parent": Clip({"wideScreen": wide}), "back": Clip()}); run(s.movie, s.movie.frames[0][1].code, clip, lambda t: "")
            self.assertEqual((clip["_x"], clip["back"].get("_xscale")), at); self.assertNotIn("_xscale", clip)
        for bad in ({"image": "pictures/logo.png", "x": 1}, {}, 3, "back.png"):
            with self.assertRaisesRegex(M.MenuError, "menus.screens.s.background"): self.pack("a", None, {"text": "a", "x": 1, "y": 1}, background=bad)

    def test_colours_that_fit_stay_as_they_are(self):
        im = Image.new("RGBA", (32, 32))
        for k in range(255): im.putpixel((k % 32, k // 32 * 2), (k, 255 - k, k * 7 % 256, 255))
        out = P.spread(im); self.assertLessEqual(len(out.getcolors(1024)), 256)
        self.assertEqual(*([i.getpixel((x, y)) for y in range(32) for x in range(32) if i.getpixel((x, y))[3]] for i in (out, im)))
        self.assertEqual(out.getchannel("A").tobytes(), im.getchannel("A").tobytes())

    def test_damaged_and_hostile_files_are_refused_or_read(self):
        def chunk(kind, data): return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        def png(w, h, depth=8, colour=6, *more, data=None, lace=0):
            raw = zlib.compress(bytes((w * 4 + 1) * h)) if data is None else data
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colour, 0, 0, lace)) + b"".join(chunk(*c) for c in more) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
        bomb = zlib.compress(bytes(64 << 20), 9); at = self.mod / "pictures/logo.png"; read = 0
        def load():
            nonlocal read
            try: im = P.load("w", self.find(), "pictures/logo.png", P.PART)
            except P.PictureError as e: self.assertIn("w", str(e)); return
            self.assertTrue(im.mode == "RGBA" and im.width <= 256 and im.height <= 256); read += 1
        for data in (png(16, 16, data=bomb), png(16, 16, 8, 6, (b"zTXt", b"a\0\0" + bomb)), png(16, 16, 8, 6, (b"iCCP", b"a\0\0" + bomb)), png(16, 16, 8, 6, (b"iTXt", b"a\0\1\0\0\0" + bomb)),
                     png(2 ** 31, 2 ** 31, data=b""), png(16, 2 ** 31, data=b""), png(16, 16, 8, 3), png(16, 16, 8, 3, (b"PLTE", b"\1\2")), png(16, 16, 3), png(16, 16, 8, 5), png(16, 16, lace=9), png(16, 16)[:40]):
            at.write_bytes(data); load()
        rng = random.Random(3)
        whole = [png(16, 16), png(16, 16, lace=1), png(16, 16, 8, 3, (b"PLTE", bytes(range(48))), (b"tRNS", bytes(9)), data=zlib.compress(bytes(17 * 16)))]
        for _ in range(1500):
            data = bytearray(rng.choice(whole))
            for _ in range(rng.randint(1, 4)):
                k = rng.randrange(8, len(data)); what = rng.random()
                if what < .7: data[k] = rng.randrange(256)
                elif what < .85: del data[k:k + rng.randint(1, 20)]
                else: data[k:k] = rng.randbytes(rng.randint(1, 20))
                if len(data) < 12: break
            for k in range(8, len(data) - 11):  # with checksums that are right, so that more than those is tried
                size = int.from_bytes(data[k:k + 4], "big")
                if data[k + 4:k + 8].isalpha() and k + 12 + size <= len(data): data[k + 8 + size:k + 12 + size] = struct.pack(">I", zlib.crc32(data[k + 4:k + 8 + size]))
            at.write_bytes(data); load()
        self.assertGreater(read, 50)

    def test_a_shape_that_is_not_known_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not the one that is known"): P.fitted(object_file(), (1.0, 2.0, 3.0, 4.0), (8, 8))


if __name__ == "__main__":
    unittest.main()
