"""The renderer choice of the in-game Graphics page (graphics.ini, "renderer = 1") reaches the game as PS2_GPU_HW (tools/restreet_play.py)."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tools"), str(Path(__file__).resolve().parent)]
import plain_functions  # noqa: E402
import restreet_play  # noqa: E402


def test_renderer_from_ini(tmp_path):
    ini = tmp_path / "graphics.ini"
    assert restreet_play.renderer_from_ini(ini) == "gpu"  # no file: the default
    ini.write_text("# Picture effects\nscene = 3\ndistance = 0\nrenderer = 1\n")
    assert restreet_play.renderer_from_ini(ini) == "gpu"
    ini.write_text("scene = 3\nrenderer = 0\n")
    assert restreet_play.renderer_from_ini(ini) == "classic"


def test_gpu_env_turns_the_card_path_on():
    env = restreet_play.GPU_RENDERER_ENV
    assert env["PS2_GPU_HW"] == "1"
    assert env["PS2_GPU_HW_INDEP_MAX"] == "all" and env["PS2_GPU_HW_SWITCH_MIN"] == "0"


def test_pipeline_list_is_seeded_once(tmp_path, monkeypatch):
    shipped = tmp_path / "repo" / "game" / "hw-pipelines.txt"
    shipped.parent.mkdir(parents=True)
    shipped.write_text("00007002\n")
    monkeypatch.setattr(restreet_play, "TOOLS", tmp_path / "repo" / "tools")
    data = tmp_path / "data"
    path = restreet_play.pipeline_list(data)
    assert path == data / "live" / "hw-pipelines.txt" and path.read_text() == "00007002\n"
    path.write_text("00007002\n0000f802\n")  # the game added one: a later start keeps it
    assert restreet_play.pipeline_list(data).read_text() == "00007002\n0000f802\n"



def test_screen_env():
    assert restreet_play.screen_env(False, False) == {}  # the Graphics page decides: by default the game's own Widescreen option
    assert restreet_play.screen_env(True, False) == {"PS2_SCREEN": "16:9"}
    assert restreet_play.screen_env(False, True) == {"PS2_SCREEN": "4:3"}


def test_intro_env():
    # a normal start skips the boot films; --intro, scripted routes and online games keep them
    assert restreet_play.intro_env(False, False, False) == {"PS2_SKIP_INTRO": "1"}
    assert restreet_play.intro_env(True, False, False) == {}
    assert restreet_play.intro_env(False, True, False) == {}
    assert restreet_play.intro_env(False, False, True) == {}


load_tests = plain_functions.loader(globals())
