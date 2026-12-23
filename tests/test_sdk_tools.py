"""Public mod creation workflows using only generated data."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import mod_cache
import mod_model
import mod_releases
import paths
import restreet_mods
import rig
import sdk
import sdk_pack
import sdk_player
import sdk_stadium
import ssh_decode
import ssh_pack
import stadium_model
from tests import fake_skeleton


class DevTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key, path in (("HOME", self.root), ("DISC", self.root / "disc")):
            patch = mock.patch.object(paths, key, path)
            patch.start()
            self.addCleanup(patch.stop)

    def cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertFalse(sdk.main(list(map(str, args))))
        return json.loads(buf.getvalue())

    def test_import_fit_roundtrip(self):
        body = self.root / "in.glb"
        target = self.root / "out.glb"
        atlas = self.root / "atlas.png"
        bones = fake_skeleton.bones()
        with mock.patch.object(rig, "load", return_value=bones):
            sdk.block_player(body)
            mapping = self.cli("import", "player", body, "--bones")
            self.assertEqual(mapping["bones"]["upper_arm.L"], "upper_arm.L")
            config = self.root / "fit.json"
            config.write_text(json.dumps({**mapping, "real_height": 1.65}))
            report = self.cli("import", "player", body, target, "--atlas", atlas, "--config", config)
        self.assertTrue(30 <= report["height"] <= 120)
        self.assertLessEqual(report["bones"], 14)
        self.assertLessEqual(report["weightings"], 30)
        parts, texture, bind = mod_model.read_glb(target)
        mod_model.check_bind(bind, bones, mod_model.used_joints(parts))
        with Image.open(atlas) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertEqual(image.tobytes(), texture.tobytes())
        with self.assertRaisesRegex(ValueError, "joint mapping"):
            sdk_player.Character(body, {"bones": {"unknown": "spine"}})
        with self.assertRaisesRegex(ValueError, "different"):
            sdk.main(["import", "player", str(body), str(body)])

    def test_gltf_local_assets_and_cycles(self):
        path = self.root / "source.gltf"
        path.write_text(json.dumps({"buffers": [{"uri": "../outside.bin"}]}))
        with self.assertRaisesRegex(ValueError, "inside"):
            sdk_stadium.load(path)
        path.write_text(json.dumps({"nodes": [{"children": [0]}]}))
        with self.assertRaisesRegex(ValueError, "cycle"):
            sdk_stadium.load(path)

    def test_import_mistakes_name_the_file_and_the_field(self):
        import struct

        body = self.root / "in.glb"
        with mock.patch.object(rig, "load", return_value=fake_skeleton.bones()):
            sdk.block_player(body)
        raw = body.read_bytes()
        (n,) = struct.unpack_from("<I", raw, 12)
        blob = raw[28 + n:]

        def broken(change, data=blob):
            g = json.loads(raw[20:20 + n])
            change(g, g["meshes"][0]["primitives"][0])
            text = json.dumps(g).encode()
            body.write_bytes(b"glTF" + struct.pack("<III", 2, 28 + len(text) + len(data), len(text)) + b"JSON" + text
                             + struct.pack("<I", len(data)) + b"BIN\0" + data)

        for change, words in [
            (lambda g, p: p.update(mode=5), "triangle strip"),
            (lambda g, p: p["attributes"].pop("POSITION"), "no POSITION"),
            (lambda g, p: p["attributes"].pop("JOINTS_0"), "no JOINTS_0"),
            (lambda g, p: p["attributes"].update(POSITION=999), r"accessors\[999\]"),
            (lambda g, p: g["accessors"][p["indices"]].update(count=4), "multiple of 3"),
            (lambda g, p: g["textures"][0].pop("source"), "no picture"),
            (lambda g, p: g["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"].update(texCoord=1), "second UV map"),
            (lambda g, p: g.update(extensionsRequired=["KHR_draco_mesh_compression"]), "compression off"),
        ]:
            broken(change)
            with self.subTest(words), self.assertRaisesRegex(ValueError, f"^in.glb: .*{words}"):
                sdk_player.Character(body)
        broken(lambda g, p: None, b"")  # NumPy would read stray memory here
        with self.assertRaisesRegex(ValueError, "in.glb: .*missing from the file"):
            sdk_player.Character(body)
        body.write_bytes(raw[:-100])
        with self.assertRaisesRegex(ValueError, "in.glb: the file is cut short"):
            sdk_stadium.load(body)
        body.write_bytes(raw)
        for config, words in [({"real_heigth": 1.7}, "did you mean 'real_height'"), ({"bones": {"head": "hed"}}, "did you mean 'head'"),
                              ({"bones": {"heed": "head"}}, "did you mean 'head'"), ({"atlas_boost": {"Fase": 2}}, "no used material 'Fase'")]:
            with self.subTest(words), self.assertRaisesRegex(ValueError, words):
                sdk_player.Character(body, config)

    def test_failed_new_leaves_nothing_in_the_way(self):
        args = ["new", "model", "again", "--into", str(self.root / "mods")]
        with mock.patch.object(sdk, "block_player", side_effect=SystemExit("no game yet")), self.assertRaises(SystemExit):
            sdk.main(args)
        self.assertFalse((self.root / "mods/again").exists())
        with mock.patch.object(rig, "load", return_value=fake_skeleton.bones()), contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(sdk.main(args))
            with self.assertRaisesRegex(SystemExit, "exists already"):
                sdk.main(args)
        self.assertTrue((self.root / "mods/again/mod.json").is_file())

    def plain(self, *args, without=()):
        """The SDK in a process of its own with an empty data folder, as if the packages in `without` were not installed."""
        code = (f"import runpy, sys; sys.modules.update(dict.fromkeys({list(without)!r})); "
                "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
        script = Path(sdk.__file__)
        return subprocess.run([sys.executable, "-B", "-c", code, str(script), *map(str, args)], cwd=self.root, capture_output=True,
                              text=True, env=dict(os.environ, RESTREET_DATA=str(self.root / "empty")), timeout=60)

    def test_json_commands_always_print_a_report(self):
        folder = self.root / "demo"
        folder.mkdir()
        (folder / "mod.json").write_text("{}")
        # Port 9 refuses at once: the release list cannot be fetched.
        offline = mock.patch.dict(os.environ, RESTREET_GITHUB_BASE="http://127.0.0.1:9")
        offline.start()
        self.addCleanup(offline.stop)
        for args, words in [(("check", folder, "--target", "v9.9.9"), ""), (("check", folder), "setup"), (("check",), "setup"), (("check", folder, "--installed"), "setup"),
                            (("check", folder / "none", "--target", "bundled"), "mod.json")]:
            with self.subTest(args):
                run = self.plain(*args, "--json")
                report = json.loads(run.stdout)
                self.assertEqual(run.returncode, 1)
                self.assertEqual((report["packs"], report["warnings"], report["metrics"]), ([], [], {}))
                self.assertIn(words, report["errors"][0])

    def test_bad_json_names_its_file(self):
        folder = self.root / "demo"
        folder.mkdir()
        good = {"mod.json": json.dumps({"name": "Demo", "version": "1", "priority": 0}), "distribution.json": '{"source": ["mod.json"]}'}
        for name in good:
            for raw, words in [(b'{"a": 1,\n oops}', "line 2, column 2"), (b"\xff", "UTF-8")]:
                for other, text in good.items():
                    (folder / other).write_text(text)
                (folder / name).write_bytes(raw)
                with self.subTest(name + words), self.assertRaisesRegex(ValueError, f"^{name}: .*{words}"):
                    sdk_pack.pack(folder, mode="source", output=self.root / "demo.zip", dry_run=True)
        config = self.root / "fit.json"
        for text, words in [("{oops", "line 1, column 2"), ('{"rotate": 90}', "did you mean 'rotate_y'")]:
            config.write_text(text)
            with self.subTest(text), self.assertRaisesRegex(ValueError, f"fit.json: .*{words}"):
                sdk.main(["import", "player", "in.glb", "out.glb", "--config", str(config)])

    def test_missing_packages_say_what_to_install(self):
        folder = self.root / "demo"
        folder.mkdir()
        (folder / "mod.json").write_text(json.dumps({"name": "Demo", "version": "1", "priority": 0}))
        (folder / "art.png").write_bytes(b"x")
        (folder / "distribution.json").write_text('{"source": ["mod.json"]}')
        self.assertEqual(self.plain("pack", folder, "--source", "--dry-run", without=("numpy", "PIL")).returncode, 0)
        body = self.root / "in.glb"
        body.write_bytes(b"")
        script = Path(sdk.__file__).resolve().parents[1] / "examples/harbour/setup.py"
        for args in [("new", "stadium", "a", "--into", self.root), ("new", "team", "b", "--into", self.root), ("import", "player", body, "o.glb"),
                     ("import", "stadium", body, "o.glb"), ("preview", body, "--out", "p.png"), ("shot", folder, "--out", "s"),
                     ("picture", folder, "abc"), ("tidy-textures", folder)]:
            with self.subTest(args):
                run = self.plain(*args, without=("numpy", "PIL"))
                self.assertEqual((run.returncode, run.stdout), (1, ""))
                self.assertRegex(run.stderr, r"^sdk: .*(NumPy|Pillow).*pip install numpy pillow")
                self.assertNotIn("Traceback", run.stderr)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name in "ab"], [])
        for error, words in [(ModuleNotFoundError("x", name="numpy"), "pip install"),
                             (subprocess.CalledProcessError(3, [sys.executable, "/a/make_layer.py", "--long"]), "^make_layer.py failed")]:
            out = io.StringIO()
            with mock.patch.object(sdk, "play_layer", side_effect=error), contextlib.redirect_stdout(out):
                self.assertEqual(sdk.main(["check", str(folder), "--json"]), 1)
            self.assertRegex(json.loads(out.getvalue())["errors"][0], words)
        with mock.patch.object(sdk, "play_layer", side_effect=ModuleNotFoundError("x", name="our_typo")), self.assertRaises(ImportError):
            sdk.main(["check", str(folder), "--json"])
        code = f"import runpy, sys; sys.modules['PIL'] = None; runpy.run_path({str(script)!r}, run_name='__main__')"
        run = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 1)
        self.assertRegex(run.stderr, "^setup.py needs Pillow: .*pip install pillow")

    def test_match_camera_tracks(self):
        import struct
        import disc_layer
        import mod_camera
        import refpack

        def key(distance):
            return struct.pack("<IIIf", 0x056B6EAB, 0, 0, distance)

        def pack(track):
            archive = disc_layer.big_pack({"SampleCt.bin": track, "frontend.bin": key(10)})
            inner = disc_layer.big_pack({"first": b"unchanged", "cameras.viv": refpack.encode(archive)})
            return disc_layer.big_pack({"initstay.big": refpack.encode(inner)})

        def read(data, name):
            return {n: data[a:a + size] for n, a, size in disc_layer.big_index(data)}[name]

        def profile(name, side, distance, pitch=0.4, fov=0.8):
            # Synthetic data including an event and the initial pose after the tracking subject list.
            label = b"SideCamera" if side else b"EndCamera"
            buf = bytearray(104 + 164)
            struct.pack_into("<II", buf, 0, 768, mod_camera.key(name))
            buf[104:104+len(label)] = label
            struct.pack_into("<ff", buf, 104 + 116, fov, fov)
            struct.pack_into("<I", buf, 104 + 156, 1)
            buf += struct.pack("<II", 10, 2) + key(distance) + struct.pack("<IIIf", 0xE06B1800, 0, 0, pitch)
            count = 1 if side else 2
            buf += struct.pack("<4I", 0, 0, 513, count) + bytes(52 + 20 * count)
            return buf + struct.pack("<fff", distance, pitch, pitch) + bytes(32)

        def track(side, end, pitch=0.4, fov=0.8):
            return (profile("SideGamebreakerHome", True, 50)
                    + b"".join(profile(name, True, side) for name in mod_camera.PROFILES["side"])
                    + b"".join(profile(name, False, end, pitch, fov) for name in mod_camera.PROFILES["end"]))

        source = pack(track(-500, 300))
        reports = list(mod_camera.describe(source))
        self.assertEqual(len(reports), 5)
        self.assertEqual(reports[0]["events"], [10])
        self.assertEqual(reports[0]["distance_m"], 12.7)
        self.assertEqual(reports[-1]["profile"], "CloseEndCameraGame")
        for settings, expected in [
            ({"side": {"distance_scale": 1.5}}, track(-750, 300)),
            ({"end": {"distance_scale": 0.75, "pitch": 30, "fov": 60}}, track(-500, 225, np.pi / 6, mod_camera.game_fov(60))),
        ]:
            result = mod_camera.camera_archive(source, settings)
            inner = refpack.decode(read(result, "initstay.big"))
            self.assertEqual(read(inner, "first"), b"unchanged")
            archive = refpack.decode(read(inner, "cameras.viv"))
            self.assertEqual(read(archive, "SampleCt.bin"), expected)
            self.assertEqual(read(archive, "frontend.bin"), key(10))
        with self.assertRaisesRegex(ValueError, "layout"):
            mod_camera.camera_archive(pack(b"unknown"), {"side": {"distance_scale": 1}})

    def test_match_camera_settings(self):
        import mod_content

        with mock.patch.object(mod_content.game_db, "GameDB"):
            content = mod_content.Content(mock.Mock(base=self.root))
        for scale in [True, -1, 0, 3, "near", float("nan")]:
            with self.assertRaisesRegex(ValueError, "distance_scale"):
                content.apply("test", {"cameras": {"side": {"distance_scale": scale}}})
        settings = {"cameras": {"side": {"distance_scale": 1.2}}}
        content.apply("wide", settings)
        with self.assertRaisesRegex(ValueError, "already sets"):
            content.apply("other", settings)

    def test_render_camera_settings(self):
        import mod_content

        self.assertEqual(mod_content.camera_patches({}), [])
        with self.assertRaisesRegex(ValueError, "reserved"):
            mod_content.memory_lines([{"address": "0x8f300", "value": 7}])
        for bad in [{}, {"offset": [1, 2]}, {"offset": [0, 0, 0]}, {"offset": [1, 2, 3], "target": [0, 0, 0]},
                    {"offset": [1, 2, 3], "fov": True}, {"offset": [1, 2, 3], "roll": float("nan")},
                    {"eye": [1, 2, 3], "target": [1, 2, 3]}, {"offset": [1, float("inf"), 0]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mod_content.stadium_camera(bad, None)
        fixed = mod_content.stadium_camera({"eye": [1, 3, 4], "target": [0, 0, 0], "roll": -15, "fov": 60}, None)
        self.assertEqual(fixed[0], 1)
        np.testing.assert_allclose(fixed[1:4], np.array([-1, 3, 4]) * stadium_model.INCHES)
        self.assertAlmostEqual(fixed[-1], -np.pi / 12)
        self.assertAlmostEqual(np.tan(fixed[-2] / 2), 4 / 3 * np.tan(np.pi / 6))
        overhead = mod_content.stadium_camera({"offset": [0, 23, 0]}, None)
        self.assertEqual(overhead[0], 2)
        self.assertGreater(overhead[3], 0)

    def test_blender_cameras_and_collision(self):
        # A visible untextured triangle, an invisible copy and two cameras under a parent.
        path = self.root / "court.gltf"
        points = np.array([[-1, -1, 0], [1, -1, 0], [0, 1, 0]], dtype="<f4")
        (self.root / "mesh.bin").write_bytes(points.tobytes())
        doc = {
            "buffers": [{"uri": "mesh.bin", "byteLength": points.nbytes}],
            "bufferViews": [{"buffer": 0, "byteLength": points.nbytes}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "nodes": [
                {"translation": [2, 0, 0], "children": [1, 2, 3, 4]},
                {"mesh": 0},
                {"name": "wall:7.001", "mesh": 0},
                {"name": "Stand", "camera": 0, "translation": [0, 0, 4], "rotation": [0, 0, 1, 0]},
                {"name": "Map", "camera": 1, "translation": [0, 0, 4]},
            ],
            "cameras": [
                {"type": "perspective", "perspective": {"yfov": 1, "znear": 0.1}},
                {"type": "orthographic", "orthographic": {"xmag": 4, "ymag": 2, "znear": 0, "zfar": 10}},
            ],
        }
        path.write_text(json.dumps(doc))
        out = self.root / "court.glb"
        report = self.cli("import", "stadium", path, out, "--center", 2, 0, 0, "--scale", 2, "--rotate-y", 90, "--mirror-x")
        self.assertCountEqual(report["cameras"], ["Stand", "Map"])
        self.assertEqual((report["triangles"], report["wall_triangles"]), (1, 1))
        scene = sdk_stadium.load(out)
        np.testing.assert_allclose(scene.cameras["Stand"].eye, [-8, 0, 0], atol=1e-6)
        np.testing.assert_allclose(scene.cameras["Stand"].up, [0, -1, 0])
        import mod_content
        view = mod_content.stadium_camera("Stand", out)
        self.assertAlmostEqual(view[1], 8 * stadium_model.INCHES)
        self.assertAlmostEqual(abs(view[-1]), np.pi)
        with self.assertRaisesRegex(ValueError, "perspective"):
            mod_content.stadium_camera("Map", out)
        with self.assertRaisesRegex(ValueError, "unknown camera"):
            mod_content.stadium_camera("Balcony", out)
        self.assertEqual(scene.cameras["Map"].projection["orthographic"]["ymag"], 4)
        for name in report["cameras"]:
            self.cli("preview", out, "--camera", name, "--out", self.root / "image.png")
            with Image.open(self.root / "image.png") as im:
                self.assertEqual(im.getpixel((480, 270)), (255, 255, 255))
        with self.assertRaisesRegex(ValueError, "unknown camera"):
            self.cli("preview", out, "--camera", "missing", "--out", self.root / "x.png")
        with self.assertRaisesRegex(ValueError, "--camera alone"):
            self.cli("preview", out, "--camera", "Map", "--fov", 40, "--out", self.root / "x.png")
        walls = []
        groups = stadium_model.read_groups(out, walls=walls)
        self.assertEqual(list(groups), [None])
        data = stadium_model.wall_data(walls).splitlines()
        self.assertEqual(data[0], b"1")
        self.assertEqual(len(data), 4)
        self.assertTrue(all(line.endswith(b",7") for line in data[1:]))
        self.assertAlmostEqual(float(data[1].split(b",")[2]), 2 * stadium_model.INCHES)
        doc["nodes"][2]["name"] = "wall:oops"
        path.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "wall:0"):
            sdk_stadium.load(path)

    def test_invalid_collision(self):
        with self.assertRaisesRegex(ValueError, "degenerate"):
            stadium_model.wall_data([(7, np.zeros((1, 3, 3)))])
        with self.assertRaisesRegex(ValueError, "156"):
            stadium_model.wall_data([(7, np.zeros((157, 3, 3)))])

    def test_walls_inside_the_court(self):
        # the base's court ends at 100 by 50; its goal recess goes on to 110
        rows = [(-100, 0, 50), (100, 0, 50), (100, 9, 50), (100, 0, -50), (-100, 0, -50), (-100, 9, -50), (110, 0, 10), (110, 0, -10), (110, 9, 10)]
        court = stadium_model.court_size(("3\r\n" + "".join(f"{x},{y},{z},7\r\n" for x, y, z in rows)).encode())
        self.assertEqual(court, (100, 50))

        def side(z, reach=100):
            return (7, np.array([[[-reach, 0, z], [reach, 0, z], [reach, 9, z]]], float))

        self.assertEqual(stadium_model.walls_inside([side(50), side(-50), side(60)], court), 0)
        self.assertEqual(stadium_model.walls_inside([side(30), side(-50)], court), 1)
        self.assertEqual(stadium_model.walls_inside([side(0, 500)], court), 1)  # no corner is inside, the wall is

    def test_stadium_mesh_lighting_movers_and_camera(self):
        s = sdk_stadium.Scene()
        mat = s.material("brick", Image.new("RGB", (16, 16), "white"))
        s.mesh(mat, [(-1, -1, 0), (1, -1, 0), (0, 1, 0)], [(0, 0), (0, 1), (1, 0)], [(0, 1, 2)], (1, 0.25, 0.5))
        s.mover("sign").quad(mat, (3, 0, 0), (1, 0, 0), (0, 1, 0), div=(2, 1))
        self.assertEqual(s.path([(3, 0, 0)]), [[-3, 0, 0]])
        f = self.root / "scene.glb"
        s.save(f)
        groups = stadium_model.read_groups(f)
        self.assertEqual(set(groups), {None, "sign"})
        pos, _, col, idx = next(iter(groups[None].values()))[1][0]
        np.testing.assert_allclose(col[0, :3], [128, 32, 64])
        self.assertEqual(idx.tolist(), [[0, 2, 1]])
        self.assertLess(pos[0, 0], 0)
        out = self.root / "converted.glb"
        metrics = self.cli("import", "stadium", f, out, "--scale", "2", "--mirror-x")
        self.assertEqual(metrics["triangles"], 5)
        self.assertEqual(metrics["movers"], ["sign"])
        self.assertEqual(
            self.cli("preview", out, "--out", self.root / "out.png", "--eye", "0", "0", "4", "--target", "0", "0", "0")[
                "triangles"
            ],
            5,
        )
        with Image.open(self.root / "out.png") as im:
            self.assertEqual(im.getpixel((480, 270)), (255, 63, 127))
        world = sdk_stadium.World(lights=[sdk_stadium.Light((0, 3, 0), (1, 1, 1), 10)])

        def bake():
            return sdk_stadium.bake(world, np.ones((4, 4, 3)), (-1, 0, 1), (2, 0, 0), (0, 0, -2))

        lit = bake()
        world.occluder((-2, 1, -2), (2, 2, 2))
        self.assertTrue(np.all(bake() < lit))

    def test_indexed_faces_preserve_match_order_and_winding(self):
        self.assertEqual(
            mod_model.faces([[1, 2, 3], [6, 7, 8], [3, 2, 4], [3, 2, 5]]), [[1, 2, 3, 4], [6, 7, 8], [3, 2, 5]]
        )
        self.assertEqual(mod_model.faces([[2, 3, 4], [2, 3, 5]]), [[4, 2, 3, 5]])

    def test_cache_changes_and_corruption(self):
        cache = mod_cache.Cache((paths.HOME / "layers/play").resolve())
        cache.root = self.root / "cache"
        make = mock.Mock(return_value=({"body": b"data", "ssh": b"texture"}, {"n": 4}))
        self.assertEqual(cache.convert([b"a", b"b"], make), cache.convert([b"a", b"b"], make))
        make.assert_called_once()
        next(p for p in cache.root.iterdir() if p.name != mod_cache.STAMP).write_bytes(b"partial")
        cache.convert([b"a", b"b"], make)
        cache.convert([b"a", b"c"], make)
        self.assertEqual((cache.hits, cache.misses), (1, 3))

    def test_preview_replacement_preserves_names_and_order(self):
        red = Image.new("RGB", (16, 16), "red")
        blue = Image.new("RGB", (32, 32), "blue")
        data = ssh_pack.build({"venue_99": red, "venue_3": red})
        updated = ssh_pack.add(data, {"venue_99": blue, "venue_101": red})
        self.assertEqual(ssh_pack.names(updated), ["venue_99", "venue_3", "venue_101"])
        self.assertEqual([e["width"] for e in ssh_decode.images(updated)], [32, 16, 16])

    def test_pack_is_explicit_and_checks_the_staged_files(self):
        base = self.root / "base"
        base.mkdir()
        (base / "disc_manifest.tsv").write_text("# test\n")
        folder = self.root / "demo"
        folder.mkdir()
        (folder / "mod.json").write_text(json.dumps({"name": "Example", "version": "1", "priority": 0}))
        (folder / "setup.py").write_text("raise RuntimeError('never run')\n")
        (folder / "local.glb").write_bytes(b"private")
        manifest = folder / "distribution.json"
        out = self.root / "demo.zip"

        def pack(mode="source", dry=False):
            return sdk_pack.pack(folder, mode=mode, output=out, dry_run=dry, base=base)

        with self.assertRaisesRegex(ValueError, "distribution"):
            pack()
        for bad in ["local.glb", "../outside", ".secret", "sub/../../file", "mod.json", "MOD.JSON"]:
            manifest.write_text(json.dumps({"source": ["mod.json", bad]}))
            with self.assertRaises(ValueError):
                pack()
        spec = {"source": ["mod.json", "setup.py"], "ready": ["mod.json"]}
        manifest.write_text(json.dumps(spec))
        self.assertEqual(pack(dry=True)["files"], spec["source"])
        self.assertFalse(out.exists())
        pack()
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.namelist(), ["demo/mod.json", "demo/setup.py"])
        with self.assertRaisesRegex(ValueError, "no files"):
            pack("ready")
        (folder / "content.json").write_text("{}")
        spec["ready"].append("content.json")
        manifest.write_text(json.dumps(spec))
        pack("ready")
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.namelist(), ["demo/content.json", "demo/mod.json"])
        img = folder / "starter.png"
        Image.new("RGB", (8, 8), "blue").save(img)
        sdk_pack.mark_original(folder, img)
        spec["ready"].append("starter.png")
        manifest.write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "repaint"):
            pack("ready")

    def test_tidy_protects_active_pictures_and_unrelated_art(self):
        pack = self.root / "hd"
        textures = pack / "textures"
        textures.mkdir(parents=True)
        active = "a" * 16 + "-2x.png"
        old = "b" * 16 + "-4x-a.png"
        for name in (old, active, "painting.png"):
            (textures / name).write_bytes(b"test")
        (textures / "textures_index.tsv").write_text(f"{'a' * 16}\t4\t4\t0\t4\t{active}\n")
        record = textures / "sources.json"
        record.write_text("{}")
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.cli("tidy-textures", pack, "--apply")
        record.write_text(json.dumps({active: "hash"}))
        self.assertEqual(self.cli("tidy-textures", pack), {"files": [old], "backup": None})
        self.assertTrue((textures / old).exists())
        result = self.cli("tidy-textures", pack, "--apply")
        self.assertEqual((Path(result["backup"]) / old).read_bytes(), b"test")
        self.assertFalse((textures / old).exists())
        self.assertTrue((textures / active).exists() and (textures / "painting.png").exists())

    def test_schema_matches_runtime_constraints(self):
        props = self.cli("schema")["properties"]
        team = props["teams"]["additionalProperties"]["properties"]
        self.assertEqual(team["rating"]["minimum"], 1)
        self.assertEqual(team["bench"]["type"], "array")
        self.assertEqual(props["players"]["additionalProperties"]["not"]["required"], ["model", "shirt"])
        self.assertEqual(len(props["stadiums"]["additionalProperties"]["oneOf"]), 2)

    def test_scenario_verification(self):
        log = """[peek] 00537C90: 00000001
[venue] 2E3368: pack venue 101 chosen, stored as 1
[discread] frame 7700 sector 900 count 32
[ee] stopped after 9200 frames, 123 cycles: frame limit reached"""
        self.assertTrue(all(sdk.evidence(log, 9200, {"id": 101}, 905, True).values()))
        self.assertFalse(sdk.evidence(log, 9200, {"id": 102}, 905, True)["venue_selected"])
        self.assertFalse(sdk.evidence(log, 9200, {"id": 101}, 932)["archive_read"])
        self.assertFalse(sdk.evidence(log, 9201)["complete"])
        self.assertFalse(sdk.evidence(log.replace("00000001", "00000002"), 9200)["match"])
        self.assertFalse(sdk.evidence("", 9200)["match"])
        plan = self.root / "scenario.json"
        presses, start, _, fast = sdk.route(["one", "two"], "one", None)
        self.assertTrue(fast)
        friendly, first, menu, fast = sdk.route(["one", "two"], "one", None, venue_steps=4)
        self.assertEqual(sum(":right:" in p for p in friendly), 4)
        self.assertTrue(fast and menu[-1] < first)
        plan.write_text(json.dumps({"press": friendly, "start": first, "skip_intro": fast}))
        self.assertEqual(sdk.route([], None, plan), (friendly, first, [], True))
        plan.write_text(json.dumps({"press": presses, "start": start}))
        self.assertEqual(sdk.route([], None, plan), (presses, start, [], False))
        plan.write_text('{"press": ["x"], "start": 10}')
        with self.assertRaisesRegex(ValueError, "scenario"):
            sdk.route([], None, plan)

    def test_friendly_starts_on_amsterdam_with_unlocked_venues_first(self):
        db = mock.Mock()
        db.table.return_value.rows = [{1: 103, 15: 1, 18: 14}, {1: 9, 15: 1, 18: 1},
                                      {1: 3, 15: 1, 18: 0}, {1: 0, 15: 1, 18: 4}, {1: 4, 15: 0, 18: 3}]
        db.get.side_effect = lambda table, row, field: 100 if row[1] == 9 else 0
        self.assertEqual(sdk.venue_steps(db, 103, "added"), 1)
        self.assertEqual(sdk.venue_steps(db, 3, "marseill"), -1)
        presses, *_ = sdk.route([], None, None, venue_steps=-1)
        self.assertIn("5060:left:12", presses)
        with self.assertRaisesRegex(ValueError, "locked"):
            sdk.venue_steps(db, 9, "locked")

    def test_selected_pack_order_and_version(self):
        mods = []
        for name, priority in (("alpha", 2), ("beta", 1)):
            path = self.root / name
            path.mkdir()
            (path / "content.json").write_text("{}")
            (path / "mod.json").write_text(json.dumps({"name": name, "priority": priority, "version": "1", "sdk": 2}))
            mods.append(path)
        report = restreet_mods.check(self.root, None, selected=mods)
        self.assertEqual([p["name"] for p in report["packs"]], ["beta", "alpha"])
        self.assertTrue(restreet_mods.check(self.root, None, selected=[self.root / "missing"])["errors"])
        (mods[0] / "mod.json").write_text('{"name":"old","priority":1,"version":"1","sdk":999}')
        self.assertIn("sdk", restreet_mods.check(self.root, None, selected=mods)["errors"][0])


class NewModRange(unittest.TestCase):
    """`sdk new` writes ranges, not exact versions: a mod made with one patch keeps loading on the next (docs/versioning.md)."""

    def test_range_accepts_later_patches_only(self):
        import semver
        self.assertEqual(mod_releases.compatible_range("0.1.0"), ">=0.1.0 <0.2.0")
        self.assertEqual(mod_releases.compatible_range("0.1.1"), ">=0.1.1 <0.2.0")
        self.assertEqual(mod_releases.compatible_range("1.4.2"), ">=1.4.2 <2.0.0")
        r = mod_releases.compatible_range("0.1.0")
        self.assertTrue(semver.satisfies("0.1.1", r))
        self.assertFalse(semver.satisfies("0.2.0", r))
        self.assertFalse(semver.satisfies("0.0.9", r))
