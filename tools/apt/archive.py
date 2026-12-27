#!/usr/bin/env python3
"""The game's menu archives: read any screen, change it, add new ones, with no limit of space.

  screens = Archive(layer, "FE")         layer: a disc_layer.Layer; FE the front end's movies, IG those of a match
  screen = screens.read("f_MAIN_i_0300") a Screen: its movie, pictures and shapes
  screens.put(screen)                    a changed screen, or a new one under a name the archive does not have
  screens.save()                         into the layer

The archive (FE.VIV) must keep its sector, and the file after it leaves about 23 KB to grow. But the game finds a screen through the
index beside it (FE.BH: where it starts in the archive, how long it is, and the hash of its name), and reads what the index says. So the
archive stays as it is on the player's disc, and the index leads for a changed or new screen past the end of the disc, where the
runtime has room for any amount. Shown in game 2026-12-24.
"""
from __future__ import annotations

import struct
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import aptfile  # noqa: E402
import refpack  # noqa: E402
from disc_layer import big_index, big_pack  # noqa: E402

FOLDER = "DATA/APTANIMS"
MEMBERS = ("apt", "const", "o", "ssh")


def name_hash(name: str) -> int:
    value = 5381
    for c in name.encode("latin-1"): value = (value * 33 + c) & 0xFFFFFFFF
    return value


def unpacked(stored: bytes) -> bytes: return refpack.decode(stored) if stored[:2] == b"\x10\xfb" else stored


def package_name(stored: bytes) -> str: return next(n[:-4] for n, _, _ in big_index(unpacked(stored)) if n.endswith(".apt"))


@dataclass
class Screen:
    name: str
    movie: aptfile.Movie
    shapes: bytes | None = None    # the .o member: what the movie's shapes draw (an object file for the console)
    pictures: bytes | None = None  # the .ssh member

    @classmethod
    def unpack(cls, name: str, stored: bytes) -> "Screen":
        data = unpacked(stored)
        parts = {n: data[at:at + size] for n, at, size in big_index(data)}
        return cls(name, aptfile.read(parts[f"{name}.apt"], parts[f"{name}.const"]), parts.get(f"{name}.o"), parts.get(f"{name}.ssh"))

    def pack(self) -> bytes:
        apt, const = aptfile.write(self.movie)
        parts = {f"{self.name}.apt": apt, f"{self.name}.const": const}
        if self.shapes is not None: parts[f"{self.name}.o"] = self.shapes
        if self.pictures is not None: parts[f"{self.name}.ssh"] = self.pictures
        return big_pack(parts, 128)  # the game's own packages start every member at a multiple of 128 (the console's DMA)


class Archive:
    def __init__(self, layer, which: str = "FE"):
        self.layer, self.big, self.index = layer, f"{FOLDER}/{which}.VIV", f"{FOLDER}/{which}.BH"
        self.data = layer.read(self.big)
        bh = layer.read(self.index)
        self.names = [n[:-4] for n, _, _ in big_index(self.data)]
        count, = struct.unpack_from(">I", bh, 8)
        if bh[:4] != b"VivF" or count < len(self.names) or len(bh) < 16 + 16 * count: raise ValueError(f"{self.index} does not describe {self.big}")
        self.head, self.rows = bh[:16], [struct.unpack_from(">4I", bh, 16 + 16 * k) for k in range(count)]
        for k in range(len(self.names), count): self.names.append(package_name(self.stored_row(k)))  # new screens of the layer this one is made from
        self.changed: dict[str, Screen] = {}

    def __contains__(self, name): return name in self.names or name in self.changed

    def stored(self, name: str) -> bytes: return self.stored_row(self.names.index(name))

    def stored_row(self, k: int) -> bytes:
        at, size, _, _ = self.rows[k]
        return self.data[at:at + size] if at + size <= len(self.data) else self.layer.attached_bytes(self.big, at, size)

    def read(self, name: str) -> Screen:
        if name in self.changed: return self.changed[name]
        if name not in self.names: raise KeyError(name)
        return Screen.unpack(name, self.stored(name))

    def put(self, screen: Screen) -> None: self.changed[screen.name] = screen

    def save(self) -> dict:
        """Returns the unpacked size of each changed screen: what it takes of the game's memory while it is open."""
        if not self.changed: return {}
        rows, taken = dict(zip(self.names, self.rows)), {row[3]: name for name, row in zip(self.names, self.rows)}
        blob, sizes = bytearray(), {}
        first = self.layer.attach_at(self.big)
        for name, screen in sorted(self.changed.items()):
            h = name_hash(f"{name}.big")
            if taken.setdefault(h, name) != name: raise ValueError(f"the screens {name} and {taken[h]} have the same hash: name one of them differently")
            data = screen.pack()
            stored = refpack.encode(data)
            blob += bytes(-len(blob) % 64)
            rows[name] = (first + len(blob), len(stored), len(data), h)
            sizes[name] = len(data)
            blob += stored
        end = self.layer.attach(self.big, bytes(blob))
        body = b"".join(struct.pack(">4I", *r) for r in rows.values())
        head = self.head[:8] + struct.pack(">II", len(rows), 16 + len(body))
        self.layer.replace(self.index, head + body + struct.pack(">I", end).ljust(16, b"\0"))
        return sizes
