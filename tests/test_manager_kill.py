"""The runtime manager stopped in the middle of a build (tools/runtimes.py, restreet run, data_layout.install_operation): while any
part of the build still runs, no other command gets the install lock. Real processes with a made-up slow build: the manager starts a
runtime's restreet, which starts a builder, which starts a compiler in a process group of its own, as ninja does."""
import json, os, shutil, signal, subprocess, sys, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import data_layout, runtimes  # noqa: E402
import test_runtimes  # noqa: E402

POSIX = os.name == "posix"
BUILD_S = 4  # how long the compiler writes when nothing stops it

# A runtime whose restreet is the real one, except for what it builds.
RESTREET = '''import importlib.machinery, importlib.util, json, os, sys
from pathlib import Path
build = Path(os.environ["RESTREET_BUILD"])
if sys.argv[1] == "status":
    print(json.dumps({"event": "result", "playable": False})); print(json.dumps({"event": "done", "ok": True})); sys.exit()
build.mkdir(parents=True, exist_ok=True)
(build / "restreet.pid").write_text(str(os.getpid()))
loader = importlib.machinery.SourceFileLoader("real_restreet", os.environ["TEST_RESTREET"])
real = importlib.util.module_from_spec(importlib.util.spec_from_loader("real_restreet", loader)); loader.exec_module(real)
real.prepare_runtime = lambda: real.run(*json.loads(os.environ["TEST_BUILDER"]), cwd=build) or 0
sys.exit(real.json_main(["prepare-runtime", "--json"]))
'''
BUILDER = '''import os, subprocess, sys
from pathlib import Path
Path("builder.pid").write_text(str(os.getpid()))
sys.exit(subprocess.Popen([sys.executable, sys.argv[1]], close_fds=os.name != "posix", start_new_session=True).wait())
'''
COMPILER = f'''import os, time
from pathlib import Path
Path("compiler.new").write_text(str(os.getpid())); os.replace("compiler.new", "compiler.pid")
end = time.monotonic() + {BUILD_S}
with open("object.o", "ab", buffering=0) as f:
    while time.monotonic() < end: f.write(b"x"); time.sleep(0.02)
'''


def wait_for(what, seconds=30):
    end = time.monotonic() + seconds
    while not (found := what()):
        if time.monotonic() > end: raise AssertionError("waited too long")
        time.sleep(0.02)
    return found


class Killed(test_runtimes.Base):
    IDENT = "v0.1.0"

    def setUp(self):
        super().setUp()
        (self.data / "disc").mkdir(); (self.data / "disc/disc_manifest.tsv").touch()
        shutil.copytree(ROOT / "tools", self.bundled / "tools", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        self.rt.install(self.gh, self.IDENT)
        (self.rt.path(self.IDENT) / "restreet").write_text(RESTREET)
        s = self.rt.state(); s["previous"] = self.IDENT; self.rt.save(s)  # rollback prepares it, without a review or GitHub
        self.build = self.rt.build(self.IDENT)
        self.work = Path(self.tmp.name)
        (self.work / "builder.py").write_text(BUILDER); (self.work / "compiler.py").write_text(COMPILER)
        self.builder = [sys.executable, str(self.work / "builder.py"), str(self.work / "compiler.py")]

    def start(self):
        env = {**os.environ, "RESTREET_DATA": str(self.data), "PYTHONDONTWRITEBYTECODE": "1", "TEST_RESTREET": str(ROOT / "restreet"),
               "TEST_BUILDER": json.dumps(self.builder)}
        # its own group, as the launcher starts it (platform/unix.rs)
        p = subprocess.Popen([sys.executable, str(self.bundled / "tools/runtimes.py"), "rollback", "--json"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        wait_for(lambda: (self.build / "compiler.pid").exists() and (self.build / "object.o").exists())
        return p

    def pid(self, name): return int((self.build / f"{name}.pid").read_text())

    def free(self):
        try:
            with data_layout.install_operation(self.data): return True
        except ValueError as e:
            self.refusal = str(e); return False

    def check(self):
        """Once the lock can be had, nothing writes the build any more."""
        self.refusal = None
        wait_for(self.free)
        size = (self.build / "object.o").stat().st_size
        time.sleep(0.5)
        self.assertEqual((self.build / "object.o").stat().st_size, size, "a second manager got the lock while the build was writing")

    def test_manager_killed(self):
        p = self.start(); p.kill(); p.wait()
        self.check()

    @unittest.skipUnless(POSIX, "Windows: the build ends with the manager (test_manager_killed)")
    def test_everything_but_the_compiler_killed(self):
        p = self.start()
        for pid in (p.pid, self.pid("restreet"), self.pid("builder")): os.kill(pid, signal.SIGKILL)
        p.wait()
        self.check()
        self.assertIn("stopped", self.refusal)
        self.assertIn("part of it is still running", self.refusal)

    @unittest.skipUnless(POSIX, "SIGTERM")
    def test_launcher_closed(self):
        """SIGTERM to the group, as cancelling and closing the launcher do; the compiler's own group does not get it."""
        p = self.start(); os.killpg(p.pid, signal.SIGTERM)
        self.assertEqual(p.wait(20), 1)
        self.check()

    @unittest.skipUnless(POSIX, "SIGTERM")
    def test_manager_told_to_stop(self):
        """SIGTERM to the manager alone: it stops what it started, and says it was cancelled."""
        p = self.start(); p.terminate()
        events = [json.loads(line) for line in p.communicate(timeout=20)[0].splitlines()]
        self.assertEqual(([e.get("code") for e in events if e["event"] == "error"], events[-1]), (["cancelled"], {"event": "done", "ok": False}))
        for name in ("restreet", "builder"):
            with self.assertRaises(ProcessLookupError, msg=name): os.kill(self.pid(name), 0)
        self.check()

    @unittest.skipUnless(POSIX and shutil.which("ninja"), "needs ninja")
    def test_real_ninja(self):
        """ninja hands the lock to its compilers, and stops them when it is told to stop."""
        self.build.mkdir(parents=True)
        (self.build / "build.ninja").write_text(f"rule cc\n  command = '{sys.executable}' '{self.work / 'compiler.py'}'\nbuild object.o: cc\n")
        self.builder = ["ninja"]
        with self.subTest("killed"):
            p = self.start()
            for pid in (p.pid, self.pid("restreet")): os.kill(pid, signal.SIGKILL)
            p.wait()
            self.check()
        with self.subTest("cancelled"):
            for name in ("object.o", "compiler.pid"): (self.build / name).unlink(missing_ok=True)
            p = self.start(); p.terminate(); p.communicate(timeout=20)
            with self.assertRaises(ProcessLookupError): os.kill(self.pid("compiler"), 0)
            self.assertTrue(self.free())

    def test_says_what_is_running(self):
        p = self.start()
        self.assertFalse(self.free())
        self.assertIn("going back to ReStreet v0.1.0", self.refusal)
        p.kill(); p.wait(); self.check()


if __name__ == "__main__":
    unittest.main()
