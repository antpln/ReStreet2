"""Real-game smoke test. Run with python3 tests/menu_roundtrip.py --out build/match-check."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import menu_test
import sdk

# The game asks to save, format the blank card, confirm formatting and create the save.
SAVE = """wait 60
expect interactive.modV.played 1
go BOOT 0100 f_bg_bootdefault MAIN
wait 120
press down
wait 45
press cross
wait 160
shot format
press down
wait 45
press cross
wait 240
shot confirm
press down
wait 45
press cross
wait 450
shot next
press cross
screen f_MAIN_0100 2400
wait 100
shot saved
"""

RELOAD = """go XMODERULES cup f_bg_default MAIN
screen f_XMODERULES_cup
wait 60
shot loaded
expect interactive.modV.played 1
"""


def fixture(out):
    mod = out / "mode-rules"
    mod.mkdir()
    sdk.fill("menu-match", mod.name, mod)
    path = mod / "content.json"
    content = json.loads(path.read_text(encoding="utf-8"))
    menus = content["menus"]
    menus["saved"] = ["played"]
    menus["rulesets"] = {"short": {"end": "time", "seconds": 20, "difficulty": {"value": "min(played, 3)"}}}
    watch = menus["screens"]["cup"]["items"][1]["do"][0]["match"]
    for key in ("end", "seconds", "difficulty"):
        del watch[key]
    watch["ruleset"] = "short"
    menus["screens"]["result"]["open"] = [{"set": {"played": "played + 1"}}]
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return mod


def play(where, renderer, mod, card, steps):
    result = menu_test.run(steps, where, [mod], renderer=renderer, card=card)
    if not result["ok"]:
        raise SystemExit(f"{where}: {result['why']}")
    missing = [step.split()[1] for step in steps if step.startswith("shot ") and step.split()[1] not in result["shots"]]
    if missing:
        raise SystemExit(f"{where}: missing pictures {missing}")


def check(out, renderer, mod):
    folder = out / renderer
    folder.mkdir()
    card = folder / "card.ps2"
    steps = menu_test.read_steps(mod / "test.menu")
    play(folder / "match", renderer, mod, card, steps + SAVE.splitlines())
    for file in (card, card.with_suffix(".restreet")):
        if not file.is_file() or not file.stat().st_size:
            raise SystemExit(f"Missing or empty {file}")
    play(folder / "reload", renderer, mod, card, menu_test.TO_MAIN + RELOAD.splitlines())
    print(f"{renderer} passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="a new directory for the pack, cards, pictures and logs")
    parser.add_argument("--renderer", choices=("classic", "gpu"), help="default is both, one at a time")
    args = parser.parse_args()
    out = args.out.resolve()
    if out.exists():
        parser.error(f"{out} already exists. Choose a new folder for the test cards.")
    out.mkdir(parents=True)
    mod = fixture(out)
    for renderer in ([args.renderer] if args.renderer else ["classic", "gpu"]):
        check(out, renderer, mod)
