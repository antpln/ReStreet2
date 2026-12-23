#!/usr/bin/env python3
"""The game's music streams: EA SCHl streams of EA-XA R2 ADPCM, 32000 Hz stereo, as DATA/AUDIO/PRIME.MUS holds them.

A stream is blocks, each a tag, its size (little-endian, the 8 header bytes included) and its data:
  SCHl  "PT" header: platform 5 (PS2), then tagged values (0x85 samples, 0x82 channels, 0x84 rate, 0xa0 codec 0x0a), 0xff
  SCCl  how many SCDl follow
  SCDl  samples in the block, one offset per channel (from the end of that table), then each channel's frames
  SCEl  the end
A frame is 28 samples: 0xEE then two big-endian history samples and 28 big-endian samples (raw), or a byte whose high nibble picks
the predictor and low nibble the shift, then 14 bytes of nibbles, high nibble first. A channel's history goes on from block to block.
The song's own streams are about 2.3 s each (73138 samples); this writer makes streams of the same length.

  ea_audio.py encode IN OUT.sch    one stream of a whole file (ffmpeg reads IN), to check with ffmpeg or `decode`
  ea_audio.py decode IN.sch OUT.wav
"""
from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

RATE, CHANNELS = 32000, 2
FRAME = 28
BLOCK_FRAMES = 77                 # frames in one SCDl, as the game's streams have them (2156 samples)
STREAM_SAMPLES = 73138            # samples in one stream (one node of the song), as the game's
COEF1 = (0, 240, 460, 392)
COEF2 = (0, 0, -208, -220)


def read_wav(path: Path) -> np.ndarray | None:
    """A 16-bit PCM WAV file as int16 samples (n, 2) at 32000 Hz (linear resampling); None for another kind of file."""
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() != 2 or w.getnchannels() not in (1, 2):
                return None
            rate, chans = w.getframerate(), w.getnchannels()
            pcm = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, chans).astype(np.float64)
    except (wave.Error, EOFError):
        return None
    if chans == 1:
        pcm = np.repeat(pcm, 2, axis=1)
    if rate != RATE and len(pcm):
        at = np.arange(0, len(pcm) - 1, rate / RATE)
        pcm = np.stack([np.interp(at, np.arange(len(pcm)), pcm[:, c]) for c in range(CHANNELS)], axis=1)
    return np.clip(np.round(pcm), -32768, 32767).astype(np.int16)


def read_audio(path: Path) -> np.ndarray:
    """A music file as int16 samples (n, 2) at 32000 Hz: a 16-bit WAV file as it is, any other file through ffmpeg."""
    pcm = read_wav(path) if Path(path).suffix.lower() == ".wav" else None
    if pcm is not None:
        if not len(pcm):
            raise ValueError(f"{path}: no sound in it")
        return pcm
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError(f"{path}: ffmpeg is needed to read this kind of file (https://ffmpeg.org); a 16-bit WAV file needs nothing")
    out = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-f", "s16le", "-ac", str(CHANNELS), "-ar", str(RATE), "-"],
                         capture_output=True)
    if out.returncode:
        raise ValueError(f"{path}: ffmpeg cannot read it: {out.stderr.decode(errors='replace').strip()[-300:]}")
    pcm = np.frombuffer(out.stdout, "<i2").reshape(-1, CHANNELS)
    if not len(pcm):
        raise ValueError(f"{path}: no sound in it")
    return pcm


def _frames(x: np.ndarray, h1: int, h2: int) -> tuple[bytes, int, int]:
    """One channel's samples (a multiple of 28) as ADPCM frames, from the history (h1 the last sample, h2 the one before)."""
    out = bytearray()
    for f in range(0, len(x), FRAME):
        s = x[f:f + FRAME].astype(np.int64)
        best = None
        for k in range(4):
            # the residual if the predictor ran on the source: it picks the predictor and the shift
            prev1 = np.concatenate(([h1], s[:-1]))
            prev2 = np.concatenate(([h2, h1], s[:-2]))[:FRAME]
            res = s - (prev1 * COEF1[k] + prev2 * COEF2[k]) / 256.0
            peak = float(np.max(np.abs(res)))
            shift = 0
            while shift < 12 and peak > (7 << shift):  # a nibble is -8..7, times 2**shift
                shift += 1
            err = float(np.sum(res * res))
            if best is None or (shift, err) < (best[1], best[2]):
                best = (k, shift, err)
        k, shift, _ = best
        c1, c2 = COEF1[k], COEF2[k]
        out.append(k << 4 | (12 - shift))
        a, b = h1, h2
        nib = []
        for v in s.tolist():
            pred = a * c1 + b * c2
            q = round((v * 256 - pred) / (256 << shift))  # the nibble closest to the sample
            q = -8 if q < -8 else 7 if q > 7 else q
            y = ((q << 8 + shift) + pred) >> 8           # what the decoder makes of it
            y = -32768 if y < -32768 else 32767 if y > 32767 else y
            nib.append(q & 15)
            b, a = a, y
        out += bytes(nib[i] << 4 | nib[i + 1] for i in range(0, FRAME, 2))
        h1, h2 = a, b
    return bytes(out), h1, h2


def _raw_frame(x: np.ndarray, h1: int, h2: int) -> bytes:
    return b"\xee" + struct.pack(">hh", h1, h2) + x.astype(">i2").tobytes()


def _block(tag: bytes, data: bytes) -> bytes:
    data += bytes(-len(data) % 4)
    return tag + struct.pack("<I", 8 + len(data)) + data


def _header(samples: int) -> bytes:
    tags = bytes([0x06, 1, 0x65, 0x13, 1, 0x7F, 0xFD, 0x80, 1, 3]) + bytes([0x85, 3]) + samples.to_bytes(3, "big") \
        + bytes([0x82, 1, CHANNELS, 0x84, 2]) + RATE.to_bytes(2, "big") + bytes([0xA0, 1, 0x0A, 0x8C, 1, 4, 0xFF])
    return _block(b"SCHl", b"PT\x05\x00" + tags)


def encode_stream(pcm: np.ndarray) -> bytes:
    """One SCHl stream of these samples (n, 2); n is padded with silence to a whole frame. Each channel starts with a raw frame."""
    n = len(pcm)
    pcm = np.concatenate((pcm, np.zeros((-n % FRAME, CHANNELS), np.int16)))
    hist = [(0, 0)] * CHANNELS
    blocks = []
    for start in range(0, len(pcm), FRAME * BLOCK_FRAMES):
        part = pcm[start:start + FRAME * BLOCK_FRAMES]
        chans = []
        for c in range(CHANNELS):
            x = part[:, c]
            h1, h2 = hist[c]
            if start == 0:
                head = _raw_frame(x[:FRAME], 0, 0)
                h1, h2 = int(x[FRAME - 1]), int(x[FRAME - 2])
                body, h1, h2 = _frames(x[FRAME:], h1, h2)
                data = head + body
            else:
                data, h1, h2 = _frames(x, h1, h2)
            hist[c] = (h1, h2)
            chans.append(data)
        offsets, at = [], 0
        for d in chans:
            offsets.append(at)
            at += len(d)
        blocks.append(_block(b"SCDl", struct.pack("<I", len(part)) + struct.pack(f"<{CHANNELS}I", *offsets) + b"".join(chans)))
    return _header(n) + _block(b"SCCl", struct.pack("<I", len(blocks))) + b"".join(blocks) + _block(b"SCEl", b"")


def encode_song(pcm: np.ndarray) -> list[tuple[bytes, int]]:
    """The song as streams the length of the game's (the last one shorter): (stream, its length in ms)."""
    out = []
    for start in range(0, len(pcm), STREAM_SAMPLES):
        part = pcm[start:start + STREAM_SAMPLES]
        out.append((encode_stream(part), round(len(part) * 1000 / RATE)))
    return out


def decode_stream(data: bytes) -> np.ndarray:
    """The samples (n, channels) of one SCHl stream (for checks; the game decodes them itself)."""
    at, chans, samples, out = 0, CHANNELS, 0, []
    hist = None
    while at < len(data):
        tag, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        body = data[at + 8:at + size]
        if tag == b"SCHl":
            i = body.index(b"\x82\x01") if b"\x82\x01" in body else -1
            chans = body[i + 2] if i >= 0 else CHANNELS
            hist = [[0, 0] for _ in range(chans)]
        elif tag == b"SCDl":
            n = struct.unpack_from("<I", body, 0)[0]
            offs = struct.unpack_from(f"<{chans}I", body, 4)
            base = 4 + 4 * chans
            block = np.zeros((n, chans), np.int16)
            for c in range(chans):
                p, a, b = base + offs[c], hist[c][0], hist[c][1]
                for f in range(n // FRAME):
                    flag = body[p]
                    if flag == 0xEE:
                        a, b = struct.unpack_from(">hh", body, p + 1)
                        vals = struct.unpack_from(">28h", body, p + 5)
                        block[f * FRAME:(f + 1) * FRAME, c] = vals
                        a, b = vals[-1], vals[-2]
                        p += 61
                        continue
                    c1, c2, shift = COEF1[flag >> 4], COEF2[flag >> 4], 20 - (flag & 15)
                    for i in range(FRAME):
                        byte = body[p + 1 + i // 2]
                        q = (byte >> 4) if i % 2 == 0 else byte & 15
                        q = q - 16 if q > 7 else q
                        y = ((q << shift) + a * c1 + b * c2) >> 8
                        y = max(-32768, min(32767, y))
                        block[f * FRAME + i, c] = y
                        b, a = a, y
                    p += 15
                hist[c] = [a, b]
            out.append(block)
        elif tag == b"SCEl":
            break
        at += size
    return np.concatenate(out) if out else np.zeros((0, chans), np.int16)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    e = sub.add_parser("encode"); e.add_argument("input", type=Path); e.add_argument("output", type=Path)
    d = sub.add_parser("decode"); d.add_argument("input", type=Path); d.add_argument("output", type=Path)
    a = ap.parse_args(argv)
    if a.command == "encode":
        a.output.write_bytes(encode_stream(read_audio(a.input)))
    else:
        pcm = decode_stream(a.input.read_bytes())
        with wave.open(str(a.output), "wb") as w:
            w.setnchannels(pcm.shape[1]); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm.astype("<i2").tobytes())
    return 0


if __name__ == "__main__":
    sys.exit(main())
