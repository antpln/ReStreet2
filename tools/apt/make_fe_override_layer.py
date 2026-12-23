#!/usr/bin/env python3
"""Build an FE.VIV override layer: edited APT screens served without touching the extracted disc.

FS2 finds FE.VIV through its own table in SLES_537.97 (sector 0x47cd60, size 0x47cd64) and finds
screens through FE.BH, so FE.VIV must keep its sector (relocating it stalls the game, 2026-12-01).
This tool keeps every member before the first edited screen in place, re-lays the edited screens and
everything after them (64-byte aligned) and grows FE.VIV into the free sectors before the next file
(about 23 KB on this disc, roughly six edited screens). No screen is sacrificed.

The output directory is a folder disc for `ps2run --disc`: new FE.VIV, FE.BH, disc_meta.bin and a
disc_manifest.tsv whose other FILE lines point at the original extracted disc by absolute path, plus
fe-table.patches (pass with `--patches`) for the game's FE.VIV size field.

  make_fe_override_layer.py ORIG_DISC OUT --screen f_MAIN_i_0100.big[=edit.py] [--screen ...]

A screen without `=edit.py` is rebuilt unchanged (useful as a control). Prints one JSON line.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent))
import refpack  # noqa: E402
from movie import Movie  # noqa: E402

SECTOR = 2048
# The game finds FE.VIV through its own table in SLES_537.97 .data (sector at 0x47cd60, size at 0x47cd64), not through the ISO directory,
# and finds screens through FE.BH: VivF header, then per member big-endian (offset, stored size, unpacked size, name hash), then
# FE.VIV's total size (big-endian) at the end.
FE_TABLE_SIZE_ADDR = 0x47CD64


def read_big(b: bytes):
    count = struct.unpack(">I", b[8:12])[0]
    q, rows = 16, []
    for _ in range(count):
        off, size = struct.unpack(">II", b[q:q + 8])
        end = b.index(b"\0", q + 8)
        rows.append({"name": b[q + 8:end].decode(), "off": off, "size": size, "entry": q})
        q = end + 1
    return rows


def pack_big(template: bytes, members: list[tuple[str, bytes]]) -> bytes:
    """Repack an inner BIGF keeping the template's header layout and member order."""
    rows = read_big(template)
    assert [r["name"] for r in rows] == [n for n, _ in members]
    head = rows[0]["off"] if rows else 16
    out = bytearray(template[:head])
    for (name, data), r in zip(members, rows):
        while len(out) % 128:  # original packages align every member to 128 bytes (PS2 DMA)
            out.append(0)
        struct.pack_into(">II", out, r["entry"], len(out), len(data))
        out += data
    total = len(out)
    if template[4:8] == struct.pack("<I", len(template)):
        out[4:8] = struct.pack("<I", total)
    elif template[4:8] == struct.pack(">I", len(template)):
        out[4:8] = struct.pack(">I", total)
    return bytes(out)


def rebuild_screen(packed: bytes, stem: str, script: str | None, art=None) -> bytes:
    """`script`: a file with `edit(movie, screen)`. `art`: a function (ssh bytes, stem) -> ssh bytes of the same length."""
    inner = refpack.decode(packed) if packed[:2] == b"\x10\xfb" else packed
    members = {r["name"]: inner[r["off"]:r["off"] + r["size"]] for r in read_big(inner)}
    if art:
        members[f"{stem}.ssh"] = art(members[f"{stem}.ssh"], stem)
    if script:
        sys.path.insert(0, str(Path(script).parent))
        spec = importlib.util.spec_from_file_location(Path(script).stem, script)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        movie = Movie(members[f"{stem}.apt"], members[f"{stem}.const"])
        module.edit(movie, stem)
        members[f"{stem}.apt"] = movie.save()
    return refpack.encode(pack_big(inner, list(members.items())), 128, 1028)  # deeper than the default: FE.VIV has little room to grow


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("orig"); ap.add_argument("out")
    ap.add_argument("--screen", action="append", required=True, help="NAME.big or NAME.big=edit_script.py")
    ap.add_argument("--title-art", action="store_true", help="the logo says RE Street 2 (tools/title_art.py)")
    a = ap.parse_args(argv)
    orig, out = Path(a.orig).resolve(), Path(a.out).resolve()
    if out.exists():
        raise SystemExit(f"output exists: {out}")
    edits = {}
    for s in a.screen:
        name, _, script = s.partition("=")
        edits[name] = str(Path(script).resolve()) if script else None
    brand = {}
    if a.title_art:
        import title_art
        brand = {f"{stem}.big": title_art.rebrand_ssh for stem in title_art.ART}
        for name in brand:
            edits.setdefault(name, None)

    manifest = (orig / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines()
    files = {l.split("\t")[4]: i for i, l in enumerate(manifest) if l.startswith("FILE")}
    fe_i, bh_i = files["DATA/APTANIMS/FE.VIV"], files["DATA/APTANIMS/FE.BH"]
    _, layer, start, size, _, fe_local = manifest[fe_i].split("\t")
    start, size = int(start), int(size)
    bh_local = manifest[bh_i].split("\t")[5]
    nxt = min(int(l.split("\t")[2]) for l in manifest if l.startswith("FILE") and int(l.split("\t")[2]) > start)
    room = (nxt - start) * SECTOR

    fe = (orig / fe_local).read_bytes()
    assert len(fe) == size
    rows = sorted(read_big(fe), key=lambda r: r["off"])
    unknown = set(edits) - {r["name"] for r in rows}
    if unknown:
        raise SystemExit(f"unknown screens: {sorted(unknown)}")

    new_data = {}
    for name, script in edits.items():
        r = next(x for x in rows if x["name"] == name)
        new_data[name] = rebuild_screen(fe[r["off"]:r["off"] + r["size"]], name[:-4], script, brand.get(name))

    first = min(i for i, r in enumerate(rows) if r["name"] in edits)
    buf = bytearray(fe[:rows[first]["off"]])
    placed = {}
    for r in rows[first:]:
        while len(buf) % 64:
            buf.append(0)
        data = new_data.get(r["name"], fe[r["off"]:r["off"] + r["size"]])
        placed[r["name"]] = (r["off"], len(buf), len(data))
        buf += data
    if len(buf) > room:
        raise SystemExit(f"FE.VIV grows to {len(buf)} bytes; only {room} fit before sector {nxt}")
    for r in rows:
        if r["name"] in placed:
            _, off, ln = placed[r["name"]]
            struct.pack_into(">II", buf, r["entry"], off, ln)
    if fe[4:8] == struct.pack("<I", size):
        buf[4:8] = struct.pack("<I", len(buf))

    bh = bytearray((orig / bh_local).read_bytes())
    count = struct.unpack(">I", bh[8:12])[0]
    by_old = {old: (name, off, ln) for name, (old, off, ln) in placed.items()}
    for k in range(count):
        e = 16 + 16 * k
        old = struct.unpack_from(">I", bh, e)[0]
        if old in by_old:
            name, off, ln = by_old[old]
            unpacked = struct.unpack_from(">I", bh, e + 8)[0]
            if name in new_data:
                d = new_data[name]
                unpacked = len(refpack.decode(d)) if d[:2] == b"\x10\xfb" else len(d)
            struct.pack_into(">III", bh, e, off, ln, unpacked)
    tail = bytes(bh).rfind(struct.pack(">I", size))
    assert tail >= 16 + 16 * count
    struct.pack_into(">I", bh, tail, len(buf))

    meta = bytearray((orig / "disc_meta.bin").read_bytes())
    rec = meta.find(b"FE.VIV;1") - 33
    assert struct.unpack_from("<I", meta, rec + 2)[0] == start and struct.unpack_from("<I", meta, rec + 10)[0] == size
    struct.pack_into("<I", meta, rec + 10, len(buf)); struct.pack_into(">I", meta, rec + 14, len(buf))

    out.mkdir(parents=True)
    (out / "FE.VIV").write_bytes(buf)
    (out / "FE.BH").write_bytes(bh)
    (out / "disc_meta.bin").write_bytes(meta)
    lines = []
    for i, l in enumerate(manifest):
        p = l.split("\t")
        if p[0] == "FILE":
            if i == fe_i:
                p[3], p[5] = str(len(buf)), str(out / "FE.VIV")
            elif i == bh_i:
                p[5] = str(out / "FE.BH")
            else:
                p[5] = str(orig / p[5])  # absolute: the original extracted file, untouched
        lines.append("\t".join(p))
    (out / "disc_manifest.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "fe-table.patches").write_text(f"0 {FE_TABLE_SIZE_ADDR:x} 4 {len(buf):x}\n")
    moved = sum(1 for n, (o, off, _) in placed.items() if o != off)
    print(json.dumps({"edited": sorted(edits), "moved_members": moved, "fe_viv_bytes": len(buf), "room_bytes": room,
                      "hashes": {f: sha(out / f) for f in ("FE.VIV", "FE.BH", "disc_meta.bin", "disc_manifest.tsv",
                                                          "fe-table.patches")}}))


if __name__ == "__main__":
    main()
