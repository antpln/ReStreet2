"""Rebuild decisions, one test per kind of change: a fake source and data folder are prepared and recorded, one kind of
file changes, and `status` must ask for exactly the matching operation. The real repository and data folder are never touched."""
import json, shutil, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import install_state, mod_cache, restreet_play  # noqa: E402

TOOLCHAIN = "clang version 18.1.8\n-DCMAKE_CXX_COMPILER=clang++\n-ffp-contract=off\npch=ON"


class Decisions(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); t = Path(self.td.name)
        self.root, self.data = t / "src", t / "data"
        files = {"versions.json": (ROOT / "versions.json").read_text(), "game/discs.json": (ROOT / "game/discs.json").read_text(),
                 "game/entries.txt": "0x100000\n", "game/code-edits.json": "{}", "game/hooks.inc": "// hooks\n", "tools/game_edits.py": "# edits\n",
                 "engine/CMakeLists.txt": "project(x)\n", "engine/runtime/src/system.cpp": "int a;\n", "engine/recomp/r.cpp": "int r;\n",
                 "engine/tests/t.cpp": "int t;\n", "engine/third_party/lib.h": "", "engine/tools/ps2_disc_toolkit/cli.py": "",
                 "launcher/src-tauri/src/commands.rs": "fn a() {}\n", "launcher/ui/app.js": "", "docs/sdk.md": "# SDK\n", "docs/how-it-works.md": "",
                 "tools/sdk.py": "# sdk\n", "tools/sdk_player.py": "# player tool\n", "tools/restreet_lobby.py": "",
                 "tools/apt/make_fe_override_layer.py": "", "tools/apt/movie.py": "", "tools/title_art.py": ""}
        files.update({f"tools/{m}.py": f"# {m}\n" for m in mod_cache.MODULES})
        files.update({f"tools/apt/edits/{s.name}": f"# {s.name}\n" for screens in restreet_play.LAYERS.values() for _, s in screens})
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True); (self.root / rel).write_text(text)
        build = self.data / "build"
        for rel, data in {"disc/disc_manifest.tsv": b"# disc\n", "disc/layer0/SLES_537.97": b"\x7fELF game", "build/tools/eerecomp" + (".exe" if sys.platform == "win32" else ""): b"translator",
                          "build/game/ps2run": b"program"}.items():
            (self.data / rel).parent.mkdir(parents=True, exist_ok=True); (self.data / rel).write_bytes(data)
        self.install = install_state.Install(self.root, self.data, build, self.data / "disc", build / "game/ps2run")
        self.prepare()
        for name, ver in (("a", "1.0"), ("b", "2.0")):
            (self.data / "mods" / name).mkdir(parents=True)
            (self.data / "mods" / name / "mod.json").write_text(json.dumps({"name": name, "version": ver, "priority": 1}))
            (self.data / "mods" / name / "content.json").write_text("{}")
        install_state.write_lock(self.root, self.data)
        mod_cache.record(self.data / "cache/mods", mod_cache.fingerprint(self.root / "tools"))  # the mods were converted at a start
        self.assertEqual(self.ops(), [])

    def tearDown(self):
        self.td.cleanup()

    def prepare(self, toolchain=TOOLCHAIN):
        """What restreet build and play leave: the translation stamp, the menu layers' stamps, then install.json."""
        stamp = self.install.stamp; stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(install_state.translation_fingerprint(self.install.eerecomp, self.install.elf(), self.root))
        for kind, want in install_state.layer_stamps(self.install.disc, self.root).items():
            (self.data / "layers" / kind).mkdir(parents=True, exist_ok=True); (self.data / "layers" / kind / "stamp").write_text(want)
        self.install.record(self.install.fingerprints(toolchain))

    def ops(self, toolchain=TOOLCHAIN):
        r = self.install.status(toolchain)
        self.assertTrue(r["playable"])
        return sorted((o["op"], o["component"]) for o in r["operations"])

    def edit(self, rel, text="// changed\n"):
        with (self.root / rel).open("a") as f: f.write(text)

    def test_launcher_update_needs_no_rebuild(self):
        self.edit("launcher/src-tauri/src/commands.rs"); self.edit("launcher/ui/app.js")
        (self.root / "versions.json").write_text((self.root / "versions.json").read_text().replace('"launcher": "0.1.0"', '"launcher": "0.2.0"'))
        self.assertEqual(self.ops(), [])

    def test_sdk_docs_and_authoring_tools_need_no_rebuild(self):
        for rel in ("docs/sdk.md", "docs/how-it-works.md", "tools/sdk.py", "tools/sdk_player.py", "tools/restreet_lobby.py",
                    "engine/tests/t.cpp", "engine/tools/ps2_disc_toolkit/cli.py", "engine/third_party/lib.h"):
            self.edit(rel)
        self.assertEqual(self.ops(), [])

    def test_mod_version_change_rebuilds_that_mod_only(self):
        (self.data / "mods/a/mod.json").write_text(json.dumps({"name": "a", "version": "1.1", "priority": 1}))
        self.assertEqual(self.ops(), [("rebuild_mod", "mods/a")])
        (self.data / "mods/b/content.json").write_text('{"players": {}}')  # same version, other files
        self.assertEqual(self.ops(), [("rebuild_mod", "mods/a"), ("rebuild_mod", "mods/b")])
        self.assertEqual([o["when"] for o in self.install.status(TOOLCHAIN)["operations"]], ["play", "play"])

    def test_converter_change_invalidates_mod_cache(self):
        self.edit("tools/stadium_model.py", "# a fix\n")
        self.assertEqual(self.ops(), [("reconvert_mods", "mod_converter")])
        self.assertNotEqual(mod_cache.fingerprint(self.root / "tools"), mod_cache.fingerprint(ROOT / "tools"))  # the cache's key: old entries miss
        self.prepare()  # a build converts nothing: still to do
        self.assertEqual(self.ops(), [("reconvert_mods", "mod_converter")])
        cache = mod_cache.Cache.__new__(mod_cache.Cache)  # the next start converts with the new converters
        cache.root, cache.version, cache.hits, cache.misses = self.data / "cache/mods", None, 0, 0
        real = mod_cache.fingerprint
        with mock.patch.object(mod_cache, "fingerprint", lambda folder=None: real(self.root / "tools")):
            cache.convert([b"a model"], lambda: ({"x": b"converted"}, {}))
        self.assertEqual(self.ops(), [])

    def test_menu_integration_change_regenerates_layers(self):
        play_script = restreet_play.LAYERS["play"][0][1].name
        self.edit(f"tools/apt/edits/{play_script}", "# new menu\n")
        self.assertEqual(self.ops(), [("regenerate_layers", "menu_layers/play"), ("regenerate_layers", "menu_layers/setup")])  # edits run one another
        self.edit("tools/title_art.py")
        self.assertEqual(self.ops()[0][0], "regenerate_layers")

    def test_engine_change_compiles(self):
        self.edit("engine/runtime/src/system.cpp")
        self.assertEqual(self.ops(), [("compile", "engine")])
        self.prepare()
        self.edit("engine/CMakeLists.txt")
        self.assertEqual(self.ops(), [("compile", "engine")])

    def test_translation_change_retranslates(self):
        for rel in ("game/hooks.inc", "tools/game_edits.py"):
            self.edit(rel)
            self.assertEqual(self.ops(), [("compile", "translation"), ("translate", "translation")])
            self.prepare()
        (self.install.eerecomp).write_bytes(b"a new translator")
        self.assertEqual(self.ops(), [("compile", "translation"), ("translate", "translation")])

    def test_build_stopped_between_translating_and_compiling(self):
        """The new stamp is there and the program is still the old code's: status must not say nothing is left to do."""
        self.edit("game/hooks.inc")
        self.install.stamp.write_text(install_state.translation_fingerprint(self.install.eerecomp, self.install.elf(), self.root))
        self.assertEqual(self.ops(), [("compile", "translation")])
        self.prepare()
        self.assertEqual(self.ops(), [])

    def test_damaged_lockfile_entries_are_left_out(self):
        (self.data / "restreet.lock.json").write_text('{"mods": {"a": "1.0", "b": null}}')
        self.assertEqual(self.ops(), [])
        self.assertEqual(set(install_state.write_lock(self.root, self.data)["mods"]), {"a", "b"})

    def test_toolchain_change_compiles(self):
        self.assertEqual(self.ops(TOOLCHAIN.replace("18.1.8", "19.1.0")), [("compile", "toolchain")])
        self.assertEqual(self.ops(TOOLCHAIN.replace("pch=ON", "pch=OFF")), [("compile", "toolchain")])

    def test_real_toolchain_identity(self):
        """Through toolchain_identity itself: the processor's flags, CMake's options and the pinned downloads are all in it."""
        import host_cpu, toolchain
        self.prepare(None)
        self.assertEqual(self.ops(None), [])
        identity = install_state.toolchain_identity(self.install.build, self.root)
        for part in ("-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", "-DPS2_WGPU_DIR=", "-DPS2_GAME_PCH=", "-DCMAKE_CXX_FLAGS="):
            self.assertIn(part, identity)
        with mock.patch.object(host_cpu, "flags", lambda: "-ffp-contract=off -mavx512f "):
            self.assertEqual(self.ops(None), [("compile", "toolchain")])
        with mock.patch.object(toolchain, "SDL_VERSION", "2.99.0"):
            self.assertEqual(self.ops(None), [("compile", "toolchain")])
        (self.root / "engine/scripts").mkdir(parents=True); (self.root / "engine/scripts/fetch_wgpu.sh").write_text("pinned=v30.0.0.1\n")
        self.assertEqual(self.ops(None), [("compile", "toolchain")])

    def test_missing_outputs_are_repaired_and_the_disc_reused(self):
        shutil.rmtree(self.data / "build/generated")
        self.assertEqual(sorted((o["op"], o["component"]) for o in self.install.status(TOOLCHAIN)["operations"]),
                         [("compile", "translation"), ("repair", "translation")])
        (self.data / "build/game/ps2run").unlink()
        r = self.install.status(TOOLCHAIN)
        self.assertFalse(r["playable"]); self.assertNotIn("extract_disc", [o["op"] for o in r["operations"]])
        (self.data / "disc/disc_manifest.tsv").unlink()
        self.assertIn(("extract_disc", "disc", "setup"), [(o["op"], o["component"], o["when"]) for o in self.install.status(TOOLCHAIN)["operations"]])


if __name__ == "__main__":
    unittest.main()
