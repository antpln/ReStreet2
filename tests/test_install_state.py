"""Install state and data safety: the data folder's persistent and regenerable lists, install.json, `restreet status`
and `repair`, an install from before install records, and the save card's backup when mods' ids change. Temporary folders only."""
import datetime, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tests")]
import data_layout, install_state, restreet_mods, save_extension  # noqa: E402
from tests import test_mod_content  # noqa: E402  (its synthetic game tables)
from fault_injection import MOST_STEPS, Fault  # noqa: E402


def tree(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.rglob("*")) if p.is_file()}


class Layout(unittest.TestCase):
    def test_every_name_the_code_writes_is_classified(self):
        """Names written at the top of the data folder by restreet, tools/, the engine (next to the card) and the launcher."""
        names = set()
        for f in [ROOT / "restreet", *(ROOT / "tools").glob("*.py"), *(ROOT / "tools/apt").glob("*.py")]:
            names |= set(re.findall(r'\b(?:data|HOME|paths\.HOME|paths\.DATA|self\.data|data_dir)\s*/\s*"([^"/]+)', f.read_text(errors="replace")))
            names |= set(re.findall(r'paths\.DISC\.with_name\("([^"]+)"\)', f.read_text(errors="replace")))
        for f in (ROOT / "launcher/src-tauri/src").rglob("*.rs"):
            names |= set(re.findall(r'data(?:_dir\(\))?\.join\("([^"/]+)', f.read_text()))
        engine = "".join(p.read_text(errors="replace") for p in [*(ROOT / "engine/runtime/src").rglob("*.inc"), *(ROOT / "engine/host").glob("*.cpp")])
        names |= set(re.findall(r'(?:base_dir\(\)\s*/|quick_folder\()\s*"([^"/]+)"', engine)) | {"keys.ini", "controllers.ini"}
        sio2 = (ROOT / "engine/runtime/src/iop/sio2.cpp").read_text()
        self.assertIn('".backups"', sio2); self.assertIn('".lock"', sio2)
        names |= {"card.backups", "card.ps2.lock"}  # beside the card: <name>.backups, <file>.lock
        for expected in ("card.ps2", "mods", "layers", "build", "states", "reports", "logs", "install.json", "restreet.lock.json", "mod-ids.json", "backups"):
            self.assertIn(expected, names)
        unclassified = sorted(n for n in names if data_layout.kind(n) is None)
        self.assertEqual(unclassified, [], "add these to data_layout.PERSISTENT or REGENERABLE")
        self.assertFalse(set(data_layout.PERSISTENT) & set(data_layout.REGENERABLE))

    def test_persistent_is_never_removed(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(t); (data / "card.ps2").write_bytes(b"card"); (data / "layers/play").mkdir(parents=True)
            for rel in ("card.ps2", "mods/x", "states", "../outside"):
                with self.assertRaises(ValueError): data_layout.remove_regenerable(data, rel)
            self.assertTrue((data / "card.ps2").is_file())
            self.assertTrue(data_layout.remove_regenerable(data, "layers/play")); self.assertFalse((data / "layers/play").exists())

    def test_backups_keep_the_newest_ten(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(t); card = data / "card.ps2"
            start = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
            for i in range(12):
                card.write_bytes(bytes([i]))
                data_layout.backup_card(data, card, start + datetime.timedelta(minutes=i))
            kept = sorted((data / "backups").iterdir())
            self.assertEqual(len(kept), 10)
            self.assertEqual(kept[0].read_bytes(), bytes([2])); self.assertEqual(kept[-1].read_bytes(), bytes([11]))
            self.assertTrue(kept[-1].name.startswith("card-2026") and kept[-1].name.endswith("Z.ps2"))


class GameFlags(unittest.TestCase):
    def test_the_profile_is_one_argument_in_a_folder_with_a_space(self):
        """restreet tune's profile in "Application Support": CMake gives the flags to the compiler's command line as they are."""
        with tempfile.TemporaryDirectory() as t:
            for name in ("plain", "with space"):
                build = Path(t) / name; build.mkdir()
                (build / "game.profdata").write_bytes(b"profile")
                flags = install_state.game_flags(build)
                if os.name != "nt": self.assertIn(f"-fprofile-use={build / 'game.profdata'}", shlex.split(flags))
                self.assertEqual('"' in flags, " " in str(build))
        self.assertEqual(install_state.flag_path("/a/b"), "/a/b")  # as before: nobody's tuned build is compiled again for this
        self.assertEqual(install_state.flag_path("/a b/c"), '"/a b/c"')


class SaveExtension(unittest.TestCase):
    """card.restreet beside the card (tools/save_extension.py): named, copied with the card, a removed mod's block goes."""
    def test_named(self):
        self.assertEqual(data_layout.kind("card.restreet"), "persistent")

    def test_save_keys(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "save-keys.txt"
            data_layout.save_keys(path, {"pack.a": {"player:ADA": 616, "squad:CODERS:RONALDO": 617, "team:CODERS": 320},
                                         "folder b": {"stadium:paris": 101}}, {"pack.a": "1.2.0", "folder b": None})
            self.assertEqual(path.read_text().splitlines(), ["mod folder%20b", "mod pack.a 1.2.0", "player 616 pack.a player:ADA",
                                                             "player 617 pack.a squad:CODERS:RONALDO"])

    def test_backup_copies_the_extension(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(t); card = data / "card.ps2"
            card.write_bytes(b"card")
            save_extension.write(data / "card.restreet", [save_extension.Chunk("XTRA", 1, b"x")])
            at = data_layout.backup_card(data, card)
            self.assertEqual(at.with_suffix(".restreet").read_bytes(), (data / "card.restreet").read_bytes())
            (data / "card.restreet").unlink()
            later = data_layout.backup_card(data, card, datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc))
            self.assertFalse(later.with_suffix(".restreet").exists())

    def test_forget_mod_drops_its_block(self):
        with tempfile.TemporaryDirectory() as t:
            data = Path(t); card = data / "card.ps2"
            card.write_bytes(b"card")
            data_layout.write_json(data / "mod-ids.json", {"schema": 1, "mods": {"pack.a": {"player:ADA": 616}}})
            save_extension.write(data / "card.restreet", [save_extension.game_chunk(1, 0, []),
                                                          save_extension.mod_chunk("pack.a", "1", []), save_extension.mod_chunk("pack.b", "1", [])])
            data_layout.forget_mod(data, "pack.a", card)
            self.assertEqual(save_extension.show(data / "card.restreet"), ["GAME count=1 crc=00000000 players=0", "MOD pack.b 1 players=0"])
            (data / "card.restreet").unlink()
            data_layout.write_json(data / "mod-ids.json", {"schema": 1, "mods": {"pack.b": {"player:B": 617}}})
            data_layout.forget_mod(data, "pack.b", card)  # no extension: nothing else to do


class ModIds(unittest.TestCase):
    """Packs applied in another order give their players other ids: the card is copied before the game uses it."""
    setUp = test_mod_content.Content.setUp
    tearDown = test_mod_content.Content.tearDown

    def pack(self, name, priority, player):
        p = self.mods / name; p.mkdir(parents=True, exist_ok=True)
        (p / "mod.json").write_text(json.dumps({"name": name, "version": "1", "priority": priority}))
        (p / "content.json").write_text(json.dumps({"players": {player: {"like": "ALPHA", "last_name": player.upper()}}}))

    def test_order_change_backs_up_the_card(self):
        data, card = self.root / "data", self.root / "data/card.ps2"
        data.mkdir(); card.write_bytes(b"the player's card")
        self.pack("a", 1, "ann"); self.pack("b", 2, "bob")
        ids = restreet_mods.build(self.base, self.mods, self.out)["ids"]
        self.assertEqual(ids, {"a": {"player:ann": 616}, "b": {"player:bob": 617}})
        self.assertEqual(data_layout.guard_card(data, ids, card), ([], None))  # first record: nothing to compare
        self.assertEqual(data_layout.guard_card(data, ids, card), ([], None))  # same order: no copy
        self.assertFalse((data / "backups").exists())
        self.pack("b", 0, "bob")  # b now goes first
        ids = restreet_mods.build(self.base, self.mods, self.out)["ids"]
        changes, backup = data_layout.guard_card(data, ids, card)
        self.assertEqual(sorted((c["mod"], c["was"], c["now"]) for c in changes), [("a", 616, 617), ("b", 617, 616)])
        self.assertEqual(backup.read_bytes(), b"the player's card")
        self.assertIn("copied to", data_layout.describe(changes, backup))
        self.assertEqual(json.loads((data / "mod-ids.json").read_text())["mods"], ids)
        self.assertEqual(data_layout.guard_card(data, ids, card)[0], [])  # recorded: told once

    def test_change_is_reported_before_play(self):
        """restreet_play.py's line becomes a warning with id_changes (--json), or the sentence alone."""
        import contextlib, importlib.machinery, importlib.util, io
        loader = importlib.machinery.SourceFileLoader("restreet_cli", str(ROOT / "restreet"))
        cli = importlib.util.module_from_spec(importlib.util.spec_from_loader("restreet_cli", loader)); loader.exec_module(cli)
        changes = [{"mod": "a", "entity": "player:ann", "was": 616, "now": 617}]
        line = json.dumps({"step": "mods", "id_changes": changes, "card_backup": "/b.ps2", "text": data_layout.describe(changes, Path("/b.ps2"))})
        for as_json in (True, False):
            cli.JSON, out, err = as_json, io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): cli.play_event(line, "info")
            if as_json:
                e = json.loads(out.getvalue())
                self.assertEqual((e["event"], e["level"], e["id_changes"], e["card_backup"]), ("log", "warning", changes, "/b.ps2"))
            else:
                self.assertEqual(out.getvalue(), ""); self.assertIn("player:ann was id 616, now 617", err.getvalue())

    def test_turned_off_mod_keeps_its_ids_until_another_takes_them(self):
        old = {"a": {"player:ann": 616}, "b": {"player:bob": 617}}
        with tempfile.TemporaryDirectory() as t:
            data = Path(t); card = data / "card.ps2"; card.write_bytes(b"c")
            data_layout.guard_card(data, old, card)
            self.assertEqual(data_layout.guard_card(data, {"b": {"player:bob": 617}}, card)[0], [])  # a off: nothing moved
            changes, backup = data_layout.guard_card(data, {"b": {"player:bob": 617}, "c": {"player:cy": 616}}, card)
            self.assertEqual(changes, [{"mod": "c", "entity": "player:cy", "was": None, "now": 616, "took_from": "a/player:ann"}])
            self.assertIsNotNone(backup)


class FakeInstall(unittest.TestCase):
    """A data folder and build/ with every kind of file, and the real source (fingerprints read it, never write it)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.tmp = Path(self.td.name)
        self.data = self.tmp / "data"; self.build = self.data / "build"
        persistent = {"card.ps2": b"CARD", "card.backups/card_1.ps2": b"OLD", "states/a.state": b"STATE", "reports/r/recording.state": b"REC",
                      "keys.ini": b"scale = 2\n", "controllers.ini": b"x", "graphics.ini": b"renderer = 1\n",
                      "mods/m/mod.json": b'{"name": "M", "version": "1.0", "priority": 1}', "mods.list": b"1\tm\tM\n",
                      "launcher.json": b'{"setup_done": true, "restreet_tag": "v0.1.0", "disc": "/x.iso"}', "logs/last-play.log": b"log",
                      "disc/disc_manifest.tsv": b"# disc\n", "texture-dump/t.png": b"png", "restreet.lock.json": b'{"mods": {}}',
                      "mod-ids.json": b'{"schema": 1, "mods": {}}', "backups/card-1.ps2": b"B"}
        for rel, data in persistent.items():
            (self.data / rel).parent.mkdir(parents=True, exist_ok=True); (self.data / rel).write_bytes(data)
        (self.data / "layers/play").mkdir(parents=True)  # a layer stopped half-way: no stamp
        (self.build / "generated").mkdir(parents=True); (self.build / "generated/f_0.cpp").write_text("half")
        self.install = install_state.Install(ROOT, self.data, self.build, self.data / "disc", self.build / "game/ps2run")
        self.before = {k: v for k, v in tree(self.data).items() if data_layout.kind(k.split("/")[0]) == "persistent"}

    def tearDown(self):
        self.td.cleanup()

    def test_legacy_install_is_imported_without_losing_data(self):
        r = self.install.status("clang 18")
        self.assertTrue(r["legacy"]); self.assertIsNone(r["installed"]); self.assertFalse(r["playable"])
        ops = {(o["op"], o["component"]) for o in r["operations"]}
        self.assertIn(("repair", "engine"), ops); self.assertIn(("repair", "translation"), ops); self.assertIn(("regenerate_layers", "menu_layers/play"), ops)
        for o in r["operations"]: self.assertEqual(set(o), {"op", "component", "reason", "when"}); self.assertTrue(o["reason"])
        self.assertEqual({k: v for k, v in tree(self.data).items() if k in self.before}, self.before)

    def test_legacy_with_a_program_compiles_and_trusts_the_translation_stamp(self):
        (self.build / "game").mkdir(); (self.build / "game/ps2run").write_bytes(b"exe")
        eerecomp = self.build / "tools" / ("eerecomp.exe" if sys.platform == "win32" else "eerecomp")
        (self.build / "tools").mkdir(); eerecomp.write_bytes(b"translator")
        (self.data / "disc/SLES_537.97").write_bytes(b"elf")
        (self.build / "generated/stamp").write_text(install_state.translation_fingerprint(eerecomp, self.data / "disc/SLES_537.97"))
        (self.data / "layers/play/stamp").write_text(install_state.layer_stamps(self.data / "disc")["play"])
        r = self.install.status("clang 18")
        self.assertTrue(r["legacy"]); self.assertTrue(r["playable"])
        self.assertEqual([(o["op"], o["component"], o["when"]) for o in r["operations"]], [("compile", "engine", "build")])
        self.install.record(r["fingerprints"])
        r = self.install.status("clang 18")
        self.assertFalse(r["legacy"]); self.assertEqual(r["operations"], []); self.assertEqual(r["installed"]["components"], r["bundled"]["components"])

    def test_runtime_reuse_is_isolated_and_requires_current_inputs(self):
        src = self.install
        src.exe.parent.mkdir()
        src.exe.write_bytes(b"program")
        src.eerecomp.parent.mkdir()
        src.eerecomp.write_bytes(b"translator")
        (src.disc / "SLES_537.97").write_bytes(b"elf")
        src.stamp.write_text(install_state.translation_fingerprint(src.eerecomp, src.elf()))
        original = src.record(src.fingerprints())
        build = self.build / "v0.1.1"
        target = install_state.Install(ROOT, self.data, build, src.disc, build / "game/ps2run")
        src.elf().write_bytes(b"changed")
        self.assertFalse(target.reuse(src))
        self.assertFalse(target.exe.exists())
        src.elf().write_bytes(b"elf")
        self.assertTrue(target.reuse(src))
        self.assertEqual(target.record_path(), build / "install.json")
        self.assertEqual(target.manifest()["fingerprints"], target.fingerprints())
        self.assertEqual(src.manifest(), original)
        target.exe.write_bytes(b"replacement")
        self.assertEqual(src.exe.read_bytes(), b"program")
        target.exe.unlink()
        (target.exe.parent / "states").mkdir()
        quick = target.exe.parent / "states/slot"
        quick.write_bytes(b"save")
        target.repair(target.status()["operations"], lambda: target.exe.write_bytes(b"repaired"))
        self.assertEqual(target.exe.read_bytes(), b"repaired")
        self.assertEqual(quick.read_bytes(), b"save")

    def test_reuse_stopped_at_every_step(self):
        """A copy of a verified build stopped anywhere: no stamp on half the code, no program without its record, and it is done again."""
        engine = install_state.tree_hash(ROOT, install_state.ENGINE_INPUTS)  # once: the source does not change here
        real = install_state.tree_hash
        for name, fake in (("toolchain_identity", lambda *a: "clang 18"),
                           ("tree_hash", lambda root, rels: engine if rels is install_state.ENGINE_INPUTS else real(root, rels))):
            patch = mock.patch.object(install_state, name, fake); patch.start(); self.addCleanup(patch.stop)
        src = self.install
        for at, data in ((src.exe, b"program"), (src.eerecomp, b"translator"), (src.disc / "SLES_537.97", b"elf"),
                         (src.build / "generated/f_1.cpp", b"one"), (src.build / "generated/sub/f_2.cpp", b"two")):
            at.parent.mkdir(parents=True, exist_ok=True); at.write_bytes(data)
        src.stamp.write_text(install_state.translation_fingerprint(src.eerecomp, src.elf()))
        src.record(src.fingerprints())
        wanted = tree(src.stamp.parent)
        build = self.build / "v0.1.1"
        target = install_state.Install(ROOT, self.data, build, src.disc, build / "game/ps2run")
        for kind in ("kill", "full"):
            for step in range(1, MOST_STEPS):
                fault = Fault(build, step, kind)
                shutil.rmtree(build, ignore_errors=True)
                (build / "generated").mkdir(parents=True); (build / "generated/old.cpp").write_text("an older translation")
                with self.subTest(kind=kind, step=step):
                    with fault:
                        try: target.reuse(src)
                        except OSError: pass
                    if target.stamp.is_file(): self.assertEqual({k: v for k, v in tree(target.stamp.parent).items() if k != "stamp.part"}, wanted)
                    self.assertEqual(target.exe.is_file(), not fault.fired)
                    if fault.fired:
                        self.assertFalse(target.status()["playable"])
                        self.assertTrue(target.reuse(src))
                    self.assertEqual(tree(target.stamp.parent), wanted); self.assertEqual(target.exe.read_bytes(), b"program")
                    self.assertEqual(target.manifest()["fingerprints"], target.fingerprints())
                if not fault.fired: break
            else: self.fail("the copy never ended on its own")
            self.assertGreater(step, 5)

    def test_repair_stopped_at_every_step_can_be_run_again(self):
        start = self.tmp / "start"
        kept = self.program_folder()
        shutil.copytree(self.data, start)
        for step in range(1, MOST_STEPS):
            fault = Fault(self.data, step)
            shutil.rmtree(self.data); shutil.copytree(start, self.data)
            with self.subTest(step=step):
                rebuilt = []
                with fault:
                    self.install.repair(self.install.status("clang 18")["operations"], lambda: rebuilt.append(True))
                if fault.fired:
                    self.assertEqual(rebuilt, [])
                    self.install.repair(self.install.status("clang 18")["operations"], lambda: rebuilt.append(True))
                self.assertEqual(rebuilt, [True])
                self.assertFalse((self.build / "game/CMakeCache.txt").exists())
                self.assertEqual({rel: (self.build / "game" / rel).read_bytes() for rel in kept}, kept)
            if not fault.fired: break
        else: self.fail("the repair never ended on its own")
        self.assertGreater(step, 5)

    def test_repair_after_a_first_configure_stopped_half_way(self):
        """CMake makes CMakeFiles first and CMakeCache.txt near the end."""
        (self.build / "game/CMakeFiles").mkdir(parents=True)
        rebuilt = []
        self.install.repair(self.install.status("clang 18")["operations"], lambda: rebuilt.append(True))
        self.assertEqual(rebuilt, [True])

    def test_repair_touches_only_regenerable_parts(self):
        rebuilt = []
        removed = self.install.repair(self.install.status("clang 18")["operations"], lambda: rebuilt.append(True))
        self.assertEqual(rebuilt, [True])
        self.assertIn(str(self.build / "generated"), removed); self.assertIn(str(self.data / "layers/play"), removed)
        self.assertFalse((self.data / "layers/play").exists()); self.assertFalse((self.build / "generated").exists())
        self.assertEqual({k: v for k, v in tree(self.data).items() if k in self.before}, self.before)
        self.assertEqual(set(self.before) - set(tree(self.data)), set())

    def program_folder(self, cmake=True):
        """build/game as a run without --memcard leaves it: CMake's files, no program, quick saves and a report beside it."""
        game = self.build / "game"
        files = {"build.ninja": b"n", ".ninja_log": b"l", "CMakeFiles/x.dir/a.o": b"o", "libps2runtime.a": b"a",
                 "states/quick_1.state": b"QUICK SAVE", "states/quick_1.state.ps2": b"ITS CARD", "reports/r1/recording.state": b"REC"}
        if cmake: files["CMakeCache.txt"] = b"CMAKE_HOME_DIRECTORY:INTERNAL=/x\n"
        for rel, data in files.items():
            (game / rel).parent.mkdir(parents=True, exist_ok=True); (game / rel).write_bytes(data)
        return {rel: data for rel, data in files.items() if rel.startswith(("states/", "reports/"))}

    def test_repair_keeps_quick_saves_beside_the_program(self):
        kept = self.program_folder()
        removed = self.install.repair(self.install.status("clang 18")["operations"], lambda: None)
        game = self.build / "game"
        for name in ("CMakeCache.txt", "CMakeFiles", "build.ninja", ".ninja_log", "libps2runtime.a"):
            self.assertFalse((game / name).exists(), name); self.assertIn(str(game / name), removed)
        self.assertEqual({rel: (game / rel).read_bytes() for rel in kept}, kept)

    def test_repair_refuses_a_folder_that_is_not_a_cmake_build(self):
        kept = self.program_folder(cmake=False)
        with self.assertRaisesRegex(ValueError, "no CMakeCache.txt.*nothing was removed"):
            self.install.repair(self.install.status("clang 18")["operations"], lambda: self.fail("no build"))
        self.assertTrue((self.build / "game/build.ninja").exists()); self.assertTrue((self.build / "generated").exists())
        self.assertEqual({rel: (self.build / "game" / rel).read_bytes() for rel in kept}, kept)
        flat = install_state.Install(ROOT, self.data, self.build, self.data / "disc", self.build / "ps2run")  # the program in build/ itself
        (self.build / "CMakeCache.txt").write_text("x")
        with self.assertRaisesRegex(ValueError, "not inside"):
            flat.repair(flat.status("clang 18")["operations"], lambda: self.fail("no build"))
        self.assertTrue((self.build / "CMakeCache.txt").exists())

    def test_install_record_is_whole(self):
        m = self.install.record({"engine": "e"}, datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc))
        self.assertEqual(json.loads((self.data / "install.json").read_text()), m)
        self.assertEqual((m["schema"], m["prepared_at"], m["fingerprints"]), (1, "2026-12-01T00:00:00Z", {"engine": "e"}))
        self.assertEqual(set(m), {"schema", "components", "commit", "fingerprints", "prepared_at"})
        self.assertFalse(list(self.data.glob("*.tmp")))
        (self.data / "install.json").write_text("{broken")
        self.assertIsNone(self.install.manifest())  # a damaged record counts as none: everything is checked again

    def test_status_and_repair_commands(self):
        env = {k: v for k, v in os.environ.items() if k not in ("RESTREET_HOME", "RESTREET_BUILD", "RESTREET_EXE", "RESTREET_WGPU")}
        env.update(RESTREET_DATA=str(self.data), HOME=str(self.tmp / "home"))
        run = lambda *a: subprocess.run([sys.executable, str(ROOT / "restreet"), *a], capture_output=True, text=True, env=env, timeout=120)
        lines = [json.loads(l) for l in run("status", "--json").stdout.splitlines()]
        self.assertEqual([e["event"] for e in lines], ["result", "done"])
        r = lines[0]
        self.assertTrue({"installed", "bundled", "operations", "playable", "legacy"} <= set(r))
        self.assertTrue(r["legacy"]); self.assertFalse(r["playable"]); self.assertTrue(r["operations"])
        self.assertIn("Not ready to play", run("status").stdout)
        (self.data / "disc/disc_manifest.tsv").unlink()  # no disc: repair cannot help, setup needs the ISO
        lines = [json.loads(l) for l in run("repair", "--json").stdout.splitlines()]
        self.assertEqual(lines[-2], {"event": "error", "code": "not_set_up", "text": "The game is not set up yet: choose your disc image first."})
        self.assertTrue((self.data / "layers/play").is_dir())
        self.assertEqual({k: v for k, v in tree(self.data).items() if k in self.before}, {k: v for k, v in self.before.items() if k != "disc/disc_manifest.tsv"})

    def test_legacy_install_through_repair_command(self):
        """The import of an old install, by the command: broken regenerable parts go, the build then needs the game's program (not
        in this fixture), and nothing persistent changed, quick saves beside the program included."""
        kept = self.program_folder()
        env = {k: v for k, v in os.environ.items() if k not in ("RESTREET_HOME", "RESTREET_BUILD", "RESTREET_EXE", "RESTREET_WGPU")}
        env.update(RESTREET_DATA=str(self.data), HOME=str(self.tmp / "home"))
        p = subprocess.run([sys.executable, str(ROOT / "restreet"), "repair", "--json"], capture_output=True, text=True, env=env, timeout=120)
        lines = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual((lines[-2]["event"], lines[-2]["code"], lines[-1]), ("error", "not_set_up", {"event": "done", "ok": False}), p.stdout)
        self.assertFalse((self.data / "layers/play").exists()); self.assertFalse((self.build / "generated").exists())
        self.assertFalse((self.build / "game/CMakeCache.txt").exists())
        self.assertEqual({k: v for k, v in tree(self.data).items() if k in self.before}, self.before)
        self.assertEqual({rel: (self.build / "game" / rel).read_bytes() for rel in kept}, kept)
        self.assertFalse((self.data / "install.json").exists())  # only a successful build writes it

    def test_protocol_documents_status(self):
        doc = (ROOT / "docs/json-protocol.md").read_text()
        for word in ("`status`", "`repair`", "`lock export", "id_changes", "operations", "playable", "legacy"):
            self.assertIn(word, doc)


if __name__ == "__main__":
    unittest.main()
