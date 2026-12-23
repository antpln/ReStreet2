#!/usr/bin/env python3
"""The game's music map, DATA/AUDIO/PATHSONG.MPF (EA PathFinder, "PFDx" version 5.1, little-endian), and how songs are added to it.

The map plays DATA/AUDIO/PRIME.MUS: one track of SCHl streams (tools/ea_audio.py). A song is a chain of nodes:
  head      sample 0, flags 0x01101000, its part number (2 per song), next node
  segments  a sample each (one stream, about 2.3 s; samples count from 1, the head's 0 is none), flags 0x01401000, the head's node | 0x04000000, next node
  end       0xffff, flags 0x01100000, the next part number (16 bytes: it has no next node)
and the game's own songs have two marker nodes (0xfffd) where the DJ may talk over the song. The game starts a song at its head node:
the track id of xdbeatrax (f0) gives it, through a table in the executable (tools/radio_content.py).

Layout, offsets from the start of the file:
  0x12 u16 nodes; 0x14 to 0x48 the sections' offsets (node index, node data, event index, events, two named routers, the track
  table and its entry, the samples, the end)
  node index   u16 per node: where its data is, / 4
  samples      (where in PRIME.MUS / 0x80, length in ms) per stream, to the end of the file
Every pointer is an offset / 4 (u16 in the node and event indexes, u32 in the track table), so the sections after the nodes move by
what the nodes grow by.

  pathfinder.py show MPF     the songs: head node, segments, seconds
"""
from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

MAGIC = b"xDFP"  # "PFDx" little-endian
HEAD_FLAGS, SEGMENT_FLAGS, END_FLAGS, MARKER = 0x01101000, 0x01401000, 0x01100000, 0xFFFD
SECTIONS = 13          # offsets from 0x14: node index ... end of file, then three zero words
NODE_INDEX, NODE_DATA, EVENT_INDEX, EVENTS, ROUTERS, TRACKS, TRACK, TRACK_INFO, SAMPLES, END = range(10)
LOOP = 0x7F00          # the half-word before a node's next node in every node of the game's


@dataclass
class Song:
    head: int
    segments: list[int]  # nodes
    ms: int


class Map:
    def __init__(self, data: bytes):
        if data[:4] != MAGIC or data[4:6] != b"\x05\x01":
            raise ValueError("not the game's music map (PFDx 5.1)")
        self.d = bytearray(data)
        self.at = list(struct.unpack_from(f"<{SECTIONS}I", data, 0x14))
        if self.at[END] != len(data):
            raise ValueError("the music map's sections do not reach its end")
        n = self.node_count
        self.nodes = [bytes(self.d[self.node_at(i):self.node_at(i + 1) if i + 1 < n else self.at[EVENT_INDEX]]) for i in range(n)]
        self.samples = [struct.unpack_from("<2I", data, s) for s in range(self.at[SAMPLES], self.at[END], 8)]

    @property
    def node_count(self) -> int:
        return struct.unpack_from("<H", self.d, 0x12)[0]

    def node_at(self, i: int) -> int:
        return struct.unpack_from("<H", self.d, self.at[NODE_INDEX] + 2 * i)[0] * 4

    def songs(self) -> list[Song]:
        out = []
        for i, n in enumerate(self.nodes):
            if struct.unpack_from("<2I", n) != (0, HEAD_FLAGS): continue
            segs, j = [], struct.unpack_from("<H", n, 18)[0]
            while len(self.nodes[j]) == 20 and len(segs) < 10000:
                w0, flags = struct.unpack_from("<2I", self.nodes[j])
                if flags == SEGMENT_FLAGS: segs.append(j)
                elif w0 & 0xFFFF != MARKER: break
                j = struct.unpack_from("<H", self.nodes[j], 18)[0]
            out.append(Song(i, segs, sum(self.samples[struct.unpack_from("<H", self.nodes[s])[0] - 1][1] for s in segs)))
        return out

    def add_song(self, streams: list[tuple[int, int]]) -> int:
        """A song of these streams (where each is in PRIME.MUS / 0x80, its length in ms), in order; returns its head node."""
        if not streams:
            raise ValueError("a song needs at least one stream")
        parts = max((struct.unpack_from("<I", n, 8)[0] for n in self.nodes if struct.unpack_from("<2I", n) in ((0, HEAD_FLAGS), (0xFFFF, END_FLAGS))),
                    default=-1) + 1
        head = len(self.nodes)
        end, first = head + 1, head + 2
        if first + len(streams) > 0xFFFF or len(self.samples) + len(streams) >= MARKER:
            raise ValueError("the music map is full")
        node = lambda sample, flags, word, nxt: struct.pack("<IIIIHH", sample, flags, word, 0, LOOP, nxt)
        self.nodes.append(node(0, HEAD_FLAGS, parts, first))
        self.nodes.append(struct.pack("<IIII", 0xFFFF, END_FLAGS, parts + 1, 0))
        for k, (where, ms) in enumerate(streams):
            self.nodes.append(node(len(self.samples) + 1, SEGMENT_FLAGS, head | 0x04000000, first + k + 1 if k + 1 < len(streams) else end))
            self.samples.append((where, ms))
        return head

    def save(self) -> bytes:
        """The map with its nodes and samples as they are now; the sections in between keep their bytes, their pointers moved."""
        old = self.at
        index = b"".join(struct.pack("<H", 0) for _ in self.nodes)  # filled below
        index_size = (len(index) + 3) & ~3
        node_data_at = old[NODE_INDEX] + index_size
        data, offsets = bytearray(), []
        for n in self.nodes:
            offsets.append(node_data_at + len(data))
            data += n
        if (node_data_at + len(data)) // 4 > 0xFFFF:
            raise ValueError("the music map's nodes are too many for its index")
        index = b"".join(struct.pack("<H", o // 4) for o in offsets).ljust(index_size, b"\0")
        shift = node_data_at + len(data) - old[EVENT_INDEX]  # everything from the event index on moves by this (a multiple of 4)
        middle = bytearray(self.d[old[EVENT_INDEX]:old[SAMPLES]])
        for k in range(0, old[EVENTS] - old[EVENT_INDEX], 2):  # the event index: offsets / 4, 0 at the end
            v = struct.unpack_from("<H", middle, k)[0]
            if v: struct.pack_into("<H", middle, k, v + shift // 4)
        for k in range(old[TRACKS] - old[EVENT_INDEX], old[TRACK_INFO] - old[EVENT_INDEX], 4):  # the track table and the track's entry
            v = struct.unpack_from("<I", middle, k)[0]
            if old[EVENT_INDEX] <= v * 4 < old[END]: struct.pack_into("<I", middle, k, v + shift // 4)
        samples = b"".join(struct.pack("<2I", *s) for s in self.samples)
        out = bytearray(self.d[:old[NODE_INDEX]]) + index + data + middle + samples
        at = [old[NODE_INDEX], node_data_at] + [v + shift for v in old[EVENT_INDEX:SAMPLES + 1]] + [len(out)] + old[END + 1:]
        struct.pack_into(f"<{SECTIONS}I", out, 0x14, *at)
        struct.pack_into("<H", out, 0x12, len(self.nodes))
        return bytes(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("show").add_argument("map", type=Path)
    a = ap.parse_args(argv)
    m = Map(a.map.read_bytes())
    for s in m.songs():
        print(f"head {s.head:5d}  {len(s.segments):4d} segments  {s.ms / 1000:7.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
