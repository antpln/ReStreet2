"""Public mod manifests and runtime switches through the real JSON commands, with a local GitHub fixture."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import test_runtimes as rt
import data_layout, install_state, mod_releases, versions


class Releases(rt.Base):
    def publish(self, version="1.0.0", *, name="city", repo="artist/kit", manual=False,
                sdk=">=0.1.0 <0.2.0", different=False, extra=None, **links):
        tag = f"{name}-{version}"
        meta = {"id": name, "version": version, "sdk": 2, "requires": {"engine": "*", "sdk": sdk}, **links}
        pack = {**meta, "name": name.title(), "priority": 50, "built_with": {"sdk": "0.1.0"}}
        if different:
            pack["version"] = "0.0.0"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("kit/mod.json", json.dumps(pack))
            z.writestr("kit/files/" + name + ".BIN", version)
            if extra:
                z.writestr(extra, "test")
            if manual:
                z.writestr("kit/setup.py", f"open({str(self.data / 'ran')!r}, 'w').close()")
        body = buf.getvalue()
        meta.update(schema=1, tag=tag, commit="a"*40, asset="pack.zip",
                    sha256=hashlib.sha256(body).hexdigest(), manual_setup=manual)
        gh = self.gh_fixture
        url = f"/dl/{tag}/"
        release = {"tag_name": tag, "assets": [{"name": fn, "browser_download_url": gh.base + url + fn}
                                              for fn in ["restreet-mod.json", "pack.zip"]]}
        gh.routes[url + "restreet-mod.json"] = meta
        gh.routes[url + "pack.zip"] = body
        gh.routes.setdefault(f"/repos/{repo}/releases", []).append(release)
        gh.routes[f"/repos/{repo}/releases/tags/{tag}"] = release
        return meta

    def command(self, *args, ok=True):
        env = dict(os.environ, RESTREET_DATA=str(self.data), RESTREET_GITHUB_BASE=self.gh_fixture.base, GITHUB_TOKEN="")
        p = subprocess.run([sys.executable, str(ROOT / "restreet"), *args, "--json"], env=env,
                           capture_output=True, text=True, timeout=30)
        events = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual(p.returncode == 0, ok, (events, p.stderr))
        self.assertEqual(events[-1], {"event": "done", "ok": ok})
        return events[-2]

    def install(self, meta, ok=True):
        return self.command("mod-releases", "install", "artist/kit", meta["tag"], meta["sha256"], ok=ok)

    def test_discovery_only_reads_metadata_and_sorts(self):
        self.publish()
        self.publish("2.0.0", sdk=">=0.9.0")
        self.publish("3.0.0-beta.1", sdk="*")
        self.publish("1.1")
        args = ["mod-releases", "list", "https://github.com/Artist/Kit.git"]
        result = self.command(*args)
        self.assertEqual([(v["manifest"]["version"], v["status"]) for v in result["versions"]],
                         [("2.0.0", "incompatible"), ("1.0.0", "compatible")])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertEqual(self.command(*args, "prereleases")["versions"][0]["manifest"]["version"], "3.0.0-beta.1")
        self.assertFalse(any(url.endswith(".zip") for url in self.gh_fixture.paths()))
        self.command("mod-releases", "list", "other.invalid/../x", ok=False)

    def test_verification_is_for_one_commit_and_archive(self):
        m = self.publish()
        target = {**versions.load(), "commit": "b"*40}
        fixture = {"city": {"repo": "artist/kit", "tag": m["tag"], "sha256": m["sha256"], "verified_commits": ["b"*40]}}
        release = {"repo": "artist/kit", "manifest": m}
        check = mod_releases.compatibility
        with mock.patch.object(data_layout, "read_json", return_value=fixture):
            self.assertEqual(check(m, target, release=release)[0], "verified")
            self.assertEqual(check(m, dict(target, commit="x"), release=release)[0], "compatible")
            self.assertEqual(check(m, target, release=release, errors=["bad pack"])[0], "incompatible")
            self.assertEqual(check({"version": "0.1"}, target, validated=True)[0], "locally_validated")

    def test_independent_pins_and_local_changes(self):
        a, b = self.publish(), self.publish("1.1.0")
        self.install(a)
        self.install(self.publish(name="kit"))
        self.install(b)
        state = install_state.read_lock(self.data)["mods"]
        self.assertEqual((state["city"]["version"], state["kit"]["version"]), ("1.1.0", "1.0.0"))
        self.assertEqual(state["city"]["archive_sha256"], b["sha256"])
        self.assertEqual(state["city"]["tag"], b["tag"])
        self.install(a)
        path = self.data / "mods/city/files/city.BIN"
        self.assertEqual(path.read_text(), "1.0.0")
        path.write_text("custom")
        self.assertIn("local changes", self.install(b, False)["text"])
        self.assertEqual(path.read_text(), "custom")
        self.assertFalse(list(self.data.rglob("*.zip")))

    def test_runtime_manager_reports_a_changed_release_over_json(self):
        m = self.publish()
        self.install(m)
        changed = {"city": {"tag": m["tag"], "sha256": "0"*64}}
        code, events = self.cli("plan", "v0.1.0", json.dumps(changed))
        self.assertEqual(code, 1)
        self.assertEqual(events[-2]["code"], "stale_plan")
        self.assertEqual(events[-1], {"event": "done", "ok": False})

    def test_bad_zip_hash_metadata_and_incompatible_targets(self):
        bad = self.publish()
        self.gh_fixture.routes[f"/dl/{bad['tag']}/pack.zip"] = b"corrupt"
        self.assertEqual(self.install(bad, False)["code"], "checksum_mismatch")
        self.assertIn("disagrees", self.install(self.publish("1.0.1", different=True), False)["text"])
        self.assertIn("unsafe", self.install(self.publish("1.0.2", extra="../outside"), False)["text"])
        self.assertIn("requires sdk", self.install(self.publish("2.0.0", sdk="1.0.0"), False)["text"])
        self.assertFalse((self.data / "mods/city").exists())
        self.assertFalse((self.data / "restreet.lock.json").exists())

    def test_a_bare_version_accepts_later_patches(self):
        """SDK 0.1.0's `sdk new` wrote "engine": "0.1.0"; such mods keep working on the patches of that minor (docs/versioning.md)."""
        target = {"components": {"engine": "0.1.1", "sdk": "0.1.1"}, "formats": {"mod": 2}}
        meta = {"sdk": 2, "requires": {"engine": "0.1.0", "sdk": "0.1.0"}}
        self.assertEqual(mod_releases.compatibility(meta, target)[0], "compatible")
        for engine in ("0.1.2", "0.2.0", "0.0.9"):
            target["components"]["engine"] = engine
            self.assertEqual(mod_releases.compatibility(meta, target)[0], "compatible" if engine == "0.1.2" else "incompatible")
        target["components"].update(engine="1.2.0", sdk="1.0.0")
        meta["requires"] = {"engine": "1.0.0", "sdk": "=1.0.0"}
        self.assertEqual(mod_releases.compatibility(meta, target)[0], "compatible")  # from 1.0.0 on, up to the next major
        target["components"]["sdk"] = "1.0.1"
        self.assertEqual(mod_releases.compatibility(meta, target)[0], "incompatible")  # "=" stays exact

    def test_manual_setup_never_executes(self):
        result = self.install(self.publish(manual=True))
        self.assertTrue(Path(result["setup_script"]).is_file())
        self.assertFalse(install_state.mod_states(self.data)["city"]["enabled"])
        self.assertFalse((self.data / "ran").exists())

    def test_reinstalling_a_removed_mod_turns_it_on(self):
        """mods.list keeps the row of a removed mod until play writes it again; an install is not left off by it."""
        m = self.publish()
        self.install(m)
        self.command("mod-switch", "city", "off")
        self.command("mod-remove", "city")
        self.install(m)
        self.assertTrue(install_state.mod_states(self.data)["city"]["enabled"])
        self.assertTrue(install_state.read_lock(self.data)["mods"]["city"]["enabled"])

    def test_updating_a_mod_that_is_off_leaves_it_off(self):
        self.install(self.publish())
        self.command("mod-switch", "city", "off")
        self.install(self.publish("1.1.0"))
        state = install_state.mod_states(self.data)["city"]
        self.assertEqual((state["version"], state["enabled"]), ("1.1.0", False))

    def test_an_update_stopped_at_any_file_change_keeps_one_whole_version(self):
        """The process dies before each rename of an update in turn (nothing after it runs): recover() gives back the old version."""
        self.install(self.publish())
        b = self.publish("1.1.0")
        release = {"repo": "artist/kit", "manifest": b, "url": self.gh_fixture.base + f"/dl/{b['tag']}/pack.zip"}
        import runtimes
        real, listing = Path.rename, (self.data / "mods.list")
        before = listing.read_bytes() if listing.is_file() else None
        with mock.patch.dict(os.environ, RESTREET_GITHUB_BASE=self.gh_fixture.base):
            for stop in (1, 2):
                count = 0

                def rename(path, target):
                    nonlocal count
                    if self.data / "mods" in (path.parent, Path(target).parent):
                        count += 1
                        if count == stop: raise KeyboardInterrupt
                    return real(path, target)
                recover = mod_releases.recover
                calls = iter((recover, lambda data: None))  # the one at the start, then the clean-up a killed process never does
                with mock.patch.object(Path, "rename", rename), mock.patch.object(mod_releases, "recover", lambda d: next(calls)(d)), \
                        mock.patch.object(mod_releases, "validate", return_value={}), self.assertRaises(KeyboardInterrupt):
                    with mod_releases.apply_plan(self.data, {"city": release}, runtimes.GitHub(), ROOT, dict(os.environ), lambda e: None): pass
                mod_releases.recover(self.data)
                state = install_state.mod_states(self.data)["city"]
                self.assertEqual((state["version"], state["enabled"]), ("1.0.0", True), stop)
                self.assertEqual((self.data / "mods/city/files/city.BIN").read_text(), "1.0.0")
                self.assertEqual(listing.read_bytes() if listing.is_file() else None, before)

    def test_a_stopped_download_is_cleared_by_the_next_change(self):
        """Killed while downloading or unpacking, nothing is pending yet, but the folder can hold gigabytes."""
        self.install(self.publish())
        root = self.data / "mod-versions"
        kept = [p.name for p in root.iterdir()]
        (root / "change-killed/city.unpack").mkdir(parents=True)
        (root / "change-killed/city.zip").write_bytes(b"half")
        mod_releases.recover(self.data)
        self.assertEqual([p.name for p in root.iterdir()], kept)  # the committed change stays: a rollback may need it

    def test_a_folder_in_the_way_says_what_to_do(self):
        (self.data / "mods/city/files").mkdir(parents=True)
        self.assertIn("move or delete", self.install(self.publish(), False)["text"])
        self.assertTrue((self.data / "mods/city/files").is_dir())

    def test_a_valid_mod_of_the_same_name_in_other_case_is_never_called_broken(self):
        """macOS and Windows open mods/City as mods/city: it is another mod, not a leftover to delete."""
        for folder in ("City", "CITY.off"):
            at = self.data / "mods" / folder
            at.mkdir(parents=True)
            (at / "mod.json").write_text(json.dumps({"name": "Mine", "version": "1", "priority": 1}))
            text = self.install(self.publish(), False)["text"]
            self.assertIn(f"already exists as the mod in the folder {folder}", text)
            self.assertNotIn("delete", text)
            self.assertTrue((at / "mod.json").is_file())
            at.rename(self.data / "kept" if folder == "City" else self.data / "kept2")

    def archive(self, *names):
        at = self.tmp_archive = self.data / f"{len(list(self.data.glob('*.zip')))}.zip"
        self.data.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(at, "w") as z:
            for n in names: z.writestr(n, "{}")
        return at

    def test_a_zip_made_by_the_finder_installs(self):
        at = self.archive(".DS_Store", "kit/mod.json", "kit/files/A", "__MACOSX/._kit", "__MACOSX/kit/._mod.json")
        self.assertEqual(mod_releases.unpack(at, self.data / "a").name, "kit")
        at = self.archive(".DS_Store", "._.kit", ".kit/mod.json")  # only the Finder's own names are ignored
        self.assertEqual(mod_releases.unpack(at, self.data / "dot").name, ".kit")
        at = self.archive("mod.json", "files/A", "__MACOSX/._mod.json")
        self.assertEqual(sorted(p.name for p in mod_releases.unpack(at, self.data / "b").iterdir()), ["files", "mod.json"])

    def test_a_zip_that_cannot_be_read_is_an_ordinary_error(self):
        at = self.archive("mod.json")
        body = bytearray(at.read_bytes())
        for flags in (6, body.find(b"PK\1\2") + 8): body[flags] |= 1  # encrypted
        at.write_bytes(body)
        with self.assertRaisesRegex(ValueError, "cannot be unpacked.*encrypted.*author"):
            mod_releases.unpack(at, self.data / "a")
        at.write_bytes(b"not a zip")
        with self.assertRaisesRegex(ValueError, "cannot be unpacked"):
            mod_releases.unpack(at, self.data / "b")

    def test_combined_validation(self):
        a = self.publish(dependencies={"kit": ">=1.0.0"})
        self.assertIn("requires enabled mod", self.install(a, False)["text"])
        self.install(self.publish(name="kit"))
        self.install(a)
        self.assertIn("requires enabled mod", self.command("mod-switch", "kit", "off", ok=False)["text"])
        self.assertTrue(install_state.mod_states(self.data)["kit"]["enabled"])
        self.assertIn("conflicts with", self.install(self.publish(name="other", conflicts={"city": "*"}), False)["text"])
        self.assertIn("requires enabled mod", self.install(self.publish("0.8.0", name="kit"), False)["text"])
        import shutil
        shutil.copytree(self.data / "mods/kit", self.data / "mods/duplicate")
        self.assertIn("already belongs", self.install(self.publish("1.2.0"), False)["text"])
        self.assertEqual(install_state.mod_states(self.data)["kit"]["version"], "1.0.0")

    def test_transaction_recovers_on_interruption_and_reverses_on_rollback(self):
        a = self.publish()
        self.install(a)
        self.install(self.publish(name="kit"))
        b = self.publish("1.1.0", sdk="*")
        choices = json.dumps({"city": {"tag": b["tag"], "sha256": b["sha256"]}, "kit": "disable"})
        target = "v0.2.0-beta.1"
        (self.data / "disc").mkdir()
        (self.data / "disc/disc_manifest.tsv").touch()
        (self.data / "card.ps2").write_bytes(b"card")
        code, events = self.cli("plan", target, choices)
        self.assertEqual(code, 0, events)
        args = ("use", target, events[0]["confirmation"], choices)
        self.assertEqual(self.cli(*args, fault="validated")[0], 70)
        self.assertEqual(self.rt.effective(), "bundled")
        mod_releases.recover(self.data)
        self.assertTrue(install_state.mod_states(self.data)["kit"]["enabled"])
        self.assertEqual(install_state.mod_states(self.data)["city"]["version"], "1.0.0")
        self.assertEqual(install_state.read_lock(self.data)["mods"]["city"]["version"], "1.0.0")
        self.assertEqual(self.cli(*args, fault="activated")[0], 70)
        code, events = self.cli("state")
        self.assertEqual(code, 0, events)
        self.assertFalse((self.data / "mod-versions/pending.json").exists())
        self.assertEqual(install_state.read_lock(self.data)["mods"]["city"]["version"], "1.1.0")
        self.assertFalse(install_state.mod_states(self.data)["kit"]["enabled"])
        self.assertEqual(install_state.mod_states(self.data)["city"]["version"], "1.1.0")
        self.assertEqual(self.rt.effective(), target)
        self.assertEqual(self.rt.rollback()["active"], "bundled")
        self.assertEqual(install_state.mod_states(self.data)["city"]["version"], "1.0.0")
        self.assertTrue(install_state.mod_states(self.data)["kit"]["enabled"])
        self.assertEqual((self.data / "card.ps2").read_bytes(), b"card")
        (self.data / "mods/city/files/city.BIN").write_text("edited")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.rt.rollback()
        self.assertEqual(self.rt.effective(), "bundled")


if __name__ == "__main__":
    unittest.main()
