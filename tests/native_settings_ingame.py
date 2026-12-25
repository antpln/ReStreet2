"""Opens the ReStreet pages (tools/native_settings.py) in the running game, from Options and from the pause menu of a match.
Needs an installed game, so it is not part of the unit tests:

  python3 tests/native_settings_ingame.py OUT    pictures and logs go to OUT/front and OUT/pause; exit code 1 when a step failed
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

FRONT = """
main menu
go MAIN 0350 f_bg_default MAIN
screen f_MAIN_0350
wait 60
press up
wait 35
shot entry
press cross
screen f_RS_settings
wait 60
shot settings
press cross
screen f_RS_graphics
wait 60
shot graphics
value interactive.modValue0
press right
wait 20
shot change
value interactive.modValue0
press up
wait 20
shot scroll
press triangle
screen f_RS_settings
wait 40
press triangle
screen f_MAIN_0350
wait 40
press cross
screen f_RS_settings
wait 60
press down
wait 15
press down
wait 15
press cross
screen f_RS_keys
wait 60
shot keys
press triangle
screen f_RS_settings
wait 40
press down
wait 15
press down
wait 15
press cross
screen f_RS_online
wait 60
shot online
press triangle
screen f_RS_settings
wait 40
press down
wait 15
press cross
screen f_RS_game
wait 60
shot game
press triangle
screen f_RS_settings
wait 40
press triangle
screen f_MAIN_0350
wait 40
go MAIN 0300 f_bg_options MAIN
screen f_MAIN_0300
wait 50
press square
wait 60
shot square
press triangle
wait 60
press circle
wait 60
shot circle
"""
PAUSE = """
main menu
wait 60
press cross
screen f_GAME_0100
wait 60
press cross
screen f_GAME_0400
wait 100
press cross
wait 60
press cross
screen f_INGAME_0100
wait 400
press start
screen f_INGAME_0200
wait 60
press up
wait 30
shot entry
press cross
screen f_RS_settings
wait 60
shot settings
press cross
screen f_RS_graphics
wait 60
shot graphics
press right
wait 30
shot change
press triangle
screen f_RS_settings
wait 40
press triangle
screen f_INGAME_0200
wait 40
press start
screen f_INGAME_0100
wait 90
shot resumed
"""


def main(out) -> int:
    import menu_test
    import sdk
    sdk.play_layer()  # made once, before the two runs share it

    def play(name, text):
        steps = [x for line in text.strip().splitlines() for x in (menu_test.TO_MAIN if line == "main menu" else [line])]
        return name, menu_test.run(steps, Path(out) / name)
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(play, ("front", "pause"), (FRONT, PAUSE)))
    for name, r in results: print(name, "ok" if r["ok"] else r["why"])
    return 0 if all(r["ok"] for _, r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
