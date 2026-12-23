"""tools/gs_swizzle.py: the GS's 32-bit and 4-bit layouts, and reading a 4-bit image stored in GS order (tiled SSH images)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plain_tests  # noqa: E402
import gs_swizzle as gs  # noqa: E402


def test_tables_fill_a_page_once():
    assert sorted(gs.OFF32.ravel().tolist()) == list(range(0, 8192, 4))
    assert sorted(gs.OFF4.ravel().tolist()) == list(range(16384))


def test_first_column_of_a_4bit_block():
    # a 32 x 4 column of 4-bit texels is the 16 words of a column (gs.wgsl upload_tiled assembles them); a word holds x, x + 8, x + 16,
    # x + 24 of one row and the same of x + 4 two rows down
    words = {int(gs.OFF4[y, x]) // 8 for y in range(4) for x in range(32)}
    assert words == set(range(16))
    assert gs.OFF4[0, 0] // 8 == gs.OFF4[0, 8] // 8 == gs.OFF4[0, 16] // 8 == gs.OFF4[0, 24] // 8 == gs.OFF4[2, 4] // 8


def test_upload_rect():
    assert gs.upload_rect(128, 128) == (64, 32) and gs.upload_rect(256, 128) == (128, 32)
    assert gs.upload_rect(64, 64) == (32, 16) and gs.upload_rect(128, 64) == (32, 32) and gs.upload_rect(64, 128) == (64, 16)
    assert gs.upload_rect(64, 32) == (16, 16) and gs.upload_rect(32, 32) == (16, 8)


def swizzle4(texels, w, h):
    """The inverse of unswizzle4: 4-bit texels (w x h, one per byte) written as the GS lays them out, read back as 32-bit pixels."""
    cw, ch = gs.upload_rect(w, h)
    bw32 = max(1, (cw + 63) // 64)
    mem = np.zeros((bw32 * max(1, (ch + 31) // 32) + 1) * 8192, np.uint8)
    for y in range(h):
        for x in range(w):
            n = int(gs.OFF4[y & 127, x & 127])
            a = gs._page(2 * bw32, x, y, 128, 128) + n // 2
            mem[a] = (mem[a] & 0x0F) | (texels[y, x] << 4) if n & 1 else (mem[a] & 0xF0) | texels[y, x]
    out = bytearray()
    for y in range(ch):
        for x in range(cw):
            a = gs._page(bw32, x, y, 64, 32) + int(gs.OFF32[y & 31, x & 63])
            out += bytes(mem[a:a + 4])
    return bytes(out)


def test_round_trip_shapes():
    rng = np.random.default_rng(5)
    for w, h in ((32, 32), (64, 32), (64, 64), (128, 64), (64, 128), (128, 128), (256, 128), (256, 256)):
        texels = rng.integers(0, 16, (h, w), dtype=np.uint8)
        packed = (texels[:, 0::2] | (texels[:, 1::2] << 4)).tobytes()
        assert gs.unswizzle4(swizzle4(texels, w, h), w, h) == packed, (w, h)


def test_refuses_odd_sizes():
    for w, h in ((31, 32), (32, 30), (16, 16), (256, 64)):
        try:
            gs.unswizzle4(bytes(w * h), w, h)
        except ValueError:
            continue
        raise AssertionError((w, h))


Functions = plain_tests.case(globals())
