"""Read authored glTF 2.0 data for the SDK converters. The game loads self-contained GLBs."""

import io
import json
import math
import struct
from pathlib import Path

import numpy as np
from PIL import Image


class Gltf:
    def __init__(self, path: Path, *, load_buffers=True):
        raw = path.read_bytes()
        self.dir = path.parent
        if raw[:4] == b"glTF":
            (n,) = struct.unpack_from("<I", raw, 12)
            self.g, self.blob = json.loads(raw[20 : 20 + n]), raw[28 + n :]
        else:
            self.g, self.blob = json.loads(raw), b""
        if not isinstance(self.g, dict) or self.g.get("asset", {}).get("version", "2.0") != "2.0":
            raise ValueError(f"{path.name}: expected glTF 2.0")
        self.buffers = []
        # Match camera selection only needs the node hierarchy, never external resources.
        for b in self.g.get("buffers", []) if load_buffers else ():
            if "uri" not in b:
                self.buffers.append(self.blob)
            elif b["uri"].startswith("data:"):
                import base64

                self.buffers.append(base64.b64decode(b["uri"].split(",", 1)[1]))
            else:
                self.buffers.append(self._local(b["uri"]))
        self.world = self._worlds()
        self._images = {}

    def _local(self, uri):
        from urllib.parse import unquote

        rel = Path(unquote(uri))
        path = (self.dir / rel).resolve()
        if rel.is_absolute() or not path.is_relative_to(self.dir.resolve()):
            raise ValueError(f"{uri}: referenced files must stay inside the model folder")
        if not path.is_file():
            raise ValueError(f"{uri}: missing local model file")
        return path.read_bytes()

    def view(self, i) -> bytes:
        v = self.g["bufferViews"][i]
        at = v.get("byteOffset", 0)
        return self.buffers[v["buffer"]][at : at + v["byteLength"]]

    def array(self, i) -> np.ndarray:
        a = self.g["accessors"][i]
        kind = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[a["type"]]
        size = np.dtype(kind).itemsize
        if "sparse" in a or "bufferView" not in a:
            raise ValueError("export dense glTF accessors without sparse data")
        v = self.g["bufferViews"][a["bufferView"]]
        data, stride = self.view(a["bufferView"]), v.get("byteStride", 0) or size * width
        start = a.get("byteOffset", 0)
        if stride < size * width or start < 0:
            raise ValueError(f"accessor {i}: invalid byte offset or stride")
        rows = np.ndarray((a["count"], width), kind, data, start, (stride, size)).astype(float)
        if a.get("normalized") and kind != "<f4":
            rows /= float(np.iinfo(np.dtype(kind)).max)
            np.maximum(rows, -1.0, out=rows)
        if not np.isfinite(rows).all():
            raise ValueError(f"accessor {i}: non-finite vertex data")
        return rows

    def _worlds(self):
        nodes = self.g.get("nodes", [])
        parent = {}
        for i, node in enumerate(nodes):
            for c in node.get("children", []):
                if type(c) is not int or not 0 <= c < len(nodes) or c in parent:
                    raise ValueError(f"node {i}: invalid or repeated child {c}")
                parent[c] = i
        self.parent = parent
        out = {}

        def local(n):
            if "matrix" in n:
                return np.array(n["matrix"], float).reshape(4, 4).T
            m = np.eye(4)
            m[:3, :3] = quat(n.get("rotation", (0, 0, 0, 1))) * np.array(n.get("scale", (1, 1, 1)), float)
            m[:3, 3] = n.get("translation", (0, 0, 0))
            return m

        active = set()

        def get(i):
            if i in active:
                raise ValueError("cycle in model nodes")
            active.add(i)
            if i not in out:
                out[i] = (get(parent[i]) if i in parent else np.eye(4)) @ local(nodes[i])
            active.remove(i)
            return out[i]

        return [get(i) for i in range(len(nodes))]

    def scene_nodes(self):
        """Walk the default scene, excluding alternative scenes and unused export nodes."""
        nodes = self.g.get("nodes", [])
        if self.g.get("scenes"):
            roots = self.g["scenes"][self.g.get("scene", 0)].get("nodes", [])
        else:
            roots = [i for i in range(len(nodes)) if i not in self.parent]
        todo, seen = list(roots), set()
        while todo:
            i = todo.pop()
            if type(i) is not int or not 0 <= i < len(nodes) or i in seen:
                raise ValueError(f"invalid or repeated scene node {i}")
            seen.add(i)
            todo.extend(nodes[i].get("children", []))
            yield i

    def image(self, i) -> Image.Image:
        if i not in self._images:
            im = self.g["images"][i]
            if "bufferView" in im:
                data = self.view(im["bufferView"])
            elif im["uri"].startswith("data:"):
                import base64

                data = base64.b64decode(im["uri"].split(",", 1)[1])
            else:
                data = self._local(im["uri"])
            self._images[i] = Image.open(io.BytesIO(data)).convert("RGBA")
        return self._images[i]

    def material_key(self, m):
        """(image index or None, base colour factor as a tuple)."""
        if m is None:
            return None, (1.0, 1.0, 1.0, 1.0), ""
        pbr = self.g["materials"][m].get("pbrMetallicRoughness", {})
        factor = tuple(round(float(c), 3) for c in pbr.get("baseColorFactor", (1, 1, 1, 1)))
        tex = pbr.get("baseColorTexture")
        return (
            (self.g["textures"][tex["index"]].get("source") if tex else None),
            factor,
            self.g["materials"][m].get("name", ""),
        )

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
