import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import plain_tests  # noqa: E402
import ssh_decode  # noqa: E402
import stadium_model  # noqa: E402
from PIL import Image  # noqa: E402


refused = lambda why: unittest.TestCase().assertRaisesRegex(ValueError, why)


def sizes(images):
    blob = stadium_model.textures(set(images) | {"zzzz"}, images)
    return {i["name"]: (i["width"], i["height"]) for i in ssh_decode.images(blob)}


def test_ground_keeps_the_games_size():
    assert sizes({"aaaa": Image.new("RGBA", (1024, 512), (90, 80, 70, 255))})["aaaa"] == (1024, 512)


def test_sides_round_to_powers_of_two_up_to_1024():
    got = sizes({"aaaa": Image.new("RGBA", (2048, 300), (1, 2, 3, 255)), "aaab": Image.new("RGBA", (200, 100), (1, 2, 3, 255))})
    assert got["aaaa"] == (1024, 256) and got["aaab"] == (256, 128)


def test_pixel_art_still_enlarged_and_unused_shapes_tiny():
    got = sizes({"aaaa": Image.new("RGBA", (16, 16), (1, 2, 3, 255))})
    assert got["aaaa"] == (64, 64) and got["zzzz"] == (16, 16)


def _frame(name):
    import disc_layer, refpack
    disc = Path.home() / f".local/share/restreet/disc/layer0/DATA/STADIUM/{name}.BIG"
    if not disc.is_file():
        raise unittest.SkipTest("needs the extracted disc")
    b = disc.read_bytes(); (_, at, size), = disc_layer.big_index(b)
    inner = b[at:at + size]
    return inner if inner[:4] in (b"BIGF", b"BIG4") else refpack.decode(inner)


def test_rio_frame_keeps_morph_geometry(tmp_path):
    """Rio's animated zones point into their own vertex data; the builder keeps it and still draws only the scene."""
    import disc_layer, glb, eagl_model
    s = glb.Scene().material("floor", Image.new("RGBA", (64, 64), (90, 90, 90, 255)))
    s.quad("floor", (-20, 0, 6), (20, 0, 6), (20, 0, -6), (-20, 0, -6), repeat=(4, 2))
    s.save(tmp_path / "s.glb")
    out = stadium_model.package(_frame("BRAZIL"), tmp_path / "s.glb", {})
    files = {n: out[o:o + k] for n, o, k in disc_layer.big_index(out)}
    piece = eagl_model.Piece(files["pitch.ord"], files["pitch.orl"])
    drawn = [h for h in stadium_model.lists(piece)]
    assert drawn and ssh_decode.images(files["pitch.ssh"])


def test_set_path_keeps_the_rest_byte_for_byte():
    text = "2\r\nZone_a,1\r\nPATH0\r\nNum_Locators,2\r\nLoopType,0\r\nLocator0\r\nVelocity,-1,0,0\r\nPos,0,0,0\r\nWait,1\r\nLocator1\r\nVelocity,1,0,0\r\nPos,5,0,0\r\nWait,2\r\n4\r\nPLANE0\r\nSize,1,1\r\n"
    out = stadium_model.set_path(text, "Zone_a", [(0, 0, 0), (0, 0, 100), (50, 0, 100)], 10.0, [1, 2, 3])
    assert out.startswith("2\r\nZone_a,1\r\nPATH0\r\nNum_Locators,3\r\nLoopType,0\r\nLocator0\r\n")
    assert out.endswith("Wait,3\r\n4\r\nPLANE0\r\nSize,1,1\r\n")
    assert "Velocity,0,0,10\r\nPos,0,0,100" in out                    # velocity points along the stretch that arrives there
    assert stadium_model.set_path(text, "Zone_a", [(0, 0, 0), (5, 0, 0)], 1.0, [1, 2]) == text


def test_movers_go_in_the_frames_moving_zones(tmp_path):
    """A GLB node mover:NAME is drawn in a moving zone of the frame, with its path written to moving_geo.dat."""
    import disc_layer, glb, eagl_model
    s = glb.Scene().material("floor", Image.new("RGBA", (64, 64), (90, 90, 90, 255))).material("box", Image.new("RGBA", (16, 16), (200, 0, 0, 255)))
    s.quad("floor", (-20, 0, 9), (20, 0, 9), (20, 0, -9), (-20, 0, -9), repeat=(4, 2))
    s.mover("van").box("box", (20, 0, -1), (22, 2, 1))
    s.save(tmp_path / "s.glb")
    frame = _frame("WESTWAY")
    with refused("without a path"):
        stadium_model.package(frame, tmp_path / "s.glb", {})
    with refused("does not have"):
        stadium_model.package(frame, tmp_path / "s.glb", {}, {"van": {"path": [[21, 0, 0], [21, 0, 5]], "speed": 1}, "bus": {"path": [[0, 0, 0], [1, 0, 0]], "speed": 1}})
    out = stadium_model.package(frame, tmp_path / "s.glb", {}, {"van": {"path": [[21, 0, 0], [21, 0, 5]], "speed": 1, "wait": [2, 3]}})
    files = {n: out[o:o + k] for n, o, k in disc_layer.big_index(out)}
    geo = files["moving_geo.dat"].decode()
    zone = stadium_model.mover_zones(geo)[0]
    assert f"{zone},1\r\nPATH0\r\nNum_Locators,2" in geo and "Pos,-826.7721,0,196.8505\r\nWait,3" in geo
    piece = eagl_model.Piece(files["pitch.ord"], files["pitch.orl"])
    drawn = {stadium_model.zone_of(piece, h) for h in stadium_model.lists(piece)}
    assert zone + "_compile" in drawn


def test_show_always_turns_on_every_camera_for_drawn_zones():
    text = "2\r\nZone_b_compile,1\r\nvgrp_b,0,1,1\r\nZone_x_compile,2\r\nvgrp_x1,0,0,1\r\nvgrp_x2,1,0,1\r\n"
    assert stadium_model.show_always(text, ["Zone_x_compile"]) == "2\r\nZone_b_compile,1\r\nvgrp_b,0,1,1\r\nZone_x_compile,2\r\nvgrp_x1,1,1,1\r\nvgrp_x2,1,1,1\r\n"
    assert stadium_model.show_always(text, []) == text


def test_main_zone_prefers_complete_visibility_groups():
    from types import SimpleNamespace
    piece = SimpleNamespace(symbols=[("__BBOX:::Zone_b_compile", 10), ("__BBOX:::Zone_a_compile", 20)])
    lists = {10: 1, 20: 1, 21: 1, 22: 1, 23: 1}
    visibility = "Zone_b_compile,3\r\nZone_a_compile,4\r\n"
    assert stadium_model.main_zone(piece, lists, visibility) == "Zone_a_compile"
    assert stadium_model.main_zone(piece, lists) == "Zone_b_compile"
    assert stadium_model.main_zone(piece, lists, visibility.replace(",3", ",1")) == "Zone_b_compile"


def _floor(tmp_path):
    import glb
    s = glb.Scene().material("floor", Image.new("RGBA", (64, 64), (90, 90, 90, 255)))
    s.quad("floor", (-20, 0, 6), (20, 0, 6), (20, 0, -6), (-20, 0, -6), repeat=(4, 2))
    s.save(tmp_path / "s.glb")
    return tmp_path / "s.glb"


def test_the_frames_crowd_goes_with_its_pictures(tmp_path):
    """Westway's crowd draws with bk2d, a picture of the pitch.ssh the scene replaces. Without it the game files a crowd material
    per level into a table sized for one (crowds.dat PARAMS) and overwrites the heap; the next match load then hangs."""
    import disc_layer
    out = stadium_model.package(_frame("WESTWAY"), _floor(tmp_path), {})
    files = {n: out[o:o + k] for n, o, k in disc_layer.big_index(out)}
    assert not {"crowds.dat", "Crowd_Biker.ord", "Crowd_Biker.orl"} & set(files)


def test_a_packs_own_crowd_keeps_the_frames_pictures(tmp_path):
    import disc_layer, ssh_pack
    frame = _frame("WESTWAY")
    crowds = {n: frame[o:o + k] for n, o, k in disc_layer.big_index(frame)}["crowds.dat"]
    mine = crowds.replace(b"PRISHIFT, 0,-25", b"PRISHIFT, 0,-20")
    out = stadium_model.package(frame, _floor(tmp_path), {"crowds.dat": mine})
    files = {n: out[o:o + k] for n, o, k in disc_layer.big_index(out)}
    assert files["crowds.dat"] == mine and "Crowd_Biker.ord" in files
    assert "bk2d" in ssh_pack.names(files["pitch.ssh"])
    with refused("nope"):
        stadium_model.package(frame, _floor(tmp_path), {"crowds.dat": mine.replace(b",bk2d,", b",nope,")})


def test_collision_mesh_replaces_only_the_ball_walls(tmp_path):
    import disc_layer
    import numpy as np
    import sdk_stadium

    frame = _frame("WESTWAY")
    scene = sdk_stadium.Scene()
    mat = scene.material("ground", Image.new("RGB", (16, 16), "white"))
    scene.quad(mat, (-1, 0, 1), (2, 0, 0), (0, 0, -2))
    path = tmp_path / "court.glb"

    def files(data):
        return {name: data[at:at + size] for name, at, size in disc_layer.big_index(data)}

    scene.save(path)
    inherited = files(stadium_model.package(frame, path, {}))
    assert inherited["wall.dat"] == files(frame)["wall.dat"]
    scene.walls.append((7, np.array([[[-1., 0, 1], [-1, 2, 1], [1, 0, 1]]])))
    scene.save(path)
    custom = files(stadium_model.package(frame, path, {}))
    assert custom.pop("wall.dat").splitlines() == [
        b"1", b"-39.370100,0.000000,39.370100,7", b"-39.370100,78.740200,39.370100,7", b"39.370100,0.000000,39.370100,7",
    ]
    inherited.pop("wall.dat")
    assert custom == inherited
    with refused("wall.dat"):
        stadium_model.package(frame, path, {"wall.dat": b"0"})


Functions = plain_tests.case(globals())
