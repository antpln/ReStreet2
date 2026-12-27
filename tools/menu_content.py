#!/usr/bin/env python3
"""The "menus" of a mod's content.json: new screens, entries added to the game's menus, changes to what its screens show.

All of it is data. Conditions and texts are small expressions over the mod's own values, checked here and turned into the menus' own
instructions (tools/apt/actionscript.py) together with the SDK's parts (tools/apt/menu_parts.as). There is no loop a mod can write, so
nothing it says can keep the game busy, and nothing in it can reach a file or the network. docs/menus.md describes every field.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [p for p in (str(TOOLS), str(TOOLS / "apt")) if p not in sys.path]
import actionscript  # noqa: E402
import aptfile as A  # noqa: E402
from archive import Archive  # noqa: E402

MENUS_VERSION = 1
LOOK = "f_MAIN_i_0350"  # the screen a new one takes its picture from unless it says "like"
PARTS = "".join((TOOLS / "apt" / f"menu_{n}.as").read_text(encoding="utf-8") for n in ("values", "parts"))
EVENTS = "".join((TOOLS / "apt" / f"menu_{n}.as").read_text(encoding="utf-8") for n in ("values", "events"))
SOUNDS = re.compile(r"k[A-Z][A-Z0-9_]{1,40}\Z")
KEY = re.compile(r"[a-z][a-z0-9]{0,15}\Z")
VALUE = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
SCREEN = re.compile(r"f_[A-Za-z0-9]+_i_[A-Za-z0-9]+\Z")
FUNCTIONS = {"min": 2, "max": 2, "int": 1}
SIGNS = {"+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", "&&", "||", "!", "?", ":", "(", ")", ","}
MAX_ROWS, MAX_TEXT, MAX_DEPTH, MAX_ACTIONS = 200, 200, 6, 1000
BACK = {"MAIN": "MAIN:0100:f_bg_default:MAIN"}


class MenuError(ValueError): pass


def coded(text: str) -> str:
    """A text as a movie holds it: the game reads UTF-8 (a byte that is not freezes its menus), and aptfile gives a byte for a character."""
    return text.encode("utf-8").decode("latin-1")


def quoted(text: str) -> str: return '"' + coded(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def section(owner: str) -> str:
    """The section a mod's screens are in: f_SECTION_i_KEY."""
    name = re.sub(r"[^A-Z0-9]", "", owner.upper())[:16]
    return "X" + name


def storage(owner: str) -> str:
    """The mod in the names of its values: letters, digits and . _ - % only (a mod without an id is named by its folder), and short enough for
    the engine (kMaxKey in menu_link.hpp). The ":" behind it is in none of the engine's own names."""
    name = re.sub(r"[^A-Za-z0-9._-]", lambda m: "".join(f"%{b:02X}" for b in m[0].encode("utf-8", "surrogatepass")), owner)
    return name if len(name) <= 50 else f"{name[:33]}~{hashlib.sha256(owner.encode('utf-8', 'surrogatepass')).hexdigest()[:16]}"


def screen_name(owner: str, key: str) -> str: return f"f_{section(owner)}_i_{key}"


def fields(where: str, data, known, required=()) -> dict:
    if not isinstance(data, dict): raise MenuError(f"{where} must be one {{...}} object")
    for k in data:
        if k not in known: raise MenuError(f"{where}: unknown field {k!r}; it can have {', '.join(sorted(known))}")
    for k in required:
        if k not in data: raise MenuError(f"{where}: {k} is missing")
    return data


def number(where, value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high: raise MenuError(f"{where} must be a number from {low} to {high}, got {value!r}")
    return value


def asks(action, depth=0) -> bool:
    """Whether an action asks a question, on any way through its ifs."""
    if not isinstance(action, dict) or depth > MAX_DEPTH: return False
    return "ask" in action or any(asks(a, depth + 1) for k in ("then", "else") if isinstance(action.get(k), list) for a in action[k])


class Pack:
    """One mod's menus, checked against themselves; compiling needs the disc's screens (Menus)."""

    def __init__(self, owner: str, data: dict):
        self.owner, self.find, self.teams = owner, None, None  # find(kind, where, name) -> number, teams() -> [(number, name)]: from Menus.finish
        self.asking = False  # inside the answers of a question
        self.event = ""  # inside what is done at an event: its words can be read
        self.each = False  # inside a row made for each thing of a list: item and item_name can be read
        self.scope = ""  # in front of the values' names in the script: two mods' rows in one menu of the game have values of the same name
        self.live_goals = False
        self.matches, self.results = False, set()  # whether a match can be started, and the results of one that are read
        d = fields("menus", data, {"version", "values", "saved", "texts", "rulesets", "screens", "add", "change", "on"})
        version = d.get("version", MENUS_VERSION)
        if type(version) is not int or not 1 <= version <= MENUS_VERSION:
            raise MenuError(f"menus: version {version!r} is not one this ReStreet knows (1 to {MENUS_VERSION}); update ReStreet or the mod")
        self.values, self.actions = {}, 0
        for name, v in fields("menus.values", d.get("values", {}), d.get("values", {})).items():
            where = f"menus.values.{name}"
            if not VALUE.match(name) or name in FUNCTIONS or name in ("true", "false") or name.startswith(("match_", "event_")): raise MenuError(f"{where}: a value's name is lowercase letters, digits and _ (up to 32), and does not start with match_ or event_")
            if not isinstance(v, (bool, int, float, str)): raise MenuError(f"{where} must be a number, true or false, or a text: what the value starts as")
            if isinstance(v, str): self.plain(where, v)
            elif not isinstance(v, bool): number(where, v, -1e9, 1e9)
            self.values[name] = v
        self.saved = d.get("saved", [])
        if not isinstance(self.saved, list) or any(not isinstance(n, str) for n in self.saved): raise MenuError("menus.saved must be a list of values' names")
        for n in self.saved:
            if n not in self.values: raise MenuError(f"menus.saved: there is no value {n!r}; menus.values has {', '.join(sorted(self.values)) or 'none'}")
        self.texts = {}
        for name, langs in fields("menus.texts", d.get("texts", {}), d.get("texts", {})).items():
            where = f"menus.texts.{name}"
            if not VALUE.match(name): raise MenuError(f"{where}: a text's name is lowercase letters, digits and _")
            fields(where, langs, LANGUAGES, ("en",))
            for l, t in langs.items(): self.plain(f"{where}.{l}", t)
            self.texts[name] = langs
        self.rulesets = fields("menus.rulesets", d.get("rulesets", {}), d.get("rulesets", {}))
        for name, rules in self.rulesets.items():
            where = f"menus.rulesets.{name}"
            if not VALUE.match(name): raise MenuError(f"{where}: use a lowercase letter followed by lowercase letters, digits or _ (up to 32 characters)")
            fields(where, rules, RULE_FIELDS)
            self.match_rules(where, rules)  # validate even unused presets
        self.screens = fields("menus.screens", d.get("screens", {}), d.get("screens", {}))
        for key, s in self.screens.items():
            where = f"menus.screens.{key}"
            if not KEY.match(key): raise MenuError(f"{where}: a screen's name is lowercase letters and digits (up to 16)")
            fields(where, s, {"title", "like", "background", "rows", "items", "parts", "open", "prompts"}, ("title",))
            if "background" in s and not (isinstance(s["background"], str) and re.match(r"f_bg_\w+\Z", s["background"], re.A)): raise MenuError(f"{where}.background must be one of the game's, such as f_bg_default")
        for key, s in self.screens.items(): self.screen(f"menus.screens.{key}", s)  # they can lead to each other
        self.add = fields("menus.add", d.get("add", {}), d.get("add", {}))
        for name, rows in self.add.items():
            where = f"menus.add.{name}"
            if not SCREEN.match(name): raise MenuError(f"{where}: name one of the game's screens, such as f_MAIN_i_0350 (sdk menu list)")
            if name.startswith("f_INGAME_i_") and name != PAUSE:
                raise MenuError(f"{where}: in a match rows can only be added to {PAUSE}")
            self.rows_script(where, rows, native=name)
        self.on = fields("menus.on", d.get("on", {}), EVENT_NAMES)
        self.events_script()
        self.change = fields("menus.change", d.get("change", {}), d.get("change", {}))
        for name, c in self.change.items():
            where = f"menus.change.{name}"
            fields(where, c, {"clips", "texts"})
            for clip, e in fields(f"{where}.clips", c.get("clips", {}), c.get("clips", {})).items():
                w = f"{where}.clips.{clip}"
                fields(w, e, {"x", "y", "scale", "colour", "visible", "text"})
                for k in ("x", "y"):
                    if k in e: number(f"{w}.{k}", e[k], -2000, 2000)
                if "scale" in e: number(f"{w}.scale", e["scale"], 0.01, 20)
                if "colour" in e: colour(f"{w}.colour", e["colour"])
                if "visible" in e and not isinstance(e["visible"], bool): raise MenuError(f"{w}.visible must be true or false")
                if "text" in e: self.plain(f"{w}.text", e["text"])
            for old, new in fields(f"{where}.texts", c.get("texts", {}), c.get("texts", {})).items(): self.plain(f"{where}.texts.{old}", new)

    # -- texts and expressions
    def plain(self, where, text):
        if not isinstance(text, str) or len(text) > MAX_TEXT or any(ord(c) < 32 and c != "\n" for c in text) or "&" in text:
            raise MenuError(f"{where} must be a text of up to {MAX_TEXT} characters without &")
        try: text.encode("cp1252")
        except UnicodeEncodeError as e: raise MenuError(f"{where}: the game's fonts have no {text[e.start]!r}") from None
        return text

    def expression(self, where, text) -> str:
        """As script; raises for anything but numbers, texts, the mod's values, FUNCTIONS and SIGNS."""
        if isinstance(text, bool): return "1" if text else "0"
        if isinstance(text, (int, float)): return f"(0 - {-text})" if text < 0 else str(text)
        if not isinstance(text, str) or not text.strip() or len(text) > 500: raise MenuError(f"{where} must be an expression, such as \"wins > 3\"")
        out, k, last = [], 0, ""
        while k < len(text):
            m = actionscript.TOKEN.match(text, k)
            if not m or text.startswith(("//", "/*"), k): raise MenuError(f"{where}: {text[k]!r} cannot be used in an expression")
            k, kind, word = m.end(), m.lastgroup, m[0]
            if not kind: continue
            if kind == "text": self.plain(where, actionscript.unquote(word)); out.append(word)
            elif kind == "number": out.append(word)
            elif kind == "sign":
                if word not in SIGNS: raise MenuError(f"{where}: {word!r} cannot be used in an expression" + ("; compare with ==" if word == "=" else ""))
                out.append(word)
            elif word in ("true", "false"): out.append("1" if word == "true" else "0")
            elif word in FUNCTIONS: out.append({"int": "int"}.get(word, f"mod_{word}"))
            elif word in self.values: out.append(f'modV["{self.scope}{word}"]')
            elif word in ("item", "item_name") and self.each: out.append(f"this.{word}")
            elif word in EVENT_WORDS and self.event: out.append(f"modHappened.{word[6:]}")
            elif word in EVENT_WORDS: raise MenuError(f"{where}: {word} is known only in menus.on")
            elif word in RESULTS: self.results.add(word); out.append(f'modV["{word}"]')
            else: raise MenuError(f"{where}: there is no value {word!r}; menus.values has {', '.join(sorted(self.values)) or 'none'}")
        script = "(" + " ".join(out) + ")"
        depth = 0
        for w in out:
            depth += (w == "(") - (w == ")")
            if depth < 0: break
        try:
            if depth: raise actionscript.ScriptError("line 1: the brackets do not match")
            actionscript.compile_script(A.Movie(1, 1, 16, [[]], [None], [], [], []), f"x = {script};")
        except actionscript.ScriptError as e: raise MenuError(f"{where}: {text!r}: {str(e).split(': ', 1)[1]}") from None
        return script

    def text(self, where, text) -> str:
        """A text as a script expression: "@name" from menus.texts, "~kNAME" one of the game's, "{expression}" inside any other."""
        self.plain(where, text)
        if text.startswith("@"):
            if text[1:] not in self.texts: raise MenuError(f"{where}: menus.texts has no {text[1:]!r}")
            langs = self.texts[text[1:]]
            out = self.filled(where, langs["en"])
            for l, t in langs.items():
                if l != "en" and t != langs["en"]: out = f"(_parent.setLanguage == _parent.{LANGUAGES[l]} ? {self.filled(where, t)} : {out})"
            return out
        return self.filled(where, text)

    def filled(self, where, text):
        parts, out = re.split(r"\{([^{}]*)\}", text), []
        for k, p in enumerate(parts):
            if k % 2: out.append(f"({self.expression(where, p)} + \"\")")
            elif p: out.append(quoted(p))
        return " + ".join(out) if out else '""'

    # -- actions
    def do(self, where, actions, native=None, depth=0) -> str:
        if not isinstance(actions, list): raise MenuError(f"{where} must be a list of actions")
        if depth > MAX_DEPTH: raise MenuError(f"{where}: more than {MAX_DEPTH} ifs inside each other")
        out = []
        for n, a in enumerate(actions):
            w = f"{where}[{n}]"
            self.actions += 1
            if self.actions > MAX_ACTIONS: raise MenuError(f"{w}: a mod can have {MAX_ACTIONS} actions")
            if not isinstance(a, dict) or not a: raise MenuError(f"{w} must be one action, such as {{\"open\": \"screen\"}}")
            if native == PAUSE and any(k in a for k in ("open", "back", "match", "ask")):
                raise MenuError(f"{w}: pause rows can only set values, play sounds, and use random and if")
            if self.event and any(k in a for k in ("open", "back", "match", "ask")): raise MenuError(f"{w}: an event can only set values, play sounds, and use random and if")
            if a is not actions[-1] and asks(a): raise MenuError(f"{w}: what comes after a question would not wait for the answer; put it in the answers")
            kind = next((k for k in ("open", "back", "set", "if", "sound", "random", "match", "ask") if k in a), None)
            if kind == "open":
                fields(w, a, {"open", "background", "context"})
                out.append(f'modOpen("{self.target(w, a)}", {1 if native else 0});')
            elif kind == "back": fields(w, a, {"back"}); out.append("modBack();")
            elif kind == "set":
                fields(w, a, {"set"})
                for name, e in fields(f"{w}.set", a["set"], self.values).items(): out.append(f'modSet("{self.scope}{name}", "{self.key(name)}", {self.expression(f"{w}.set.{name}", e)});')
            elif kind == "random":
                fields(w, a, {"random", "of"}, ("of",))
                if a["random"] not in self.values: raise MenuError(f"{w}: there is no value {a['random']!r}")
                out.append(f'modRandom("{self.scope}{a["random"]}", "{self.key(a["random"])}", {self.expression(f"{w}.of", a["of"])});')
            elif kind == "sound":
                fields(w, a, {"sound"})
                if not isinstance(a["sound"], str) or not SOUNDS.match(a["sound"]): raise MenuError(f"{w}.sound must be one of the game's sound names, such as kCMN_MENU_SELECT")
                out.append(f'modSound("{a["sound"]}");')
            elif kind == "if":
                fields(w, a, {"if", "then", "else"}, ("then",))
                out.append(f'if ({self.expression(f"{w}.if", a["if"])}) {{ {self.do(f"{w}.then", a["then"], native, depth + 1)} }} else {{ {self.do(f"{w}.else", a.get("else", []), native, depth + 1)} }}')
            elif kind == "ask":
                fields(w, a, {"ask", "answers"}, ("answers",))
                if self.asking: raise MenuError(f"{w}: an answer cannot ask again; open a screen instead")
                answers = a["answers"]
                if not isinstance(answers, list) or not 1 <= len(answers) <= 3: raise MenuError(f"{w}.answers must be a list of one to three answers")
                names, acts, self.asking = [], [], True
                try:
                    for k, x in enumerate(answers):
                        fields(f"{w}.answers[{k}]", x, {"text", "do"}, ("text",))
                        if isinstance(x["text"], str) and "|" in x["text"]: raise MenuError(f"{w}.answers[{k}].text cannot have a |")
                        names.append(self.text(f"{w}.answers[{k}].text", x["text"]))
                        acts.append(f'function () {{ {self.do(f"{w}.answers[{k}].do", x.get("do", []), native, depth + 1)} }}')
                finally: self.asking = False
                out.append(f"modAsk(this, {self.text(f'{w}.ask', a['ask'])}, [{', '.join(names)}], [{', '.join(acts)}]);")
            elif kind == "match": out.append(self.match(w, fields(w, a, {"match"})["match"]))
            else: raise MenuError(f"{w}: unknown action {next(iter(a))!r}; there are open, back, set, random, sound, match, ask and if")
        return " ".join(out)

    def events_script(self) -> str:
        """An object with a function for each event, and values() to read the mod's values before one."""
        self.results, out = set(), []
        for name, actions in self.on.items():
            self.event = name
            out.append(f"{name}: function () {{ {self.do(f'menus.on.{name}', actions, False)} }}")
        self.event = ""
        return "{" + ", ".join([f"values: function () {{ {self.values_script()} }}", *out]) + "}"

    def key(self, name): return f"{storage(self.owner)}:{name}"

    def thing(self, where, kind, v) -> str:
        """A team, stadium or player: {"value": "expression"} (its number), or its name, a mod's key, or its number."""
        if isinstance(v, dict): return self.expression(where, fields(where, v, {"value"}, ("value",))["value"])
        if type(v) not in (int, str): raise MenuError(f"{where} must be the name of a {kind}, its number, or {{\"value\": \"an expression\"}}")
        if self.find is None: return "0"  # what the disc and the other mods have is known when the menus are put together
        try: return str(self.find(kind, where, v))
        except ValueError as e: raise MenuError(str(e)) from None

    def goal_hook(self, where, hooks):
        fields(where, hooks, {"goal"}, ("goal",))
        where += ".goal"
        keys = ("side", "home", "away", "add", "min", "max")
        h = fields(where, hooks["goal"], keys, keys)
        if h["side"] not in ("scoring", "conceding"):
            raise MenuError(f"{where}.side must be scoring or conceding")
        for k in ("min", "max", "add"):
            if type(h[k]) is not int or not -1000000 <= h[k] <= 1000000:
                raise MenuError(f"{where}.{k} must be an integer from -1000000 to 1000000")
        if h["min"] >= h["max"]: raise MenuError(f"{where}.max must be above min")
        if h["home"] == h["away"]: raise MenuError(f"{where}: name separate home and away counters")
        for side in ("home", "away"):
            name = h[side]
            if not isinstance(name, str) or type(self.values.get(name)) is not int:
                raise MenuError(f"{where}.{side} must name an integer in menus.values")
            if not h["min"] <= self.values[name] <= h["max"]:
                raise MenuError(f"{where}.{side}: the starting value of {name} must be between min and max")
        # Compact data in console RAM, never a callback into the mod's own code.
        return " ".join([h["side"], self.key(h["home"]), self.key(h["away"]),
                         *(str(h[k]) for k in ("add", "min", "max")),
                         str(self.values[h["home"]]), str(self.values[h["away"]])])

    def match_rules(self, where, m):
        out = {}
        if "hooks" in m:
            out["goalHook"] = quoted(self.goal_hook(f"{where}.hooks", m["hooks"]))
        order = m.get("decide_by", [])
        if "decide_by" in m:
            if not isinstance(order, list) or not 1 <= len(order) <= len(STATS):
                raise MenuError(f"{where}.decide_by must be a nonempty list of up to {len(STATS)} final stats")
            for i, stat in enumerate(order):
                if stat not in STATS: raise MenuError(f"{where}.decide_by[{i}] must be one of {', '.join(STATS)}")
                if stat in order[:i]: raise MenuError(f"{where}.decide_by[{i}] repeats {stat}")
        out["decide"] = quoted(",".join(order))
        end = m.get("end", "goals")
        if not isinstance(end, str) or end not in ENDS: raise MenuError(f"{where}.end must be one of {', '.join(ENDS)}")
        out["end"] = str(list(ENDS).index(end))
        level = m.get("difficulty", "medium")
        if isinstance(level, dict): out["difficulty"] = self.thing(f"{where}.difficulty", "", level)
        elif level in DIFFICULTY: out["difficulty"] = str(DIFFICULTY.index(level))
        else: raise MenuError(f"{where}.difficulty must be one of {', '.join(DIFFICULTY)}, or {{\"value\": \"an expression\"}} from 0 to 3")
        for k, start, low, high in (("target", ENDS[end], 1, 1000000), ("seconds", 360, 10, 3600), ("ball", 1, 1, 13)):
            v = m.get(k, start)
            if isinstance(v, dict): out[k] = self.thing(f"{where}.{k}", "", v); continue
            number(f"{where}.{k}", v, low, high)
            if type(v) is not int: raise MenuError(f"{where}.{k} must be a whole number")
            out[k] = str(v)
        start = m.get("head_start", [0, 0])
        if not isinstance(start, list) or len(start) != 2 or any(type(v) is not int or not 0 <= v <= 20 for v in start): raise MenuError(f"{where}.head_start must be two whole numbers from 0 to 20, home first")
        out["starthome"], out["startaway"] = map(str, start)
        return out

    def match(self, where, m) -> str:
        self.matches = True
        fields(where, m, {"home", "away", "stadium", "home_players", "away_players", "ruleset", *RULE_FIELDS, "pads", "then"}, ("home", "away", "then"))
        out = {"home": self.thing(f"{where}.home", "team", m["home"]), "away": self.thing(f"{where}.away", "team", m["away"])}
        if "stadium" in m: out["stadium"] = self.thing(f"{where}.stadium", "stadium", m["stadium"])
        for side in ("home", "away"):
            if f"{side}_players" in m:
                four = m[f"{side}_players"]
                if not isinstance(four, list) or len(four) != 4: raise MenuError(f"{where}.{side}_players must be four players, the goalkeeper first")
                out[f"{side}players"] = "[" + ", ".join(self.thing(f"{where}.{side}_players[{k}]", "player", p) for k, p in enumerate(four)) + "]"
        if "ruleset" in m:
            name = m["ruleset"]
            if not isinstance(name, str) or name not in self.rulesets:
                raise MenuError(f"{where}.ruleset: name a preset in menus.rulesets, got {name!r}")
            defaults = self.rulesets[name].copy()
            # A target in trick points cannot double as a number of goals.
            if "end" in m and m["end"] != defaults.get("end", "goals"):
                defaults.pop("target", None)
            m = {**defaults, **m}
        out.update(self.match_rules(where, m))
        if "hooks" in m: self.live_goals = True
        pads = m.get("pads", ["home"])
        if not isinstance(pads, list) or not len(pads) <= 4 or any(p not in PAD_SIDES for p in pads): raise MenuError(f"{where}.pads must be up to four of home, away and none, controller 1 first")
        out["pads"] = "[" + ", ".join(f"({PAD_SIDES[p]})" for p in (pads + ["none"] * 4)[:4]) + "]"
        # nothing is on the screen when the menus come back, so there is no background to keep
        then = {"open": m["then"], **({} if self.screens.get(m["then"] if isinstance(m["then"], str) else "", {}).get("background") else {"background": "f_bg_default"})}
        out["then"] = quoted(self.target(f"{where}.then", then))
        return "modMatch({" + ", ".join(f"{k}: {v}" for k, v in out.items()) + "});"

    def target(self, where, a) -> str:
        to = a["open"]
        background, context = a.get("background", ""), a.get("context", "MAIN")
        for k, v in (("background", background), ("context", context)):
            if not isinstance(v, str) or not re.match(r"\w*\Z", v, re.A) or k == "context" and "_" in v: raise MenuError(f"{where}.{k} must be a name")
        if isinstance(to, str) and to in self.screens: return f"{section(self.owner)}:{to}:{background or self.screens[to].get('background', '')}:{context}"
        if isinstance(to, str) and SCREEN.match(to):
            _, s, _, sub = to.split("_")
            return f"{s}:{sub}:{background}:{context}"
        raise MenuError(f"{where}: there is no screen {to!r}; menus.screens has {', '.join(sorted(self.screens)) or 'none'}, or name one of the game's (f_MAIN_i_0300)")

    # -- rows
    def rows_script(self, where, rows, native=None) -> str:
        if not isinstance(rows, list) or len(rows) > MAX_ROWS: raise MenuError(f"{where} must be a list of up to {MAX_ROWS} rows")
        out = []
        for n, r in enumerate(rows):
            w = f"{where}[{n}]"
            fields(w, r, {"text", "if", "value", "do", "toggle", "choice", "slider", "each"}, ("text",))
            if native == PAUSE and "each" in r:
                raise MenuError(f"{w}.each: use individual rows in the pause menu")
            each = self.source(f"{w}.each", r["each"]) if "each" in r else None
            self.each = each is not None
            f = {"text": f"return {self.text(f'{w}.text', r['text'])};"}
            if "if" in r: f["show"] = f"return {self.expression(f'{w}.if', r['if'])};"
            if "value" in r: f["value"] = f"return {self.text(f'{w}.value', r['value'])};"
            special = [k for k in ("toggle", "choice", "slider") if k in r]
            if len(special) > 1 or special and "value" in r: raise MenuError(f"{w}: a row has one of value, toggle, choice and slider")
            if special:
                kind, s = special[0], r[special[0]]
                name = s if kind == "toggle" else fields(f"{w}.{kind}", s, {"value", "options"} if kind == "choice" else {"value", "min", "max", "step"},
                                                         ("value", "options") if kind == "choice" else ("value", "min", "max"))["value"]
                if not isinstance(name, str) or name not in self.values: raise MenuError(f"{w}.{kind}: there is no value {name!r} in menus.values")
                if isinstance(self.values[name], str): raise MenuError(f"{w}.{kind}: the value {name} must start as a number" + (" or true or false" if kind == "toggle" else ""))
                v, put = f'modV["{self.scope}{name}"]', f'modSet("{self.scope}{name}", "{self.key(name).replace("%", "%%")}", %s);'
                if kind == "toggle":
                    f["value"] = f'return {v} ? "~kMENU_ON" : "~kMENU_OFF";'
                    f["turn"] = put % f"{v} ? 0 : 1"
                elif kind == "choice":
                    options = s["options"]
                    if not isinstance(options, list) or not 2 <= len(options) <= 64: raise MenuError(f"{w}.choice.options must be a list of 2 to 64 texts; the value is the place in it, from 0")
                    f["value"] = "var o = [" + ", ".join(self.text(f"{w}.choice.options[{k}]", o) for k, o in enumerate(options)) + f"]; return o[{v}];"
                    f["turn"] = put % f"({v} + by + {len(options)}) % {len(options)}"
                else:
                    low, high = (number(f"{w}.slider.{k}", s[k], -1e6, 1e6) for k in ("min", "max"))
                    step = number(f"{w}.slider.step", s.get("step", 1), 0.001, 1e6)
                    if low >= high: raise MenuError(f"{w}.slider: min must be below max")
                    e = lambda x: self.expression(w, x)
                    f["value"] = f'return {v} + "";'
                    f["turn"] = put % f"mod_min({e(high)}, mod_max({e(low)}, {v} + by * {e(step)}))"
            if "do" in r: f["act"] = self.do(f"{w}.do", r["do"], native)
            elif special: f["act"] = "this.turn(1);"
            row = ", ".join(f"{k}: function ({'by' if k == 'turn' else ''}) {{ {body} }}" for k, body in f.items())
            out.append(f"modEach({each}, function (item, name) {{ return {{item: item, item_name: name, {row}}}; }})" if self.each else "{" + row + "}")
            self.each = False
        return "modJoin([" + ", ".join(out) + "])"

    def source(self, where, what) -> str:
        """The list a row is made for each thing of."""
        if what == "teams": return "[" + ", ".join(f"[{n}, {quoted(t)}]" for n, t in (self.teams() if self.teams else [])) + "]"
        if what == "stadiums": return "modStadiums()"
        if isinstance(what, dict) and set(what) == {"players"}: return f"modPlayers({self.thing(f'{where}.players', 'team', what['players'])})"
        raise MenuError(f"{where} must be \"teams\", \"stadiums\" or {{\"players\": a team}}")

    def values_script(self) -> str:
        number_of = lambda v: "0" if isinstance(v, str) else "1"
        start = lambda v: quoted(v) if isinstance(v, str) else self.expression("menus.values", v)
        own = [f'modLoad("{self.scope}{n}", "{self.key(n)}", {start(v)}, {number_of(v)});' for n, v in self.values.items()]
        return "\n".join(own + [f'modLoad("{n}", "match.{n[6:]}", {quoted(RESULTS[n]) if isinstance(RESULTS[n], str) else 0}, {number_of(RESULTS[n])});' for n in sorted(self.results)])

    def screen(self, where, s) -> str:
        """Everything of a screen but its picture, as script."""
        self.results = set()
        if "like" in s and not (isinstance(s["like"], str) and SCREEN.match(s["like"])): raise MenuError(f"{where}.like must be one of the game's screens, such as {LOOK}")
        r = fields(f"{where}.rows", s.get("rows", {}), {"x", "y", "step", "count", "value_x"})
        for k in ("x", "y", "value_x"):
            if k in r: number(f"{where}.rows.{k}", r[k], 0, 640)
        if "step" in r: number(f"{where}.rows.step", r["step"], 8, 200)
        if "count" in r and (type(r["count"]) is not int or not 1 <= r["count"] <= 14): raise MenuError(f"{where}.rows.count must be a whole number from 1 to 14")
        texts, pictures = [], []
        for n, p in enumerate(s.get("parts", []) if isinstance(s.get("parts", []), list) else [None]):
            w = f"{where}.parts[{n}]"
            if isinstance(p, dict) and "picture" in p:
                fields(w, p, {"picture", "x", "y", "width", "height", "if"}, ("x", "y"))
                for k, low, high in (("x", 0, 640), ("y", 0, 480), ("width", 8, 640), ("height", 8, 480)):
                    if k in p: number(f"{w}.{k}", p[k], low, high)
                of = fields(f"{w}.picture", p["picture"], PICTURES)
                if len(of) != 1: raise MenuError(f"{w}.picture must be one of {', '.join(PICTURES)}, such as {{\"team\": \"Brazil\"}}")
                (kind, what), = of.items()
                shown = self.expression(f"{w}.if", p["if"]) if "if" in p else "1"
                texts.append('function () { return ""; }')  # the parts' numbers are those of the fields
                pictures.append(f'{{clip: "modPicture{n}", last: 0 - 1, shown: function () {{ return {shown}; }}, index: function () {{ return {self.thing(f"{w}.picture.{kind}", kind, what)}; }}}}')
                continue
            fields(w, p, {"text", "x", "y", "width", "size", "lines", "colour", "align", "if"}, ("text", "x", "y"))
            if "lines" in p and (type(p["lines"]) is not int or not 1 <= p["lines"] <= 20): raise MenuError(f"{w}.lines must be a whole number from 1 to 20")
            for k, low, high in (("x", 0, 640), ("y", 0, 480), ("width", 8, 640), ("size", 8, 80)):
                if k in p: number(f"{w}.{k}", p[k], low, high)
            if "colour" in p: colour(f"{w}.colour", p["colour"])
            if p.get("align", "left") not in ALIGN: raise MenuError(f"{w}.align must be left, right or centre")
            t = self.text(f"{w}.text", p["text"])
            texts.append(f"function () {{ return {self.expression(f'{w}.if', p['if']) + ' ? ' + t + ' : ' + quoted('') if 'if' in p else t}; }}")
        prompts = fields(f"{where}.prompts", s.get("prompts", {}), {"select", "back"})
        for k, t in prompts.items(): self.plain(f"{where}.prompts.{k}", t)
        rest = [f"modRows = {self.rows_script(f'{where}.items', s.get('items', []))};", f"modFields = [{', '.join(texts)}];", f"modPictures = [{', '.join(pictures)}];",
                f"function modStart() {{ {self.do(f'{where}.open', s.get('open', []))} }}", f"modTitle = {self.text(f'{where}.title', s['title'])};"]
        return "\n".join([self.values_script(), *rest])  # the values last: by now it is known which results of a match are read


RULE_FIELDS = {"hooks", "decide_by", "difficulty", "end", "target", "seconds", "head_start", "ball"}
ENDS = {"time": 5, "goals": 5, "gamebreaker points": 4, "trick points": 10000, "goal difference": 2, "back to basics": 5, "panna": 4}  # and the usual target
DIFFICULTY = ("easy", "medium", "hard", "super hard")
PAD_SIDES = {"home": "0 - 1", "none": "0", "away": "1"}
# What a mod's texts and conditions can read after a match, and what each is before the first one.
STATS = ("score", "shots", "points", "beats", "possession", "goals", "attempted_beats", "blocked_beats", "gamebreakers", "combo", "combo_value")
RESULTS = {"match_rule_winner": "", "match_state": "", "match_winner": "", "match_time": "", "match_home_goals": 0, "match_away_goals": 0,
           **{f"match_{side}_{s}": 0 for side in ("home", "away") for s in STATS}}
PAUSE = "f_INGAME_i_0200"
AFTER_MATCH, RESULT = "f_INGAME_i_1000", TOOLS / "apt" / "menu_result.as"
# What happens in the game (tools/apt/menu_events.as), and what can be read then.
EVENT_NAMES = ("screen_opened", "screen_closed", "match_started", "match_paused", "match_resumed", "goal", "match_ended")
EVENT_WORDS = ("event_screen", "event_side", "event_home_goals", "event_away_goals")
ALIGN = {"left": 0, "right": 1, "centre": 2}
LANGUAGES = {"en": "LANGUAGE_FE_ENGLISH", "fr": "LANGUAGE_FE_FRENCH", "de": "LANGUAGE_FE_GERMAN", "es": "LANGUAGE_FE_SPANISH", "it": "LANGUAGE_FE_ITALIAN"}
HELPERS = "function mod_min(a, b) { return a < b ? a : b; }\nfunction mod_max(a, b) { return a > b ? a : b; }\n"


def schema() -> dict:
    """The menus section, for sdk schema. What names lead to is checked by Pack."""
    text = {"type": "string", "maxLength": MAX_TEXT}
    expr = {"type": ["string", "number", "boolean"], "description": "an expression over the mod's values, such as wins > 3"}
    obj = lambda required=(), **p: {"type": "object", "additionalProperties": False, "properties": p, **({"required": list(required)} if required else {})}
    names = lambda of: {"type": "object", "additionalProperties": of}
    num = lambda low, high: {"type": "number", "minimum": low, "maximum": high}
    ref = lambda n: {"$ref": f"#/properties/menus/$defs/{n}"}
    thing = {"oneOf": [{"type": ["string", "integer"]}, obj(("value",), value=expr)]}
    amount = lambda low, high: {"oneOf": [{"type": "integer", "minimum": low, "maximum": high}, obj(("value",), value=expr)]}
    ink = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$"}
    four = {"type": "array", "items": thing, "minItems": 4, "maxItems": 4, "description": "the goalkeeper first"}
    do = {"type": "array", "items": ref("action")}
    rule_name = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,31}$"}
    counter = {"type": "integer", "minimum": -1000000, "maximum": 1000000}
    goal = obj(("side", "home", "away", "add", "min", "max"), side={"enum": ["scoring", "conceding"]},
               home=rule_name, away=rule_name, add=counter, min=counter, max=counter)
    rules = dict(hooks=obj(("goal",), goal=goal),
                 decide_by={"type": "array", "items": {"enum": list(STATS)}, "minItems": 1, "maxItems": len(STATS), "uniqueItems": True},
                 difficulty={"oneOf": [{"enum": list(DIFFICULTY)}, obj(("value",), value=expr)]}, end={"enum": list(ENDS)}, target=amount(1, 1000000), seconds=amount(10, 3600),
                   ball=amount(1, 13), head_start={"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 20}, "minItems": 2, "maxItems": 2})
    actions = [obj(("open",), open={"type": "string"}, background={"type": "string"}, context={"type": "string"}), obj(("back",), back={"const": True}),
               obj(("set",), set=names(expr)), obj(("random", "of"), random={"type": "string"}, of=expr), obj(("sound",), sound={"type": "string", "pattern": "^k[A-Z][A-Z0-9_]+$"}),
               obj(("if", "then"), **{"if": expr, "then": do, "else": do}),
               obj(("ask", "answers"), ask=text, answers={"type": "array", "items": obj(("text",), text=text, do=do), "minItems": 1, "maxItems": 3}),
               obj(("match",), match=obj(("home", "away", "then"), home=thing, away=thing, stadium=thing, home_players=four, away_players=four,
                   ruleset=rule_name, **rules,
                   pads={"type": "array", "items": {"enum": list(PAD_SIDES)}, "maxItems": 4}, then={"type": "string"}))]
    row = obj(("text",), text=text, value=text, do=do, toggle={"type": "string"},
              choice=obj(("value", "options"), value={"type": "string"}, options={"type": "array", "items": text, "minItems": 2, "maxItems": 64}),
              slider=obj(("value", "min", "max"), value={"type": "string"}, min={"type": "number"}, max={"type": "number"}, step={"type": "number", "exclusiveMinimum": 0}),
              each={"oneOf": [{"enum": ["teams", "stadiums"]}, obj(("players",), players=thing)]}, **{"if": expr})
    rows = {"type": "array", "items": ref("row"), "maxItems": MAX_ROWS}
    shown = {"oneOf": [obj((k,), **{k: thing}) for k in PICTURES]}
    part = {"oneOf": [obj(("picture", "x", "y"), picture=shown, x=num(0, 640), y=num(0, 480), width=num(8, 640), height=num(8, 480), **{"if": expr}), obj(("text", "x", "y"), text=text, x=num(0, 640), y=num(0, 480), width=num(8, 640), size=num(8, 80), lines={"type": "integer", "minimum": 1, "maximum": 20}, colour=ink, align={"enum": list(ALIGN)}, **{"if": expr})]}
    screen = obj(("title",), title=text, like={"type": "string", "pattern": "^f_[A-Za-z0-9]+_i_[A-Za-z0-9]+$"}, background={"type": "string", "pattern": "^f_bg_"}, items=rows,
                 rows=obj(x=num(0, 640), y=num(0, 640), step=num(8, 200), count={"type": "integer", "minimum": 1, "maximum": 14}, value_x=num(0, 640)),
                 parts={"type": "array", "items": part}, open=do, prompts=obj(select=text, back=text))
    clip = obj(x=num(-2000, 2000), y=num(-2000, 2000), scale=num(0.01, 20), colour=ink, visible={"type": "boolean"}, text=text)
    return {**obj(version={"type": "integer", "minimum": 1, "maximum": MENUS_VERSION}, values=names({"type": ["number", "boolean", "string"]}),
                  saved={"type": "array", "items": {"type": "string"}, "description": "the values that go with the player's save"},
                  rulesets={**names(obj(**rules)), "propertyNames": rule_name},
                  texts=names(obj(("en",), **{l: text for l in LANGUAGES})), screens={**names(ref("screen")), "propertyNames": {"pattern": "^[a-z][a-z0-9]{0,15}$"}},
                  on=obj(**{n: do for n in EVENT_NAMES}), add=names(rows), change=names(obj(clips=names(clip), texts=names(text)))),
            "$defs": {"action": {"oneOf": actions}, "row": row, "screen": screen}}


def colour(where, text) -> int:
    if not isinstance(text, str) or not re.match(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?\Z", text): raise MenuError(f"{where} must be a colour such as #ffcc00")
    v = bytes.fromhex(text[1:]) + (b"\xff" if len(text) == 7 else b"")
    return v[3] << 24 | v[0] << 16 | v[1] << 8 | v[2]


def resources(owner: str, data) -> dict:
    """What another mod's menus could change too: {resource: how to name it}. Rows added to one menu do not clash."""
    out = {}
    if not isinstance(data, dict): return out
    if data.get("screens"): out["section", section(owner)] = f"the menu section {section(owner)} (from the mod's id)"
    for name, c in (data.get("change") or {}).items() if isinstance(data.get("change"), dict) else ():
        if not isinstance(c, dict): continue
        clips, texts = (c.get(k) if isinstance(c.get(k), dict) else {} for k in ("clips", "texts"))
        for clip, e in clips.items():
            for k in e if isinstance(e, dict) else (): out["clip", name, clip, k] = f"the {k} of {clip} in the menu {name}"
        for old in texts: out["text", name, old] = f"the text {old!r} in the menu {name}"
    return out


def place(depth, character, x, y, name=None, code=None, matrix=(1.0, 0.0, 0.0, 1.0)):
    P = A.Place
    return P(P.CHARACTER | P.MATRIX | (P.NAME if name else 0) | (P.ACTIONS if code else 0), depth, character, matrix, float(x), float(y), name=name,
             actions=[A.ClipAction(0x40000, 0, code)] if code else None)


def change_archive(name):
    return "IG" if name.startswith("f_INGAME_i_") else "FE"


class Menus:
    """Collects the mods' menus, then writes them into the layer."""

    def __init__(self, layer):
        self.layer, self.packs, self.sizes = layer, [], {}

    def archives(self, packs):
        archives = {"FE": Archive(self.layer)}
        if any(PAUSE in p.add or any(change_archive(n) == "IG" for n in p.change) for p in packs):
            archives["IG"] = Archive(self.layer, "IG")
        return archives

    def apply(self, owner: str, data, declared=()) -> None:
        """declared: the mods this one says it goes on top of."""
        pack = Pack(owner, data)
        pack.declared = set(declared)
        archives = self.archives([pack])
        fe = archives["FE"]
        for key, s in pack.screens.items():
            if s.get("like", LOOK) not in fe: raise MenuError(f"menus.screens.{key}.like: the game has no screen {s['like']}")
        for name in pack.change:
            if name not in archives[change_archive(name)]: raise MenuError(f"menus.change.{name}: the game has no such screen (sdk menu list)")
        for name in pack.add:
            target = archives[change_archive(name)]
            if name not in target: raise MenuError(f"menus.add.{name}: the game has no such screen (sdk menu list)")
            spots(name, target.read(name).movie)
        self.packs.append(pack)

    def saved(self) -> dict:
        """{mod: the names its saved values have in the engine}, for the save extension."""
        return {p.owner: [p.key(n) for n in dict.fromkeys(p.saved)] for p in self.packs if p.saved}

    def refuse_shared_labels(self, archives) -> None:
        """One mod names a label by its clip, another by its words: `resources` cannot see that they are the same one."""
        order = {id(p): n for n, p in enumerate(self.packs)}
        def on_top(p, q):
            low, high = sorted((p, q), key=lambda x: order[id(x)])
            return low.owner in high.declared  # as restreet_mods.overlaps: only the later one can say so
        for p in self.packs:
            for name, c in p.change.items():
                clips = {k for k, e in c.get("clips", {}).items() if "text" in e}
                others = [(q, old) for q in self.packs if q is not p and not on_top(p, q) for old in q.change.get(name, {}).get("texts", {})]
                if not clips or not others: continue
                movie = archives[change_archive(name)].read(name).movie
                for i in movie.items():
                    if not isinstance(i, A.Place) or i.name not in clips: continue
                    said = {code[k + 1].value for code, k in labels(i)}
                    for q, old in others:
                        if coded(old) in said:
                            raise MenuError(f"{p.owner} and {q.owner} both change the text {old!r} of {i.name} in the menu {name}. Turn one of them off")

    def finish(self, find=None, teams=None) -> None:
        """find(kind, where, name): the number of a team, stadium or player; teams(): every team's number and name."""
        if not self.packs: return
        for p in self.packs: p.find, p.teams, p.actions = find, teams, 0
        archives = self.archives(self.packs)
        fe, added = archives["FE"], {}
        self.refuse_shared_labels(archives)
        for p in self.packs:
            for name, c in p.change.items():
                target = archives[change_archive(name)]
                s = target.read(name); change(name, s.movie, c, p); target.put(s)
            if SHARED not in fe and any("picture" in x for d in p.screens.values() for x in d.get("parts", [])): fe.put(shared_parts(fe))
            for key, d in p.screens.items(): fe.put(new_screen(fe, p, key, d))
            for name, rows in p.add.items(): added.setdefault(name, []).append((p, rows))
        for name, more in added.items():
            target = archives[change_archive(name)]
            s = target.read(name); extend(name, s.movie, more); target.put(s)
        self.sizes = {}
        for target in archives.values(): self.sizes.update(target.save())
        waiting = [p for p in self.packs if p.on]
        # The screen manager starts and stops score observation even without menu listeners.
        if waiting or any(p.live_goals for p in self.packs):
            handlers = []
            for n, p in enumerate(waiting):
                p.scope = f"m{n}_"; handlers.append(p.events_script()); p.scope = ""
            script = EVENTS + HELPERS + f"modHandlers = [{', '.join(handlers)}];\n"
            for which in ("FE", "IG"):  # the screen manager of the menus, and the one of a match
                a = Archive(self.layer, which)
                s = a.read("CommonComponents"); s.movie.frames[0].append(A.Action(compiled("menus.on", s.movie, script)))
                a.put(s); self.sizes.update(a.save())
        if waiting or any(p.matches for p in self.packs):
            ig = Archive(self.layer, "IG")
            s = ig.read(AFTER_MATCH)
            s.movie.frames[0].append(A.Action(compiled(AFTER_MATCH, s.movie, RESULT.read_text(encoding="utf-8"))))
            ig.put(s); self.sizes.update(ig.save())


def character(movie, name, package="CommonComponents"):
    """The number of a clip of a package of shared parts in this movie, imported if it is not yet."""
    for i in movie.imports:
        if tuple(i[:2]) == (package, name): return i[2]
    movie.characters.append(None)
    movie.imports.append([package, name, len(movie.characters) - 1])
    return len(movie.characters) - 1


def variables(movie, **values):
    return actionscript.compile_script(movie, "".join(f"{k} = {v};" for k, v in values.items()))


# Pictures the game itself swaps by number: any quad does, with the file its picture comes from. The quad is the ball of the rules screen, the
# smallest screen with one, 36 wide and high; its package has that screen's shapes and pictures and nothing else of it.
SHARED, DONOR, QUAD = "modparts", "f_GAME_i_0500", (0.5, 1.6, 36.0)
PICTURES = {"team": ("teamflag", "teamflag"), "player": ("portl", "playerl"), "stadium": ("venuelg", "venuelg")}


def shared_parts(fe):
    s = copy.deepcopy(fe.read(DONOR)); s.name = SHARED
    ball = next(i.character for i in s.movie.items() if isinstance(i, A.Place) and i.actions and any(x.value == "ThumbNail" for a in i.actions for x in a.code))
    s.movie.frames = [[A.Action([actionscript.I("stop"), actionscript.I("end")])]]
    s.movie.exports = [["Picture", ball]]
    return s


def picture(movie, depth, name, kind, x, y, width, height):
    file, shape = PICTURES[kind]
    sx, sy = width / QUAD[2], height / QUAD[2]
    p = place(1, character(movie, "Picture", SHARED), -QUAD[0] * sx, -QUAD[1] * sy, "image", [], (sx, 0.0, 0.0, sy))
    p.flags |= A.Place.ACTIONS
    p.actions = [A.ClipAction(0x40000, 0, variables(movie, _type='"ThumbNail"', _file=quoted(file), _shape=quoted(shape), _totalThumbs="1", _anchorIndex="0"))]
    movie.characters.append(A.Sprite([[p]]))  # in a clip of its own: the game keeps one file for all the pictures of a clip
    return place(depth, len(movie.characters) - 1, x, y, name)


def new_screen(fe, pack: Pack, key: str, d: dict):
    s = copy.deepcopy(fe.read(d.get("like", LOOK)))
    m, r = s.movie, {"x": 153, "y": 177, "step": 31, "count": 4, "value_x": 420, **d.get("rows", {})}
    s.name = screen_name(pack.owner, key)
    helps = {character(m, "Help Button")}
    for items in m.frames:  # its picture stays: shapes and the clips that move them, without its rows, prompts and script
        items[:] = [i for i in items if not isinstance(i, (A.Action, A.InitAction)) and not (isinstance(i, A.Place) and (i.name or i.character in helps))]
    m.exports = []
    top = max([i.depth for items in m.frames for i in items if isinstance(i, (A.Place, A.Remove))], default=0) + 1
    row = character(m, "Menu Item")
    m.characters.append(A.Font("EAS SansCondensed", [])); font = len(m.characters) - 1
    first = m.frames[0]

    def field(*what):
        nonlocal top
        text_field(m, top, font, *what); top += 1
    for k in range(r["count"]):
        first.append(place(top, row, r["x"], r["y"] + k * r["step"], f"r_{k}", variables(m, cp_label='""', cp_bDynamicLabel="false"))); top += 1
    if any(k in i for i in d.get("items", []) for k in VALUES):
        for k in range(r["count"]): field(f"modValue{k}", r["value_x"] - 200, r["y"] + k * r["step"] - 14, 200, 22, "right", 0xFFB22222)
    for n, p in enumerate(d.get("parts", [])):
        if "picture" in p:
            first.append(picture(m, top, f"modPicture{n}", next(iter(p["picture"])), p["x"], p["y"], p.get("width", 64), p.get("height", p.get("width", 64)))); top += 1
            continue
        field(f"modField{n}", p["x"], p["y"], p.get("width", 640 - p["x"]), p.get("size", 22), p.get("align", "left"), colour("", p["colour"]) if "colour" in p else 0xFF202020, p.get("lines", 1))
    prompts = {"back": "~kBUTTON_BACK", **({"select": "~kBUTTON_SELECT"} if d.get("items") else {}), **d.get("prompts", {})}
    for k, (which, button, x) in enumerate((("back", "B", 71), ("select", "A", 440))):
        if which in prompts:
            first.append(place(top, character(m, "Help Button"), x, 419, None, variables(m, m_button=quoted(button), m_label=quoted(prompts[which]), m_position='"As Is"'))); top += 1
    # DefaultButtons presses "down" for each controller on what is there, so it comes before the list
    # and the events of opening it come before its values are read: a handler may change them
    script = f"""_parent.DefaultButtons();
_parent.SetScreenInfo("f_{section(pack.owner)}_{key}", "{key}");
{PARTS}{HELPERS}
modSpots = {r["count"]}; modHome = "{BACK["MAIN"]}";
{pack.screen(f"menus.screens.{key}", d)}
function TriggerButton(currentButton, buttonId) {{ modTrigger(buttonId); }}
function OnPressButton(currentButton, buttonId) {{ modPress(buttonId); }}
_parent.NowAtSection(0, 0, 0);
_parent.feSetScreenTitle(modTitle);
_parent.mcGameMode.gotoAndStop("BLANK");
modReturn();
modStart();
"""
    first.append(A.Action(compiled(f"menus.screens.{key}", m, script)))
    if len(m.frames) < 2: m.frames.append([])
    m.frames[1].append(A.Action(actionscript.compile_script(m, 'modDraw(); command("mod?sub=ready", modHere);')))  # the rows are there from the second frame on
    m.frames[-1].append(A.Action([actionscript.I("stop"), actionscript.I("end")]))
    return s


VALUES = ("value", "toggle", "choice", "slider")


def text_field(movie, depth, font, variable, x, y, width, size, align, ink, lines=1) -> None:
    """A text that shows a variable of the screen's script; with more than one line it wraps between words."""
    movie.characters.append(A.EditText((-2.0, -2.0, float(width), size * 1.3 * lines), font, ALIGN[align], ink, float(size), 1, int(lines > 1), int(lines > 1), "", variable))
    movie.frames[0].append(place(depth, len(movie.characters) - 1, x, y))


def compiled(where, movie, script):
    try: return actionscript.compile_script(movie, script)
    except actionscript.ScriptError as e: raise MenuError(f"{where}: {e}") from None


def spots(name, movie):
    """The rows r_0... of a menu that lists them and counts them in kNUM_SLOTS, in order."""
    rows = {}
    for i in movie.frames[0]:
        if isinstance(i, A.Place) and i.name and re.match(r"r_\d+\Z", i.name): rows[int(i.name[2:])] = i
    named = {i.value for code in movie.streams() for i in code if isinstance(i.value, str)} | {v for _, v in movie.constants if isinstance(v, str)}
    if not rows or not {"kNUM_SLOTS", "mCurSlot"} <= named: raise MenuError(f"menus.add.{name}: this screen is not a list rows can be added to")
    return [rows[k] for k in range(len(rows)) if k in rows]


def extend(name, movie, more) -> None:
    """More rows after a native menu's own, which keep their script: the parts' list takes over the cursor and hands them their buttons."""
    places = spots(name, movie)
    extra_depths = ()
    if any(k in r for _, rows in more for r in rows for k in VALUES):
        top = max(i.depth for items in movie.frames for i in items if isinstance(i, (A.Place, A.Remove))) + 1
        movie.characters.append(A.Font("EAS SansCondensed", [])); font = len(movie.characters) - 1
        for k, i in enumerate(places): text_field(movie, top + k, font, f"modValue{k}", i.x + 67, i.y - 14, 200, 22, "right", 0xFFB22222)
        extra_depths = range(top, top + len(places))
    script = ["modNativeTrigger = TriggerButton; modNativePress = OnPressButton; modSpots = kNUM_SLOTS; modFields = []; modPictures = []; modRows = [];",
              "modNativeRow = function (k) { return {text: function () { return this.label; }, label: this[\"r_\" + k].cp_label, act: undefined, native: k + 1}; };",
              "for (var k = 0; k < kNUM_SLOTS; k++) { modRows[k] = modNativeRow(k); }"]
    for n, (p, rows) in enumerate(more):
        p.results, p.scope = set(), f"m{n}_"
        more_rows = p.rows_script(f"menus.add.{name}", rows, native=name)
        script += [p.values_script(), f"modMore = {more_rows};", "for (var k = 0; k < modMore.length; k++) { modRows[modRows.length] = modMore[k]; }"]
        p.scope = ""
    script.append("""
TriggerButton = function (currentButton, buttonId) {
  if (modShown[modCursor].native || buttonId != "next") { mCurSlot = modShown[modCursor].native ? modShown[modCursor].native - 1 : 0; this.modNativeTrigger(currentButton, buttonId); }
  else { modTrigger(buttonId); }
};
OnPressButton = function (currentButton, buttonId) {
  if (buttonId == "up" || buttonId == "down") { modPress(buttonId); if (modShown[modCursor].native) { mCurSlot = modShown[modCursor].native - 1; } }
  else if (!modShown[modCursor].native && (buttonId == "left" || buttonId == "right")) { modPress(buttonId); }
  else { this.modNativePress(currentButton, buttonId); }
};
modReturn();
""")
    draw = "modDraw();"
    if name == PAUSE:
        # The juggling mini-game has a shorter menu and special quit handling.
        script = ["if (!isJugglingMinigame) {", *script, "}"]
        draw = "if (!isJugglingMinigame) { modDraw(); }"
        # The disconnect screen replaces TriggerButton and removes the native rows.
        for frame in movie.frames:
            if any(isinstance(i, A.Label) and i.name == "unplug" for i in frame):
                frame.extend(A.Remove(depth) for depth in extra_depths)
                frame.append(A.Action(actionscript.compile_script(movie, "if (!isJugglingMinigame) { OnPressButton = modNativePress; }")))
    script = [PARTS, HELPERS, *script]
    movie.frames[0].append(A.Action(compiled(f"menus.add.{name}", movie, "\n".join(script))))
    if len(movie.frames) < 2: raise MenuError(f"menus.add.{name}: this screen has a single frame")
    movie.frames[1].append(A.Action(actionscript.compile_script(movie, draw)))


def labels(placed):
    """Where a clip's own script gives it its words: [(code, number of the instruction before the text)]."""
    return [(a.code, k) for a in placed.actions or () for k, x in enumerate(a.code[:-1]) if x.value in ("cp_label", "m_label") and isinstance(a.code[k + 1].value, str)]


def change(name, movie, c, pack) -> None:
    placed = {}
    for i in movie.items():
        if isinstance(i, A.Place) and i.name: placed.setdefault(i.name, []).append(i)
    for clip, e in c.get("clips", {}).items():
        if clip not in placed: raise MenuError(f"menus.change.{name}.clips: there is no clip {clip!r}; it has {', '.join(sorted(placed)) or 'none with a name'}")
        for i in placed[clip]:
            if i.flags & A.Place.MATRIX or i.character >= 0:
                i.x, i.y = float(e.get("x", i.x)), float(e.get("y", i.y))
                if "scale" in e: i.matrix = tuple(v * e["scale"] for v in i.matrix)
                i.flags |= A.Place.MATRIX
            if "colour" in e: i.colour = colour("", e["colour"]); i.flags |= A.Place.COLOUR
            if e.get("visible") is False: i.matrix = (0.0, 0.0, 0.0, 0.0); i.flags |= A.Place.MATRIX
            if "text" in e:
                found = labels(i)
                if not found: raise MenuError(f"menus.change.{name}.clips.{clip}.text: this clip has no label; use texts")
                for code, k in found: code[k + 1].value = coded(e["text"])  # one instruction holds the text and sets the variable
    for old, new in c.get("texts", {}).items():
        found, shown, old, new = 0, old, coded(old), coded(new)
        for t, (kind, v) in enumerate(movie.constants):
            if v == old and kind == A.STRING_CONSTANT: movie.constants[t] = (kind, new); found += 1
        for code in movie.streams():
            for i in code:
                if i.name in ("push_string", "set_string_variable", "set_string_member") and i.value == old: i.value = new; found += 1
        for x in movie.characters:
            if isinstance(x, A.EditText) and x.text == old: x.text = new; found += 1
        if not found: raise MenuError(f"menus.change.{name}.texts: the screen has no text {shown!r} (sdk menu show {name})")
