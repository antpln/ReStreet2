#!/usr/bin/env python3
"""Checks the game's heaps in a dump of main memory: every block header, the chain of blocks in address order and each free list.

The game's allocator (malloc 0x3c96b0, free 0x3ca2b0, heap setup 0x3c9f..) keeps up to 64 heaps in a table at 0x52cee0. A heap is
an object of 0x50 bytes: +0x08 its first block, +0x0c its last, +0x10 a block that heads its free list (links at +0x20, +0x24).
A block starts with a header: u16 magic 0x42xx ('BS' 0x4253 at the ends, 'BF' 0x4246 free, 'BM' 0x424d in use), u16 flags
(the heap number in the low 6 bits, 0x4000 free), +0x08 the next block in memory, +0x0c the one before; a free block also has
+0x10 the next free block and +0x14 the one before. An overrun of a block breaks the header behind it, and the allocator then
walks wild pointers (a match load stuck in malloc, 2026-12-19). This finds the first broken header without waiting for that.

  heap_check.py DUMP...              check memory dumps (PS2_DUMP, or PS2_DUMP_EVERY's ram_<frame>.bin)
  heap_check.py --watch DIR [--keep] check each ram_*.bin as it appears in DIR, deleting it after (--keep: the first bad one stays)
"""
from __future__ import annotations

import argparse
import struct
import sys
import time
from pathlib import Path

RAM = 32 << 20
TABLE, HEAPS = 0x52CEE0, 64
FREE = 0x4000
LIMIT = 200_000  # blocks in one heap; more means a loop


def check(ram: bytes) -> list[str]:
    """The problems found, at most one per heap (the first): [] when every heap is whole."""
    if len(ram) < RAM:
        return [f"a dump of main memory is {RAM} bytes, this one {len(ram)}"]
    w = lambda a: struct.unpack_from("<I", ram, a)[0]
    h = lambda a: struct.unpack_from("<H", ram, a)[0]
    inside = lambda a: 0x100000 <= a <= RAM - 0x18 and a % 4 == 0
    out = []
    for n in range(HEAPS):
        heap = w(TABLE + 4 * n)
        if not heap:
            continue
        where = f"heap {n} at {heap:#x}"
        if not inside(heap):
            out.append(f"{where}: not in main memory")
            continue
        first, last, head = w(heap + 8), w(heap + 0xC), heap + 0x10
        problem, free_blocks = None, set()
        block, before, count = first, None, 0
        while problem is None:
            if not inside(block):
                problem = f"block {block:#x} (after {before:#x}) is not in main memory" if before else f"first block {block:#x} is not in main memory"
            elif h(block) >> 8 != 0x42:
                problem = f"block {block:#x} (after {before:#x}): header {w(block):08x} {w(block + 4):08x}, not a block"
            elif before is not None and w(block + 0xC) != before:
                problem = f"block {block:#x}: points back to {w(block + 0xC):#x}, the block before it is {before:#x}"
            elif before is not None and block <= before:
                problem = f"block {block:#x} comes after {before:#x}, out of address order"
            elif (count := count + 1) > LIMIT:
                problem = f"more than {LIMIT} blocks: a loop"
            else:
                if h(block + 2) & FREE:
                    free_blocks.add(block)
                if block == last:
                    break
                before, block = block, w(block + 8)
        if problem is None:
            seen, node, before = set(), w(head + 0x10), head
            while node != head and problem is None:
                if node not in free_blocks:
                    problem = (f"free list: {node:#x} (after {before:#x}) is not a free block of this heap"
                               + ("" if not inside(node) else f" (header {w(node):08x})"))
                elif w(node + 0x14) != before:
                    problem = f"free list: {node:#x} points back to {w(node + 0x14):#x}, the one before it is {before:#x}"
                elif node in seen:
                    problem = f"free list: {node:#x} twice"
                else:
                    seen.add(node)
                    before, node = node, w(node + 0x10)
            if problem is None and seen != free_blocks:
                missing = sorted(free_blocks - seen)
                problem = f"{len(missing)} free block(s) not on the free list, the first {missing[0]:#x}"
        if problem:
            out.append(f"{where}: {problem}")
    return out


def watch(folder: Path, keep: bool) -> int:
    """Checks dumps as they appear until the folder disappears or a dump is bad; 1 at the first bad one."""
    checked = 0
    while folder.is_dir():
        dumps = sorted(folder.glob("ram_*.bin"))
        for dump in dumps:
            problems = check(dump.read_bytes())
            checked += 1
            if problems:
                print(f"{dump.name}: " + "; ".join(problems), flush=True)
                if not keep:
                    dump.unlink()
                return 1
            dump.unlink()
        if not dumps:
            time.sleep(0.5)
    print(f"{checked} dumps, every heap whole", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dumps", nargs="*", type=Path)
    ap.add_argument("--watch", type=Path)
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args(argv)
    if a.watch:
        return watch(a.watch, a.keep)
    bad = 0
    for dump in a.dumps:
        problems = check(dump.read_bytes()[:RAM])
        print(f"{dump}: " + ("; ".join(problems) if problems else "every heap whole"))
        bad += bool(problems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
