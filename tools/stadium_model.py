#!/usr/bin/env python3
"""Build a stadium in the game's format from a GLB scene, using one of the game's stadiums as the frame.

A stadium archive holds pitch.ord/.orl (an EAGL object with one model per Zone_...), pitch.ssh (textures) and text files: wall.dat
(collision), lit.dat (light), and others. This keeps the frame's zones, names and text files, empties the zones' drawing and draws
the new scene in one of them:
  a zone's drawing is a word list: [0x01000000, program], then per batch: texture, matrix, state and texture parameters, and
  [0x14000004, 0x30000000 | quadwords, data, 0, 0]; a data block is a VIF stream for MVPClipTextureBlend: vertex count at 0, strip
  starts * 3 (12 bytes) at 0x14, positions (floats) at 0x17, uv at 0x5f, RGBA8 colours (0x80 = as the texture) at 0xa7, up to 72 vertices.
Units are inches, +y up; the GLB is in metres and mirrored in x (the game is left-handed). Evidence: docs/experiments/mod-content.md.
"""
from __future__ import annotations

import io
import json
import math
import re
import struct
from pathlib import Path

import numpy as np

import eagl_model
import ssh_pack
from mod_model import faces

INCHES = 39.3701
MAX_VERTICES, MAX_STRIPS = 72, 13
MAX_SIDE = 1024  # the GS's largest texture side; every venue of the game has a 1024x512 ground
MATRIX, FADE = "gpModelViewProjectionMatrix", "__COORD4:::FIFASTBehindCameraAlphaFix"
# program, state, where the batch's fields start (the see-through program has one more parameter before them)
SOLID = ("MVPClipTextureBlend0__EAGLMicroCode", "__EAGL::GeoPrimState:::FIFASTBehindCameraState", 0)
CUT_OUT = ("FifastClipTextureTranslucent1Bit0__EAGLMicroCode", "__EAGL::GeoPrimState:::FIFASTBehindPS2TransCameraStateAlphaTest", 1)


def read_scene(path: Path):
    """[(texture PIL image, [(positions, uvs, colours, triangles)])] in game units: everything but the movers."""
    return [(image, parts) for image, parts in read_groups(path).get(None, {}).values()]


def wall_surface(name):
    match = re.fullmatch(r"wall:([0-9]{1,2})(?:[.:].+)?", name)
    if not match or int(match[1]) > 32:
        raise ValueError(f"{name}: use wall:0 through wall:32 for collision meshes")
    return int(match[1])


def validate_walls(walls):
    count = sum(len(points) for _, points in walls)
    if not 1 <= count <= 156:
        raise ValueError("use 1 to 156 wall triangles (the largest original venue is Roma)")
    for surface, points in walls:
        a, b, c = points.transpose(1, 0, 2)
        if not np.isfinite(points).all() or np.any(np.linalg.norm(np.cross(b - a, c - a), axis=1) < 1e-6):
            raise ValueError(f"wall:{surface}: invalid or degenerate collision triangle")
    return count


def wall_data(walls):
    """Write wall.dat from indexed GLB triangles already transformed to game inches."""
    lines = [str(validate_walls(walls))]
    for surface, points in walls:
        # Undo the winding reversal caused by the GLB-to-game reflection.
        for x, y, z in points[:, [0, 2, 1]].reshape(-1, 3):
            lines.append(f"{x:.6f},{y:.6f},{z:.6f},{surface}")
    return ("\r\n".join(lines) + "\r\n").encode("ascii")


def court_size(wall_dat):
    """Half the court's length and width in inches, from a base venue's own wall.dat: where its side walls end. The game keeps this
    size apart from the walls and, while the ball is inside it, does not look at them (0x15c3d8)."""
    rows = [line.replace(b",", b" ").split() for line in wall_dat.splitlines()[1:] if line.strip()]
    x, z = np.abs(np.array([[float(row[0]), float(row[2])] for row in rows])).T
    width = z.max()
    return x[z > width * 0.95].max(), width


def walls_inside(walls, court, margin=4.0):
    """How many triangles reach into the court seen from above, by more than `margin` inches (about the ball's radius)."""
    count = 0
    for _, points in walls:
        for triangle in points:
            shape = [np.asarray(p)[[0, 2]] for p in triangle]
            for axis, limit in enumerate(court):
                for sign in (1, -1):  # cut away what lies beyond this side of the court
                    room = [limit - margin - sign * p[axis] for p in shape]
                    cut = []
                    for i, p in enumerate(shape):
                        if room[i] > 0:
                            cut.append(p)
                        j = (i + 1) % len(shape)
                        if room[i] * room[j] < 0:
                            cut.append(p + (shape[j] - p) * room[i] / (room[i] - room[j]))
                    shape = cut
            count += bool(shape)
    return count


def read_groups(path: Path, *, walls=None) -> dict:
    """{mover name or None: {texture key: (image, parts)}} in game units. A node named `mover:NAME` and everything below it
    belong to mover NAME; the rest is the still scene."""
    from PIL import Image
    raw = path.read_bytes()
    if raw[:4] != b"glTF":
        raise ValueError(f"{path.name} is not a GLB model")
    n, = struct.unpack_from("<I", raw, 12)
    g, blob = json.loads(raw[20:20 + n]), raw[28 + n:]

    def view(i):
        v = g["bufferViews"][i]
        return blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]

    def array(i):
        a = g["accessors"][i]
        kind = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        if g["bufferViews"][a["bufferView"]].get("byteStride", 0) not in (0, np.dtype(kind).itemsize * width):
            raise ValueError(f"{path.name}: interleaved vertex data is not supported; export without it")
        return np.frombuffer(view(a["bufferView"]), kind, a["count"] * width, a.get("byteOffset", 0)).reshape(a["count"], width)

    images = {}

    def texture(material):
        pbr = g["materials"][material].get("pbrMetallicRoughness", {})
        if "baseColorTexture" in pbr:
            i = g["textures"][pbr["baseColorTexture"]["index"]]["source"]
            if i not in images:
                images[i] = Image.open(io.BytesIO(view(g["images"][i]["bufferView"]))).convert("RGBA")
            return ("image", i), images[i]
        colour = tuple(round(255 * c) for c in pbr.get("baseColorFactor", (1, 1, 1, 1)))
        return ("colour", colour), Image.new("RGBA", (16, 16), colour)

    out = {}
    nodes = [(i, np.eye(4), None) for i in g["scenes"][g.get("scene", 0)]["nodes"]]
    seen = set()
    while nodes:
        i, parent, mover = nodes.pop()
        if i in seen:
            raise ValueError(f"{path.name}: node {i} appears twice or has a cycle")
        seen.add(i)
        node = g["nodes"][i]
        if str(node.get("name", "")).startswith("mover:"):
            mover = node["name"].removeprefix("mover:")
        local = np.eye(4)
        if "matrix" in node:
            local = np.array(node["matrix"], float).reshape(4, 4).T
        else:
            x, y, z, w = node.get("rotation", (0, 0, 0, 1))
            local[:3, :3] = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]) * node.get("scale", (1, 1, 1))
            local[:3, 3] = node.get("translation", (0, 0, 0))
        world = parent @ local
        nodes += [(c, world, mover) for c in node.get("children", [])]
        for p in g["meshes"][node["mesh"]]["primitives"] if "mesh" in node else []:
            at = p["attributes"]
            if p.get("mode", 4) != 4:
                raise ValueError(f"{path.name}: export triangles")
            pos = array(at["POSITION"]).astype(float) @ world[:3, :3].T + world[:3, 3]
            pos = pos * (-INCHES, INCHES, INCHES)
            if node.get("name", "").startswith("wall:"):
                if mover is not None:
                    raise ValueError("collision walls cannot move")
                surface = wall_surface(node["name"])
                idx = array(p["indices"]) if "indices" in p else np.arange(len(pos))
                if idx.dtype.kind not in "iu" or not idx.size or idx.min() < 0 or idx.max() >= len(pos):
                    raise ValueError("invalid wall indices")
                if walls is not None:
                    triangles = pos[idx.reshape(-1, 3)]
                    if np.linalg.det(world[:3, :3]) < 0:
                        triangles = triangles[:, [0, 2, 1]]
                    walls.append((surface, triangles))
                continue
            if "TEXCOORD_0" not in at or "indices" not in p:
                raise ValueError(f"{path.name}: {node.get('name')} needs indexed triangles with UVs")
            colours = np.full((len(pos), 4), 128.0)
            if "COLOR_0" in at:
                c = array(at["COLOR_0"]).astype(float) / {"u1": 255, "u2": 65535}.get(array(at["COLOR_0"]).dtype.str[1:], 1)
                colours[:, :c.shape[1]] = c * 128
            key, image = texture(p["material"])
            out.setdefault(mover, {}).setdefault(key, (image, []))[1].append(
                (pos, array(at["TEXCOORD_0"]).astype(float), colours, array(p["indices"]).reshape(-1, 3)))
    return out


def cut_out(image) -> bool:
    return image.getchannel("A").getextrema()[0] < 128


def batches(parts):
    """Vertex batches [(positions, uvs, colours, strip starts)] of one texture."""
    strips = []
    for pos, uv, colour, tris in parts:
        for f in faces_fast(tris):
            strips.append([(pos[i], uv[i], colour[i]) for i in f])
    now = []
    for s in strips:
        if now and (sum(map(len, now)) + len(s) > MAX_VERTICES or len(now) == MAX_STRIPS):
            yield now
            now = []
        now.append(s)
    if now:
        yield now


def faces_fast(tris):
    """Two triangles that follow each other and share an edge become a quad."""
    out, i, tris = [], 0, [list(map(int, t)) for t in tris]
    while i < len(tris):
        pair = faces(tris[i:i + 2])
        if len(pair) == 1 and i + 1 < len(tris):
            out.append(pair[0])
            i += 2
        else:
            out.append(tris[i])
            i += 1
    return out


def block(batch, shift=0) -> bytes:
    verts = [v for s in batch for v in s]
    k = len(verts)
    starts, at = [], 0
    for s in batch[:-1]:
        at += len(s)
        starts.append(3 * at)
    starts += [0] * (12 - len(starts))
    out = struct.pack("<6I", 0x6C01C000, k, 0, 0, 0, 0x6E01C014 + shift) + bytes(starts[:4]) + struct.pack("<I", 0x6E01C015 + shift) + bytes(starts[4:8])
    out += struct.pack("<I", 0x6E01C016 + shift) + bytes(starts[8:]) + struct.pack("<I", 0x6C00C017 + shift | k << 16)
    out += b"".join(struct.pack("<4f", *v[0], 1.0) for v in verts) + struct.pack("<I", 0x6C00C05F + shift | k << 16)
    out += b"".join(struct.pack("<4f", *v[1], 1.0, 0.0) for v in verts) + struct.pack("<I", 0x6E00C0A7 + shift | k << 16)
    out += b"".join(bytes(min(255, max(0, round(c))) for c in v[2]) for v in verts)
    out += struct.pack("<I", 0x17000000)
    return out + bytes(-len(out) % 16)


def symbol(piece, part: str) -> int:
    hits = [i for i, s in enumerate(piece.symbols) if part in s[0]]
    if not hits:
        raise ValueError(f"the frame stadium does not use {part}")
    return hits[0]


def shape_symbols(piece) -> dict[str, int]:
    """First texture symbol per SHAPENAME without extra states."""
    out = {}
    for i, s in enumerate(piece.symbols):
        m = re.fullmatch(r"__EAGL::TAR:::RUNTIME_ALLOC::UID=\d+;SHAPENAME=(\w+),1;", s[0])
        if m:
            out.setdefault(m[1], i)
    return out


def lists(piece) -> dict[int, int]:
    """Every drawing list: header address -> begin. The header follows the list: its begin, and the header's own address."""
    programs = {i for i, s in enumerate(piece.symbols) if s[0].endswith("__EAGLMicroCode")}
    out = {}
    for at, info in piece.relocs.items():
        if info == piece.local and piece.relocs.get(at + 4) == piece.local and piece.word(at + 4) == at:
            begin = piece.word(at)
            if piece.word(begin) == 0x01000000 and piece.relocs.get(begin + 4, 0) >> 8 in programs:
                out[at] = begin
    return out


def zone_of(piece, header: int) -> str:
    """The zone whose bounding box comes last before the header."""
    boxes = [(s[1], s[0].removeprefix("__BBOX:::")) for s in piece.symbols if s[0].startswith("__BBOX:::") and s[1] <= header]
    return max(boxes)[1]


def compact(piece, found: dict[int, int]) -> set[int]:
    """Drop the lists' words and the geometry only they draw; what is left moves down, with every pointer.
    Returns the headers' new addresses."""
    words = [(begin, head // 16 * 16) for head, begin in found.items()]
    in_words = lambda at: any(a <= at < b for a, b in words)
    # Geometry something else points into stays (Rio's morph zones animate their vertices through a skeleton);
    # its list is still emptied, so it is never drawn.
    pointed = sorted(piece.word(at) for at, info in piece.relocs.items() if info == piece.local and not in_words(at) and at not in found)
    drop = list(words)
    for head, begin in found.items():
        for at in range(begin, head, 4):
            if piece.word(at) >> 16 == 0x3000 and piece.relocs.get(at + 4) == piece.local:
                data = piece.word(at + 4)
                end = data + (piece.word(at) & 0xFFFF) * 16
                if not any(data <= p < end for p in pointed):
                    drop.append((data, end))
    joined = []
    for a, b in sorted((a, b) for a, b in drop if b > a):
        if joined and a <= joined[-1][1]:
            joined[-1][1] = max(b, joined[-1][1])
        else:
            joined.append([a, b])
    moved = lambda at: at - sum(min(at, b) - a for a, b in joined if at > a)
    inside = lambda at: any(a <= at < b for a, b in joined)
    data, last = bytearray(), 0
    for a, b in joined:
        data += piece.data[last:a]
        last = b
    data += piece.data[last:]
    relocs = {}
    for at, info in piece.relocs.items():
        if inside(at):
            continue
        if info == piece.local:
            target = piece.word(at)
            if inside(target) and at not in found:
                raise ValueError(f"the frame's object points into dropped geometry at {at:#x}")
            struct.pack_into("<I", data, moved(at), moved(target))
        relocs[moved(at)] = info
    kept = {moved(h) for h in found}
    piece.symbols = [(n, moved(v) if sec == 1 else v, i, sec) for n, v, i, sec in piece.symbols]
    piece.data, piece.relocs = data, relocs
    return kept


def drawing(piece, items) -> int:
    """Append data blocks and a drawing list; returns the list's address. Items: (kind, texture symbol, batch)."""
    matrix = symbol(piece, MATRIX)
    words, relocs, now = [], {}, None
    put = lambda *values: words.extend(values)

    def sym(i, addend=0):
        relocs[len(words)] = i
        words.append(addend)

    for kind, texture, batch in items:
        program, state, shift = kind
        data = block(batch, shift)
        at = piece.append(data)
        if kind != now:
            put(0x01000000); sym(symbol(piece, program))
        put(0x03000001); sym(texture, 0x40000000)
        put(0x0E000000)
        if kind != now:
            put(0x05000005, 8); sym(matrix); put(0x20000000, 0, 0x01000404, 0x05000000, 0x6C04C001)
        else:
            put(0x05000001, 8); sym(matrix); put(0x6C04C001)
        put(0x07000001, 0x10); sym(symbol(piece, state)); put(0x6C08C005)
        if shift:
            put(0x05000001, 2); sym(symbol(piece, FADE)); put(0x6C01C00D)
        put(0x06010001, 0xE); sym(texture); put(0x6C07C00D + shift)
        put(0x14000004, 0x30000000 | len(data) // 16); sym(None, at); put(0, 0)
        now = kind
    words.append(0)
    start = piece.append(struct.pack(f"<{len(words)}I", *words))
    for i, s in relocs.items():
        piece.relocs[start + 4 * i] = piece.local if s is None else s << 8 | 2
    return start


def set_bounds(piece, box: int, head: int, end: int, low, high) -> None:
    was = struct.unpack_from("<6f", piece.data, box)
    size = [max(abs(a), abs(b), 1e-3) for a, b in zip(low, high)]
    was_size = [max(abs(was[k]), abs(was[k + 3])) for k in range(3)]
    near = lambda at, v: all(abs(x - y) <= 1e-4 * max(1, abs(y)) for x, y in zip(struct.unpack_from(f"<{len(v)}f", piece.data, at), v))
    centre = [(a + b) / 2 for a, b in zip(low, high)]
    radius = float(np.linalg.norm(np.subtract(high, low))) / 2
    for at in range(head, end - 48, 4):
        if near(at, (*was[:3], 1.0, *was[3:], 1.0)):
            struct.pack_into("<12f", piece.data, at, *low, 1.0, *high, 1.0, *centre, radius)
        elif near(at, (*(4 * x for x in was_size), 1.0, *(2 * x for x in was_size))):
            struct.pack_into("<8f", piece.data, at, *(4 * x for x in size), 1.0, *(2 * x for x in size), 0.0)
    struct.pack_into("<6f", piece.data, box, *low, *high)


def main_zone(piece, found=None, visibility: str | None = None) -> str:
    """The zone the scene is drawn in: the frame's b, a or ground zone.

    Prefer a zone with a drawing list for each visibility group. Berlin's b zone
    has one list for three groups and stays hidden. Its a zone covers all four."""
    found = lists(piece) if found is None else found
    zones = [z for h in sorted(found) if "_collision_" not in (z := zone_of(piece, h))]
    order = [z for end in ("_b_compile", "_a_compile", "_ground_compile") for z in zones if z.endswith(end)]
    groups = {z: int(n) for z, n in re.findall(r"^(Zone_\w+),(\d+)\r?$", visibility or "", re.M)}
    whole = [z for z in order if not z.endswith("_ground_compile") and zones.count(z) >= groups.get(z, math.inf)]
    zone = next(iter(whole or order), None)
    if zone is None:
        raise ValueError("the frame stadium has no main zone")
    return zone


def show_always(text: str, zones) -> str:
    """visibility.dat with every group of these zones shown by all cameras. Per zone "Zone_x_compile,N" then N groups
    "name,side camera,end camera,cutscenes" (1 = drawn); Westway's moving zones are cutscene-only (0,0,1) and its b zone
    is hidden from the side camera."""
    lines, out, i = text.split("\n"), [], 0
    want = set(zones)
    while i < len(lines):
        line = lines[i]; out.append(line); i += 1
        head = line.rstrip("\r").split(",")
        if len(head) == 2 and head[0] in want and head[1].isdigit():
            for _ in range(int(head[1])):
                g = lines[i]; end = "\r" if g.endswith("\r") else ""
                name = g.rstrip("\r").split(",")[0]
                out.append(f"{name},1,1,1{end}"); i += 1
    return "\n".join(out)


def rebuild(ord_: bytes, orl: bytes, scene, movers=None, visibility: str | None = None) -> tuple[bytes, bytes, dict]:
    """(pitch.ord, pitch.orl, {shape name: image}) with the scene in place of everything the frame draws.

    movers: {frame zone (without _compile): (scene, [offset of each path point from the first, inches])}; each is drawn in that
    zone, whose geometry the game moves along its path. Its bounds cover the whole way. visibility: the frame's visibility.dat."""
    if movers is not None and not isinstance(movers, dict):
        raise ValueError("movers must be an object")
    movers = movers or {}
    piece = eagl_model.Piece(ord_, orl)
    found = {h: b for h, b in lists(piece).items() if "_collision_" not in zone_of(piece, h)}
    target_zone = main_zone(piece, found, visibility)
    zones = {zone_of(piece, h) for h in found}
    for zone in movers:
        if zone + "_compile" not in zones:
            raise ValueError(f"the frame stadium draws nothing in {zone}")
    heads = sorted(compact(piece, found))
    shapes = shape_symbols(piece)
    pictures = [image for image, _ in scene]
    for mover_scene, _ in movers.values():
        pictures += [image for image, _ in mover_scene if not any(image is q for q in pictures)]
    if len(pictures) > len(shapes):
        raise ValueError(f"the scene has {len(pictures)} textures; {len(shapes)} are possible")
    if not scene:
        raise ValueError("the scene is empty")
    sym_of, images = {}, {}
    for image, (shape, sym) in zip(pictures, sorted(shapes.items())):
        images[shape] = image
        sym_of[id(image)] = sym

    def items_of(groups):
        items, low, high = [], np.full(3, np.inf), np.full(3, -np.inf)
        for image, parts in groups:
            for b in batches(parts):
                items.append((CUT_OUT if cut_out(image) else SOLID, sym_of[id(image)], b))
            for pos, *_ in parts:
                low, high = np.minimum(low, pos.min(0)), np.maximum(high, pos.max(0))
        items.sort(key=lambda i: i[0][2])  # see-through last
        return items, low, high

    end_of_frame = len(piece.data)
    nothing = ((np.zeros(3), np.zeros(2), np.zeros(4)),) * 3
    items, low, high = items_of(scene)
    empty = drawing(piece, [(SOLID, items[0][1], [nothing])])
    lists_of = {target_zone: (drawing(piece, items), low, high)}
    for zone, (mover_scene, offsets) in movers.items():
        m_items, m_low, m_high = items_of(mover_scene)
        if not m_items:
            raise ValueError(f"mover in {zone} has no geometry")
        lows = [m_low + np.asarray(o, float) for o in offsets] + [m_low]
        highs = [m_high + np.asarray(o, float) for o in offsets] + [m_high]
        lists_of[zone + "_compile"] = (drawing(piece, m_items), np.min(lows, 0), np.max(highs, 0))
    boxes = sorted(s[1] for s in piece.symbols if s[0].startswith("__BBOX:::"))
    done = set()
    for head in heads:
        zone = zone_of(piece, head)
        if zone in lists_of and zone not in done:
            done.add(zone)
            start, z_low, z_high = lists_of[zone]
            piece.pointer(head, start)
            box = max(b for b in boxes if b <= head)
            after = min([b for b in boxes if b > head] + [end_of_frame])
            set_bounds(piece, box, head, after, z_low.tolist(), z_high.tolist())
        else:
            piece.pointer(head, empty)
    return (*piece.files(), images)


# ---------------------------------------------------------------- moving_geo.dat
# A count line, then per zone "Zone_name,1" and PATH0 (Num_Locators, LoopType, per locator Velocity, Pos, Wait), then a count of
# PLANE blocks (pictures that travel with it). Positions in inches, game axes. The zone's vertices are where it is at locator 0; the
# game moves them by (position - Pos of locator 0). Velocity at locator i points along the stretch that arrives there (from i - 1),
# its length the speed in inches per second (every venue's movers: 2 locators, LoopType 0).

def mover_zones(text: str) -> list[str]:
    """Zones that have a path, in file order."""
    return re.findall(r"^(Zone_\w+),1\r?\nPATH0", text, re.M)


def set_path(text: str, zone: str, points, speed: float, waits) -> str:
    """moving_geo.dat with zone's path replaced; everything else unchanged. points in inches (game axes)."""
    nl = "\r\n" if "\r\n" in text else "\n"
    m = re.search(rf"^{zone},1{nl}PATH0{nl}Num_Locators,(\d+){nl}LoopType,(-?\d+){nl}", text, re.M)
    if not m:
        raise ValueError(f"moving_geo.dat has no path for {zone}")
    lines = text[m.end():].split(nl)
    rest = nl.join(lines[4 * int(m[1]):])
    pts = [np.asarray(p, float) for p in points]
    out = [f"{zone},1", "PATH0", f"Num_Locators,{len(pts)}", f"LoopType,{m[2]}"]
    for i, p in enumerate(pts):
        d = p - pts[i - 1]
        v = d / max(np.linalg.norm(d), 1e-9) * speed
        out += [f"Locator{i}", "Velocity," + ",".join(f"{x:.7g}" for x in v), "Pos," + ",".join(f"{x:.7g}" for x in p), f"Wait,{waits[i]:g}"]
    return text[:m.start()] + nl.join(out) + nl + rest


def textures(names, images, size=64) -> bytes:
    """pitch.ssh: the scene's pictures under their shape names and tiny ones for the rest.

    Sides become powers of two from 16 to 1024, as in the game's own venues (each has a 1024x512 ground, a few 512 strips,
    and mostly 64 to 256 pictures); 8-bit pictures of at most 32 are enlarged to `size` without blur."""
    from PIL import Image
    grey = Image.new("RGBA", (16, 16), (128, 128, 128, 255))
    out = {}
    for n in sorted(names):
        im = images.get(n, grey)
        side = [max(16, min(MAX_SIDE, 2 ** round(np.log2(max(1, s))))) for s in im.size]
        if im.size[0] <= 32 and n in images:  # pixel art: enlarged without blur
            side = [max(s, size) for s in side]
        out[n] = im if im.size == tuple(side) else im.resize(side, Image.NEAREST if im.size[0] <= 32 else Image.LANCZOS)
    return ssh_pack.build(out)


def package(archive: bytes, glb: Path, extra: dict[str, bytes], movers: dict | None = None) -> bytes:
    """A stadium archive (stadium.big, unpacked) made from the frame archive, the scene and replaced text files.

    movers: {name: {"path": [[x, y, z] metres, ...], "speed": m/s, "wait": seconds or [per point]}}. GLB nodes named mover:NAME
    are modelled where the mover is at its first point; each takes one of the frame's moving zones, in the order given."""
    import disc_layer
    files = {n: archive[o:o + s] for n, o, s in disc_layer.big_index(archive)}
    walls = []
    groups = read_groups(glb, walls=walls)
    if walls:
        if "wall.dat" in extra:
            raise ValueError("choose either wall: meshes or files.wall.dat")
        files["wall.dat"] = wall_data(walls)
    if movers is not None and not isinstance(movers, dict):
        raise ValueError("movers must be an object")
    movers = movers or {}
    named = set(groups) - {None}
    if named - set(movers):
        raise ValueError(f"the model has movers without a path in content.json: {', '.join(sorted(named - set(movers)))}")
    if set(movers) - named:
        raise ValueError(f"content.json has movers the model does not have (nodes named mover:NAME): {', '.join(sorted(set(movers) - named))}")
    placed = {}
    if movers:
        text = files.get("moving_geo.dat", b"").decode("latin1")
        piece = eagl_model.Piece(files["pitch.ord"], files["pitch.orl"])
        drawn = {zone_of(piece, h).removesuffix("_compile") for h in lists(piece)}
        free = [z for z in mover_zones(text) if z in drawn]
        if len(movers) > len(free):
            raise ValueError(f"{len(movers)} movers; this frame stadium has {len(free)} ({', '.join(free)})")
        for (name, m), zone in zip(movers.items(), free):
            if not isinstance(m, dict) or set(m) - {"path", "speed", "wait"}:
                raise ValueError(f"mover {name}: expected an object with path, speed and optional wait")
            def numeric(x):
                return type(x) in (int, float) and math.isfinite(x)
            path = m.get("path")
            if not isinstance(path, list) or len(path) < 2 or any(not isinstance(p, list) or len(p) != 3 or not all(map(numeric, p)) for p in path):
                raise ValueError(f"mover {name}: path is a list of at least two [x, y, z] points (metres)")
            speed = m.get("speed")
            if not numeric(speed) or speed <= 0:
                raise ValueError(f"mover {name}: speed is metres per second, above 0")
            wait = m.get("wait", 0)
            waits = wait if isinstance(wait, list) else [wait] * len(path)
            if len(waits) != len(path) or any(not numeric(w) or w < 0 for w in waits):
                raise ValueError(f"mover {name}: wait is seconds, one number or one per point")
            pts = [np.asarray(p, float) * (-INCHES, INCHES, INCHES) for p in path]
            text = set_path(text, zone, pts, speed * INCHES, waits)
            placed[zone] = ([(image, parts) for image, parts in groups[name].values()], [p - pts[0] for p in pts[1:]])
        files["moving_geo.dat"] = text.encode("latin1")
    still = [(image, parts) for image, parts in groups.get(None, {}).values()]
    visibility = files.get("visibility.dat", b"").decode("latin1")
    piece = eagl_model.Piece(files["pitch.ord"], files["pitch.orl"])
    main = main_zone(piece, visibility=visibility)
    files["pitch.ord"], files["pitch.orl"], images = rebuild(files["pitch.ord"], files["pitch.orl"], still, placed, visibility)
    if "visibility.dat" in files:
        files["visibility.dat"] = show_always(visibility, [main] + [z + "_compile" for z in placed]).encode("latin1")
    names = set(re.findall(rb"SHAPENAME=(\w+),", files["pitch.orl"]))
    frame_ssh = files["pitch.ssh"]
    files["pitch.ssh"] = textures({n.decode() for n in names}, images)
    for n, data in extra.items():
        if n not in files:
            raise ValueError(f"the stadium has no file {n}; it has {', '.join(sorted(files))}")
        files[n] = data
    crowd(files, frame_ssh, "crowds.dat" in extra)
    return disc_layer.big_pack(files, 128)


def crowd(files: dict, frame_ssh: bytes, own: bool) -> None:
    """The frame's crowd leaves with the rest of what the frame draws; a pack's own crowds.dat keeps the frame's crowd pictures.

    Each crowd model draws with a picture of pitch.ssh (MODEL,model,picture,...). Without it the game files one crowd material per
    level into a table sized by PARAMS and writes past it into the heap, and a later match load hangs in the allocator."""
    if "crowds.dat" not in files:
        return
    models = re.findall(r"^MODEL,(\w+),(\w+),", files["crowds.dat"].decode("latin1"), re.M)
    if not own:
        for n in ["crowds.dat"] + [f"{m}.{x}" for m, _ in models for x in ("ord", "orl")]:
            files.pop(n, None)
        return
    import ssh_decode
    from PIL import Image
    have, frame = set(ssh_pack.names(files["pitch.ssh"])), ssh_pack.names(frame_ssh)
    entries = ssh_decode.images(frame_ssh)
    pictures = {}
    for _, picture in models:
        if picture in have or picture in pictures:
            continue
        if picture not in frame:
            raise ValueError(f"crowds.dat draws with the picture {picture}, which the frame stadium does not have ({', '.join(frame)})")
        w, h, pixels = ssh_decode.decode_indexed8(frame_ssh, entries[frame.index(picture)])
        pictures[picture] = Image.frombytes("RGBA", (w, h), pixels)
    if pictures:
        files["pitch.ssh"] = ssh_pack.add(files["pitch.ssh"], pictures)

def budget(archive, scene, path):
    """Report empirical load budgets. A larger archive is a risk, not a proven hard limit."""
    import disc_layer
    import ssh_decode
    walls = []
    groups = read_groups(path, walls=walls)
    triangles = sum(len(t) for g in groups.values() for _, parts in g.values() for *_, t in parts)
    base_size = sum(n for _, _, n in disc_layer.big_index(archive))
    at, size = next((o, n) for name, o, n in disc_layer.big_index(scene) if name == "pitch.ssh")
    pictures = ssh_decode.images(scene[at:at+size])
    warnings = []
    if len(scene) > base_size:
        warnings.append(f"archive {len(scene)} bytes exceeds the base payload {base_size}, reduce geometry or textures")
    if size > 1_712_480 * 1.1:
        warnings.append(f"pitch.ssh {size} bytes exceeds 110% of the largest original texture set")
    base = next((archive[o:o + n] for name, o, n in disc_layer.big_index(archive) if name == "wall.dat"), None)
    if walls and base:
        court = court_size(base)
        inside = walls_inside(walls, court)
        if inside:
            length, width = (v / INCHES for v in court)
            warnings.append(f"{inside} wall triangles are inside the base stadium's court ({length:.2f} m by {width:.2f} m from the centre): "
                            "the ball goes through walls there")
    if triangles > 20_000:
        warnings.append(f"{triangles} triangles exceeds the approximate 10,000 quad guideline")
    return dict(archive_bytes=len(scene), base_bytes=base_size, texture_bytes=size, pictures=len(pictures),
                triangles=triangles, wall_triangles=sum(len(points) for _, points in walls), movers=sorted(set(groups) - {None}), warnings=warnings)
