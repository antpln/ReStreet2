#!/usr/bin/env python3
"""The game's own menus, read from the player's disc (docs/menu-commands.md, docs/sdk.md "Menus").

  ./restreet sdk menu list [WORD]             every screen, part and background: size, title, how many commands it uses
  ./restreet sdk menu show SCREEN             one of them as readable text: layout, clips, texts, navigation, actions as script
  ./restreet sdk menu show SCREEN --json      the same as data, with every action disassembled
  ./restreet sdk menu find TEXT               where a text, command, clip, sound or picture is used
  ./restreet sdk menu commands [WORD]         the commands screens send to the game, and who sends them
  ./restreet sdk menu reference               writes docs/menu-commands.md from our own notes (tools/apt/menu_notes.json); needs no disc
  ./restreet sdk menu map --out DIR           the whole map of the menus, as map.json and map.md (kept out of Git: it quotes the disc)
  ./restreet sdk menu verify                  reads and writes every movie of the disc and compares
"""
from __future__ import annotations

import functools
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(TOOLS), str(TOOLS / "apt")]
import aptfile as A  # noqa: E402
import decompile  # noqa: E402
import sdk_errors  # noqa: E402
from archive import Archive, name_hash  # noqa: E402

NOTES = TOOLS / "apt" / "menu_notes.json"  # what each screen and command is for, in our own words
REFERENCE = TOOLS.parent / "docs" / "menu-commands.md"  # the same for reading
SOUND = re.compile(r"playsfx&name=(\w+)")
SCREEN = re.compile(r"f_([A-Z]+)_i_(\w+)")
# what a choice is called in the navigation table; the rest are the numbers and words screens give to Click()
CLICKS = [str(i) for i in range(64)] + ["prev", "next", "done", "start", "misc", "help", "option", "up", "down", "left", "right", "l1", "r1", "l2", "r2",
          "yes", "no", "skip", "timer", "save", "load", "create", "edit", "quit", "exit", ""]


class Menus:
    def __init__(self, layer=None):
        if layer is None:
            import disc_layer, paths
            if not (paths.DISC / "disc_manifest.tsv").is_file(): raise ValueError("Run ./restreet setup GAME.iso first: the menus are read from your disc.")
            layer = disc_layer.Layer(paths.DISC)
        self.layer = layer
        self.archives = {which: Archive(layer, which) for which in ("FE", "IG")}

    def names(self):
        """(name, archives it is in): most parts and loading screens are in both."""
        out = {}
        for which, a in self.archives.items():
            for n in a.names: out.setdefault(n, []).append(which)
        return sorted(out.items())

    @functools.lru_cache(maxsize=None)
    def screen(self, name):
        name = re.sub(r"\.(big|swf|apt)$", "", name)
        known = dict(self.names())
        if name not in known:
            lower = {n.lower(): n for n in known}
            m = re.fullmatch(r"f_([A-Za-z]+)_(\w+)", name)
            name = lower.get(name.lower()) or m and lower.get(f"f_{m[1]}_i_{m[2]}".lower()) or name
        if name not in known: raise ValueError(f"There is no menu {name!r}{sdk_errors.nearest(name, known)} (`sdk menu list` names them all)")
        return self.archives[known[name][0]].read(name)

    @functools.cached_property
    def links(self):
        """The game's navigation table (xdbnavto): [{from, click, context, to, to_context, background, reload}]. The table keeps only a hash of
        `SCREEN_bCLICK_CONTEXT`; the click and the context are those whose hash it is."""
        import game_db, struct
        t = game_db.GameDB(self.layer).table("xdbnavto")
        text, hashes = t.string_at, struct.unpack(f"<{len(t.mid) // 4}I", t.mid)
        rows = [(text(r[4]), hashes[r[8]], text(r[0]), text(r[1]), text(r[2]), text(r[3]), r[6]) for r in t.rows]
        contexts = {r[4] for r in rows} | {"GAMEON", "MC", ""}
        contexts |= {"MC" + c for c in contexts} | {"EP" + c for c in contexts}
        names, known = dict(self.names()), {}
        for start in {r[0] for r in rows}:
            own = start.replace("_", "_i_", 2).replace("_i_", "_", 1) if start.startswith("f_") else start
            clicks = {*CLICKS, *(self.clicks(own) if own in names else ())}
            for b in clicks:
                for c in contexts: known.setdefault(name_hash(f"{start}_b{b}_{c}"), (b, c))
        out = []
        for start, h, section, sub, context, background, reload in rows:
            hit = known.get(h, (None, None))
            out.append({"from": start, "click": hit[0], "context": hit[1], "to": f"f_{section}_{sub}", "to_context": context, "background": background, "reload": bool(reload)})
        return out

    @functools.lru_cache(maxsize=None)
    def clicks(self, name):
        return {s for _, v in self.screen(name).movie.constants if isinstance(v, str) for s in [v] if re.fullmatch(r"\w{1,24}", v)}


@functools.lru_cache(maxsize=None)
def _script(movie, code): return decompile.script(movie.it, code.it)


class _Key:  # a movie or a list of instructions, itself as the key
    def __init__(self, it): self.it = it
    def __hash__(self): return id(self.it)
    def __eq__(self, other): return self.it is other.it


def script(movie, code): return _script(_Key(movie), _Key(code))


def place_id(name):
    """f_MAIN_i_0300 is f_MAIN_0300 in the navigation table."""
    return name.replace("_i_", "_", 1)


def texts(movie):
    """Every text of a movie's actions and fields."""
    out = {}
    for code in movie.streams():
        for i, named in A.pools(movie, code):
            for s in (named, i.value if isinstance(i.value, str) and i.op in (0xA1, 0xA6, 0xA7) else None):
                if s: out[s] = out.get(s, 0) + 1
    for c in movie.characters:
        if isinstance(c, A.EditText) and c.text: out[c.text] = out.get(c.text, 0) + 1
    return out


PICKS = {"mc": "cmd", "pause": "gameControl"}  # the argument that says what a command does, where it is not `sub`


def commands(movie):
    """The commands a movie sends, as `name?sub=what` (`mc?cmd=what`, `pause?gameControl=what`), with the names of their other arguments.
    Where the screen only knows the `what` as it runs, the name stands alone (`pause?gameControl`)."""
    out, scripts = {}, [script(movie, code) for code in movie.streams()]
    for lines in scripts:
        for k, line in enumerate(lines):
            for m in re.finditer(r"command\((.*)\);", line):
                sent = m[1].rsplit(",", 1)[0]
                if re.fullmatch(r"\w+", sent): sent = _built(lines[:k], sent)
                # the text with a * for each part the screen fills in
                whole = "".join(part[1] or "*" for part in re.finditer(r'"((?:[^"\\]|\\.)*)"|[^"+]*[^"+ ][^"+]*', sent))
                if whole.endswith(".swf") or not re.match(r"[A-Za-z]\w*(\?|$)", whole): continue
                head, _, args = whole.partition("?")
                keys = dict(a.split("=", 1) if "=" in a else (a, "") for a in args.split("&") if a)
                pick = PICKS.get(head, "sub")
                whats = [keys.pop(pick)] if pick in keys else []
                if "*" in whats:
                    name = re.search(rf"[?&]{pick}=\" \+ (\w+)", sent)
                    whats = name and _given(scripts, lines[:k], name[1]) or [""]
                for what in whats or [None]:
                    name = head if what is None else f"{head}?{pick}" + (f"={what}" if what else "")
                    out.setdefault(name, set()).update(re.sub(r"\*", "N", a) for a in keys if a != "*")
    return out


def _built(before, name):
    """What a variable holds that was put together over several lines."""
    sent = ""
    for line in reversed(before):
        m = re.fullmatch(rf"\s*(?:var )?{name} = (.*);", line)
        if not m: continue
        more = m[1].removeprefix(f"{name} + ")
        sent = more + (" + " + sent if sent else "")
        if more == m[1]: break
    return sent


def _given(scripts, before, name):
    """The texts that the callers of the function around a line give for one of its parameters."""
    for line in reversed(before):
        m = re.match(r"\s*function (\w+)\((.*)\) \{", line)
        if not m: continue
        if name not in m[2].split(", "): return []
        at = m[2].split(", ").index(name)
        calls = [c.split(", ") for lines in scripts for l in lines for c in re.findall(rf"(?<!function )\b{m[1]}\((.*)\);", l)]
        return sorted({c[at].strip('"') for c in calls if len(c) > at and c[at].startswith('"')})
    return []


def summary(menus, name):
    s = menus.screen(name)
    m = s.movie
    t = texts(m)
    listed = " ".join(k for k in t)
    names = [i.name for i in m.items() if isinstance(i, A.Place) and i.name]
    titles = [x for code in m.streams() for l in script(m, code) for x in re.findall(r'feSetScreenTitle\("([^"]+)"\)', l)]
    buttons = sorted({x for code in m.streams() for l in script(m, code) for x in re.findall(r'(?:buttonId|button) [=!]= "(\w+)"', l)})
    here = place_id(name)
    used = commands(m)
    return {"name": name, "purpose": notes().get("screens", {}).get(name, ""), "size": [m.width, m.height], "titles": sorted(set(titles)),
            "imports": sorted({f"{i[0]}: {i[1]}" for i in m.imports}), "exports": sorted({e[0] for e in m.exports}), "clips": sorted(set(names)),
            "texts": sorted(k for k in t if k.startswith(("~k", "&~k"))), "fonts": sorted({c.name for c in m.characters if isinstance(c, A.Font)}),
            "pictures": sum(isinstance(c, A.Image) for c in m.characters), "sounds": sorted(set(SOUND.findall(listed))), "buttons": buttons,
            "commands": {k: sorted(v) for k, v in sorted(used.items())},
            "reached_from": [l for l in menus.links if l["to"] == here], "leads_to": [l for l in menus.links if l["from"] == here],
            "loads": sorted(set(re.findall(r"\b([\w]+)\.swf", listed)))}


@functools.cache
def notes(): return json.loads(NOTES.read_text(encoding="utf-8")) if NOTES.is_file() else {}


def show(menus, name):
    s = menus.screen(name)
    m, info = s.movie, summary(menus, s.name)
    out = [f"{s.name}  {m.width}x{m.height}, a frame every {m.frame_ms} ms" + (f": {info['purpose']}" if info["purpose"] else "")]
    for key in ("titles", "imports", "exports", "texts", "fonts", "sounds", "buttons"):
        if info[key]: out.append(f"{key}: " + ", ".join(info[key]))
    for l in info["reached_from"]: out.append(f"reached from {l['from']} with {l['click'] or '?'} ({l['context'] or 'no context'})")
    for l in info["leads_to"]: out.append(f"{l['click'] or '?'} ({l['context'] or 'no context'}) leads to {l['to']}, background {l['background']}")
    for clip, frames in m.clips():
        for k, items in enumerate(frames):
            for i in items:
                where = f"[clip {clip}, frame {k + 1}]" if clip else f"[frame {k + 1}]"
                if isinstance(i, A.Label): out.append(f"{where} label {i.name}")
                elif isinstance(i, A.Remove): out.append(f"{where} remove depth {i.depth}")
                elif isinstance(i, (A.Action, A.InitAction)):
                    out.append(f"{where} {'action' if isinstance(i, A.Action) else f'class of clip {i.sprite}'}:")
                    out += ["    " + l for l in script(m, i.code)]
                elif isinstance(i, A.Place):
                    c = m.characters[i.character] if 0 < i.character < len(m.characters) else None
                    imported = next((x for x in m.imports if x[2] == i.character), None)
                    what = f"{imported[0]}: {imported[1]}" if imported else {A.EditText: "text", A.StaticText: "text", A.Sprite: "clip", A.Shape: "shape"}.get(type(c), "")
                    out.append(f"{where} {'place' if i.flags & i.CHARACTER else 'move'} {i.name or ''} depth {i.depth}"
                               + (f" at {i.x:g}, {i.y:g}" if i.flags & i.MATRIX else "") + (f" colour {A.colour(i.colour)}" if i.flags & i.COLOUR else "")
                               + (f": {what} {i.character}" if i.character > 0 else "") + (f" {c.text!r} from {c.variable!r}" if isinstance(c, A.EditText) else ""))
                    for a in i.actions or (): out += ["    " + l for l in script(m, a.code)]
    return out


def find(menus, text, kind=None):
    """[(screen, what, text)] for what holds this text, whatever the case."""
    want, out = text.lower(), []
    for name, _ in menus.names():
        m = menus.screen(name).movie
        found = {"text": texts(m), "clip": [i.name for i in m.items() if isinstance(i, A.Place) and i.name], "command": commands(m),
                 "part": [f"{i[0]}: {i[1]}" for i in m.imports] + [e[0] for e in m.exports], "label": [i.name for i in m.items() if isinstance(i, A.Label)]}
        for what, listed in found.items():
            if kind and kind != what: continue
            out += [(name, what, s) for s in sorted(set(listed)) if want in s.lower()]
    return out


def verify(menus):
    """(movies, the same byte for byte, [those that do not come back the same])."""
    count = same = 0
    bad = []
    for a in menus.archives.values():
        for name in a.names:
            s = a.read(name)
            import refpack
            from disc_layer import big_index
            stored = a.stored(name)
            data = refpack.decode(stored) if stored[:2] == b"\x10\xfb" else stored
            parts = {n: data[at:at + size] for n, at, size in big_index(data)}
            apt, const = A.write(s.movie)
            back = A.read(apt, const)
            count += 1
            same += apt == parts[f"{name}.apt"] and const == parts[f"{name}.const"]
            if A.describe(back) != A.describe(s.movie) or back.constants != s.movie.constants: bad.append(name)
    return count, same, bad


def map_(menus, out):
    out.mkdir(parents=True, exist_ok=True)
    data = {"screens": [summary(menus, n) | {"archives": w} for n, w in menus.names()], "links": menus.links}
    (out / "map.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# The game's menus", "", "Made by `./restreet sdk menu map` from your disc. It quotes the game: keep it to yourself.", ""]
    for s in data["screens"]:
        if not (s["commands"] or s["leads_to"] or s["reached_from"] or s["purpose"]): continue
        lines += [f"## {s['name']}", ""] + ([s["purpose"], ""] if s["purpose"] else [])
        row = lambda k, v: lines.append(f"- {k}: {v}") if v else None
        row("Title", ", ".join(s["titles"])); row("In", ", ".join(s["archives"]))
        row("Reached from", ", ".join(sorted({f"{l['from']} ({l['click'] or '?'})" for l in s["reached_from"]})))
        row("Leads to", ", ".join(sorted({f"{l['to']} ({l['click'] or '?'})" for l in s["leads_to"]})))
        for k in ("buttons", "clips", "texts", "fonts", "sounds", "imports", "commands"): row(k.capitalize(), ", ".join(s[k]))
        lines.append("")
    (out / "map.md").write_text("\n".join(lines), encoding="utf-8")
    return data


INTRO = """# Menu commands

Made by `./restreet sdk menu reference` from `tools/apt/menu_notes.json`: change the notes, not this page.

The game's menus are small Flash-like movies (EA calls them APT). A screen draws itself and reads the pad; everything else, from the chosen team to the
memory card, belongs to the game's program. The two talk through commands:

```
command("teaminfo?sub=getteam&side=0", this);
```

- The text before `?` names the command. `sub` says what to do; `mc` uses `cmd` for that, and `pause` uses `gameControl`. The rest are arguments, as `name=value`.
- The answer is a text such as `teamid=12&logoid=12`. Each part becomes a variable of the clip given as second argument, here `this`, so the next line
  of the script can read `teamid`. All values arrive as text: use `Number()` before you calculate.
- A command or `sub` the program does not know does nothing, and says nothing on screen. Mind the spelling, capitals included.
- `N` in a name stands for a number that counts from 0: `teamid0`, `teamid1` and so on, usually with a `count`.
- A text that starts with `~` is a key of the game's language files, such as `~kMENU_YES`.

`./restreet sdk menu commands WORD` names the screens that send a command, and `./restreet sdk menu show SCREEN` shows how they use it.

**How sure is this?** Most of it was read from the program's code that answers the command. "Known from the screens only" marks what comes from the menus that
send it and from its name. "Confirmed in the running game" marks those that were sent there, with an answer or an effect that agrees with what is written here.

## Setting up a match from a menu

The game keeps one set of choices: sides, teams, players, pitch, rules, difficulty. The commands fill it in, and leaving the menus through `NavTo` starts the match.
This is the order the game's own screens use for a friendly:

1. Pick sides (`f_GAME_i_0100`): `controller?sub=setcontrol&controllerid=1&selectedside=-1` for each pad, 1 to 4. -1 is home, 0 nobody, 1 away. A side without
   a pad is played by the computer. `controller?sub=setfilter&controllerid=1&value=1` ignores a pad that does not play; here pads count from 0.
2. Teams (`f_GAME_i_0400`): `teaminfo?sub=setteam&side=0&teamid=12`, then the same with `side=1`. Each also fills in the team's default four players.
   `teaminfo?sub=getteamids&side=0` lists what can be chosen. Then `stadium?sub=randomvenue`, so that there is a pitch in any case.
3. Players (`f_GAME_i_0200`): `playerinfo?sub=fulllineup&side=0` lists them, `playerinfo?sub=setlineup&side=0&count=4&player0=...&player1=...&player2=...&player3=...`
   chooses them, the goalkeeper as `player0`. Always after `setteam`, which would undo it.
4. Pitch (`f_GAME_i_0300`): `stadium?sub=venuelist` lists the pitches, `stadium?sub=setvenuebyid&venueid=3` chooses one.
5. Rules (`f_GAME_i_0500`): `rules?sub=setrules&difficulty=1&headstarthome=0&headstartaway=0&endgame=1&matchtimesecs=360&goalstowin=5&gameball=1`, all seven at once.
6. Start: `_parent.Click("next")`. CommonComponents turns it into `NavTo?sub=navTo&currentId=f_GAME_0500_bnext_FRIENDLY`. That row of the navigation table leads
   to the section EXIT with the context FRIENDLY: the program marks the match as a friendly, takes the rules above, and answers with a loading screen.
   The loading screen sends `Playgame`, and the match loads.

Play Now is shorter: sides, then teams, then `f_GAME_0400_bdefault_GAMEON`. The program then puts its own rules in place (first to five goals, no head start, a fixed
ball), so `setrules` has no effect there; the difficulty stays. A screen of your own can send steps 1 to 5 by itself in this order, but it needs a way out:
a row of the navigation table whose section is EXIT and whose context is GAMEON or FRIENDLY. No command starts a match without one.

The contexts MINIGAME, RTSINTRO and RTSGAME start the juggling game (after `MiniGame?sub=setupGame`) and the matches of Rule the Street (after
`rts?sub=setupIntroGame`, or `rts?sub=selectEvent` and `rts?sub=runSelectedEvent`).

## Reading the result

After the match the screens of the match archive ask for it:

- `gamestats?sub=finalscore` gives both names and the score (`score_0` home, `score_1` away). No screen of the disc uses it, but the program answers it.
- `gamestats?sub=scoredesc` says how it was won and by which side (`winTeam`), `gamestats?sub=matchtime` how long it took.
- `gamestats` gives the table of statistics, `gamestats?sub=venueinfo` the teams and the place.
- `gamestats?sub=getSkillBills` and, in Rule the Street, `rts?sub=getRewards` give what was earned.
- `rules?sub=getgametype` tells which kind of match it was, `ingame?sub=rematch` and `ingame?sub=rematchswitch` play it again.
"""


def reference(known):
    """docs/menu-commands.md: every command and screen of our notes, for reading."""
    out, group = [INTRO], None
    named = lambda what, listed: [f"- {what}:"] + [f"  - `{k}`: {v}" for k, v in listed.items()] if listed else []
    for key, c in sorted(known["commands"].items(), key=lambda kc: (kc[0].partition("?")[0].lower(), kc[0])):
        head = key.partition("?")[0]
        if head != group: out.append(f"## {head}\n"); group = head
        rows = named("Arguments", c["arguments"]) + named("Answer", c["results"])
        seen = [t for t, yes in (("Known from the screens only.", c["source"] == "script"), ("Confirmed in the running game.", c["confirmed"])) if yes]
        out.append("\n".join([f"### `{key}`\n", " ".join([c["does"], *seen]), *([""] + rows if rows else [])]) + "\n")
    out.append("## Commands no screen sends\n\nThe program answers these as well, so a screen of your own can use them. In brackets: arguments; answer.\n")
    out.append("\n".join(f"- `{k}`: {v}" for k, v in known["unsent"].items()) + "\n")
    out.append("## Screens\n\nWhat every screen, part and background is for. In the navigation table `f_GAME_i_0100` is called `f_GAME_0100`.\n\n| Name | What it is for |\n| --- | --- |")
    return "\n".join(out) + "\n" + "".join(f"| `{k}` | {v} |\n" for k, v in known["screens"].items())


def preview_steps(screen, background=None, context=None, press=(), folders=()):
    """Reach the right screen manager before asking it to open a screen. folders: the mods, one of which may have it."""
    import menu_content, menu_sweep, menu_test
    m = re.fullmatch(r"f_([A-Za-z0-9]+)_(?:i_)?(\w+)", screen)
    if not m: raise ValueError(f"{screen} is not a screen's name (f_MAIN_i_0300). Parts and backgrounds show only inside a screen.")
    name = f"f_{m[1]}_{m[2]}"
    steps = list(menu_test.TO_MAIN)
    own = menu_test.mods_screens(folders).get((m[1], m[2]), (None, {}))[1]
    if own.get("in_match"):
        steps.extend([*menu_sweep.TO_PAUSE, f"go {m[1]} {m[2]} {background or menu_content.MATCH_BACKGROUND} {context or 'INGAME'}", f"screen {name}"])
    elif menu_sweep.in_match(name):
        # Pregame and the match itself need live game state. They cannot be entered from pause.
        if name in menu_sweep.IN_MATCH:
            steps.extend(menu_sweep.PLAY_NOW)
            steps.append(f"screen {name} 3000")
        else:
            steps.extend(menu_sweep.TO_PAUSE)
            if name != "f_INGAME_0200" or background or context:
                if not context:
                    context = menu_sweep.ways(Menus()).get(name, (None, "INGAME"))[1]
                steps.extend([f"go {m[1]} {m[2]} {background or 'f_INGAME_b_default'} {context}", f"screen {name}"])
    else:
        steps.append(f"go {m[1]} {m[2]} {background or ('own' if m[1].startswith('X') else 'f_bg_default')} {context or 'MAIN'}")
        if m[1].startswith("X"): steps.append(f"screen {name}")  # a mod's: it must open, and answer
    steps.extend(["wait 150", "shot screen"])
    used = set()
    for button in press:
        # Keep the game's input syntax, including controller prefixes and chords,
        # out of capture names. Preserve the original name for a single press.
        stem = "after-" + re.sub(r"[^A-Za-z0-9_-]+", "-", button).strip("-")[:48]
        shot, n = stem, 1
        while shot in used:
            n += 1
            shot = f"{stem}-{n}"
        used.add(shot)
        steps.extend([f"press {button}", "wait 60", f"shot {shot}"])
    return steps


def add_arguments(sub):
    p = sub.add_parser("menu", help="the game's own menus: list, show, find, commands, reference, map, verify")
    s = p.add_subparsers(dest="action", required=True)
    q = s.add_parser("list"); q.add_argument("word", nargs="?"); q.add_argument("--json", action="store_true")
    q = s.add_parser("show"); q.add_argument("screen"); q.add_argument("--json", action="store_true")
    q = s.add_parser("find"); q.add_argument("text"); q.add_argument("--in", dest="kind", choices=("text", "clip", "command", "part", "label")); q.add_argument("--json", action="store_true")
    q = s.add_parser("commands"); q.add_argument("word", nargs="?"); q.add_argument("--json", action="store_true")
    q = s.add_parser("reference"); q.add_argument("--out", type=Path, default=REFERENCE)
    q = s.add_parser("sweep"); q.add_argument("mods", nargs="*"); q.add_argument("--out", type=Path, required=True)
    q.add_argument("--only", metavar="REGEX", help="filter navigation ids, e.g. f_MAIN_0100"); q.add_argument("--renderer", choices=("classic", "gpu"), default="gpu")
    q = s.add_parser("map"); q.add_argument("--out", type=Path, required=True)
    s.add_parser("verify")
    for name in ("test", "preview"):
        q = s.add_parser(name, help="play a menu test" if name == "test" else "open one screen and take its picture")
        q.add_argument("what", help="a file of steps" if name == "test" else "a screen"); q.add_argument("mods", nargs="*"); q.add_argument("--out", type=Path, required=True)
        q.add_argument("--renderer", choices=("classic", "gpu"), default="gpu"); q.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
        q.add_argument("--card", type=Path, help="a memory card file to use and keep, for tests of saving; without it a new one each time")
        if name == "preview":
            q.add_argument("--watch", action="store_true", help="take the pictures again after every change to the mods, until Ctrl-C")
            q.add_argument("--background", help="override the front end or match background")
            q.add_argument("--context", help="override the navigation context")
            q.add_argument("--press", action="append", default=[], help="repeat to take a picture after each button press")


def main(a) -> int:
    if a.action == "sweep":
        import menu_sweep, sdk
        r = menu_sweep.sweep(a.out, [sdk.mod_folder(m) for m in a.mods], a.only, renderer=a.renderer)
        print(f"{r['opened']} of {r['of']} tested screens open, {len(r['left out'])} left out of {r['selected']} selected. See {a.out / 'sweep.json'}")
        if "why" in r: print(r["why"], file=sys.stderr)
        return 0 if r["ok"] else 1
    if a.action in ("test", "preview"):
        import menu_test, sdk
        folders = [sdk.mod_folder(m) for m in a.mods]
        if a.action == "test": steps = menu_test.read_steps(a.what)
        else: steps = preview_steps(a.what, a.background, a.context, a.press, folders)
        if getattr(a, "watch", False):
            if not folders: raise ValueError("--watch needs the folder of a mod to look at: sdk menu preview SCREEN MOD --watch --out DIR")
            try: menu_test.watch(steps, a.out, folders, say=lambda s: print(s, flush=True), renderer=a.renderer, env=a.env, card=a.card)
            except KeyboardInterrupt: return 0
        r = menu_test.run(steps, a.out, folders, renderer=a.renderer, env=a.env, card=a.card)
        print(json.dumps(r))
        return 0 if r["ok"] else 1
    if a.action == "reference":
        a.out.write_text(reference(notes()), encoding="utf-8")
        print(json.dumps({"commands": len(notes()["commands"]), "screens": len(notes()["screens"]), "out": str(a.out)}))
        return 0
    menus = Menus()
    if a.action == "list":
        rows = []
        for name, where in menus.names():
            if a.word and a.word.lower() not in name.lower() and a.word.lower() not in notes().get("screens", {}).get(name, "").lower(): continue
            m = menus.screen(name).movie
            rows.append({"name": name, "archives": where, "size": [m.width, m.height], "commands": len(commands(m)), "purpose": notes().get("screens", {}).get(name, "")})
        if a.json: print(json.dumps(rows, ensure_ascii=False))
        else:
            for r in rows: print(f"{r['name']:32} {'+'.join(r['archives']):6} {r['commands']:3} commands  {r['purpose']}")
    elif a.action == "show":
        if a.json:
            s = menus.screen(a.screen)
            print(json.dumps(summary(menus, s.name) | {"movie": A.describe(s.movie)}, ensure_ascii=False))
        else: print("\n".join(show(menus, a.screen)))
    elif a.action == "find":
        rows = find(menus, a.text, a.kind)
        if a.json: print(json.dumps([dict(zip(("screen", "in", "text"), r)) for r in rows], ensure_ascii=False))
        else:
            for r in rows: print(f"{r[0]:32} {r[1]:8} {r[2]}")
        return 0 if rows else 1
    elif a.action == "commands":
        out = {}
        for name, _ in menus.names():
            for c, args in commands(menus.screen(name).movie).items():
                row = out.setdefault(c, {"arguments": set(), "screens": []})
                row["arguments"] |= args; row["screens"].append(name)
        known = notes().get("commands", {})
        rows = [{"command": c, "arguments": sorted(r["arguments"]), "screens": r["screens"], "does": known.get(c, {}).get("does", "")}
                for c, r in sorted(out.items()) if not a.word or a.word.lower() in c.lower()]
        if a.json: print(json.dumps(rows, ensure_ascii=False))
        else:
            for r in rows: print(f"{r['command']}  ({', '.join(r['arguments'])})  {r['does']}\n    {', '.join(r['screens'][:6])}{' and more' if len(r['screens']) > 6 else ''}")
    elif a.action == "map":
        data = map_(menus, a.out)
        print(json.dumps({"screens": len(data["screens"]), "links": len(data["links"]), "unnamed_links": sum(l["click"] is None for l in data["links"]), "out": str(a.out)}))
    else:
        count, same, bad = verify(menus)
        print(json.dumps({"movies": count, "byte_identical": same, "different": bad}))
        return 1 if bad else 0
    return 0
