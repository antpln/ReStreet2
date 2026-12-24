#!/usr/bin/env python3
"""Disc override layers whose files may be larger than the originals.

Files are found through the ISO directory and, for archives with a .BH next to them, through that index. A layer keeps every file's
sector: a file may grow into the unused sectors before the next one (files are 32 KiB aligned, so there usually are some). Files that may move
are put into the largest unused stretch of the disc when they need more. The game unpacks its own table of sectors and sizes at boot;
patches() says how to change it. FE.VIV is left to tools/apt/make_fe_override_layer.py.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

SECTOR = 2048
TABLE = Path(__file__).resolve().with_name("disc_table.json")
FE_SIZE_AT = 0x47CD64  # FE.VIV's size in the program's data (its sector is the word before)
SPARE = (0x90000, 0xA0000)  # where a longer file table goes (disc_table.json, "spare") and must end: the radio stations' table follows


def table_hash(name: str) -> int:
    value = 5381
    for c in reversed(name.encode("ascii")):
        value = (value * 33 + c) & 0xFFFFFFFF
    return value


class Layer:
    """A read view of a layer directory (disc_manifest.tsv, disc_meta.bin) that collects changed files."""

    def __init__(self, base: Path):
        self.base = Path(base).resolve()
        self.lines = (self.base / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines()
        self.rows = {}
        for i, line in enumerate(self.lines):
            f = line.split("\t")
            if f[0] == "FILE":
                self.rows[f[4].upper()] = (i, f)
        self.changed: dict[str, bytes] = {}
        self.moved: dict[str, int] = {}
        self.added: list[str] = []
        self.extended: dict[str, tuple[int, bytes]] = {}  # name -> (its new sector, the bytes that follow its own)
        self.attached: dict[str, list[tuple[int, bytes]]] = {}  # name -> pieces: (a sector past the end of the disc, bytes its index leads to)
        for name in [n for n in self.rows if n.rstrip("+") != n and n.rstrip("+") in self.rows]:
            i, f = self.rows[name]
            own = self.rows[name.rstrip("+")][1]
            if int(f[2]) == int(own[2]) + (int(own[3]) + SECTOR - 1) // SECTOR: continue  # extend(): right after the file's own bytes
            self.attached.setdefault(name.rstrip("+"), []).append((int(f[2]), self.path(name).read_bytes()))  # attach() of the layer this one is made from
            del self.rows[name]
            self.lines[i] = ""

    def path(self, name: str) -> Path:
        p = Path(self.rows[name.upper()][1][5])
        return p if p.is_absolute() else self.base / p

    def read(self, name: str) -> bytes:
        name = name.upper()
        return self.changed[name] if name in self.changed else self.path(name).read_bytes()

    def room(self, name: str) -> int:
        """Bytes the file may have: up to the next file's sector."""
        start = int(self.rows[name.upper()][1][2])
        after = [int(f[2]) for _, f in self.rows.values() if int(f[2]) > start]
        if not after:
            return int(self.rows[name.upper()][1][3])
        return (min(after) - start) * SECTOR

    def add(self, name: str, data: bytes) -> None:
        """A new file; the game finds it through its file table."""
        name = name.upper()
        if name in self.rows:
            raise ValueError(f"{name} is already on the disc")
        if len(name) > 62:
            raise ValueError(f"{name}: the path is too long")
        self.moved[name] = start = self.hole(len(data))
        self.rows[name] = (len(self.lines), ["FILE", "0", str(start), str(len(data)), name, name])
        self.lines.append("")
        self.added.append(name)
        self.changed[name] = data

    def extend(self, name: str, data: bytes) -> int:
        """More bytes after a file's own, which stays where it is on the player's disc: the file moves past the end of the disc, where
        the runtime reads its own bytes and then these (two spans of the manifest), from the sector after its own (the bytes in
        between read as zeros). Returns where they start in the file."""
        name = name.upper()
        size = int(self.rows[name][1][3])
        if name in self.changed or name in self.extended:
            raise ValueError(f"{name} cannot be extended")
        self.extended[name] = (self.past_end(), data)
        return (size + SECTOR - 1) // SECTOR * SECTOR

    def attach_at(self, name: str) -> int:
        """Where in the file the bytes of the next attach() start."""
        return (self.past_end() - int(self.rows[name.upper()][1][2])) * SECTOR

    def attach(self, name: str, data: bytes) -> int:
        """Bytes past the end of the disc that count as part of a file which must keep its sector and has no room to grow: the file's size
        is made to reach them, over the files in between. Only for an archive with an index that says where to read. Bytes attached before
        stay where they are. Returns that size."""
        name = name.upper()
        if name in self.moved or name in self.extended: raise ValueError(f"{name} cannot have bytes attached")
        size = self.attach_at(name) + len(data)
        self.attached.setdefault(name, []).append((self.past_end(), data))
        return size

    def attached_size(self, name: str) -> int:
        """The file's size when it reaches the last piece attached to it."""
        at, data = max(self.attached[name])
        return (at - int(self.rows[name][1][2])) * SECTOR + len(data)

    def attached_bytes(self, name: str, at: int, size: int) -> bytes:
        """What an index entry past the file's own bytes leads to."""
        for start, data in self.attached.get(name.upper(), ()):
            k = at - (start - int(self.rows[name.upper()][1][2])) * SECTOR
            if 0 <= k and k + size <= len(data): return data[k:k + size]
        raise ValueError(f"{name}: its index leads outside the file")

    def total_sectors(self) -> int:
        return next((int(l.split("\t")[1]) for l in self.lines if l.startswith("TOTAL_SECTORS")), 0)

    def patches(self) -> list[str]:
        """Memory edits (the runtime's --patches lines, every frame) to the game's file table for new, moved or resized files."""
        table = json.loads(TABLE.read_text())

        def place(n):
            if n in self.attached:
                return int(self.rows[n][1][2]), self.attached_size(n)
            if n in self.extended:
                return self.extended[n][0], (int(self.rows[n][1][3]) + SECTOR - 1) // SECTOR * SECTOR + len(self.extended[n][1])
            return self.moved.get(n, int(self.rows[n][1][2])), len(self.changed[n]) if n in self.changed else int(self.rows[n][1][3])
        if self.added:  # a table of its own, sorted by hash as the game searches it
            names = [n for n in table["files"]] + self.added
            blob = b"".join(struct.pack("<III", table_hash(f"/{n}"), *place(n)) + f"/{n}".encode("ascii").ljust(64, b"\0")
                            for n in sorted(names, key=lambda n: table_hash(f"/{n}")))
            if table["spare"] + len(blob) > SPARE[1]:
                raise ValueError(f"mods add {len(self.added)} files; the game's file table has room for {(SPARE[1] - SPARE[0]) // table['entry'] - len(table['files'])}")
            out = [f"1 {table['spare'] + i:x} 4 {struct.unpack_from('<I', blob, i)[0]:x}" for i in range(0, len(blob), 4)]
            return out + [f"1 {table['count_at']:x} 4 {len(names):x}", f"1 {table['pointer_at']:x} 4 {table['spare']:x}"]
        out = []
        for name in dict.fromkeys([*self.changed, *self.extended, *self.attached]):
            if name in table["files"] and (name in self.moved or name in self.attached or name in self.extended or len(self.changed[name]) != int(self.rows[name][1][3])):
                at = table["address"] + table["entry"] * table["files"][name]
                start, size = place(name)
                out += [f"1 {at + 4:x} 4 {start:x}", f"1 {at + 8:x} 4 {size:x}"]
        return out

    def boot_patches(self) -> list[str]:
        """Memory edits for before the program starts. FE.VIV is also in the program itself: its size there must reach what was attached."""
        name = "DATA/APTANIMS/FE.VIV"
        if name not in self.attached: return []
        return [f"0 {FE_SIZE_AT:x} 4 {self.attached_size(name):x}"]

    def hole(self, size: int) -> int:
        """A sector inside the largest gap between files."""
        need = (size + SECTOR - 1) // SECTOR + 16
        used = sorted([(int(f[2]), (int(f[3]) + SECTOR - 1) // SECTOR) for _, f in self.rows.values()]
                      + [(at, (len(self.changed[n]) + SECTOR - 1) // SECTOR) for n, at in self.moved.items()])
        gap, start = max((b[0] - a[0] - a[1], a[0] + a[1]) for a, b in zip(used, used[1:])) if len(used) > 1 else (0, 0)
        if gap < need:
            return self.past_end()  # the runtime reads a folder disc of any size
        return (start + 15) // 16 * 16

    def past_end(self) -> int:
        """A sector after every file and the end of the disc (write() makes the disc that much longer)."""
        ends = [self.total_sectors()] + [int(f[2]) + (int(f[3]) + SECTOR - 1) // SECTOR for _, f in self.rows.values()]
        ends += [at + (len(self.changed[n]) + SECTOR - 1) // SECTOR for n, at in self.moved.items()]
        ends += [at + (int(self.rows[n][1][3]) + SECTOR - 1) // SECTOR + (len(d) + SECTOR - 1) // SECTOR for n, (at, d) in self.extended.items()]
        ends += [at + (len(d) + SECTOR - 1) // SECTOR for pieces in self.attached.values() for at, d in pieces]
        return (max(ends) + 15) // 16 * 16

    def replace(self, name: str, data: bytes, may_move: bool = False) -> None:
        name = name.upper()
        if len(data) > self.room(name) and may_move:
            self.moved[name] = self.hole(len(data))
        elif len(data) > self.room(name):
            raise ValueError(f"{name} would be {len(data)} bytes; only {self.room(name)} fit on the disc at its place")
        self.changed[name] = data

    def write(self, out: Path, final: Path | None = None) -> None:
        """Write the layer to out; its manifest names files under final (default: out), for a later rename."""
        out, final = Path(out), Path(final or out).absolute()
        out.mkdir(parents=True, exist_ok=True)
        meta = bytearray((self.base / "disc_meta.bin").read_bytes())
        lines = list(self.lines)
        for i, f in self.rows.values():
            if not Path(f[5]).is_absolute() and f[4].upper() not in self.added:
                lines[i] = "\t".join(f[:5] + [str(self.base / f[5])])
        for name, data in self.changed.items():
            i, f = self.rows[name]
            dest = out / "files" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            lines[i] = "\t".join(f[:2] + [str(self.moved.get(name, f[2])), str(len(data)), f[4], str(final / "files" / name)])
            if name not in self.added and (len(data) != int(f[3]) or name in self.moved):
                set_directory_record(meta, name.rsplit("/", 1)[-1], int(f[2]), int(f[3]), self.moved.get(name, int(f[2])), len(data))
        for name, (start, data) in self.extended.items():
            i, f = self.rows[name]
            size = (int(f[3]) + SECTOR - 1) // SECTOR * SECTOR
            dest = out / "files" / f"{name}+"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            lines[i] = "\t".join(f[:2] + [str(start)] + f[3:5] + [str(Path(f[5]) if Path(f[5]).is_absolute() else self.base / f[5])])
            lines.append("\t".join(["FILE", "0", str(start + size // SECTOR), str(len(data)), f"{name}+", str(final / "files" / f"{name}+")]))
            set_directory_record(meta, name.rsplit("/", 1)[-1], int(f[2]), int(f[3]), start, size + len(data))
        for name, pieces in self.attached.items():
            for k, (start, data) in enumerate(pieces, 1):
                piece = name + "+" * k
                dest = out / "files" / piece
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                lines.append("\t".join(["FILE", "0", str(start), str(len(data)), piece, str(final / "files" / piece)]))
        last = self.past_end()
        lines = [f"TOTAL_SECTORS\t{max(last, int(l.split(chr(9))[1]))}\t" + "\t".join(l.split("\t")[2:]) if l.startswith("TOTAL_SECTORS") else l
                 for l in lines if l]
        (out / "disc_meta.bin").write_bytes(meta)
        (out / "disc_manifest.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_directory_record(meta: bytearray, name: str, start: int, old: int, new_start: int, new: int) -> None:
    """Change sector and size in the file's ISO 9660 directory record, found by name, sector and size."""
    tag, at = name.encode() + b";1", -1
    while (at := meta.find(tag, at + 1)) >= 0:
        rec = at - 33
        if rec >= 0 and struct.unpack_from("<I", meta, rec + 2)[0] == start and struct.unpack_from("<I", meta, rec + 10)[0] == old:
            for offset, value in ((2, new_start), (10, new)):
                struct.pack_into("<I", meta, rec + offset, value)
                struct.pack_into(">I", meta, rec + offset + 4, value)
            return
    raise ValueError(f"no directory record for {name} at sector {start}")


def big_index(data: bytes) -> list[tuple[str, int, int]]:
    if data[:4] not in (b"BIGF", b"BIG4"):
        raise ValueError("not a BIG archive")
    rows, p = [], 16
    for _ in range(struct.unpack_from(">I", data, 8)[0]):
        off, size = struct.unpack_from(">II", data, p)
        end = data.index(b"\0", p + 8)
        rows.append((data[p + 8:end].decode("latin-1"), off, size))
        p = end + 1
    return rows


def big_pack(files: dict[str, bytes], align: int = 16, magic: bytes = b"BIGF", marker: bytes = b"L233\0\0\0\0") -> bytes:
    """An archive of the files, in this order."""
    end = 16 + sum(9 + len(n.encode("latin-1")) for n in files)
    out, index = bytearray(end) + marker, b""
    for name, data in files.items():
        out += bytes(-len(out) % align)
        index += struct.pack(">II", len(out), len(data)) + name.encode("latin-1") + b"\0"
        out += data
    out[:end] = magic + struct.pack("<I", len(out)) + struct.pack(">II", len(files), end + len(marker)) + index
    return bytes(out)


def big_add(big: bytes, new: dict[str, bytes]) -> bytes:
    """The archive with members replaced, or added after the last name of their kind that sorts before."""
    rows = big_index(big)
    files = {n: big[o:o + s] for n, o, s in rows}
    order = list(files)
    for name in new:
        if name not in files:
            kind = lambda n: (n[:4], n.rsplit(".", 1)[-1])
            before = [i for i, n in enumerate(order) if kind(n) == kind(name) and n < name]
            order.insert(before[-1] + 1 if before else len(order), name)
    end = 16 + sum(9 + len(n.encode("latin-1")) for n, _, _ in rows)
    align = math.gcd(*(o for _, o, _ in rows))
    return big_pack({n: new.get(n, files.get(n)) for n in order}, min(align, 2048), big[:4], big[end:end + 8])


def big_replace(big: bytes, bh: bytes | None, new: dict[str, tuple[bytes, int]], align: int = 64) -> tuple[bytes, bytes | None]:
    """Replace members (name -> stored bytes, unpacked size) of a BIGF archive and of its VivF index (same member order)."""
    rows = big_index(big)
    unknown = set(new) - {r[0] for r in rows}
    if unknown:
        raise ValueError(f"not in the archive: {sorted(unknown)}")
    order = sorted(range(len(rows)), key=lambda i: rows[i][1])
    first = min((k for k, i in enumerate(order) if rows[i][0] in new), default=len(order))
    out = bytearray(big[:rows[order[first]][1]] if first < len(order) else big)
    placed = {}
    for i in order[first:]:
        name, off, size = rows[i]
        out += bytes(-len(out) % align)
        data = new[name][0] if name in new else big[off:off + size]
        placed[i] = (len(out), len(data))
        out += data
    p = 16
    for i, (name, off, size) in enumerate(rows):
        if i in placed:
            struct.pack_into(">II", out, p, *placed[i])
        p += 9 + len(name.encode("latin-1"))
    if struct.unpack_from("<I", big, 4)[0] == len(big):
        struct.pack_into("<I", out, 4, len(out))
    if bh is None:
        return bytes(out), None
    bh = bytearray(bh)
    if bh[:4] != b"VivF" or struct.unpack_from(">I", bh, 8)[0] != len(rows):
        raise ValueError("the .BH index does not describe this archive")
    for i, (name, off, size) in enumerate(rows):
        at = 16 + 16 * i
        if struct.unpack_from(">II", bh, at) != (off, size):
            raise ValueError(f"the .BH index disagrees about {name}")
        if i in placed:
            struct.pack_into(">II", bh, at, *placed[i])
        if name in new:
            struct.pack_into(">I", bh, at + 8, new[name][1])
    end = 16 + 16 * len(rows)
    if struct.unpack_from(">I", bh, end)[0] == len(big):
        struct.pack_into(">I", bh, end, len(out))
    return bytes(out), bytes(bh)
