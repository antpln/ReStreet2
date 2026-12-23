"""./restreet build and play load without numpy and Pillow: only converting a mod's content needs them."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Imports(unittest.TestCase):
    def test_build_and_play_load_without_numpy_and_pillow(self):
        code = ("import sys; sys.modules['numpy'] = sys.modules['PIL'] = None; sys.path.insert(0, 'tools'); "
                "import install_state, restreet_mods, restreet_play")
        run = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
