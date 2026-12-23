"""Fit a skinned glTF or GLB to the game skeleton. See docs/sdk-tools.md.

Adapted from the shared fitting code in the local team generators.
"""

import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

import glb
from sdk_errors import unknown
from sdk_gltf import Gltf, rot_y

ATLAS, OUT_TEXTURE = 1024, 256
METRES_PER_UNIT = 1.0


def rotation_between(a, b):
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    v, c = np.cross(a, b), float(np.dot(a, b))
    if c < -0.9999:
        axis = np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0])
        axis /= np.linalg.norm(axis)
        return 2 * np.outer(axis, axis) - np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


# --- texture atlas ------------------------------------------------------------------------------------


def pack_atlas(tiles: dict, usage: dict):
    """{key: image} -> (atlas image ATLAS x ATLAS, {key: (x, y, w, h) in pixels}). Sizes follow how much of the model uses each."""
    keys = sorted(tiles, key=lambda k: -usage.get(k, 1))
    total = sum(usage.get(k, 1) for k in keys) or 1
    pad = 8
    for fill in (0.9, 0.75, 0.6, 0.45, 0.35, 0.25, 0.18, 0.12):
        sizes = {}
        for k in keys:
            w, h = tiles[k].size
            want = math.sqrt(fill * ATLAS * ATLAS * max(usage.get(k, 1), total * 0.004) / total)
            f = want / math.sqrt(w * h) if tiles[k].size != (8, 8) else 16 / 8
            f = min(
                f, (ATLAS - pad) / w, (ATLAS - pad) / h
            )  # a tile wider than the atlas would wrap its UVs past the edge
            sizes[k] = (max(8, int(w * f)), max(8, int(h * f)))
        x = y = row = 0
        places = {}
        for k in sorted(keys, key=lambda k: -sizes[k][1]):
            w, h = sizes[k]
            if x + w + pad > ATLAS:
                x, y, row = 0, y + row + pad, 0
            if y + h + pad > ATLAS:
                break
            places[k] = (x + pad // 2, y + pad // 2, w, h)
            x, row = x + w + pad, max(row, h)
        else:
            atlas = Image.new("RGBA", (ATLAS, ATLAS), (0, 0, 0, 255))
            for k, (px, py, w, h) in places.items():
                im = tiles[k].resize((w, h), Image.LANCZOS)
                # bleed the edges into the padding so the shrink to 256 does not pull in black
                big = im.resize((w + pad, h + pad), Image.NEAREST)
                atlas.paste(big, (px - pad // 2, py - pad // 2))
                atlas.paste(im, (px, py))
            return atlas, places
    raise ValueError("too many textures to pack")


def wrap_uv(uv_tri):
    """UVs of one triangle moved into 0..1 where they repeat; clamped when the triangle itself spans more than one repeat."""
    shift = np.floor(uv_tri.min(0) + 1e-6)
    out = uv_tri - shift
    return np.clip(out, 0, 1)


# --- characters ---------------------------------------------------------------------------------------

CLASS_RULES = [
    ("toe", r"toe|ball"),
    ("foot", r"foot|ankle|heel"),
    ("shin", r"knee|shin|calf|lowerleg|leg_?2|leg_?low|crus"),
    ("thigh", r"thigh|upleg|upperleg|leg_?1|leg|femur"),
    ("hand", r"finger|thumb|hand|wrist|palm|index|middle|ring|pinky|claw|fing"),
    ("forearm", r"forearm|elbow|lowerarm|arm_?2|ulna"),
    ("upper_arm", r"upperarm|arm_?1|arm|humerus"),
    ("clavicle", r"clavicle|collar|shoulder|clav"),
    ("head", r"head|skull|face|hat|cap|hair|eye|mouth|jaw|nose|must|beard|brow|cheek|ear|crown|tongue|lip"),
    ("neck", r"neck"),
    ("chest", r"chest|spine_?[2-9]|(^|_)spin(_|$)|upperchest|torso|breast|bust|shell|back"),
    ("spine", r"spine|belly|stomach|waist|abdomen"),
    ("pelvis", r"hip|pelvis|root|center|centre|body|trans|tail|skirt|dress|cog"),
]
LIMBS = {"clavicle", "upper_arm", "forearm", "hand", "thigh", "shin", "foot", "toe"}
FOLD = {
    "pelvis": "pelvis",
    "spine": "spine",
    "chest": "chest",
    "clavicle": "chest",
    "neck": "head",
    "head": "head",
    "upper_arm": "upper_arm",
    "forearm": "forearm",
    "hand": "forearm",
    "thigh": "thigh",
    "shin": "shin",
    "foot": "foot",
    "toe": "foot",
}
PAIRS = {
    ("pelvis", "spine"),
    ("spine", "chest"),
    ("pelvis", "chest"),
    ("chest", "head"),
    *{
        (a, b)
        for s in "LR"
        for a, b in (
            ("chest", f"upper_arm.{s}"),
            (f"upper_arm.{s}", f"forearm.{s}"),
            ("pelvis", f"thigh.{s}"),
            (f"thigh.{s}", f"shin.{s}"),
            (f"shin.{s}", f"foot.{s}"),
        )
    },
}


def side_of(name: str):
    n = name
    if (
        re.search(r"(^|[^a-z])(l|left)([^a-z]|$)", n.lower())
        or re.search(r"(Left|L)(?=[A-Z_\d.]|$)", n)
        or re.match(r"^L[A-Z_]", n)
    ):
        return "L"
    if (
        re.search(r"(^|[^a-z])(r|right)([^a-z]|$)", n.lower())
        or re.search(r"(Right|R)(?=[A-Z_\d.]|$)", n)
        or re.match(r"^R[A-Z_]", n)
    ):
        return "R"
    return None


def classify(name: str):
    n = re.sub(r"[^a-z0-9]+", "_", re.sub(r"(left|right)", "", name.lower()))
    n = re.sub(r"(^|_)[lr](_|$)", "_", n)
    for cls, rule in CLASS_RULES:
        if re.search(rule, n):
            return cls
    return None


OPTIONS = ("bones", "rotate_y", "real_height", "metres_per_unit", "atlas_boost")
TARGETS = sorted((set(FOLD) - LIMBS) | {f"{limb}.{side}" for limb in LIMBS for side in "LR"})


def check_config(cfg):
    """What can be wrong with the configuration before the model is known."""

    def number(x):
        return type(x) in (int, float) and math.isfinite(x)

    if not isinstance(cfg, dict):
        raise ValueError("player configuration must be an object: {...}")
    for key in cfg:
        if key not in OPTIONS:
            raise ValueError(f"unknown player option {key!r}{unknown(key, OPTIONS)}")
    for key in ("bones", "atlas_boost"):
        if not isinstance(cfg.get(key, {}), dict):
            raise ValueError(f"{key} must be an object: {{...}}")
    for key, value in [
        *((f"atlas_boost {name!r}", v) for name, v in cfg.get("atlas_boost", {}).items()),
        *((k, cfg[k]) for k in ("real_height", "metres_per_unit") if k in cfg),
    ]:
        if not number(value) or value <= 0:
            raise ValueError(f"{key} must be a positive number, got {value!r}")
    if not number(cfg.get("rotate_y", 0)):
        raise ValueError(f"rotate_y must be a finite number of degrees, got {cfg['rotate_y']!r}")
    for name, target in cfg.get("bones", {}).items():
        if target not in TARGETS:
            raise ValueError(f"invalid joint mapping {name!r} to {target!r}{unknown(target, TARGETS)}")


class Character:
    """Read an upright source. report() returns the inferred map. build(path, rig.load()) writes the fitted body."""

    def __init__(self, path: Path, cfg=None):
        path = Path(path)
        if cfg is None:
            cfg = {}
        check_config(cfg)
        self.warnings = []
        self.cfg, self.gl = cfg, Gltf(path)
        g = self.gl.g
        turn = rot_y(cfg.get("rotate_y", 0))
        world = [np.block([[turn, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]) @ w for w in self.gl.world]
        self.active = set(self.gl.scene_nodes())
        joints = set()
        for i, n in enumerate(g.get("nodes", [])):
            if i in self.active and "skin" in n:
                skin = self.gl.item("skins", n["skin"], f"node {n.get('name', i)!r}")
                for j in skin.get("joints", []):
                    self.gl.item("nodes", j, "the skin")
                    joints.add(j)
        joints = sorted(joints)
        if not joints:
            raise ValueError(
                f"{path.name}: no skin (export the character with its armature, and with skinning on; "
                "./restreet sdk rig OUT.glb gives a skeleton to weight a plain mesh on)"
            )
        self.jpos = {j: world[j][:3, 3] for j in joints}
        depth = {}
        for j in joints:
            d, k = 0, j
            while k in self.gl.parent:
                k, d = self.gl.parent[k], d + 1
            depth[j] = d
        self.depth = depth
        # classify every joint: own name, override, else the parent's class
        overrides = cfg.get("bones", {})
        names = {j: g["nodes"][j].get("name", f"node{j}") for j in joints}
        for name in overrides:
            if name not in names.values():
                raise ValueError(
                    f"invalid joint mapping: {path.name} has no joint {name!r}{unknown(name, sorted(names.values()))}"
                )
        root_x = np.median([self.jpos[j][0] for j in joints])
        self.cls = {}
        for j in sorted(joints, key=lambda j: depth[j]):
            name = names[j]
            if name in overrides:
                self.cls[j] = overrides[name]
                continue
            c = classify(name)
            p = self.gl.parent.get(j)
            inherited = self.cls.get(p) if p in self.cls else None
            if c is None:
                self.cls[j] = inherited or "pelvis"
                continue
            if c in LIMBS:
                s = side_of(name)
                if s is None and inherited and "." in inherited:
                    s = inherited[-1]
                if s is None:
                    s = "L" if self.jpos[j][0] > root_x else "R"
                c = f"{c}.{s}"
                if c.startswith("thigh") and inherited and inherited.split(".")[0] in ("shin", "foot", "thigh"):
                    c = f"shin.{s}" if inherited.startswith("thigh") else inherited
                if (
                    c.startswith("upper_arm")
                    and inherited
                    and inherited.split(".")[0] in ("upper_arm", "forearm", "hand")
                ):
                    c = f"forearm.{s}" if inherited.startswith("upper_arm") else inherited
            self.cls[j] = c
        self.names = names
        self.parts = list(self._meshes(world))
        if not self.parts:
            raise ValueError(f"{path.name}: character has no triangle meshes, include the mesh in the export")
        materials = sorted({part[-1][2] for part in self.parts})
        for name in cfg.get("atlas_boost", {}):
            if name not in materials:
                raise ValueError(f"atlas_boost: {path.name} has no used material {name!r}{unknown(name, materials)}")

    def _meshes(self, world):
        g, gl = self.gl.g, self.gl
        for ni, node in enumerate(g.get("nodes", [])):
            if ni not in self.active or "mesh" not in node:
                continue
            for label, p in gl.primitives(ni):
                at = p["attributes"]
                key = gl.material_key(p.get("material"))
                if key[0] is not None and "TEXCOORD_0" not in at:
                    raise ValueError(f"{gl.name}: {label}: textured geometry needs UVs, unwrap it")
                pos = gl.attribute(p, "POSITION", label, (3,))
                count = len(pos)
                nrm = gl.attribute(p, "NORMAL", label, (3,), count) if "NORMAL" in at else np.zeros_like(pos)
                uv = gl.attribute(p, "TEXCOORD_0", label, (2,), count) if "TEXCOORD_0" in at else np.zeros((count, 2))
                tri = gl.triangles(p, count, label)
                if "NORMAL" not in at:
                    a, b, c = pos[tri].transpose(1, 0, 2)
                    normals = np.cross(b - a, c - a)
                    for corner in tri.T:
                        np.add.at(nrm, corner, normals)
                if "skin" in node:
                    skin = g["skins"][node["skin"]]
                    ibm = (
                        gl.array(skin["inverseBindMatrices"], "the skin's inverseBindMatrices")
                        if "inverseBindMatrices" in skin
                        else np.repeat(np.eye(4).reshape(1, 16), len(skin["joints"]), 0)
                    )
                    if ibm.shape != (len(skin["joints"]), 16):
                        raise ValueError(f"{gl.name}: the skin needs one inverse bind matrix per joint, export it again")
                    ibm = ibm.reshape(-1, 4, 4).transpose(0, 2, 1)
                    js = gl.attribute(p, "JOINTS_0", label, (4,), count).astype(int)
                    ws = gl.attribute(p, "WEIGHTS_0", label, (4,), count)
                    if "JOINTS_1" in at:
                        js, ws = (
                            np.hstack([js, gl.attribute(p, "JOINTS_1", label, (4,), count).astype(int)]),
                            np.hstack([ws, gl.attribute(p, "WEIGHTS_1", label, (4,), count)]),
                        )
                    if js.min() < 0 or js.max() >= len(skin["joints"]):
                        raise ValueError(f"{gl.name}: {label} follows joint {js.max()}, the skin has {len(skin['joints'])}")
                    loose = int((ws[np.unique(tri)].max(1) <= 1e-9).sum())
                    if loose:
                        raise ValueError(f"{gl.name}: {label}: {loose} points without a skin weight, assign them to a bone")
                    mats = np.stack([world[j] @ m for j, m in zip(skin["joints"], ibm)])
                    ws = ws / np.maximum(ws.sum(1, keepdims=True), 1e-9)
                    blend = np.einsum("vk,vkij->vij", ws, mats[js])
                    pos = np.einsum("vij,vj->vi", blend[:, :3, :3], pos) + blend[:, :3, 3]
                    nrm = np.einsum("vij,vj->vi", blend[:, :3, :3], nrm)
                    jnodes = np.array(skin["joints"])[js]
                else:
                    w = world[ni]
                    pos, nrm = pos @ w[:3, :3].T + w[:3, 3], nrm @ w[:3, :3].T
                    k = ni
                    while k not in self.jpos and k in gl.parent:
                        k = gl.parent[k]
                    if k not in self.jpos:
                        k = min(self.jpos, key=lambda j: self.depth[j])
                        self.warnings.append(
                            f"{label} has no skin and hangs on no joint: all of it follows {self.names[k]!r}. "
                            "Weight it to the armature, or parent it to a bone"
                        )
                    jnodes, ws = np.full((len(pos), 1), k), np.ones((len(pos), 1))
                yield pos, nrm, uv, jnodes, ws, tri, key

    def report(self):
        return {self.names[j]: self.cls[j] for j in self.cls}

    def anchors(self):
        out = {}
        for j, c in self.cls.items():
            if c not in out or self.depth[j] < self.depth[out[c]]:
                out[c] = j
        return {c: self.jpos[j] for c, j in out.items()}

    def build(self, out: Path, bones):
        game = {b.name: np.array(b.glb) for b in bones}
        a = self.anchors()
        if "pelvis" not in a or "head" not in a:
            raise ValueError(f'{self.gl.name}: pelvis and head bones not found; name them in the configuration ("bones", see --bones)')

        def mean(names):
            found = [a[n] for n in names if n in a]
            return np.mean(found, 0) if found else None

        P = np.vstack([p[0] for p in self.parts])
        sole, top = float(P[:, 1].min()), float(P[:, 1].max())
        tall = top - sole
        hip_s = mean(["thigh.L", "thigh.R"])
        sh_s = mean(["upper_arm.L", "upper_arm.R"])
        if hip_s is None or sh_s is None:
            raise ValueError(f'{self.gl.name}: thigh and upper_arm bones not found; name them in the configuration ("bones", see --bones)')
        hip_g = (game["thigh.L"] + game["thigh.R"]) / 2
        sh_g = (game["upper_arm.L"] + game["upper_arm.R"]) / 2
        # The game moves every body with its human skeleton, scaled by the player's height. Pick the scale k (height / 72) that
        # stretches legs and torso least, then the geometry's scale s so the character keeps its real size and head.
        real = self.cfg.get("real_height", tall * self.cfg.get("metres_per_unit", METRES_PER_UNIT))
        if not tall > 0 or not sole < hip_s[1] < sh_s[1]:
            raise ValueError(
                f"{self.gl.name}: expected an upright figure (y up) with shoulders above hips and hips above feet, "
                "check the export's axes and the bone map (--bones)"
            )
        k_leg = (hip_s[1] - sole) / tall * real / hip_g[1]
        k_torso = (sh_s[1] - hip_s[1]) / tall * real / (sh_g[1] - hip_g[1])
        k = float(np.clip(math.sqrt(k_leg * k_torso), 30 / 72, 120 / 72))
        self.fit_height = round(72 * k)
        s = real / k / tall

        trans = {}
        # torso: true width and depth, stretched upright from the hip line to the shoulder line
        ky = (sh_g[1] - hip_g[1]) / (sh_s[1] - hip_s[1])
        m = np.diag([s, ky, s])
        src0, dst0 = (
            np.array([a["pelvis"][0], hip_s[1], a["pelvis"][2]]),
            np.array([game["pelvis"][0], hip_g[1], game["pelvis"][2]]),
        )
        torso = (m, dst0 - m @ src0)
        for c in ("pelvis", "spine", "chest", "clavicle.L", "clavicle.R"):
            trans[c] = torso
        # head and neck: true scale, sitting where the torso puts the shoulder line
        neck0 = np.array([a["pelvis"][0], sh_s[1], a["pelvis"][2]])
        top_at = torso[0] @ neck0 + torso[1]
        for c in ("neck", "head"):
            trans[c] = (s * np.eye(3), top_at - s * neck0)
        chains = [("upper_arm", "forearm"), ("forearm", "hand"), ("thigh", "shin"), ("shin", "foot")]
        for side in "LR":
            for top_, end in chains:
                c, e = f"{top_}.{side}", f"{end}.{side}"
                if c not in a:
                    continue
                g0, g1 = game[f"{top_}.{side}"], game[f"{end}.{side}"]
                if e in a and np.linalg.norm(a[e] - a[c]) > 1e-4:
                    d = a[e] - a[c]
                    L = np.linalg.norm(d)
                    d = d / L
                    kk = np.clip(np.linalg.norm(g1 - g0) / L, 0.4 * s, 3.0 * s)
                    m = rotation_between(d, g1 - g0) @ (s * np.eye(3) + (kk - s) * np.outer(d, d))
                else:
                    m = s * np.eye(3)
                trans[c] = (m, g0 - m @ a[c])
            f = f"foot.{side}"
            if f in a:  # the ankle on the game's, the sole on the ground
                m = np.diag([s, game[f][1] / max(a[f][1] - sole, 1e-6), s])
                trans[f] = (m, game[f] - m @ a[f])
            for child, parent in (
                (f"hand.{side}", f"forearm.{side}"),
                (f"toe.{side}", f"foot.{side}"),
                (f"clavicle.{side}", "chest"),
            ):
                if parent in trans and child not in trans:
                    trans[child] = trans[parent]
        fallback = trans["pelvis"]

        def fine_of(c):
            while c not in trans:
                base = c.split(".")[0]
                parents = {
                    "hand": "forearm",
                    "forearm": "upper_arm",
                    "upper_arm": "clavicle",
                    "toe": "foot",
                    "foot": "shin",
                    "shin": "thigh",
                }
                if base not in parents:
                    return None
                c = parents[base] + c[len(base) :]
            return c

        # gather vertices, unwelded per triangle so UVs can be moved into their atlas tile
        P, N, UV, W, keys = [], [], [], [], []
        usage = {}
        for pos, nrm, uv, jn, ws, tri, key in self.parts:
            for t in tri:
                P.append(pos[t])
                N.append(nrm[t])
                UV.append(wrap_uv(uv[t]))
                keys.append(key)
                W.append(
                    [[(self.cls.get(int(j), "pelvis"), float(w)) for j, w in zip(jn[i], ws[i]) if w > 1e-3] for i in t]
                )
                e1, e2 = pos[t[1]] - pos[t[0]], pos[t[2]] - pos[t[0]]
                usage[key] = usage.get(key, 0) + np.linalg.norm(np.cross(e1, e2))
        boost = self.cfg.get("atlas_boost", {})
        usage = {k: u * boost.get(k[2] if len(k) > 2 else "", 1) for k, u in usage.items()}
        tiles = {k: self.gl.tile(k) for k in usage}
        atlas, places = pack_atlas(tiles, usage)

        rows, index, tris = [], {}, []
        matrices = set()
        for ti in range(len(P)):
            x, y, w, h = places[keys[ti]]
            tri = []
            for v, n, uv, wl in zip(P[ti], N[ti], UV[ti], W[ti]):
                fine = {}
                for c, wt in wl:
                    c = fine_of(c) or "pelvis"
                    fine[c] = fine.get(c, 0) + wt
                if not fine:
                    raise ValueError("vertex without an effective skin weight")
                tot = sum(fine.values())
                newv = sum(
                    (trans.get(c, fallback)[0] @ v + trans.get(c, fallback)[1]) * (wt / tot) for c, wt in fine.items()
                )
                m = sum(trans.get(c, fallback)[0] * (wt / tot) for c, wt in fine.items())
                nn = np.linalg.inv(m).T @ n if abs(np.linalg.det(m)) > 1e-9 else n
                nn = nn / (np.linalg.norm(nn) or 1)
                game_w = {}
                for c, wt in fine.items():
                    base, sfx = c.split(".")[0], c[len(c.split(".")[0]) :]
                    gb = FOLD[base] + (sfx if FOLD[base] in LIMBS else "")
                    game_w[gb] = game_w.get(gb, 0) + wt / tot
                top = sorted(game_w.items(), key=lambda kv: -kv[1])
                if (
                    len(top) > 1
                    and top[1][1] >= 0.3 * (top[0][1] + top[1][1])
                    and ((top[0][0], top[1][0]) in PAIRS or (top[1][0], top[0][0]) in PAIRS)
                ):
                    weights = tuple(sorted(((top[0][0], 0.5), (top[1][0], 0.5))))
                else:
                    weights = ((top[0][0], 1.0),)
                matrices.add(weights)
                u = (x + uv[0] * w) / ATLAS
                vv = (y + uv[1] * h) / ATLAS
                row = (tuple(np.round(newv, 5)), tuple(np.round(nn, 3)), (round(u, 5), round(vv, 5)), weights)
                if row not in index:
                    index[row] = len(rows)
                    rows.append(row)
                tri.append(index[row])
            if len(set(tri)) == 3:
                tris.append(tri)
        used = {b for m in matrices for b, _ in m}
        if len(used) > 14 or len(matrices) > 30:
            raise ValueError(
                f"{self.gl.name}: {len(used)} bones, {len(matrices)} weightings (14 and 30 possible). "
                "Map small joints to their neighbours in the configuration's bones, or simplify the weights"
            )
        if not tris:
            raise ValueError("no non-degenerate triangles after fitting")
        records = {b.name: b.record for b in bones}
        buf = glb._Buffer()
        nodes = []
        for b in bones:
            up = bones[b.parent].glb if b.parent >= 0 else (0.0, 0.0, 0.0)
            nodes.append({"name": b.name, "translation": [o - u for o, u in zip(b.glb, up)]})
        for b in bones:
            kids = [c.record for c in bones if c.parent == b.record]
            if kids:
                nodes[b.record]["children"] = kids
        jrows = [tuple(([records[n] for n, _ in r[3]] + [0, 0, 0, 0])[:4]) for r in rows]
        wrows = [tuple(([w for _, w in r[3]] + [0.0] * 4)[:4]) for r in rows]
        tex = atlas.resize((OUT_TEXTURE, OUT_TEXTURE), Image.LANCZOS)
        mesh = {
            "name": "body",
            "primitives": [
                {
                    "material": 0,
                    "attributes": {
                        "POSITION": buf.array([r[0] for r in rows], "f", 5126, "VEC3", True),
                        "NORMAL": buf.array([r[1] for r in rows], "f", 5126, "VEC3"),
                        "TEXCOORD_0": buf.array([r[2] for r in rows], "f", 5126, "VEC2"),
                        "JOINTS_0": buf.array(jrows, "B", 5121, "VEC4"),
                        "WEIGHTS_0": buf.array(wrows, "f", 5126, "VEC4"),
                    },
                    "indices": buf.array([(i,) for t in tris for i in t], "I", 5125, "SCALAR"),
                }
            ],
        }
        nodes.append({"name": "body", "mesh": 0, "skin": 0})
        inverse = [(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -b.glb[0], -b.glb[1], -b.glb[2], 1) for b in bones]
        glb._write(
            out,
            {
                "scene": 0,
                "scenes": [{"nodes": [0, len(nodes) - 1]}],
                "nodes": nodes,
                "meshes": [mesh],
                "materials": [{"name": "atlas", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
                "textures": [{"source": 0}],
                "images": [{"bufferView": buf.view(glb.png(tex)), "mimeType": "image/png"}],
                "skins": [
                    {
                        "name": "restreet",
                        "joints": [b.record for b in bones],
                        "skeleton": 0,
                        "inverseBindMatrices": buf.array(inverse, "f", 5126, "MAT4"),
                    }
                ],
            },
            buf,
        )
        self.atlas = tex
        return len(rows), len(tris), len(used), len(matrices)


def fit(source, output, config=None, *, bones=None, atlas=None):
    """Write the GLB and optionally a copy of the atlas. Return metrics and the content.json height."""
    import rig

    character = Character(source, config)
    vertices, triangles, used, weights = character.build(Path(output), bones if bones is not None else rig.load())
    if atlas is not None:
        character.atlas.save(atlas)
    return {
        "model": str(output),
        "height": character.fit_height,
        "vertices": vertices,
        "triangles": triangles,
        "bones": used,
        "weightings": weights,
        "texture": list(character.atlas.size),
        "warnings": character.warnings,
    }
