"""tools/release.py on a copy of versions.json and the launcher's version files (the real ones are never changed)."""
import contextlib, io, json, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import release, versions  # noqa: E402


class ReleaseTool(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.root = Path(self.td.name)
        for rel in ("versions.json", *release.LAUNCHER_FILES, release.LOCK):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / rel, self.root / rel)

    def tearDown(self):
        self.td.cleanup()

    def run_tool(self, *args):
        """(exit code, stdout + stderr)"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try: rc = release.main(["--root", str(self.root), *args])
            except SystemExit as e: rc, _ = (e.code if isinstance(e.code, int) else 1), out.write(str(e.code))
        return rc, out.getvalue()

    def text(self, rel):
        return (self.root / rel).read_text()

    def test_show_and_check(self):
        rc, out = self.run_tool("show"); self.assertEqual(rc, 0); self.assertEqual(json.loads(out), versions.load())
        self.assertEqual(self.run_tool("check")[0], 0)
        cur = versions.component("launcher", self.root)
        p = self.root / "launcher/src-tauri/tauri.conf.json"; p.write_text(p.read_text().replace(f'"version": "{cur}"', '"version": "9.9.9"', 1))
        rc, out = self.run_tool("check"); self.assertEqual(rc, 1); self.assertIn("tauri.conf.json: 9.9.9", out)

    def test_bump_launcher_changes_every_place_and_nothing_else(self):
        before = {rel: self.text(rel) for rel in ("versions.json", *release.LAUNCHER_FILES, release.LOCK)}
        cur = versions.component("launcher", self.root)
        self.assertEqual(self.run_tool("bump", "launcher", "0.9.1-beta.2")[0], 0)
        self.assertEqual(versions.component("launcher", self.root), "0.9.1-beta.2")
        self.assertEqual(set(release.launcher_versions(self.root).values()), {"0.9.1-beta.2"})
        self.assertEqual(self.run_tool("check")[0], 0)
        self.assertEqual(json.loads(self.text("launcher/package.json"))["version"], "0.9.1-beta.2")
        self.assertEqual(json.loads(self.text("launcher/src-tauri/tauri.conf.json"))["version"], "0.9.1-beta.2")
        self.assertEqual(versions.components(self.root)["runtime"], versions.component("runtime"))
        for rel, old in before.items():  # one number changed in each file, layout kept
            new = self.text(rel); self.assertEqual(len(new.splitlines()), len(old.splitlines()), rel)
            self.assertEqual(new.replace("0.9.1-beta.2", cur, 1) if rel != "versions.json" else new.replace('"launcher": "0.9.1-beta.2"', f'"launcher": "{cur}"'), old, rel)
        # other packages of Cargo.lock that happen to have the same version are untouched
        self.assertEqual(self.text(release.LOCK).count("0.9.1-beta.2"), 1)

    def test_bump_other_component_leaves_launcher_files(self):
        launcher = {rel: self.text(rel) for rel in release.LAUNCHER_FILES}
        self.assertEqual(self.run_tool("bump", "engine", "0.2.0")[0], 0)
        self.assertEqual(versions.component("engine", self.root), "0.2.0")
        self.assertEqual(launcher, {rel: self.text(rel) for rel in release.LAUNCHER_FILES})

    def test_bump_refuses(self):
        before = self.text("versions.json")
        self.assertEqual(self.run_tool("bump", "runtime", "1.2")[0], 1)
        self.assertEqual(self.run_tool("bump", "runtime", "v1.2.0")[0], 1)
        self.assertEqual(self.run_tool("bump", "nothing", "1.2.0")[0], 1)
        self.assertEqual(self.run_tool("bump", "runtime", "0.2.0")[0], 0)
        rc, out = self.run_tool("bump", "runtime", "0.1.9"); self.assertEqual(rc, 1); self.assertIn("lower", out)
        self.assertEqual(self.run_tool("bump", "runtime", "0.2.0-rc.1")[0], 1)  # a pre-release of it sorts lower too
        self.assertEqual(versions.component("runtime", self.root), "0.2.0")
        self.assertEqual(self.run_tool("bump", "runtime", versions.component("runtime"), "--force")[0], 0)
        self.assertEqual(self.text("versions.json"), before)

    def test_bump_is_all_or_nothing(self):
        p = self.root / "launcher/src-tauri/tauri.conf.json"; p.write_text(p.read_text().replace('  "version"', '  "ver"', 1))
        before = {rel: self.text(rel) for rel in ("versions.json", *release.LAUNCHER_FILES, release.LOCK)}
        rc, out = self.run_tool("bump", "launcher", "0.5.0"); self.assertEqual(rc, 1); self.assertIn("tauri.conf.json", out)
        self.assertEqual(before, {rel: self.text(rel) for rel in before})

    def test_check_tag(self):
        self.run_tool("bump", "runtime", "0.3.0"); self.run_tool("bump", "launcher", "0.4.0")
        self.assertEqual(self.run_tool("check-tag", "v0.3.0")[0], 0)
        self.assertEqual(self.run_tool("check-tag", "launcher-v0.4.0")[0], 0)
        for tag in ("v0.3.1", "0.3.0", "v0.4.0", "launcher-v0.3.0", "launcher-0.4.0", "v0.3", "main@abc", ""):
            self.assertEqual(self.run_tool("check-tag", tag)[0], 1, tag)


if __name__ == "__main__":
    unittest.main()
