"""./restreet test (tools/run_tests.py): files in parallel give the serial run's counts, and nothing that goes wrong passes for a success."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import run_tests  # noqa: E402

GOOD = """import unittest
class T(unittest.TestCase):
    def test_a(self): print("said by a")
    def test_b(self): pass
    @unittest.skip("not here")
    def test_c(self): pass
"""


class RunTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.tests = Path(td.name, "tests"); self.tests.mkdir()
        self.put(__init__="", test_good=GOOD, test_more=GOOD)

    def put(self, **files):
        for name, text in files.items():
            (self.tests / f"{name}.py").write_text(text)

    def run_them(self, *args):
        code = "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import run_tests; sys.exit(run_tests.main(sys.argv[3:], Path(sys.argv[2])))"
        p = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT / "tools"), str(self.tests), *args], capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_same_counts_as_serial_and_quiet(self):
        rc, out = self.run_them()
        self.assertEqual(rc, 0, out)
        self.assertIn("Ran 6 tests from 2 files", out); self.assertIn("(skipped=2)", out); self.assertNotIn("said by a", out)
        rc, out = self.run_them("--serial")
        self.assertEqual(rc, 0, out); self.assertIn("Ran 6 tests in", out); self.assertIn("skipped=2", out)

    def test_every_kind_of_failure_is_one(self):
        for name, text, says in (("test_bad", GOOD.replace("pass", "self.fail('broken here')"), "broken here"),
                                 ("test_import", "import no_such_module_here", "no_such_module_here"),
                                 ("test_empty", "def test_x(): pass", "no tests in it"),
                                 ("test_dies", "import os; print('last words', flush=True); os._exit(0)", "last words"),
                                 ("test_exits", GOOD + "import atexit, os; atexit.register(os._exit, 3)", "exit code 3")):
            with self.subTest(name):
                self.put(**{name: text})
                rc, out = self.run_them()
                (self.tests / f"{name}.py").unlink()
                self.assertEqual(rc, 1, out)
                self.assertIn(says, out); self.assertIn(f"FAILED: {name}.py", out)

    def test_unittest_arguments(self):
        rc, out = self.run_them("-k", "test_a", "-v")
        self.assertEqual(rc, 0, out); self.assertIn("Ran 2 tests from 2 files", out); self.assertIn("said by a", out)
        rc, out = self.run_them("-p", "test_mo*.py")
        self.assertEqual(rc, 0, out); self.assertIn("Ran 3 tests from 1 files", out)
        self.assertEqual(self.run_them("-k", "nothing_has_this_name")[0], 5)
        self.assertIsNone(run_tests.split_args(["-f"]))  # stopping at the first failure needs an order: serial
        self.assertIsNone(run_tests.split_args(["-k"]))
        self.assertEqual(run_tests.split_args(["-j", "3", "-b"]), (3, "test*.py", False, False, ["-b"]))


if __name__ == "__main__":
    unittest.main()
