"""A mod's own pictures in its menus: a PNG of the mod's folder as one of the game's packages of a single picture.

  p = load(where, find, name, PART)       checks and reads it; find(where, name) gives the path, or says why there is none
  archive.put(package(archive, key, p))   the package a screen loads into a clip of its own
  archive.put(background(archive, key, p))  the same as a background the screen manager can load

Nothing is made by hand but the picture: the shape (a quad with one texture over all of it) is the one the game's own arrows and backgrounds
have, each a package with nothing else in it. A screen loads a picture into a clip that is there, as the game does its button icons. It does
not import it: the game puts an imported package that arrives late into a clip that does not exist, and writes to address 0. Every picture has a
package of its own, named by its mod and its path: two mods can both have a logo.png. Shown in game 2026-12-27.
"""
from __future__ import annotations

import copy
import hashlib
import struct
import sys
from pathlib import Path

sys.path[:0] = [p for p in (str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent / "apt")) if p not in sys.path]
import actionscript  # noqa: E402
import aptfile as A  # noqa: E402

PART, BACKGROUND = (256, 256), (640, 480)  # the largest one of a part, and the largest background (the size of the game's own)
SMALLEST = 8
MAX_BYTES = 4 << 20  # of the file: many times what a picture of this size needs
MAX_PICTURES, MAX_PIXELS = 16, 4 * 256 * 256  # in one screen: different ones, and their pixels together
DONOR, DONOR_BACK, SHAPE, TEXTURE = "ArrBRight", "f_bg_options", 2, "1"  # packages of one shape, number 2, that draws texture 1


class PictureError(ValueError): pass


def key(owner: str, name: str) -> str: return hashlib.sha256(f"{owner}\0{name}".encode("utf-8", "surrogatepass")).hexdigest()[:12]


def load(where: str, find, name, most):
    """The picture as RGBA, or a PictureError that names the file, what is wrong and what to do; None without find. The size is read before the pixels are."""
    if not isinstance(name, str) or not name: raise PictureError(f"{where} must be the path of a PNG file in the mod's folder, such as \"pictures/logo.png\"")
    if "\\" in name or name.startswith(("/", "~")) or name[1:2] == ":" or any(ord(c) < 32 for c in name) or any(p in ("", ".", "..") for p in name.split("/")):
        raise PictureError(f"{where}: {name!r} is not inside the mod's folder; put the picture there and write its path from that folder, with forward slashes: pictures/logo.png")
    if not find: return None
    try: path = find(where, name)
    except ValueError as e: raise PictureError(f"{e}. A picture is a file of its own in the mod's folder; check its name, capital letters too") from None
    from PIL import Image
    with open(path, "rb") as f: head = f.read(33)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR" or len(head) < 33: raise PictureError(f"{where}: {name} is not a PNG picture; export it as PNG (another name is not enough)")
    w, h, depth = struct.unpack(">IIB", head[16:25])
    if w > most[0] or h > most[1]: raise PictureError(f"{where}: {name} is {w}x{h}; the largest is {most[0]}x{most[1]}, so make it smaller (width and height can show it larger)")
    if w < SMALLEST or h < SMALLEST: raise PictureError(f"{where}: {name} is {w}x{h}; the smallest is {SMALLEST}x{SMALLEST}. Add an empty border")
    if depth > 8: raise PictureError(f"{where}: {name} has {depth} bits per channel; export it as an 8-bit PNG")
    size = path.stat().st_size
    if size > MAX_BYTES: raise PictureError(f"{where}: {name} is {size >> 10} KB; the limit is {MAX_BYTES >> 10} KB. Export it without extra data")
    try:
        with Image.open(path, formats=("PNG",)) as im: return im.convert("RGBA")
    except (OSError, SyntaxError, ValueError, struct.error) as e: raise PictureError(f"{where}: {name} is damaged ({e}); export or copy it again") from None


def stored_size(size) -> tuple[int, int]:
    """The console takes widths in steps of 8 and heights in steps of 4."""
    return -(-size[0] // 8) * 8, -(-size[1] // 4) * 4


def spread(im):
    """The colour of the nearest seen pixels in place of a clear one's, which is mixed in where the picture is drawn at another size: no dark rim."""
    from PIL import Image, ImageFilter
    if im.getchannel("A").getextrema()[0] == 255: return im
    alpha, out = im.getchannel("A"), im
    soft = im
    for _ in range(3):  # each time a little further out
        soft = soft.convert("RGBa").filter(ImageFilter.BoxBlur(1)).convert("RGBA")
        solid = soft.getchannel("A").point(lambda a: 255 if a else 0)
        known = out.getchannel("A").point(lambda a: 255 if a else 0)
        under = Image.new("RGBA", im.size); under.paste(soft, mask=solid); under.paste(out, mask=known)
        out = soft = under
    out.putalpha(alpha)
    seen = im.getcolors(256)
    if not seen or out.getcolors(256): return out
    # All its own colours fit, so the ones under the clear pixels take only the places that are left.
    room = 256 - sum(c[3] > 0 for _, c in seen)
    few = out.convert("RGB").quantize(room, Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGBA"); few.putalpha(alpha)
    out.paste(few, mask=alpha.point(lambda a: 0 if a else 255))
    return out


def reduced(im) -> tuple[bytes, bytes]:
    """(pixels, stored palette): the picture's own colours when there are at most 256."""
    from PIL import Image
    import ssh_pack
    own = im.getcolors(256)
    if own:
        colours = [c for _, c in sorted(own, key=lambda x: x[1])]
        place = {c: n for n, c in enumerate(colours)}
        raw = im.tobytes()
        return bytes(place[tuple(raw[k:k + 4])] for k in range(0, len(raw), 4)), stored_palette(colours)
    if im.getchannel("A").getextrema()[0] < 255: return ssh_pack.indexed(im, im.size, Image.BICUBIC)
    few = im.convert("RGB").quantize(256, Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    few = im.convert("RGB").quantize(palette=few, dither=Image.Dither.FLOYDSTEINBERG)
    p = few.getpalette("RGB")
    return few.tobytes(), stored_palette([(*p[k:k + 3], 255) for k in range(0, len(p), 3)])


def stored_palette(colours) -> bytes:
    import ssh_pack
    out = bytearray(1024)
    for n, (r, g, b, a) in enumerate(colours): out[4 * ssh_pack.swizzle(n):4 * ssh_pack.swizzle(n) + 4] = bytes((r, g, b, (a + 1) // 2))
    return bytes(out)


def _filled(archive, donor, name, im):
    import ssh_pack
    from PIL import Image
    s = copy.deepcopy(archive.read(donor))
    s.name = name
    im = spread(im.resize(stored_size(im.size), Image.BICUBIC) if im.size != stored_size(im.size) else im)
    out, (pixels, colours) = bytearray(ssh_pack.build({TEXTURE: im})), reduced(im)
    at = struct.unpack_from("<I", out, 20)[0] + 16  # behind the heads of the picture and of its palette
    out[at:at + len(pixels)] = pixels
    out[at + len(pixels) + 16:at + len(pixels) + 16 + 1024] = colours
    s.pictures = bytes(out)
    s.shapes = fitted(s.shapes, s.movie.characters[SHAPE].bounds, im.size)
    return s


def fitted(shapes: bytes, bounds, size) -> bytes:
    """The object file with all of a texture of this size on its quad. Its data starts with the matrix that leads from a place in the shape to
    one in the texture, in pixels: the scales on the diagonal, the way to go in the last row (compared in six packages of one shape)."""
    left, top, right, bottom = bounds
    sections, each = struct.unpack_from("<I", shapes, 32)[0], struct.unpack_from("<H", shapes, 46)[0]
    at, = struct.unpack_from("<I", shapes, sections + each + 16)  # the first section behind the empty one is .data
    if [round(v * 100) for v in struct.unpack_from("<2f", shapes, at + 64)] != [round(v * 100) for v in (left, top)]: raise ValueError("the shape of this disc's pictures is not the one that is known")
    x, y = size[0] / (right - left), size[1] / (bottom - top)
    return shapes[:at] + struct.pack("<16f", x, 0, 0, 0, 0, y, 0, 0, 0, 0, 1, 0, -left * x, -top * y, 0, 1) + shapes[at + 64:]


def package(archive, name: str, im):
    s = _filled(archive, DONOR, name, im)
    left, top, _, _ = s.movie.characters[SHAPE].bounds
    s.movie.frames = [[A.Place(A.Place.CHARACTER | A.Place.MATRIX, 1, SHAPE, x=-left, y=-top)]]  # its corner at 0, 0
    s.movie.exports, s.movie.imports = [], []
    return s


def side(archive) -> tuple:
    """Width and height of what a package shows."""
    left, top, right, bottom = archive.read(DONOR).movie.characters[SHAPE].bounds
    return right - left, bottom - top


def background(archive, name: str, im):
    """Over the whole screen. The manager gives a wide screen its own files for the game's backgrounds alone, so this one makes itself wide.
    It scales a clip of its own: a scale put on the manager's clip stays there, and the game's own backgrounds are black from then on."""
    s = _filled(archive, DONOR_BACK, name, im)
    m = s.movie
    left, top, right, bottom = m.characters[SHAPE].bounds
    wide, high = right - left, bottom - top
    code = f'if (_parent.wideScreen == "1") {{ _x = 0; back._xscale = {100 * 854 / 640}; }} else {{ _x = 106.5; }}'
    matrix = (640 / wide, 0.0, 0.0, 480 / high)
    m.characters.append(A.Sprite([[A.Place(A.Place.CHARACTER | A.Place.MATRIX, 1, SHAPE, matrix, -left * matrix[0], -top * matrix[3])]]))
    m.frames = [[A.Place(A.Place.CHARACTER | A.Place.MATRIX | A.Place.NAME, 1, len(m.characters) - 1, name="back"), A.Action(actionscript.compile_script(m, code))]]
    return s
