#!/usr/bin/env python3
"""The game's own menus, read from the player's disc (docs/menus.md).

  ./restreet sdk menu list [WORD]             every screen, part and background: size, title, how many commands it uses
  ./restreet sdk menu show SCREEN             one of them as readable text: layout, clips, texts, navigation, actions as script
  ./restreet sdk menu show SCREEN --json      the same as data, with every action disassembled
  ./restreet sdk menu find TEXT               where a text, command, clip, sound or picture is used
  ./restreet sdk menu commands [WORD]         the commands screens send to the game, and who sends them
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

NOTES = TOOLS / "apt" / "menu_notes.json"  # what each screen is for, in our own words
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


def commands(movie):
    """The commands a movie sends, as `name?sub=what`, with the names of their other arguments."""
    out = {}
    for code in movie.streams():
        for line in script(movie, code):
            for m in re.finditer(r'command\((.*)\);', line):
                parts = re.findall(r'"((?:[^"\\]|\\.)*)"', m[1].rsplit(",", 1)[0])
                whole = "*".join(parts)
                if not parts or whole.endswith(".swf") or not re.match(r"[A-Za-z]\w*(\?|$)", whole): continue
                head, _, args = whole.partition("?")
                keys = dict(a.split("=", 1) if "=" in a else (a, "") for a in args.split("&") if a)
                sub = keys.pop("sub", None)
                name = head + (f"?sub={sub.rstrip('*')}" if sub else "?" + "&".join(sorted(keys)) if head in ("mc", "pause") else "")
                out.setdefault(name, set()).update(k.strip("*") for k in keys if k.strip("*"))
    return out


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


def add_arguments(sub):
    p = sub.add_parser("menu", help="the game's own menus: list, show, find, commands, map, verify")
    s = p.add_subparsers(dest="action", required=True)
    q = s.add_parser("list"); q.add_argument("word", nargs="?"); q.add_argument("--json", action="store_true")
    q = s.add_parser("show"); q.add_argument("screen"); q.add_argument("--json", action="store_true")
    q = s.add_parser("find"); q.add_argument("text"); q.add_argument("--in", dest="kind", choices=("text", "clip", "command", "part", "label")); q.add_argument("--json", action="store_true")
    q = s.add_parser("commands"); q.add_argument("word", nargs="?"); q.add_argument("--json", action="store_true")
    q = s.add_parser("map"); q.add_argument("--out", type=Path, required=True)
    s.add_parser("verify")
    for name in ("test", "preview"):
        q = s.add_parser(name, help="play a menu test" if name == "test" else "open one screen and take its picture")
        q.add_argument("what", help="a file of steps" if name == "test" else "a screen"); q.add_argument("mods", nargs="*"); q.add_argument("--out", type=Path, required=True)
        q.add_argument("--renderer", choices=("classic", "gpu"), default="gpu"); q.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
        if name == "preview": q.add_argument("--background", default="f_bg_default"); q.add_argument("--context", default="MAIN"); q.add_argument("--press", action="append", default=[], help="buttons to press before the last picture")


def main(a) -> int:
    if a.action in ("test", "preview"):
        import menu_test, sdk
        folders = [sdk.mod_folder(m) for m in a.mods]
        if a.action == "test": steps = menu_test.read_steps(a.what)
        else:
            m = re.fullmatch(r"f_([A-Za-z]+)_(?:i_)?(\w+)", a.what)
            if not m: raise ValueError(f"{a.what} is not a screen's name (f_MAIN_i_0300). Parts and backgrounds show only inside a screen.")
            steps = [*menu_test.TO_MAIN, f"go {m[1]} {m[2]} {a.background} {a.context}", "wait 150", "shot screen",
                     *(x for b in a.press for x in (f"press {b}", "wait 60", f"shot after-{b}"))]
        r = menu_test.run(steps, a.out, folders, renderer=a.renderer, env=a.env)
        print(json.dumps(r))
        return 0 if r["ok"] else 1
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
