"""Checks the screens reachable through the navigation table, one after the other, first the front end's and then, from the pause menu of a match, those of a match, and says which open: ./restreet sdk menu sweep [MOD...] --out DIR.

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
}
# No row of the navigation table leads to these; they open all the same: (background, context).
UNLINKED = {"f_OPTIONS_0900": ("f_bg_default", "MAIN"), "f_OPTIONS_1200": ("f_bg_default", "MAIN"), "f_RTS_PopUp": ("f_bg_default", "RTS"), "f_MAIN_0600": ("f_bg_default", "MAIN"),
            **{f"f_INGAME_{n}": ("f_INGAME_b_default", "INGAME") for n in ("0700", "1800", "JuggleIntro")}}
IN_MATCH = {"f_INGAME_0100": "behind the match itself; the way to the pause menu passes it", "f_INGAME_1400": "before the kick-off; the way to the pause menu passes it"}
VIDEOS = {"f_MAIN_0600", "f_OPTIONS_0700", "f_OPTIONS_0800"}  # the menus wait for the video: only that it starts can be seen


# From the main menu to the pause menu of a match, with the buttons a player presses.
PLAY_NOW = ["press cross", "screen f_GAME_0100", "wait 60", "press cross", "screen f_GAME_0400", "wait 100", "press cross", "wait 60", "press cross"]
TO_PAUSE = [*PLAY_NOW, "screen f_INGAME_0100", "wait 400", "press start", "screen f_INGAME_0200"]

NAME_A = ["press cross", "wait 20", *["press right"] * 5, "press down", "wait 20", "press cross"]  # on the keyboard: A, then Done

# What takes more than a jump, walked with the buttons a player presses, each in a game of its own: (the screens it is there for, its steps).
WALKS = {
    "pitch editor": (("f_CPITCH_0100", "f_CPITCH_0300", "f_CPITCH_TRANSITIONIN", "f_CPITCH_TRANSITIONOUT"), [
        "go CPITCH 0100 f_bg_default CPITCH", "screen f_CPITCH_0100", "wait 60", "press cross", "wait 60", "press cross", "wait 90", *NAME_A,  # country, name
        "screen f_CPITCH_0300 1500", "wait 200", "press cross", "wait 60", "press right", "wait 40", "shot surface", "press cross", "wait 60",
        "press start", "wait 60", "press cross", "screen f_BOOT_0100 900", "wait 60", "shot kept",  # done: it asks whether to save
        "go CPITCH 0100 f_bg_default CPITCH", "screen f_CPITCH_0100", "wait 100", "press cross", "screen f_CPITCH_0300 1500", "wait 200",
        "press triangle", "wait 60", "press down", "wait 20", "press cross", "screen f_CPITCH_0100 900", "wait 60", "shot cancelled"]),
    "player editor": (("f_CP_0050", "f_CP_0100"), [
        "go CP 0050 f_bg_default CP", "wait 200", "press cross", "wait 100", "press cross", "wait 100", "press cross", "wait 100", *NAME_A,  # position, number, name
        "screen f_CP_0100 1500", "wait 200", "press cross", "wait 60", "press right", "wait 40", "press cross", "wait 60", "shot changed",
        "press start", "wait 60", "press cross", "screen f_BOOT_0100 900", "wait 60", "shot kept"]),
    "playlist": (("f_OPTIONS_0400",), [
        "go OPTIONS 0400 f_bg_default OPTIONS", "wait 150", "press cross", "wait 60", "shot chosen", "press start", "screen f_OPTIONS_1000"]),
    "juggling": (("f_MG_0100", "f_INGAME_0300", "f_INGAME_JuggleIntro", "f_INGAME_JuggleStats"), [
        "go MG 0100 f_bg_default MINIGAME", "wait 200", "press cross", "wait 60", *NAME_A, "wait 100", "press cross", "wait 100", "shot players",
        "press start", "screen f_INGAME_1400 3000", "wait 1000", "shot intro", "press cross", "screen f_INGAME_0100", "wait 200", "shot turn",
        "press start", "screen f_INGAME_0200", "wait 60", "go INGAME JuggleStats f_INGAME_b_default INGAME", "wait 120", "shot result", "press cross", "wait 120",
        "go INGAME 0200 f_INGAME_b_default INGAME", "screen f_INGAME_0200", "wait 60", "press down", "wait 20", "press cross", "screen f_INGAME_0300", "wait 60",
        "press down", "wait 20", "press cross", "screen f_INGAME_1400", "wait 60", "shot again"]),
}


def in_match(name: str) -> bool: return name.startswith("f_INGAME_")


def screen_names(menus) -> dict:
    """Navigation id to archive name. Parts and backgrounds are not standalone screens."""
    return {n.replace("_i_", "_", 1): n for n, _ in menus.names() if "_i_" in n}


def ways(menus) -> dict:
    """{f_SEC_SUB: (background, context)} for every screen with a row that leads to it."""
    names = screen_names(menus)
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
    try: pattern = re.compile(only or "")
    except re.error as e: raise ValueError(f"Invalid --only pattern {only!r}: {e}") from None
    menus = sdk_menu.Menus()
    names = screen_names(menus)
    routes = {**{n: w for n, w in UNLINKED.items() if n in names}, **ways(menus)}
    selected = [n for n in sorted(names) if pattern.search(n)]
    special = {**NOT_ALONE, **IN_MATCH}
    walks = {n: w for n, w in WALKS.items() if any(s in selected for s in w[0])}
    walked = {s for screens, _ in walks.values() for s in screens if s in selected}
    only_walked = {s for s in walked if s.startswith("f_CPITCH_") and s != "f_CPITCH_0100"}  # the game stops when one opens without a pitch
    skipped = {n: special.get(n, "no incoming navigation link") for n in selected if n not in only_walked and (n in special or n not in routes)}
    todo = [(n, routes[n]) for n in selected if n not in skipped and n not in only_walked]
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
        # A missing image need not be the last one. Only retry screens after the
        # step where the game stopped, keeping later shots from a completed batch.
        last = max((i for i, (n, _) in enumerate(part) if n in r["shots"]), default=-1)
        for i, (n, (background, context)) in enumerate(part):
            if n in r["shots"]:
                loaded = re.search(rf"^\[menu\] frame \d+ load {re.escape(names[n])}$", log, re.M | re.I)
                result[n] = {"ok": True} if loaded else {"ok": False, "why": "its file was not loaded"}
            else:
                why = "no picture was captured" if i < last or not r["why"] else r["why"]
                result[n] = {"ok": False, "why": why, "background": background, "context": context}
                print(f"{n}: {why}", flush=True)
                if i > last and r["why"]: break
        todo = todo[i + 1:]
    loading = set(re.findall(r" load (f_LOADING_\w+)$", "\n".join(p.read_text(errors="replace") for p in out.glob("game*/game.log")), re.M)) if game else set()
    walk_report = {}
    for walk, (screens, steps) in walks.items():
        r = menu_test.run([*menu_test.TO_MAIN, *steps], out / ("walk-" + walk.replace(" ", "-")), folders, **options)
        log = Path(r["log"]).read_text(errors="replace")
        commands |= seen(log)
        loading |= set(re.findall(r" load (f_LOADING_\w+)$", log, re.M))
        walk_report[walk] = {"ok": r["ok"], "why": r["why"]}
        if not r["ok"]: print(f"{walk}: {r['why']}", flush=True)
        for n in screens:
            if n not in only_walked and n in result: continue
            if n not in names or n not in selected: continue
            loaded = re.search(rf"^\[menu\] frame \d+ load {re.escape(names[n])}$", log, re.M | re.I)
            result[n] = {"ok": bool(loaded and r["ok"]), "walk": walk, **({} if r["ok"] and loaded else {"why": r["why"] or "its file was not loaded"})}
            skipped.pop(n, None)
    for n in selected:
        if n.startswith("f_LOADING_") and n in skipped:
            if names[n] in loading: result[n] = {"ok": True, "seen": "while a match loaded"}; del skipped[n]
            else: skipped[n] = "a loading screen: the game picks one at random for each match, and this one did not come"
    report = {"ok": bool(result) and all(r["ok"] for r in [*result.values(), *walk_report.values()]), "opened": sum(r["ok"] for r in result.values()), "of": len(result), "screens": result,
              "walks": walk_report, "left out": skipped, "commands": sorted(commands), "inventory": len(names), "selected": len(selected)}
    if not result:
        report["why"] = ("No screen matched --only. Use a navigation id such as f_MAIN_0100." if not selected
                         else "All selected screens need a separate route. See 'left out' in sweep.json.")
    (out / "sweep.json").write_text(json.dumps(report, indent=1) + "\n")
    return report
