"""Stadium authoring, baked light and offline previews. Adapted from the local Atlanta and Paris scene kits.

World units are metres, y up. The pitch is x -16.83..16.83, z -9.35..9.35 (ReStreet docs/installing-mods.md).
Lighting is baked like the game's own venues: unique surfaces (ground, facades) carry their light in the picture,
tiling surfaces get it in vertex colours (1.0 = the picture as is, up to 2.0 brighter).
"""

from __future__ import annotations

import math
from pathlib import Path

from dataclasses import dataclass, field

import glb

import numpy as np
from PIL import Image

from sdk_errors import unknown

PITCH_X, PITCH_Z = 16.83, 9.35


# ---------------------------------------------------------------- light
@dataclass
class Light:
    pos: tuple
    colour: tuple
    power: float  # brightness at 1 m
    reach: float = 12.0  # distance where it has faded out
    down: float = 0.0  # >0: a lamp facing down, cone sharpness
    shadows: bool = True


@dataclass
class World:
    lights: list = field(default_factory=list)
    boxes: list = field(default_factory=list)  # occluders: (low, high)
    screens: list = field(default_factory=list)  # see-through occluders: (origin, u, v, alpha HxW, opacity)
    ambient: tuple = (0.075, 0.08, 0.115)
    sky: tuple = (0.05, 0.06, 0.10)  # extra light from above (moon, city glow)

    def occluder(self, low, high):
        self.boxes.append((np.asarray(low, float), np.asarray(high, float)))

    def light_at(self, p, n, *, shadows=True, ao=None):
        """Light (N x 3) reaching points p (N x 3) of normal n (3,) or (N x 3)."""
        p = np.asarray(p, float).reshape(-1, 3)
        n = np.broadcast_to(np.asarray(n, float), p.shape)
        out = np.tile(np.asarray(self.ambient, float), (len(p), 1))
        out += np.asarray(self.sky)[None] * np.clip(0.5 + 0.5 * n[:, 1:2], 0, 1)
        if ao is not None:
            out *= ao[:, None]
        for L in self.lights:
            d = np.asarray(L.pos, float)[None] - p
            dist = np.linalg.norm(d, axis=1) + 1e-6
            u = d / dist[:, None]
            lam = np.clip((u * n).sum(1), 0, 1)
            fall = L.power / (1 + dist**2) * np.clip(1 - (dist / L.reach) ** 2, 0, 1) ** 2
            if L.down:
                fall *= np.clip(u[:, 1], 0, 1) ** L.down  # lamp points down: light leaves below it
            k = lam * fall
            live = k > 1e-4
            if shadows and L.shadows and live.any():
                k[live] *= self.visible(p[live] + n[live] * 0.02, np.asarray(L.pos, float))
            out += k[:, None] * np.asarray(L.colour, float)[None]
        return out

    def visible(self, p, q):
        """1 where the segment p -> q is free of occluder boxes (soft at the edges is not attempted)."""
        d = q[None] - p
        vis = np.ones(len(p))
        for lo, hi in self.boxes:
            with np.errstate(divide="ignore", invalid="ignore"):
                t0 = (lo[None] - p) / d
                t1 = (hi[None] - p) / d
            tmin = np.nanmax(np.minimum(t0, t1), axis=1)
            tmax = np.nanmin(np.maximum(t0, t1), axis=1)
            hit = (tmax >= np.maximum(tmin, 1e-4)) & (tmin < 0.999)
            vis[hit] = 0.0
        for o, u, v, alpha, opacity in self.screens:
            n = np.cross(u, v)
            den = d @ n
            with np.errstate(divide="ignore", invalid="ignore"):
                t = ((o - p) @ n) / den
            ok = (t > 1e-4) & (t < 0.999) & np.isfinite(t)
            if not ok.any():
                continue
            x = p[ok] + t[ok, None] * d[ok] - o
            s = (x @ u) / (u @ u)
            r = (x @ v) / (v @ v)
            inside = (s >= 0) & (s < 1) & (r >= 0) & (r < 1)
            H, W = alpha.shape
            a = np.zeros(len(s))
            a[inside] = alpha[
                ((1 - r[inside]) * H).astype(int).clip(0, H - 1), (s[inside] * W).astype(int).clip(0, W - 1)
            ]
            idx = np.flatnonzero(ok)
            vis[idx] *= 1 - opacity * a
        return vis

    def screen(self, o, u, v, alpha, opacity=0.8):
        self.screens.append(
            (np.asarray(o, float), np.asarray(u, float), np.asarray(v, float), np.asarray(alpha, float), opacity)
        )


def tone(x, exposure=1.0):
    """Light to picture brightness: soft roll-off, keeps the darks dark."""
    x = np.asarray(x) * exposure
    return 1 - np.exp(-x * 1.25)


# ---------------------------------------------------------------- scene
@dataclass
class Camera:
    eye: np.ndarray
    forward: np.ndarray
    up: np.ndarray
    projection: dict

    @classmethod
    def from_node(cls, world, camera, turn, center, scale):
        kind = camera["type"]
        if kind not in ("perspective", "orthographic"):
            raise ValueError(f"unknown camera type {kind}")
        params = dict(camera[kind])
        for key in ("znear", "zfar", "xmag", "ymag"):
            if key in params:
                params[key] *= scale
        if not all(math.isfinite(params[k]) for k in ("znear", "zfar", "xmag", "ymag", "yfov") if k in params):
            raise ValueError("non-finite camera parameter")
        if kind == "perspective":
            if not 0 < params["yfov"] < math.pi or params["znear"] <= 0:
                raise ValueError("invalid camera field of view or near plane")
            if not 0 < params.get("aspectRatio", 1) < math.inf:
                raise ValueError("invalid camera aspect ratio")
        elif min(params["xmag"], params["ymag"]) <= 0 or params["znear"] < 0 or "zfar" not in params:
            raise ValueError("invalid orthographic camera")
        if params.get("zfar", math.inf) <= params["znear"]:
            raise ValueError("camera far plane must be beyond its near plane")
        eye = turn @ (world[:3, 3] - center) * scale
        forward = -turn @ world[:3, 2]
        right = np.cross(forward, turn @ world[:3, 1])
        if not np.isfinite([eye, forward, right]).all() or min(np.linalg.norm(forward), np.linalg.norm(right)) < 1e-12:
            raise ValueError("invalid camera transform")
        forward /= np.linalg.norm(forward)
        up = np.cross(right / np.linalg.norm(right), forward)
        return cls(eye, forward, up, {"type": kind, kind: params})

    def matrix(self, mirror_x):
        m = np.eye(4)
        m[:3, :] = np.column_stack((np.cross(self.forward, self.up), self.up, -self.forward, self.eye))
        if mirror_x:
            m[0] *= -1
            m[:, 0] *= -1  # rebuild a right-handed camera after reflecting the scene
        return m.T.flatten().tolist()


class Scene:
    """Build in pitch metres. mirror_x=True compensates for the game conversion, including winding and motion."""

    def __init__(self, mirror_x=True):
        self.mirror_x = mirror_x
        self.mats: dict[str, Image.Image] = {}
        self.parts: dict[str, list] = {}
        self.cameras: dict[str, Camera] = {}
        self.walls = []
        self.movers: dict[str, "Scene"] = {}

    def camera(self, name, eye, target, fov=60, up=(0, 1, 0)):
        """Aim a perspective camera in authored coordinates. Supply a horizontal up vector for overhead shots."""
        if not name or name in self.cameras:
            raise ValueError("choose a unique, nonempty camera name")
        world = np.eye(4)
        world[:3, 3] = eye
        world[:3, 2] = np.asarray(eye) - target
        world[:3, 1] = up
        projection = {"type": "perspective", "perspective": {"yfov": math.radians(fov), "znear": 0.02}}
        self.cameras[name] = Camera.from_node(world, projection, np.eye(3), np.zeros(3), 1)

    def mover(self, name):
        """A part that travels (content.json movers[name]), modelled where it is at its path's first point. Shares the materials."""
        if name not in self.movers:
            m = Scene(self.mirror_x)
            m.mats = self.mats
            self.movers[name] = m
        return self.movers[name]

    def material(self, name, image):
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        self.mats[name] = image
        self.parts.setdefault(name, [])
        return name

    def mesh(self, mat, points, uv, triangles, colours=1.0):
        """Add indexed triangles with a UV pair and optional RGB multiplier per point."""
        if mat not in self.mats:
            raise ValueError(f"unknown material {mat!r}")
        p, t, indices = np.asarray(points, float), np.asarray(uv, float), np.asarray(triangles)
        if p.ndim != 2 or p.shape[1] != 3 or t.shape != (len(p), 2):
            raise ValueError("mesh expects N xyz points and N uv pairs")
        c = np.broadcast_to(np.asarray(colours, float), p.shape)
        if not (np.isfinite(p).all() and np.isfinite(t).all() and np.isfinite(c).all()):
            raise ValueError("mesh contains non-finite values")
        if (
            indices.ndim != 2
            or indices.shape[1] != 3
            or indices.dtype.kind not in "iu"
            or not indices.size
            or indices.min() < 0
            or indices.max() >= len(p)
        ):
            raise ValueError("triangles must be triples of valid vertex indices")
        self.parts.setdefault(mat, []).append((p, t, c, indices))

    def poly(self, mat, pts, uvs, cols=1.0):
        """A convex polygon with corners in counter-clockwise order from the front."""
        self.mesh(mat, pts, uvs, [(0, i, i + 1) for i in range(1, len(pts) - 1)], cols)

    def path(self, points):
        """Convert authored mover points for the content.json path field."""
        return [[-x if self.mirror_x else x, y, z] for x, y, z in points]

    def quad(
        self,
        mat,
        o,
        u,
        v,
        *,
        uv=((0, 1), (1, 1), (1, 0), (0, 0)),
        light=None,
        world=None,
        div=(1, 1),
        normal=None,
        tint=(1, 1, 1),
    ):
        """Rectangle from corner o along u (picture right) and v (picture up). `uv`: of the corners o, o+u, o+u+v, o+v.
        With `world`, colours come from its lights at each vertex of a div grid; else from `light` (a float or rgb)."""
        o, u, v = (np.asarray(a, float) for a in (o, u, v))
        uv = np.asarray(uv, float)
        n = normal if normal is not None else np.cross(u, v)
        n = np.asarray(n, float) / (np.linalg.norm(n) + 1e-9)
        nu, nv = div
        if nu < 1 or nv < 1:
            raise ValueError("div must be positive")
        for i in range(nu):
            for j in range(nv):
                st = [(i / nu, j / nv), ((i + 1) / nu, j / nv), ((i + 1) / nu, (j + 1) / nv), (i / nu, (j + 1) / nv)]
                pts = [o + s * u + t * v for s, t in st]
                uvs = [
                    uv[0] * (1 - s) * (1 - t) + uv[1] * s * (1 - t) + uv[2] * s * t + uv[3] * (1 - s) * t for s, t in st
                ]
                if world is not None:
                    cols = tone(world.light_at(np.array(pts), n)) * np.asarray(tint)[None] * 1.6
                else:
                    k = 1.0 if light is None else light
                    cols = np.tile(np.broadcast_to(np.asarray(k, float), (3,)) * np.asarray(tint), (4, 1))
                self.poly(mat, pts, uvs, cols)

    def box(self, mat, lo, hi, *, world=None, light=None, scale=1.0, sides="tnsew", div=1):
        """Axis box; picture repeats every `scale` metres. sides: t(op) n(-z) s(+z) e(+x) w(-x) b(ottom)."""
        (x0, y0, z0), (x1, y1, z1) = lo, hi
        w, h, d = (x1 - x0) / scale, (y1 - y0) / scale, (z1 - z0) / scale
        faces = {
            "t": ((x0, y1, z1), (x1 - x0, 0, 0), (0, 0, z0 - z1), (w, d)),
            "s": ((x0, y0, z1), (x1 - x0, 0, 0), (0, y1 - y0, 0), (w, h)),
            "n": ((x1, y0, z0), (x0 - x1, 0, 0), (0, y1 - y0, 0), (w, h)),
            "e": ((x1, y0, z1), (0, 0, z0 - z1), (0, y1 - y0, 0), (d, h)),
            "w": ((x0, y0, z0), (0, 0, z1 - z0), (0, y1 - y0, 0), (d, h)),
            "b": ((x0, y0, z0), (x1 - x0, 0, 0), (0, 0, z1 - z0), (w, d)),
        }
        for s in sides:
            o, u, v, (ru, rv) = faces[s]
            dv = (
                (max(1, round(abs(np.linalg.norm(u)) / 2.5 * div)), max(1, round(abs(np.linalg.norm(v)) / 2.5 * div)))
                if world
                else (1, 1)
            )
            self.quad(mat, o, u, v, uv=((0, rv), (ru, rv), (ru, 0), (0, 0)), world=world, light=light, div=dv)

    def markings(self, material, *, width=0.11, goals=True):
        """Draw touchlines, halfway stripe and optional goal frames on the standard pitch."""
        if not 0 < width < 1:
            raise ValueError("line width must be between zero and one metre")

        def line(x, z, w, d):
            self.quad(material, (x, 0.015, z), (w, 0, 0), (0, 0, -d))

        line(-width / 2, PITCH_Z, width, PITCH_Z * 2)
        for side in (-1, 1):
            x = side * PITCH_X
            line(x - width / 2, PITCH_Z, width, PITCH_Z * 2)
            line(-PITCH_X, side * PITCH_Z + width / 2, PITCH_X * 2, width)
            if goals:
                for z in (-2.58, 2.58):
                    self.box(material, (x - 0.05, 0, z - 0.05), (x + 0.05, 1.37, z + 0.05))
                self.box(material, (x - 0.05, 1.32, -2.63), (x + 0.05, 1.42, 2.63))

    def save(self, path):
        """Write one self-contained GLB with a node per mover."""
        buf = glb._Buffer()
        groups = [("scene", self), *((f"mover:{key}", scene) for key, scene in self.movers.items())]
        names = [name for name in self.mats if any(g.parts.get(name) for _, g in groups)]
        if not names:
            raise ValueError("empty stadium")
        meshes, nodes = [], []
        for label, group in groups:
            primitives = []
            for m, name in enumerate(names):
                parts = group.parts.get(name)
                if not parts:
                    continue
                pos, uv, colours, triangles = zip(*parts)
                p = np.concatenate(pos)
                starts = np.cumsum([0] + [len(v) for v in pos[:-1]])
                idx = np.concatenate([t + start for t, start in zip(triangles, starts)])
                if self.mirror_x:
                    p[:, 0] *= -1
                    idx = idx[:, [0, 2, 1]]
                attributes = {
                    "POSITION": buf.array(p, "f", 5126, "VEC3", True),
                    "TEXCOORD_0": buf.array(np.concatenate(uv), "f", 5126, "VEC2"),
                    "COLOR_0": buf.array(np.clip(np.concatenate(colours), 0, 1.99), "f", 5126, "VEC3"),
                }
                primitives.append(
                    {
                        "material": m,
                        "attributes": attributes,
                        "indices": buf.array(idx.reshape(-1, 1), "I", 5125, "SCALAR"),
                    }
                )
            if primitives:
                nodes.append({"name": label, "mesh": len(meshes)})
                meshes.append({"primitives": primitives})
            elif group is not self:
                raise ValueError(f"{label} has no geometry")
        for surface, points in self.walls:
            p = points.copy()
            if self.mirror_x:
                p[:, :, 0] *= -1
                p = p[:, [0, 2, 1]]
            pos = buf.array(p.reshape(-1, 3), "f", 5126, "VEC3", True)
            nodes.append({"name": f"wall:{surface}", "mesh": len(meshes)})
            meshes.append({"primitives": [{"attributes": {"POSITION": pos}}]})
        for i, (name, camera) in enumerate(self.cameras.items()):
            nodes.append({"name": name, "camera": i, "matrix": camera.matrix(self.mirror_x)})
        glb._write(
            path,
            {
                "scene": 0,
                "scenes": [{"nodes": list(range(len(nodes)))}],
                "nodes": nodes,
                "meshes": meshes,
                **({"cameras": [c.projection for c in self.cameras.values()]} if self.cameras else {}),
                "materials": [
                    {"name": n, "pbrMetallicRoughness": {"baseColorTexture": {"index": i}}} for i, n in enumerate(names)
                ],
                "textures": [{"source": i} for i in range(len(names))],
                "images": [{"bufferView": buf.view(glb.png(self.mats[n])), "mimeType": "image/png"} for n in names],
            },
            buf,
        )

    def stats(self):
        parts = [self.parts, *(m.parts for m in self.movers.values())]
        triangles = sum(len(t) for group in parts for meshes in group.values() for _, _, _, t in meshes)
        tex = [im.size for n, im in self.mats.items() if any(g.get(n) for g in parts)]
        return {
            "triangles": triangles,
            "materials": len(tex),
            "movers": list(self.movers),
            "cameras": list(self.cameras),
            "wall_triangles": sum(len(points) for _, points in self.walls),
            "texture_bytes_8bit": sum(_pow2(w) * _pow2(h) for w, h in tex),
        }


def camera_views(src, *, turn=None, center=(0, 0, 0), scale=1):
    """The same names and world transforms for import, previews and match cameras."""
    turn = np.eye(3) if turn is None else turn
    views = {}
    for i in src.scene_nodes():
        node = src.g["nodes"][i]
        if "camera" in node:
            camera = src.item("cameras", node["camera"], f"node {node.get('name', i)!r}")
            name = node.get("name") or camera.get("name") or f"Camera_{i}"
            if name in views:
                name = f"{name}_{i}"
                while name in views:
                    name += "_"
            try:
                views[name] = Camera.from_node(src.world[i], camera, turn, center, scale)
            except KeyError as e:
                raise ValueError(f"{src.name}: camera {name!r} has no {e.args[0]}, export it again") from e
            except (ValueError, TypeError, AttributeError) as e:
                raise ValueError(f"{src.name}: camera {name!r}: {e}") from e
    return views


def load(path, *, mirror_x=False, scale=1.0, rotate_y=0, center=(0, 0, 0), max_side=1024, drop=()):
    """Flatten the active scene, keeping mover groups, collision meshes and named camera views."""
    import stadium_model
    from sdk_gltf import Gltf, rot_y

    if not math.isfinite(scale) or scale <= 0 or not 1 <= max_side <= 1024:
        raise ValueError(f"scale must be positive and max_side in 1..1024, got {scale:g} and {max_side}")
    if not all(math.isfinite(x) for x in (rotate_y, *center)):
        raise ValueError("rotate_y and center must be finite numbers")
    src = Gltf(Path(path))
    doc = src.g
    materials = {m.get("name", "") for m in doc.get("materials", [])}
    for name in drop:
        if name not in materials:
            raise ValueError(f"drop: {src.name} has no material {name!r}{unknown(name, sorted(materials))}")
    scene = Scene(mirror_x)
    groups = {}
    turn = rot_y(rotate_y)
    scene.cameras = camera_views(src, turn=turn, center=center, scale=scale)
    for i in src.scene_nodes():
        group = groups.get(src.parent.get(i), scene)
        node = doc["nodes"][i]
        if node.get("name", "").startswith("mover:"):
            group = scene.mover(node["name"][6:])
        groups[i] = group
        if "mesh" not in node:
            continue
        if "skin" in node:
            raise ValueError(
                f"{src.name}: mesh {str(node.get('name', i))!r} has an armature, export the stadium as static geometry"
            )
        world = src.world[i]
        for label, prim in src.primitives(i):
            material = prim.get("material")
            key = src.material_key(material)
            if key[2] in drop:
                continue
            attr = prim["attributes"]
            p = src.attribute(prim, "POSITION", label, (3,)) @ world[:3, :3].T + world[:3, 3]
            p = (p - center) @ turn.T * scale
            idx = src.triangles(prim, len(p), label)
            if np.linalg.det(world[:3, :3]) < 0:
                idx = idx[:, [0, 2, 1]]
            if node.get("name", "").startswith("wall:"):
                if group is not scene:
                    raise ValueError(f"{src.name}: {label}: collision walls cannot move, take it out of the mover")
                scene.walls.append((stadium_model.wall_surface(node["name"]), p[idx]))
                continue
            name = f"{material}_{key[2]}"
            if name not in scene.mats:
                image = src.tile(key).copy()
                image.thumbnail((max_side, max_side), Image.LANCZOS)
                scene.material(name, image)
            if key[0] is not None and "TEXCOORD_0" not in attr:
                raise ValueError(f"{src.name}: {label}: textured geometry needs UVs, unwrap it")
            uv = src.attribute(prim, "TEXCOORD_0", label, (2,), len(p)) if "TEXCOORD_0" in attr else np.zeros((len(p), 2))
            col = src.attribute(prim, "COLOR_0", label, (3, 4), len(p))[:, :3] if "COLOR_0" in attr else 1
            group.mesh(name, p, uv, idx, col)
    if scene.walls:
        stadium_model.validate_walls([(surface, points * stadium_model.INCHES) for surface, points in scene.walls])
    if not scene.stats()["triangles"]:
        raise ValueError(f"{src.name}: no triangles in the selected scene, include the meshes in the export")
    return scene


def _pow2(s):
    return max(16, min(1024, 2 ** round(math.log2(max(1, s)))))


# ---------------------------------------------------------------- baking
def bake(world, albedo, o, u, v, *, emissive=None, ao=None, exposure=1.0, shadows=True, normal=None):
    """Picture of a flat rectangle (corner o, axes u right, v up) lit by the world. albedo: float HxWx3 in 0..1 (or HxWx4)."""
    a = np.asarray(albedo, float)
    H, W = a.shape[:2]
    o, u, v = (np.asarray(x, float) for x in (o, u, v))
    n = normal if normal is not None else np.cross(u, v)
    n = np.asarray(n, float) / np.linalg.norm(n)
    s = (np.arange(W) + 0.5) / W
    t = 1 - (np.arange(H) + 0.5) / H
    S, T = np.meshgrid(s, t)
    P = o[None, None] + S[..., None] * u[None, None] + T[..., None] * v[None, None]
    L = world.light_at(
        P.reshape(-1, 3), n, shadows=shadows, ao=None if ao is None else np.asarray(ao, float).reshape(-1)
    ).reshape(H, W, 3)
    rgb = a[..., :3] * L
    if emissive is not None:
        rgb = rgb + np.asarray(emissive, float)[..., :3]
    out = tone(rgb, exposure)
    if a.shape[2] == 4:
        out = np.concatenate([out, a[..., 3:4]], 2)
    return out


def to_image(a):
    a = np.clip(np.asarray(a, float), 0, 1)
    mode = "RGBA" if a.shape[2] == 4 else "RGB"
    return Image.fromarray((a * 255 + 0.5).astype("u1"), mode)


# ---------------------------------------------------------------- preview
def _clip_near(points, uv, colours, triangles, depth, near=0.02):
    """Clip triangles crossing the camera plane, interpolating their UVs and vertex light."""
    front = depth >= near
    if front.all():
        return points, uv, colours, triangles, depth
    mask = front[triangles]
    keep = triangles[mask.all(axis=1)]
    clipped = []
    extra = []
    for tri in triangles[mask.any(axis=1) & ~mask.all(axis=1)]:
        corners = []
        prev = tri[-1]
        for i in tri:
            if front[i] != front[prev]:
                t = (near - depth[prev]) / (depth[i] - depth[prev])
                corners.append(len(points) + len(extra))
                extra.append(tuple(a[prev] + t * (a[i] - a[prev]) for a in (points, uv, colours)))
            if front[i]:
                corners.append(i)
            prev = i
        clipped.extend((corners[0], corners[k], corners[k + 1]) for k in range(1, len(corners) - 1))
    if not extra:
        return points, uv, colours, keep, depth
    pos, tex, light = zip(*extra)
    return (
        np.vstack([points, pos]),
        np.vstack([uv, tex]),
        np.vstack([colours, light]),
        np.vstack([keep, clipped]),
        np.append(depth, np.full(len(extra), near)),
    )


def preview(scene, eye=None, target=None, size=(960, 540), fov=40.0, background=(8, 10, 18), *, camera=None):
    """Software render of the scene (depth buffer, nearest texels, alpha test): a rough idea of the game's view."""
    W, H = size
    near, far, ortho = 0.02, math.inf, None
    aspect = W / H
    if camera is not None:
        if camera not in scene.cameras:
            raise ValueError(f"unknown camera {camera!r}{unknown(camera, scene.cameras)}")
        view = scene.cameras[camera]
        eye, f, up = view.eye, view.forward, view.up
        r = np.cross(f, up)
        params = view.projection[view.projection["type"]]
        near, far = params["znear"], params.get("zfar", math.inf)
        if "yfov" in params:
            aspect = params.get("aspectRatio", aspect)
            fov = math.degrees(params["yfov"])
        else:
            aspect = params["xmag"] / params["ymag"]
            ortho = min(W / (2 * params["xmag"]), H / (2 * params["ymag"]))
    else:
        if eye is None or target is None:
            raise ValueError("give a camera name or both eye and target")
        eye, target = np.asarray(eye, float), np.asarray(target, float)
        if not 0 < fov < 180:
            raise ValueError(f"fov must be between 0 and 180 degrees, got {fov:g}")
        if not (np.isfinite(eye).all() and np.isfinite(target).all()):
            raise ValueError("eye and target must be finite numbers")
        if np.linalg.norm(np.cross(target - eye, (0, 1, 0))) < 1e-8:
            raise ValueError("camera needs a horizontal direction: move target sideways from eye")
        f = target - eye
        f /= np.linalg.norm(f)
        r = np.cross(f, (0, 1, 0))
        r /= np.linalg.norm(r)
        up = np.cross(r, f)
    # Fit the authored frame inside the requested image, with bars outside the camera gate.
    height = min(H, W / aspect)
    left, top = round((W - height * aspect) / 2), round((H - height) / 2)
    focal = 0.5 * height / math.tan(math.radians(fov) / 2)
    img = np.zeros((H, W, 3), np.float32)
    img[:] = np.asarray(background, np.float32) / 255
    zbuf = np.full((H, W), np.inf, np.float32)
    texcache = {n: np.asarray(im.convert("RGBA"), np.float32) / 255 for n, im in scene.mats.items()}
    groups = [scene.parts] + [m.parts for m in scene.movers.values()]
    for name, parts in ((n, p) for g in groups for n, p in g.items()):
        tex = texcache[name]
        th, tw = tex.shape[:2]
        for P, T, C, triangles in parts:
            rel = P - eye
            cz = rel @ f
            rel, T, C, triangles, cz = _clip_near(rel, T, C, triangles, cz, near)
            scale = ortho or focal / np.maximum(cz, near)
            sx = W / 2 + scale * (rel @ r)
            sy = H / 2 - scale * (rel @ up)
            for tri in triangles:
                a = np.array([[sx[i], sy[i]] for i in tri])
                M = np.array([[a[1, 0] - a[0, 0], a[2, 0] - a[0, 0]], [a[1, 1] - a[0, 1], a[2, 1] - a[0, 1]]])
                if abs(np.linalg.det(M)) < 1e-6:
                    continue
                Mi = np.linalg.inv(M)
                tx0, tx1 = int(max(left, np.floor(a[:, 0].min()))), int(min(W - left - 1, np.ceil(a[:, 0].max())))
                ty0, ty1 = int(max(top, np.floor(a[:, 1].min()))), int(min(H - top - 1, np.ceil(a[:, 1].max())))
                if tx0 > tx1 or ty0 > ty1:
                    continue
                X, Y = np.meshgrid(np.arange(tx0, tx1 + 1) + 0.5, np.arange(ty0, ty1 + 1) + 0.5)
                d = np.stack([X - a[0, 0], Y - a[0, 1]], -1) @ Mi.T
                b1, b2 = d[..., 0], d[..., 1]
                b0 = 1 - b1 - b2
                inside = (b0 >= -1e-3) & (b1 >= -1e-3) & (b2 >= -1e-3)
                if not inside.any():
                    continue
                w = np.stack([b0, b1, b2], -1)
                if ortho:
                    zz = w @ cz[tri]
                else:
                    w /= cz[tri]
                    zz = 1 / np.maximum(w.sum(-1), 1e-10)
                    w *= zz[..., None]
                inside &= zz <= far
                uv = w @ T[list(tri)]
                col = w @ C[list(tri)]
                tu = (np.mod(uv[..., 0], 1) * tw).astype(int).clip(0, tw - 1)
                tv = (np.mod(uv[..., 1], 1) * th).astype(int).clip(0, th - 1)
                texel = tex[tv, tu]
                ok = inside & (texel[..., 3] >= 0.5)
                sub = zbuf[ty0 : ty1 + 1, tx0 : tx1 + 1]
                ok &= zz < sub
                rgb = np.clip(texel[..., :3] * col, 0, 1)
                region = img[ty0 : ty1 + 1, tx0 : tx1 + 1]
                region[ok] = rgb[ok]
                sub[ok] = zz[ok]
    return Image.fromarray((img * 255).astype("u1"))
