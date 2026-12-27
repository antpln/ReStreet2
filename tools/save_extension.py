#!/usr/bin/env python3
"""The save extension: <card>.restreet beside the save card, what the game's save has no room for (docs/how-it-works.md).

The game's save keeps 362 player stat records; with mods there are more. The engine writes every record into this file in the
same flush as the card, one block for the game and one per mod, so a mod's records stay its own when mods come and go. This is
the reference reader and writer (engine/runtime/src/save_extension.cpp is the engine's), used by the tools and the tests.

Little-endian. Header: "RSX1", u16 format version (1), u16 chunk count, u32 CRC-32 of everything after the 12 header bytes.
Chunk: char[4] tag, u16 version, u16 0, u32 payload length, the payload padded to 4. Strings: u16 length, UTF-8, padded to 4.
  GAME v1  u32 the count the game saved, u32 CRC-32 of the first min(count, 362) records it saved, sub-chunks
  MOD  v1  string mod (its id, else its folder), string its version, sub-chunks
  VALS v1  (a sub-chunk of a MOD) u32 count, then per value of its menus: string key, string value
  PLYR v1  (a sub-chunk) u32 count, then per record: string entity, u32 its id when saved, 6 u32 (position, 5 stats)
Entities: "game:<id>" and "id:<n>" in GAME, "player:<KEY>" and "squad:<TEAM>:<SOURCE>" in a MOD. A chunk, sub-chunk or version
this reader does not know is kept as it is and written back.

  save_extension.py show FILE    one line per block
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path

MAGIC, FORMAT = b"RSX1", 1


@dataclass
class Chunk:
    tag: str
    version: int
    payload: bytes


@dataclass
class Record:
    entity: str
    id: int
    words: tuple = field(default=(0,) * 6)


def pad(b: bytes) -> bytes:
    return b + b"\0" * (-len(b) % 4)


def pack_chunks(chunks: list[Chunk]) -> bytes:
    out = b""
    for c in chunks:
        tag = c.tag.encode("ascii")
        if len(tag) != 4: raise ValueError(f"chunk tag {c.tag!r} is not 4 characters")
        out += tag + struct.pack("<HHI", c.version, 0, len(c.payload)) + pad(c.payload)
    return out


def unpack_chunks(data: bytes, count: int | None = None) -> list[Chunk]:
    """count None: chunks until the end of data."""
    out, at = [], 0
    while (len(out) < count) if count is not None else at < len(data):
        if at + 12 > len(data): raise ValueError("a chunk is cut off")
        tag = data[at:at + 4].decode("ascii", "replace")
        version, _, n = struct.unpack_from("<HHI", data, at + 4)
        if at + 12 + n > len(data): raise ValueError(f"chunk {tag} is cut off")
        out.append(Chunk(tag, version, bytes(data[at + 12:at + 12 + n])))
        at += 12 + n + (-n % 4)
    if at != len(data): raise ValueError("bytes after the last chunk")
    return out


def pack_string(s: str) -> bytes:
    b = s.encode("utf-8")
    return pad(struct.pack("<H", len(b)) + b)


def unpack_string(data: bytes, at: int) -> tuple[str, int]:
    n, = struct.unpack_from("<H", data, at)
    s = data[at + 2:at + 2 + n].decode("utf-8")
    return s, at + ((2 + n + 3) & ~3)


def pack_players(records: list[Record]) -> Chunk:
    body = struct.pack("<I", len(records))
    for r in records:
        body += pack_string(r.entity) + struct.pack("<7I", r.id, *r.words)
    return Chunk("PLYR", 1, body)


def unpack_players(c: Chunk) -> list[Record]:
    n, = struct.unpack_from("<I", c.payload, 0)
    out, at = [], 4
    for _ in range(n):
        entity, at = unpack_string(c.payload, at)
        w = struct.unpack_from("<7I", c.payload, at)
        out.append(Record(entity, w[0], tuple(w[1:])))
        at += 28
    return out


def split_players(subs: list[Chunk]) -> tuple[list[Record], list[Chunk]]:
    records, kept = [], []
    for s in subs:
        if s.tag == "PLYR" and s.version == 1: records += unpack_players(s)
        else: kept.append(s)
    return records, kept


def damaged_as_value_error(parse):
    """A block cut short or with bad text raises ValueError, as a damaged file does."""
    def checked(c: Chunk):
        try: return parse(c)
        except (struct.error, UnicodeDecodeError) as e: raise ValueError(f"chunk {c.tag} is damaged: {e}") from None
    return checked


def pack_values(values: dict[str, str]) -> Chunk:
    return Chunk("VALS", 1, struct.pack("<I", len(values)) + b"".join(pack_string(k) + pack_string(v) for k, v in sorted(values.items())))


@damaged_as_value_error
def unpack_values(c: Chunk) -> dict[str, str]:
    (n,), at, out = struct.unpack_from("<I", c.payload, 0), 4, {}
    for _ in range(n):
        key, at = unpack_string(c.payload, at)
        out[key], at = unpack_string(c.payload, at)
    return out


def game_chunk(saved_count: int, saved_crc: int, records: list[Record], extra: list[Chunk] = ()) -> Chunk:
    return Chunk("GAME", 1, struct.pack("<II", saved_count, saved_crc) + pack_chunks([pack_players(records), *extra]))


def mod_chunk(mod: str, version: str, records: list[Record], extra: list[Chunk] = ()) -> Chunk:
    return Chunk("MOD ", 1, pack_string(mod) + pack_string(version) + pack_chunks([pack_players(records), *extra]))


@damaged_as_value_error
def parse_game(c: Chunk) -> tuple[int, int, list[Record], list[Chunk]]:
    count, crc = struct.unpack_from("<II", c.payload, 0)
    return (count, crc, *split_players(unpack_chunks(c.payload[8:])))


@damaged_as_value_error
def parse_mod(c: Chunk) -> tuple[str, str, list[Record], list[Chunk]]:
    mod, at = unpack_string(c.payload, 0)
    version, at = unpack_string(c.payload, at)
    return (mod, version, *split_players(unpack_chunks(c.payload[at:])))


def read(path: Path) -> list[Chunk]:
    data = Path(path).read_bytes()
    if len(data) < 12 or data[:4] != MAGIC: raise ValueError(f"{path}: not a save extension file")
    version, count, crc = struct.unpack_from("<HHI", data, 4)
    if version != FORMAT: raise ValueError(f"{path}: format version {version}, this reader knows {FORMAT}")
    if zlib.crc32(data[12:]) != crc: raise ValueError(f"{path}: the CRC does not match (a damaged file)")
    return unpack_chunks(data[12:], count)


def write(path: Path, chunks: list[Chunk]) -> None:
    body = pack_chunks(chunks)
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(MAGIC + struct.pack("<HHI", FORMAT, len(chunks), zlib.crc32(body)) + body)
            f.flush()
            os.fsync(f.fileno())  # else a power cut after the replace can leave an empty file under the name
        os.replace(tmp, path)
    except OSError:  # a full disk: the old file is still whole
        tmp.unlink(missing_ok=True)
        raise


def mod_name(mod: str) -> str:
    """How a mod (its id, else its folder) is named in the file and in PS2_SAVE_KEYS: one word, another one for every mod ("Street Team" and
    "Street_Team" are two folders): white space and % are written as %XX."""
    return "".join("".join(f"%{b:02X}" for b in c.encode("utf-8")) if c.isspace() or c == "%" else c for c in mod)


def drop_mod(path: Path, mod: str) -> bool:
    """The file without the block of `mod` (an uninstalled mod); False when there is no file or no such block. A damaged file is
    left as it is: the engine does not use it either, and keeps a copy of it before it writes a new one."""
    if not Path(path).is_file(): return False
    mod = mod_name(mod)
    try:
        chunks = read(path)
        keep = [c for c in chunks if not (c.tag == "MOD " and c.version == 1 and parse_mod(c)[0] == mod)]
    except ValueError as e:
        print(f"warning: {e}; the block of {mod} stays in it", file=sys.stderr)
        return False
    if len(keep) == len(chunks): return False
    write(path, keep)
    return True


def records_crc(rows: list[tuple]) -> int:
    """CRC-32 of records as the game saves them: 7 words each (id, position, 5 stats)."""
    return zlib.crc32(b"".join(struct.pack("<7I", *r) for r in rows))


def show(path: Path) -> list[str]:
    lines = []
    for c in read(path):
        if c.tag == "GAME" and c.version == 1:
            count, crc, records, kept = parse_game(c)
            lines.append(f"GAME count={count} crc={crc:08x} players={len(records)}" + (f" (+{len(kept)} kept)" if kept else ""))
        elif c.tag == "MOD " and c.version == 1:
            mod, version, records, kept = parse_mod(c)
            values = {k: v for s in kept if s.tag == "VALS" and s.version == 1 for k, v in unpack_values(s).items()}
            kept = [s for s in kept if s.tag != "VALS" or s.version != 1]
            lines.append(f"MOD {mod} {version} players={len(records)}" + (f" values={len(values)}" if values else "") + (f" (+{len(kept)} kept)" if kept else ""))
            lines += [f"  {k} = {v}" for k, v in values.items()]
        else:
            lines.append(f"{c.tag} v{c.version} {len(c.payload)} bytes (kept)")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("show").add_argument("file", type=Path)
    a = ap.parse_args(argv)
    try:
        print("\n".join(show(a.file)))
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
