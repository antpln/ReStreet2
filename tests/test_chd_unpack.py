"""The .chd unpacker (engine/recomp/chdunpack) under the address and undefined-behaviour sanitizers, without game data: the sample files
of engine/tests/chd_fixtures.py unpack exactly, and damaged copies of them are refused or still come out right (engine/tests/chd_unpack.cpp).

RESTREET_CHD_ROUNDS: damaged copies of each sample (default 20).
"""
import base64, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "engine"
sys.path.insert(0, str(ENGINE / "tests"))
from chd_fixtures import FIXTURES


def zstd_plain():
    """What ZSTD_FRAME (Python's compression.zstd, level 19) holds: 8192 bytes of 4 six-byte words with a stray byte after each."""
    x, out = 1, bytearray()
    def step():
        nonlocal x
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        return x >> 16
    words = [bytes(step() & 255 for _ in range(6)) for _ in range(4)]
    while len(out) < 8192: out += words[step() % 4] + bytes([step() & 255])
    return bytes(out[:8192])


ZSTD_FRAME = """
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
"""


@unittest.skipIf(sys.platform == "win32" or not shutil.which("clang++"), "needs clang++ for this computer")
class ChdUnpack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        td = tempfile.TemporaryDirectory()
        cls.addClassCleanup(td.cleanup)
        cls.dir, cls.exe = Path(td.name), Path(td.name) / "chd_unpack"
        source = ENGINE / "recomp/chdunpack"
        cmd = ["clang++", "-std=c++20", "-O1", "-g1", "-pthread", ENGINE / "tests/chd_unpack.cpp",
               *(source / f"{n}.cpp" for n in ("codecs", "flac", "zstd")), "-o", cls.exe]
        # a clang without the sanitizer libraries still checks the results
        if subprocess.run([*cmd, "-fsanitize=address,undefined", "-fno-sanitize-recover=all"], capture_output=True).returncode:
            subprocess.run(cmd, check=True)

    def run_exe(self, *args):
        done = subprocess.run([self.exe, *args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-4000:])

    def test_samples_and_damaged_copies(self):
        for name, (sha1, *text) in FIXTURES.items():
            (self.dir / f"{name}.chd").write_bytes(base64.b64decode("".join(text)))
            (self.dir / f"{name}.sha1").write_text(sha1)
        self.run_exe(os.environ.get("RESTREET_CHD_ROUNDS", "20"), self.dir)

    def test_zstd_probability_above_127(self):
        """One sequence symbol in over a quarter of a block's sequences: its share of the table (of 512) does not fit in 8 bits."""
        frame, plain = self.dir / "frame", self.dir / "plain"
        frame.write_bytes(base64.b64decode(ZSTD_FRAME))
        plain.write_bytes(zstd_plain())
        self.run_exe("zstd", frame, plain)


if __name__ == "__main__":
    unittest.main()
