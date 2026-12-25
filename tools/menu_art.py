"""The pieces of the game's own menus that a mod's screen can place: cards, tapes, papers, icons and the stat bar.

Each is a clip or shape of one of the game's screens. A screen that takes its picture from the same one ("like") has it already. For the
others the game's package goes into the archive a second time under a name of ours, without its script and layout, and gives its pieces away.
"""
from __future__ import annotations

import copy
import struct

import actionscript
import aptfile as A

SWAP, SKILLS, FOUR = "f_RTS_i_Swap", "f_SK_i_0100", "f_GAME_i_0200"
# name: (screen, number of the piece in it, the box it fills around its own origin)
PIECES = {
    "prompt bar": ("CommonComponents", "underhelp_mov", (4.85, -5.15, 617.85, 43.85)),  # the paper behind the buttons
    "blue card": (SWAP, 11, (0, 0, 197, 249)),
    "red card": (SWAP, 48, (0, 0, 201, 250)),
    "wood": (SWAP, 14, (0, 0, 166, 58)),
    "tape": (SWAP, 30, (0, 0, 190, 35)),
    "brush": (SWAP, 41, (0, 0, 432, 51)),
    "speed icon": (SWAP, 17, (-19.5, -16.05, 49.5, 40.95)),
    "shot icon": (SWAP, 21, (-24, -9, 54, 34)),
    "tricks icon": (SWAP, 23, (0.2, -20.05, 43.2, 44.95)),
    "defence icon": (SWAP, 25, (-6, -13.35, 47, 42.7)),
    "keeper icon": (SWAP, 27, (-9.6, -17.05, 48.4, 41.95)),
    "fire icon": (SWAP, 19, (-19.95, -5.6, 50.05, 30.5)),
    "power icon": (FOUR, 118, (0.05, -17.3, 46.3, 30.45)),
    "panel": (SKILLS, 4, (315.25, 90.3, 615.3, 433.35)),
    "tag": (SKILLS, 61, (0.05, 0, 92.75, 53.8)),
    "paper strip": (SKILLS, 14, (0, 0, 321.8, 50)),
    "frame": (SKILLS, 9, (0, 0, 128, 128)),
    "arrow": (SKILLS, 37, (0, 0, 39.9, 31.55)),
    "splash": (SKILLS, 80, (0.05, 0, 50.4, 50.4)),
    "dark frame": (FOUR, 51, (0, 0, 90.95, 83)),
}
ART = {name: (screen, number) for name, (screen, number, _) in PIECES.items()}
BAR = dict(back=44, frame=49, notch=51)  # of SKILLS, as its clip 52 puts them together
BAR_WIDTH, BAR_START, BAR_LENGTH = 191.0, -86.9, 174.0
GREEN, MORE, LESS = (0x00, 0x89, 0x00), (0x6E, 0xD2, 0x28), (0xC0, 0x24, 0x1C)


def size(name: str): return PIECES[name][2]


def package(screen: str) -> str: return "modart" + screen.replace("_", "").lower()


def pictures(blob: bytes, names) -> bytes:
    """An SHPS file with only these of its images, each with everything stored behind it (its palette)."""
    count = struct.unpack_from("<I", blob, 8)[0]
    found = [(blob[16 + 8 * k:20 + 8 * k], struct.unpack_from("<I", blob, 20 + 8 * k)[0]) for k in range(count)]
    ends = sorted({at for _, at in found}) + [struct.unpack_from("<I", blob, 4)[0]]
    kept = [(n, blob[at:ends[ends.index(at) + 1]]) for n, at in found if n.decode("ascii").strip() in names]
    rows, body = b"", b""
    first = 16 + 8 * len(kept)
    first += -first % 16
    for n, data in kept:
        rows += n + struct.pack("<I", first + len(body))
        body += data + bytes(-len(data) % 16)
    return blob[:4] + struct.pack("<II", first + len(body), len(kept)) + blob[12:16] + rows.ljust(first - 16, b"\0") + body


def shared(archive, screen: str, names):
    """The named pieces of a screen in a package that gives them away, without the screen's other pictures: a menu's memory is small."""
    s = copy.deepcopy(archive.read(screen)); s.name = package(screen); m = s.movie
    wanted, shapes, todo = {ART[n][1] for n in names if n in ART}, set(), []
    if "bar" in names: wanted |= set(BAR.values())
    todo = list(wanted)
    while todo:
        n = todo.pop(); c = m.characters[n]
        if n in shapes: continue
        shapes.add(n)
        if isinstance(c, A.Sprite): todo += [i.character for frame in c.frames for i in frame if isinstance(i, A.Place) and i.character > 0]
    # a shape's picture is the piece in front of it; a plain one, such as the bar's filling, has none
    images = {n - 1 for n in shapes if isinstance(m.characters[n], A.Shape) and isinstance(m.characters[n - 1], A.Image)}
    m.characters = [c if k in shapes | images else None if k == 0 else A.Sprite([[]]) for k, c in enumerate(m.characters)]
    m.frames, m.imports, m.exports = [[A.Action([actionscript.I("stop"), actionscript.I("end")])]], [], []
    for n in sorted(wanted):
        if isinstance(m.characters[n], A.Shape):  # only a clip can be given away
            m.characters.append(A.Sprite([[A.Place(A.Place.CHARACTER | A.Place.MATRIX, 1, n)]]))
            m.exports.append([f"piece{n}", len(m.characters) - 1])
        else: m.exports.append([f"piece{n}", n])
    s.pictures = pictures(s.pictures, {str(m.characters[k].texture) for k in images})
    return s
