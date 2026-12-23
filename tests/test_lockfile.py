"""The lockfile: `restreet lock export` then `lock import` gives the same mods turned on; another version or a
missing mod is reported, not downloaded. A temporary data folder only."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import install_state, mod_releases, restreet_mods, versions  # noqa: E402
from fault_injection import MOST_STEPS, Fault  # noqa: E402


class Lockfile(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.tmp = Path(self.td.name)
        self.data = self.tmp / "data"
        for name, ver in (("alpha", "1.0.0"), ("beta", "0.1"), ("gamma.off", "2.0")):  # an old-style version and a folder turned off by name
            d = self.data / "mods" / name; d.mkdir(parents=True)
            (d / "mod.json").write_text(json.dumps({"name": name.upper(), "version": ver, "priority": 1}))
            (d / "content.json").write_text("{}")
        self.env = {k: v for k, v in os.environ.items() if k not in ("RESTREET_HOME", "RESTREET_BUILD", "RESTREET_EXE", "RESTREET_WGPU")}
        self.env.update(RESTREET_DATA=str(self.data), HOME=str(self.tmp / "home"))

    def tearDown(self):
        self.td.cleanup()

    def restreet(self, *args):
        p = subprocess.run([sys.executable, str(ROOT / "restreet"), *map(str, args), "--json"], capture_output=True, text=True, env=self.env, timeout=120)
        events = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual(events[-1]["event"], "done", p.stdout + p.stderr)
        return events

    def result(self, *args):
        events = self.restreet(*args)
        self.assertTrue(events[-1]["ok"], events)
        return next(e for e in events if e["event"] == "result")

    def enabled(self):
        return {k for k, m in install_state.mod_states(self.data).items() if m["enabled"]}

    def test_shape(self):
        lock = self.result("lock", "export")["lock"]
        comps = versions.components()
        self.assertEqual({k: lock["runtime"][k] for k in ("version", "engine", "sdk")}, {"version": comps["runtime"], "engine": comps["engine"], "sdk": comps["sdk"]})
        self.assertIn("commit", lock["runtime"])
        self.assertEqual(sorted(lock["mods"]), ["alpha", "beta", "gamma"])
        self.assertEqual(lock["mods"]["beta"], {"version": "0.1", "source": "local", "sha256": install_state.pack_hash(self.data / "mods/beta"), "enabled": True})
        self.assertFalse(lock["mods"]["gamma"]["enabled"])

    def test_export_import_round_trip(self):
        self.result("mod-switch", "beta", "off")
        self.assertEqual(json.loads((self.data / "restreet.lock.json").read_text())["mods"]["beta"]["enabled"], False)  # kept after a switch
        file = self.tmp / "shared.lock.json"
        self.result("lock", "export", file)
        want = self.enabled()
        self.assertEqual(want, {"alpha"})
        self.result("mod-switch", "beta", "on"); self.result("mod-switch", "gamma.off", "on"); self.result("mod-switch", "alpha", "off")
        self.assertEqual(self.enabled(), {"beta", "gamma"})
        r = self.result("lock", "import", file)
        self.assertEqual(self.enabled(), want)
        self.assertEqual((r["missing"], r["mismatched"], r["runtime"]["same"]), ([], [], True))
        self.assertEqual(json.loads(file.read_text())["mods"], json.loads((self.data / "restreet.lock.json").read_text())["mods"])

    def test_import_stopped_at_every_step(self):
        """All the switches or none, once the next command has recovered: never a mix that no one chose."""
        lock = {"mods": {k: {"version": "x", "enabled": k == "gamma"} for k in ("alpha", "beta", "gamma")}}
        start = self.tmp / "start"
        self.result("mod-switch", "beta", "off")
        shutil.copytree(self.data, start)
        def switch(folder, on):
            """restreet switch_mod's file operations."""
            mods, listing = self.data / "mods", self.data / "mods.list"
            if folder.endswith(".off"): (mods / folder).rename(mods / folder[:-4]); folder = folder[:-4]
            restreet_mods.switches(mods, listing)
            rows = [l.split("\t") for l in listing.read_text().splitlines()]
            listing.write_text("".join("\t".join([str(int(on)) if r[1] == folder else r[0], *r[1:]]) + "\n" for r in rows))
        for kind in ("kill", "full"):
            for step in range(1, MOST_STEPS):
                fault = Fault(self.data, step, kind)
                shutil.rmtree(self.data); shutil.copytree(start, self.data)
                with self.subTest(kind=kind, step=step):
                    failed = None
                    with fault:
                        try: install_state.import_lock(ROOT, self.data, lock, switch)
                        except OSError as e: failed = e
                    if fault.fired:
                        mod_releases.recover(self.data)
                        self.assertIn(self.enabled(), ({"alpha"}, {"gamma"}))
                        self.assertEqual({k for k, m in install_state.read_lock(self.data)["mods"].items() if m["enabled"]}, self.enabled())
                        install_state.import_lock(ROOT, self.data, lock, switch)
                    self.assertEqual(self.enabled(), {"gamma"})
                    self.assertFalse((self.data / "mod-versions/pending.json").exists())
                if not fault.fired: break
            else: self.fail("the import never ended on its own")
            self.assertIsNone(failed); self.assertGreater(step, 5)

    def test_import_reports_missing_and_other_versions(self):
        lock = install_state.make_lock(ROOT, self.data)
        lock["mods"]["alpha"]["version"] = "1.1.0"
        lock["mods"]["beta"]["sha256"] = "0" * 64
        lock["mods"]["delta"] = {"version": "3.0.0", "source": "someone/Delta", "sha256": "1" * 64, "enabled": True}
        lock["runtime"]["version"] = "9.9.9"
        file = self.tmp / "other.json"; file.write_text(json.dumps(lock))
        events = self.restreet("lock", "import", file)
        r = next(e for e in events if e["event"] == "result")
        self.assertEqual(r["missing"], [{"mod": "delta", "version": "3.0.0", "source": "someone/Delta"}])
        self.assertEqual([(m["mod"], m["want"], m["have"]) for m in r["mismatched"]], [("alpha", "1.1.0", "1.0.0"), ("beta", "0.1", "0.1")])
        self.assertFalse(r["runtime"]["same"])
        warnings = [e["text"] for e in events if e["event"] == "log" and e["level"] == "warning"]
        self.assertEqual(len(warnings), 4, warnings)
        self.assertFalse((self.data / "mods/delta").exists())  # nothing downloaded

    def test_bad_lockfile(self):
        file = self.tmp / "x.json"; file.write_text("[]")
        self.assertEqual(self.restreet("lock", "import", file)[-2]["code"], "usage")
        self.assertEqual(self.restreet("lock", "import", self.tmp / "none.json")[-2]["code"], "no_file")
        self.assertEqual(self.restreet("lock", "frobnicate")[-2]["code"], "usage")

    def test_mod_add_records_its_source(self):
        src = self.tmp / "epsilon"; src.mkdir()
        (src / "mod.json").write_text(json.dumps({"name": "E", "version": "1.0", "priority": 1})); (src / "content.json").write_text("{}")
        self.result("mod-add", src)
        lock = json.loads((self.data / "restreet.lock.json").read_text())
        self.assertEqual(lock["mods"]["epsilon"]["source"], "local")
        self.assertEqual(lock["mods"]["epsilon"]["sha256"], install_state.pack_hash(src))


if __name__ == "__main__":
    unittest.main()
