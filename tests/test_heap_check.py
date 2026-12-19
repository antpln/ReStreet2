import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import heap_check  # noqa: E402

HEAP, A, B, C, END = 0x553630, 0x1000000, 0x1000100, 0x1000300, 0x1000400


def memory():
    """Heap 0 with blocks A (in use), B (free), C (in use) and END, B alone on the free list."""
    ram = bytearray(heap_check.RAM)
    put = lambda at, fmt, *v: struct.pack_into(fmt, ram, at, *v)
    put(heap_check.TABLE, "<I", HEAP)
    put(HEAP + 8, "<II", A, END)
    head = HEAP + 0x10
    put(head, "<HH", 0x4253, 0)
    put(head + 0x10, "<II", B, B)
    for block, before, after, magic, flags in ((A, 0, B, 0x424D, 0), (B, A, C, 0x4246, 0x4000), (C, B, END, 0x424D, 0), (END, C, 0, 0x4253, 0x8000)):
        put(block, "<HHIII", magic, flags, after - block if after else 0, after, before)
    put(B + 0x10, "<II", head, head)
    return ram


class HeapCheck(unittest.TestCase):
    def test_a_whole_heap(self):
        self.assertEqual(heap_check.check(bytes(memory())), [])

    def test_an_overrun_header(self):
        ram = memory()
        struct.pack_into("<I", ram, C, 0xFFE7FFE7)  # what the crowd table wrote (PRISHIFT -25)
        self.assertIn("not a block", heap_check.check(bytes(ram))[0])

    def test_a_wrong_back_link(self):
        ram = memory()
        struct.pack_into("<I", ram, C + 0xC, 0x581)
        self.assertIn("points back to 0x581", heap_check.check(bytes(ram))[0])

    def test_a_broken_free_list(self):
        ram = memory()
        struct.pack_into("<I", ram, HEAP + 0x20, 0)  # the free list's start cleared, as the bad free did
        self.assertIn("free list", heap_check.check(bytes(ram))[0])
        ram = memory()
        struct.pack_into("<I", ram, HEAP + 0x20, HEAP + 0x10)  # an empty list while B is free
        self.assertIn("not on the free list", heap_check.check(bytes(ram))[0])

    def test_a_short_dump(self):
        self.assertTrue(heap_check.check(b"\0" * 16))


if __name__ == "__main__":
    unittest.main()
