"""Opens every screen of the game, one after the other, first the front end's and then, from the pause menu of a match, those of a match, and says which open: ./restreet sdk menu sweep [MOD...] --out DIR.

Each screen is opened the way the game's own navigation table does, with a background and a context from a row that leads to it. For each one:
its file is loaded, the screen manager still answers a second later and has the screen, and a picture is taken. A screen that stops the game or never opens fails, and the sweep goes on
behind it with a new game. DIR gets sweep.json, a picture of each screen, and the logs with every command and answer.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import menu_test

PER_GAME = 40  # screens in one run of the game
# These need more than a jump: the title's own steps, and what only runs while something else does.
NOT_ALONE = {
    "f_BOOT_0400": "the language of a first start; every test passes it", "f_BOOT_0500": "a start screen; every test passes it",
    "f_BOOT_0800": "a start screen; every test passes it", "f_BOOT_0900": "a start screen; every test passes it",
    "f_CPITCH_0300": "part of making a pitch: the game stops without one", "f_CPITCH_TRANSITIONIN": "part of making a pitch", "f_CPITCH_TRANSITIONOUT": "leaves at once",
}
IN_MATCH = {"f_INGAME_0100": "behind the match itself; the way to the pause menu passes it", "f_INGAME_1400": "before the kick-off; the way to the pause menu passes it"}
VIDEOS = {"f_OPTIONS_0700", "f_OPTIONS_0800"}  # the menus wait for the video: only that it starts can be seen


# From the main menu to the pause menu of a match, with the buttons a player presses.
PLAY_NOW = ["press cross", "screen f_GAME_0100", "wait 60", "press cross", "screen f_GAME_0400", "wait 100", "press cross", "wait 60", "press cross"]
TO_PAUSE = [*PLAY_NOW, "screen f_INGAME_0100", "wait 400", "press start", "screen f_INGAME_0200"]


def in_match(name: str) -> bool: return name.startswith("f_INGAME_")


def ways(menus) -> dict:
    """{f_SEC_SUB: (background, context)} for every screen with a row that leads to it."""
    names = {n.replace("_i_", "_", 1) for n, where in menus.names() if "_i_" in n}
    out = {}
    for l in menus.links:
        if l["to"] not in names: continue
        if in_match(l["to"]):
            score = (l["to_context"] == "INGAME", l["to_context"] == "GAMEON")
            if l["to"] not in out or score > out[l["to"]][0]: out[l["to"]] = (score, "f_INGAME_b_default", l["to_context"])
            continue
        background = l["background"] if l["background"].startswith("f_bg_") else "f_bg_default"
        score = (l["to_context"] not in ("", "na"), l["to_context"] == "MAIN", l["background"].startswith("f_bg_"))
        if l["to"] not in out or score > out[l["to"]][0]: out[l["to"]] = (score, background, l["to_context"] if score[0] else "MAIN")
    return {n: w[1:] for n, w in sorted(out.items())}


def seen(log: str) -> set:
    """The commands in a game's log that were answered or taken, as the notes name them: `stadium?sub=getcount`."""
    out = set()
    for text in re.findall(r"^\[menu\] frame \d+ > (.*)$", log, re.M):
        head, _, rest = text.partition("?")
        first = rest.split("&")[0]
        out.add(f"{head}?{first}" if re.match(r"(sub|cmd|scr)=", first) else head)
    return out


def sweep(out: Path, folders=(), only=None, **options) -> dict:
    import sdk_menu
    todo = [(n, w) for n, w in ways(sdk_menu.Menus()).items() if n not in NOT_ALONE and n not in IN_MATCH and (not only or re.search(only, n))]
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    todo.sort(key=lambda t: (t[0] in VIDEOS, in_match(t[0])))  # last, and each in a game of its own: the menus do not come back from one
    result, commands, game = {}, set(), 0
    while todo:
        where = in_match(todo[0][0])
        part, game = [t for t in todo[:PER_GAME] if t[0] not in VIDEOS and in_match(t[0]) == where] or todo[:1], game + 1
        steps = [*menu_test.TO_MAIN, *(TO_PAUSE if where else [])]
        for name, (background, context) in part:
            _, section, sub = name.split("_", 2)
            steps += [f"go {section} {sub} {background} {context}", "wait 120", *([] if name in VIDEOS else [f"expect setSubSection {sub}"]), f"shot {name}"]
        r = menu_test.run(steps, out / f"game{game}", folders, **options)
        log = Path(r["log"]).read_text(errors="replace")
        commands |= seen(log)
        for name in r["shots"]: shutil.move(r["shots"][name], out / f"{name}.png")
        done = [n for n, _ in part if n in r["shots"]]
        for n in done:
            loaded = re.search(rf"^\[menu\] frame \d+ load {re.escape(n.replace('_', '_i_', 2).replace('_i_', '_', 1))}$", log, re.M | re.I)
            result[n] = {"ok": True} if loaded else {"ok": False, "why": "its file was not loaded"}
        if len(done) == len(part): todo = todo[len(part):]; continue
        at = part[len(done)][0]
        result[at] = {"ok": False, "why": r["why"], "background": part[len(done)][1][0], "context": part[len(done)][1][1]}
        print(f"{at}: {r['why']}", flush=True)
        todo = todo[len(done) + 1:]
    report = {"ok": all(r["ok"] for r in result.values()), "opened": sum(r["ok"] for r in result.values()), "of": len(result), "screens": result,
              "left out": {**NOT_ALONE, **IN_MATCH}, "commands": sorted(commands)}
    (out / "sweep.json").write_text(json.dumps(report, indent=1) + "\n")
    return report
