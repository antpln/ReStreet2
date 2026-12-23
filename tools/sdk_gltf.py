"""Read authored glTF 2.0 data for the SDK converters. The game loads self-contained GLBs."""

import io
import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image

from sdk_errors import parse_json


# Extensions a file can require that change where its vertices or pictures are: without them the data reads as nothing or as noise.
COMPRESSED = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression"}
KINDS = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
MODES = {0: "points", 1: "lines", 2: "lines", 3: "lines", 5: "a triangle strip", 6: "a triangle fan"}
LISTS = ("accessors", "buffers", "bufferViews", "cameras", "images", "materials", "meshes", "nodes", "scenes", "skins", "textures")


class Gltf:
    def __init__(self, path: Path, *, load_buffers=True):
        raw = path.read_bytes()
        self.dir, self.name = path.parent, path.name
        if raw[:4] == b"glTF":
            if len(raw) < 20 or len(raw) < struct.unpack_from("<I", raw, 8)[0]:
                raise ValueError(f"{self.name}: the file is cut short, copy or export it again")
            (n,) = struct.unpack_from("<I", raw, 12)
            text, self.blob = raw[20 : 20 + n], raw[28 + n :]
        else:
            text, self.blob = raw, b""
            if not raw.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{"):
                raise ValueError(f"{self.name}: not a glTF model, export it as glTF 2.0 (.glb or .gltf)")
        self.g = parse_json(text, self.name)
        asset = self.g.get("asset", {})
        if not isinstance(asset, dict) or asset.get("version", "2.0") != "2.0":
            raise ValueError(f"{self.name}: expected glTF 2.0, export it again as glTF 2.0")
        for kind in LISTS:
            rows = self.g.get(kind, [])
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError(f"{self.name}: {kind} must be a list of objects")
        self.buffers = []
        if load_buffers:
            required = self.g.get("extensionsRequired", [])
            packed = sorted(COMPRESSED.intersection(required if isinstance(required, list) else ()))
            if packed:
                raise ValueError(f"{self.name}: the mesh is compressed ({packed[0]}), export it with compression off")
        # Match camera selection only needs the node hierarchy, never external resources.
        for i, b in enumerate(self.g.get("buffers", []) if load_buffers else ()):
            self.buffers.append(self._data(b["uri"], f"buffer {i}") if "uri" in b else self.blob)
        self.world = self._worlds()
        self._images = {}

    def item(self, kind, i, user):
        """Entry i of one of the file's lists, which `user` refers to."""
        rows = self.g.get(kind, [])
        if type(i) is not int or not 0 <= i < len(rows):
            raise ValueError(f"{self.name}: {user} uses {kind}[{i}], which is not in the file, export it again")
        return rows[i]

    def _data(self, uri, user):
        if not isinstance(uri, str):
            raise ValueError(f"{self.name}: {user}: uri must be text")
        if not uri.startswith("data:"):
            return self._local(uri)
        import base64

        try:
            return base64.b64decode(uri.split(",", 1)[1], validate=True)
        except (ValueError, IndexError) as e:
            raise ValueError(f"{self.name}: {user}: broken embedded data, export it again") from e

    def _local(self, uri):
        from urllib.parse import unquote

        rel = Path(unquote(uri))
        path = (self.dir / rel).resolve()
        if rel.is_absolute() or not path.is_relative_to(self.dir.resolve()):
            raise ValueError(f"{self.name}: {uri}: referenced files must stay inside the model folder")
        if not path.is_file():
            raise ValueError(f"{self.name}: {uri}: missing local model file, put it beside the model or export one .glb")
        return path.read_bytes()

    def view(self, i, user="the model") -> bytes:
        v = self.item("bufferViews", i, user)
        self.item("buffers", v.get("buffer"), f"bufferView {i}")
        at, size, data = v.get("byteOffset", 0), v.get("byteLength"), self.buffers[v["buffer"]]
        if type(at) is not int or type(size) is not int or at < 0 or size < 0 or at + size > len(data):
            raise ValueError(f"{self.name}: {user}: its data is missing from the file, copy or export it again")
        return data[at : at + size]

    def array(self, i, user=None) -> np.ndarray:
        user = user or f"accessor {i}"
        a = self.item("accessors", i, user)
        kind, width = KINDS.get(a.get("componentType")), WIDTHS.get(a.get("type"))
        if kind is None or width is None:
            raise ValueError(f"{self.name}: {user}: unknown data type {a.get('type')} of {a.get('componentType')}")
        size = np.dtype(kind).itemsize
        if "sparse" in a or "bufferView" not in a:
            raise ValueError(
                f"{self.name}: {user}: export dense glTF accessors without sparse data (shape keys and compression off)"
            )
        data = self.view(a["bufferView"], user)
        stride = self.g["bufferViews"][a["bufferView"]].get("byteStride", 0) or size * width
        start, count = a.get("byteOffset", 0), a.get("count")
        if any(type(x) is not int for x in (stride, start, count)) or stride < size * width or start < 0 or count < 1:
            raise ValueError(f"{self.name}: {user}: invalid count, byte offset or stride")
        # NumPy does not check this itself when the data is empty: it would read whatever is in memory there.
        if start + stride * (count - 1) + size * width > len(data):
            raise ValueError(f"{self.name}: {user}: {count} entries do not fit in its data, export it again")
        rows = np.ndarray((count, width), kind, data, start, (stride, size)).astype(float)
        if a.get("normalized") and kind != "<f4":
            rows /= float(np.iinfo(np.dtype(kind)).max)
            np.maximum(rows, -1.0, out=rows)
        if not np.isfinite(rows).all():
            raise ValueError(f"{self.name}: {user}: non-finite vertex data (NaN or infinity)")
        return rows

    def primitives(self, i):
        """(what to call it in a message, primitive) for each part of node i's mesh. Anything but triangles is refused."""
        node = self.g["nodes"][i]
        mesh = self.item("meshes", node["mesh"], f"node {node.get('name', i)!r}")
        label = f"mesh {str(node.get('name') or mesh.get('name') or i)!r}"
        parts = mesh.get("primitives")
        if not isinstance(parts, list) or not all(
            isinstance(p, dict) and isinstance(p.get("attributes"), dict) for p in parts
        ):
            raise ValueError(f"{self.name}: {label} has no geometry, export it again")
        for p in parts:
            if p.get("mode", 4) != 4:
                raise ValueError(
                    f"{self.name}: {label} is made of {MODES.get(p['mode'], 'an unknown shape')}, "
                    "export triangles (triangulate it, or leave it out)"
                )
            yield label, p

    def attribute(self, prim, key, label, widths, count=None):
        """One vertex attribute, with as many rows as the mesh has points."""
        if key not in prim["attributes"]:
            raise ValueError(f"{self.name}: {label} has no {key}, export it again with it")
        rows = self.array(prim["attributes"][key], f"{label} {key}")
        if rows.shape[1] not in widths or count not in (None, len(rows)):
            raise ValueError(
                f"{self.name}: {label} {key} has {len(rows)} x {rows.shape[1]} values, "
                f"expected {count or 'N'} x {' or '.join(map(str, widths))}"
            )
        return rows

    def triangles(self, prim, count, label):
        if "indices" in prim:
            idx = self.array(prim["indices"], f"{label} indices")
            if idx.shape[1] != 1 or self.g["accessors"][prim["indices"]]["componentType"] not in (5121, 5123, 5125):
                raise ValueError(f"{self.name}: {label} indices must be unsigned whole numbers")
            idx = idx.astype(int).ravel()
        else:
            idx = np.arange(count)
        if len(idx) % 3:
            raise ValueError(f"{self.name}: {label} has {len(idx)} corners, not a multiple of 3: triangulate it")
        if idx.max() >= count:
            raise ValueError(f"{self.name}: {label} uses point {idx.max()} but has only {count}, export it again")
        return idx.reshape(-1, 3)

    def _worlds(self):
        nodes = self.g.get("nodes", [])
        parent = {}
        for i, node in enumerate(nodes):
            for c in node.get("children", []):
                if type(c) is not int or not 0 <= c < len(nodes) or c in parent:
                    raise ValueError(f"{self.name}: node {i}: invalid or repeated child {c}")
                parent[c] = i
        self.parent = parent
        out = {}

        def numbers(i, key, default):
            value = nodes[i].get(key, default)
            if (
                not isinstance(value, (list, tuple))
                or len(value) != len(default)
                or not all(type(x) in (int, float) and math.isfinite(x) for x in value)
            ):
                raise ValueError(
                    f"{self.name}: node {nodes[i].get('name', i)!r}: {key} must be {len(default)} finite numbers"
                )
            return np.array(value, float)

        def local(i):
            if "matrix" in nodes[i]:
                return numbers(i, "matrix", (0,) * 16).reshape(4, 4).T
            m = np.eye(4)
            m[:3, :3] = quat(numbers(i, "rotation", (0, 0, 0, 1))) * numbers(i, "scale", (1, 1, 1))
            m[:3, 3] = numbers(i, "translation", (0, 0, 0))
            return m

        active = set()

        def get(i):
            if i in active:
                raise ValueError(f"{self.name}: cycle in model nodes")
            active.add(i)
            if i not in out:
                out[i] = (get(parent[i]) if i in parent else np.eye(4)) @ local(i)
            active.remove(i)
            return out[i]

        return [get(i) for i in range(len(nodes))]

    def scene_nodes(self):
        """Walk the default scene, excluding alternative scenes and unused export nodes."""
        nodes = self.g.get("nodes", [])
        if self.g.get("scenes"):
            roots = self.item("scenes", self.g.get("scene", 0), "the file").get("nodes", [])
        else:
            roots = [i for i in range(len(nodes)) if i not in self.parent]
        todo, seen = list(roots), set()
        while todo:
            i = todo.pop()
            if type(i) is not int or not 0 <= i < len(nodes) or i in seen:
                raise ValueError(f"{self.name}: invalid or repeated scene node {i}")
            seen.add(i)
            todo.extend(nodes[i].get("children", []))
            yield i

    def image(self, i) -> Image.Image:
        if i not in self._images:
            im = self.item("images", i, "a texture")
            label = f"picture {str(im.get('name') or i)!r}"
            if "bufferView" not in im and "uri" not in im:
                raise ValueError(f"{self.name}: {label} has no data, export it again with its pictures")
            data = self.view(im["bufferView"], label) if "bufferView" in im else self._data(im["uri"], label)
            try:
                self._images[i] = Image.open(io.BytesIO(data)).convert("RGBA")
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
                raise ValueError(f"{self.name}: {label} is broken or not a PNG, JPEG or WebP picture") from e
        return self._images[i]

    def material_key(self, m):
        """(image index or None, base colour factor as a tuple, name)."""
        if m is None:
            return None, (1.0, 1.0, 1.0, 1.0), ""
        material = self.item("materials", m, "a mesh")
        name, pbr = material.get("name", ""), material.get("pbrMetallicRoughness", {})
        where = f"{self.name}: material {str(name or m)!r}"
        if not pbr and "KHR_materials_pbrSpecularGlossiness" in material.get("extensions", {}):
            raise ValueError(f"{where} uses the old specular-glossiness extension, export it as metallic-roughness")
        factor = pbr.get("baseColorFactor", (1, 1, 1, 1))
        if (
            not isinstance(factor, (list, tuple))
            or len(factor) != 4
            or not all(type(c) in (int, float) and math.isfinite(c) for c in factor)
        ):
            raise ValueError(f"{where}: baseColorFactor must be 4 numbers")
        tex = pbr.get("baseColorTexture")
        return self._picture(tex, where) if tex else None, tuple(round(float(c), 3) for c in factor), name

    def _picture(self, tex, where):
        """The image of a base colour texture. What the converters cannot follow is refused, or the model comes out painted wrong."""
        moved = tex.get("extensions", {}).get("KHR_texture_transform", {})
        if tex.get("texCoord", 0) != 0 or moved.get("texCoord", 0) != 0:
            raise ValueError(f"{where} uses a second UV map, make it the first UV map (TEXCOORD_0)")
        if any(moved.get(k, v) != v for k, v in (("offset", [0, 0]), ("scale", [1, 1]), ("rotation", 0))):
            raise ValueError(f"{where} moves or scales its texture (a Mapping node), apply that to the UVs instead")
        texture = self.item("textures", tex.get("index"), where)
        extensions = texture.get("extensions", {})
        source = texture.get("source", extensions.get("EXT_texture_webp", {}).get("source"))
        if source is None:
            kind = "a KTX2 picture" if "KHR_texture_basisu" in extensions else "no picture"
            raise ValueError(f"{where} has {kind}, export its texture as PNG or JPEG")
        return source

    def tile(self, key) -> Image.Image:
        source, factor = key[:2]
        im = self.image(source) if source is not None else Image.new("RGBA", (8, 8), (255, 255, 255, 255))
        if factor != (1.0, 1.0, 1.0, 1.0):
            a = np.asarray(im).astype(float) * np.array(factor)
            im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "RGBA")
        return im


def quat(q):
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def rot_y(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
