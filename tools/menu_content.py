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
import menu_pictures  # noqa: E402
from archive import Archive  # noqa: E402

MENUS_VERSION = 1
LOOK = "f_MAIN_i_0350"  # the screen a new one takes its picture from unless it says "like"
PARTS = "".join((TOOLS / "apt" / f"menu_{n}.as").read_text(encoding="utf-8") for n in ("values", "parts", "data"))
EVENTS = "".join((TOOLS / "apt" / f"menu_{n}.as").read_text(encoding="utf-8") for n in ("values", "events"))
SOUNDS = re.compile(r"k[A-Z][A-Z0-9_]{1,40}\Z")
KEY = re.compile(r"[a-z][a-z0-9]{0,15}\Z")
VALUE = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
SCREEN = re.compile(r"f_[A-Za-z0-9]+_i_[A-Za-z0-9]+\Z")
FUNCTIONS = {"min": 2, "max": 2, "int": 1}
SIGNS = {"+", "-", "*", "/", "%", "<", ">", "<=", ">=", "==", "!=", "&&", "||", "!", "?", ":", "(", ")", ","}
MAX_ROWS, MAX_TEXT, MAX_DEPTH, MAX_ACTIONS = 200, 200, 6, 1000
MAX_TABS, MAX_SPOTS = 6, 24  # tabs of a screen, rows on the screen at once
# What the game's memory holds, as measured in the running game (docs/menus.md, Limits; docs/how-it-works.md, Menus). A screen is one block of its
# unpacked size. A function a screen's script makes takes two of the 4,095 references the game can count to one of its objects.
SCREEN_BYTES, SCREEN_FUNCTIONS = 3 << 19, 1800
SCREEN_PICTURES = 20  # with 21 the menus stop as the screen opens; the cause is not known
MANY = 40  # stadiums, or players of a team: only the running game knows how many a row with "each" is repeated for
BACK = {"MAIN": "MAIN:0100:f_bg_default:MAIN", "INGAME": "INGAME:0200:f_INGAME_b_default:INGAME"}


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

    def __init__(self, owner: str, data: dict, file=None):
        self.file, self.images = file, {}  # file(where, path) finds a file of the mod's folder; images: {(path, largest size): the picture}, read once
        self.owner, self.find, self.teams = owner, None, None  # find(kind, where, name) -> number, teams() -> [(number, name)]: from Menus.finish
        self.asking = False  # inside the answers of a question
        self.event = ""  # inside what is done at an event: its words can be read
        self.each = False  # inside a row made for each thing of a list: item and item_name can be read
        self.scope = ""  # in front of the values' names in the script: two mods' rows in one menu of the game have values of the same name
        self.in_match = False  # inside a screen or a row of the pause menu: what would disturb the match is refused
        self.live_goals = False
        self.matches, self.results = False, set()  # whether a match can be started, and the results of one that are read
        d = fields("menus", data, {"version", "values", "saved", "texts", "rulesets", "screens", "add", "change", "on"})
        version = d.get("version", MENUS_VERSION)
        if type(version) is not int or not 1 <= version <= MENUS_VERSION:
            raise MenuError(f"menus: version {version!r} is not one this ReStreet knows (1 to {MENUS_VERSION}); update ReStreet or the mod")
        self.values, self.actions, self.functions = {}, 0, 0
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
            fields(where, s, {"title", "like", "background", "rows", "items", "tabs", "parts", "open", "prompts", "in_match"}, ("title",))
            if not isinstance(s.get("in_match", False), bool): raise MenuError(f"{where}.in_match must be true or false")
            for k in ("like", "background"):
                if s.get("in_match") and k in s: raise MenuError(f"{where}.{k}: a screen with in_match looks like the pause menu's own; leave this out")
            if isinstance(s.get("background"), dict): self.image(f"{where}.background.image", fields(f"{where}.background", s["background"], {"image"}, ("image",))["image"], menu_pictures.BACKGROUND)
            elif "background" in s and not (isinstance(s["background"], str) and re.match(r"f_bg_\w+\Z", s["background"], re.A)): raise MenuError(f"{where}.background must be one of the game's, such as f_bg_default, or {{\"image\": \"pictures/back.png\"}}")
        for key, s in self.screens.items(): self.screen(f"menus.screens.{key}", s)  # they can lead to each other
        leads = {k: next((a["open"] for a in s.get("open", []) if "open" in a), None) for k, s in self.screens.items()}
        for key in leads:
            to, seen = leads[key], [key]
            while to in leads and to not in seen: seen.append(to); to = leads[to]
            if to == key: raise MenuError(f"menus.screens.{key}.open: {' opens '.join([*seen, key])} as soon as it is there, without end")
        self.add = fields("menus.add", d.get("add", {}), d.get("add", {}))
        for name, rows in self.add.items():
            where = f"menus.add.{name}"
            if not SCREEN.match(name): raise MenuError(f"{where}: name one of the game's screens, such as f_MAIN_i_0350 (sdk menu list)")
            if name.startswith("f_INGAME_i_") and name != PAUSE:
                raise MenuError(f"{where}: in a match rows can only be added to {PAUSE}")
            self.pause_rows(where, name, rows)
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

    def held(self, where, number):
        if not abs(number) <= 0x7FFFFFFF: raise MenuError(f"{where}: {number} is too large; the game's numbers go up to 2147483647")

    def expression(self, where, text) -> str:
        """As script; raises for anything but numbers, texts, the mod's values, FUNCTIONS and SIGNS."""
        if isinstance(text, bool): return "1" if text else "0"
        if isinstance(text, (int, float)):
            self.held(where, text)
            return f"(0 - {-text})" if text < 0 else str(text)
        if not isinstance(text, str) or not text.strip() or len(text) > 500: raise MenuError(f"{where} must be an expression, such as \"wins > 3\"")
        out, k, last = [], 0, ""
        while k < len(text):
            m = actionscript.TOKEN.match(text, k)
            if not m or text.startswith(("//", "/*"), k): raise MenuError(f"{where}: {text[k]!r} cannot be used in an expression")
            k, kind, word = m.end(), m.lastgroup, m[0]
            if not kind: continue
            if kind == "text": out.append(quoted(self.plain(where, actionscript.unquote(word))))
            elif kind == "number": self.held(where, float(word)); out.append(word)
            elif kind == "sign":
                if word not in SIGNS: raise MenuError(f"{where}: {word!r} cannot be used in an expression" + ("; compare with ==" if word == "=" else ""))
                out.append(word)
            elif word in ("true", "false"): out.append("1" if word == "true" else "0")
            elif word in FUNCTIONS: out.append({"int": "int"}.get(word, f"mod_{word}"))
            elif word in self.values: out.append(f'modV["{self.scope}{word}"]')
            elif word in GAME_WORDS:
                if self.event: raise MenuError(f"{where}: {word} is known only in screens and rows, not in menus.on")
                if self.in_match and word.startswith("team_"): raise MenuError(f"{where}: {word} would change the teams of the match; keep it in a value before the match")
                script, of = GAME_WORDS[word]
                if of and not re.match(r"\s*\(", text[k:]): raise MenuError(f"{where}: say which {of}, such as {word}(20)")
                out.append(script)
            elif word in ("item", "item_name") and self.each: out.append(f"this.{word}")
            elif word in EVENT_WORDS and self.event: out.append(f"modHappened.{word[6:]}")
            elif word in EVENT_WORDS: raise MenuError(f"{where}: {word} is known only in menus.on")
            elif word in RESULTS: self.results.add(word); out.append(f'modV["{word}"]')
            else: raise MenuError(f"{where}: there is no value {word!r}; menus.values has {', '.join(sorted(self.values)) or 'none'}; the game's own begin with player_, team_ and setting_ (docs/menus.md)")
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
            own = f"menus.texts.{text[1:]}"  # where a mistake is
            out = self.filled(f"{own}.en", langs["en"])
            for l, t in langs.items():
                if l != "en" and t != langs["en"]: out = f"(_parent.setLanguage == _parent.{LANGUAGES[l]} ? {self.filled(f"{own}.{l}", t)} : {out})"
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
            if native == PAUSE and any(k in a for k in ("back", "match", "ask")):
                raise MenuError(f"{w}: pause rows can only open a screen with in_match, set values, play sounds, and use random and if")
            if self.in_match and "match" in a: raise MenuError(f"{w}: a match cannot be started during another one")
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
        if not isinstance(to, str): raise MenuError(f"{where}.open must be the name of a screen")
        if to in self.screens and bool(self.screens[to].get("in_match")) != self.in_match:
            raise MenuError(f"{where}: {to} is " + ("not a screen for a match; give it \"in_match\": true" if self.in_match else "a screen for a match (in_match); open it from a row of the pause menu"))
        if self.in_match:
            if to not in self.screens: raise MenuError(f"{where}: during a match only the mod's own screens with \"in_match\": true can be opened")
            if background or "context" in a: raise MenuError(f"{where}: a screen for a match has no background or context of its own")
            return f"{section(self.owner)}:{to}:{MATCH_BACKGROUND}:INGAME"
        if isinstance(to, str) and to in self.screens: return f"{section(self.owner)}:{to}:{background or self.background(to)}:{context}"
        if isinstance(to, str) and SCREEN.match(to):
            _, s, _, sub = to.split("_")
            if s == "INGAME": raise MenuError(f"{where}: {to} is a screen of the match; it cannot be opened from the menus")
            if s.startswith("X"): raise MenuError(f"{where}: {to} is a mod's screen; name your own as in menus.screens, those of other mods cannot be opened")
            return f"{s}:{sub}:{background}:{context}"
        raise MenuError(f"{where}: there is no screen {to!r}; menus.screens has {', '.join(sorted(self.screens)) or 'none'}, or name one of the game's (f_MAIN_i_0300)")

    def image(self, where, name, most):
        """A picture of the mod's folder, or None when there is no folder to look in."""
        try:
            if not isinstance(name, str) or (name, most) not in self.images: self.images[name, most] = menu_pictures.load(where, self.file, name, most)
        except ValueError as e: raise MenuError(str(e)) from None
        return self.images[name, most]

    def background(self, key) -> str:
        """The name of a screen's background: the game's, or the package its own picture is in."""
        return own_background(self.owner, self.screens[key].get("background", ""))

    def image_name(self, name) -> str: return f"modimage_{menu_pictures.key(self.owner, name)}"

    # -- rows
    def pause_rows(self, where, name, rows) -> str:
        self.in_match = name == PAUSE
        try: return self.rows_script(where, rows, native=name)
        finally: self.in_match = False

    def rows_script(self, where, rows, native=None, grid=False) -> str:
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
            if grid and special:  # left and right belong to the cursor
                if special[0] == "slider": raise MenuError(f"{w}.slider: in a grid left and right move the cursor; use a choice, which the select button changes, or leave out rows.columns")
                if "do" in r: raise MenuError(f"{w}: in a grid the select button changes a {special[0]}, so it cannot have do too")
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
            self.functions += len(f) * (len(self.teams() if self.teams else []) if r.get("each") == "teams" else MANY if self.each else 1)
            row = ", ".join(f"{k}: function ({'by' if k == 'turn' else ''}) {{ {body} }}" for k, body in f.items())
            out.append(f"modEach({each}, function (item, name) {{ return {{item: item, item_name: name, {row}}}; }})" if self.each else "{" + row + "}")
            self.each = False
        return "modJoin([" + ", ".join(out) + "])"

    def source(self, where, what) -> str:
        """The list a row is made for each thing of."""
        if self.in_match and what != "teams": raise MenuError(f"{where}: during a match the only list there can be is \"teams\"")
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
        self.in_match = bool(s.get("in_match"))
        try: return self.screen_script(where, s)
        finally: self.in_match = False

    def screen_script(self, where, s) -> str:
        self.results = set()
        if "like" in s and not (isinstance(s["like"], str) and SCREEN.match(s["like"])): raise MenuError(f"{where}.like must be one of the game's screens, such as {LOOK}")
        r = fields(f"{where}.rows", s.get("rows", {}), {"x", "y", "step", "count", "value_x", "columns", "column_step", "scroll_x", "tabs_y", "tabs_colour"})
        for k in ("x", "y", "value_x", "scroll_x", "tabs_y"):
            if k in r: number(f"{where}.rows.{k}", r[k], 0, 640)
        if "tabs_colour" in r: colour(f"{where}.rows.tabs_colour", r["tabs_colour"])
        if "step" in r: number(f"{where}.rows.step", r["step"], 8, 200)
        if "count" in r and (type(r["count"]) is not int or not 1 <= r["count"] <= 14): raise MenuError(f"{where}.rows.count must be a whole number from 1 to 14")
        columns = r.get("columns", 1)
        if type(columns) is not int or not 1 <= columns <= 6: raise MenuError(f"{where}.rows.columns must be a whole number from 1 to 6")
        if "column_step" in r:
            number(f"{where}.rows.column_step", r["column_step"], 40, 640)
            if columns < 2: raise MenuError(f"{where}.rows.column_step is the distance between the columns of a grid; say how many with columns")
        if columns > 1 and "value_x" in r: raise MenuError(f"{where}.rows.value_x: in a grid a value ends where its column does; use column_step")
        if columns * r.get("count", 4) > MAX_SPOTS: raise MenuError(f"{where}.rows: {r.get('count', 4)} lines of {columns} are more than the {MAX_SPOTS} rows there can be on the screen at once; lower count or columns")
        g = layout(s)
        if columns > 1 and g["x"] + columns * g["column_step"] > 660: raise MenuError(f"{where}.rows: {columns} columns {g['column_step']} apart from x {g['x']} go over the right edge (640); lower column_step or x")
        texts, pictures, bars, images, own, parts = [], [], [], [], {}, s.get("parts", [])
        if not isinstance(parts, list): raise MenuError(f"{where}.parts must be a list")
        shows = sum(isinstance(p, dict) and ("picture" in p or "card" in p) for p in parts)
        if shows > SCREEN_PICTURES:
            raise MenuError(f"{where}.parts: this screen of {self.owner} has {shows} pictures, with those of its cards; the limit is {SCREEN_PICTURES}, because the game's menus stop at more. Use several screens")
        flat = 0  # the parts' numbers are those of the fields; a card is several
        for n, p in enumerate(parts):
            w = f"{where}.parts[{n}]"
            shown = lambda: self.expression(f"{w}.if", p["if"]) if "if" in p else "1"
            kind = next((k for k in ("picture", "bar", "card", "image") if isinstance(p, dict) and k in p), "text")
            fields(w, p, *PART_FIELDS[kind])
            if self.in_match and kind in ("picture", "card", "image"): raise MenuError(f"{w}.{kind}: the game loads such pictures from the disc, which a match needs; use texts and bars")
            for k, low, high in (("x", 0, 640), ("y", 0, 480), ("width", 120 if kind == "card" else 8, 640), ("height", 4 if kind == "bar" else 8, 480), ("size", 8, 80)):
                if k in p: number(f"{w}.{k}", p[k], low, high)
            for k in ("colour", "back"):
                if k in p: colour(f"{w}.{k}", p[k])
            if kind == "picture":
                of = fields(f"{w}.picture", p["picture"], PICTURES)
                if len(of) != 1: raise MenuError(f"{w}.picture must be one of {', '.join(PICTURES)}, such as {{\"team\": \"Brazil\"}}")
                (kind, what), = of.items()
                made = [("picture", shown(), self.thing(f"{w}.picture.{kind}", kind, what))]
            elif kind == "image":
                self.image(f"{w}.image", p["image"], menu_pictures.PART); made = [("image", shown())]
                own = {i: self.images[i, menu_pictures.PART] for i in [*own, p["image"]]}
                if len(own) > menu_pictures.MAX_PICTURES: raise MenuError(f"{w}.image: a screen can show {menu_pictures.MAX_PICTURES} different pictures of yours; leave some out, or put several into one PNG")
                if sum(i.width * i.height for i in own.values() if i) > menu_pictures.MAX_PIXELS: raise MenuError(f"{w}.image: with {p['image']} the screen's pictures are more than {menu_pictures.MAX_PIXELS} pixels (four of 256x256) together; make some smaller")
            elif kind == "bar":
                if isinstance(p["max"], (int, float)) and not p["max"] > 0: raise MenuError(f"{w}.max must be above 0: it is what a full bar stands for")
                made = [("bar", shown(), self.expression(f"{w}.bar", p["bar"]), self.expression(f"{w}.max", p["max"]))]
            elif kind == "card":
                of = fields(f"{w}.card", p["card"], CARDS)
                if len(of) != 1: raise MenuError(f"{w}.card must be a player or a team, such as {{\"team\": \"Brazil\"}}")
                (kind, what), = of.items()
                stats = p.get("stats", list(CARDS[kind]))
                if not isinstance(stats, list) or not stats or any(not isinstance(x, str) or x not in CARDS[kind] for x in stats) or len(set(stats)) < len(stats):
                    raise MenuError(f"{w}.stats must be a list of {', '.join(CARDS[kind])}, each at most once")
                made, index = [], self.thing(f"{w}.card.{kind}", kind, what)
                for piece in card(p):
                    if "picture" in piece: made.append(("picture", shown(), index))
                    elif "bar" in piece: made.append(("bar", shown(), f"mod_{kind}_{piece['bar']}({index})", "100"))
                    else: made.append(("text", shown(), f"mod_{kind}_name({index})" if piece["text"] == "name" else quoted(CARDS[kind][piece["text"]])))
            else:
                if "lines" in p and (type(p["lines"]) is not int or not 1 <= p["lines"] <= 20): raise MenuError(f"{w}.lines must be a whole number from 1 to 20")
                if not isinstance(p.get("align", "left"), str) or p.get("align", "left") not in ALIGN: raise MenuError(f"{w}.align must be left, right or centre")
                made = [("text", shown(), self.text(f"{w}.text", p["text"]))]
            for kind, when, *what in made:
                texts.append(f"function () {{ return {what[0] if when == '1' else f'{when} ? {what[0]} : ' + quoted('')}; }}" if kind == "text" else 'function () { return ""; }')
                if kind == "picture": pictures.append(f'{{clip: "modPicture{flat}", last: 0 - 1, shown: function () {{ return {when}; }}, index: function () {{ return {what[0]}; }}}}')
                if kind == "bar": bars.append(f'{{clip: "modBar{flat}", shown: function () {{ return {when}; }}, value: function () {{ return {what[0]}; }}, max: function () {{ return {what[1]}; }}}}')
                if kind == "image" and when != "1": images.append(f'{{clip: "modImage{flat}", shown: function () {{ return {when}; }}}}')
                flat += 1
        if "tabs" in s:
            tabs = s["tabs"]
            if "items" in s: raise MenuError(f"{where}: a screen has items or tabs; put the items into one of the tabs")
            if not isinstance(tabs, list) or not 2 <= len(tabs) <= MAX_TABS: raise MenuError(f"{where}.tabs must be a list of 2 to {MAX_TABS} tabs, each with text and items")
            made = []
            before, each = self.functions, []
            for n, t in enumerate(tabs):
                w, self.functions = f"{where}.tabs[{n}]", 0
                fields(w, t, {"text", "items"}, ("text", "items"))
                made.append(f"{{text: function () {{ return {self.text(f'{w}.text', t['text'])}; }}, rows: function () {{ return {self.rows_script(f'{w}.items', t['items'], grid=columns > 1)}; }}}}")
                each.append(self.functions)
            self.functions = before + sum(sorted(each)[-2:])  # only one tab's rows are there, and those of the one before while it changes
            rows = f"modTabs = [{', '.join(made)}]; modShowTab(0);"
        else: rows = f"modRows = {self.rows_script(f'{where}.items', s.get('items', []), grid=columns > 1)};"
        prompts = fields(f"{where}.prompts", s.get("prompts", {}), {"select", "back"})
        for k, t in prompts.items(): self.plain(f"{where}.prompts.{k}", t)
        rest = [rows, f"modFields = [{', '.join(texts)}];", f"modPictures = [{', '.join(pictures)}];", f"modBars = [{', '.join(bars)}];", *([f"modImages = [{', '.join(images)}];"] if images else []),
                f"function modStart() {{ {self.do(f'{where}.open', s.get('open', []))} }}", f"modTitle = {self.text(f'{where}.title', s['title'])};"]
        return "\n".join([self.values_script(), *rest])  # the values last: by now it is known which results of a match are read


# What a part can have, and what it must.
PART_FIELDS = {"image": ({"image", "x", "y", "width", "height", "if"}, ("x", "y")), "picture": ({"picture", "x", "y", "width", "height", "if"}, ("x", "y")), "bar": ({"bar", "max", "x", "y", "width", "height", "colour", "back", "if"}, ("max", "x", "y")),
               "card": ({"card", "x", "y", "width", "stats", "colour", "if"}, ("x", "y")), "text": ({"text", "x", "y", "width", "size", "lines", "colour", "align", "if"}, ("text", "x", "y"))}
RULE_FIELDS = {"hooks", "decide_by", "difficulty", "end", "target", "seconds", "head_start", "ball"}
ENDS = {"time": 5, "goals": 5, "gamebreaker points": 4, "trick points": 10000, "goal difference": 2, "back to basics": 5, "panna": 4}  # and the usual target
DIFFICULTY = ("easy", "medium", "hard", "super hard")
PAD_SIDES = {"home": "0 - 1", "none": "0", "away": "1"}
# What a mod's texts and conditions can read after a match, and what each is before the first one.
STATS = ("score", "shots", "points", "beats", "possession", "goals", "attempted_beats", "blocked_beats", "gamebreakers", "combo", "combo_value")
RESULTS = {"match_rule_winner": "", "match_state": "", "match_winner": "", "match_time": "", "match_home_goals": 0, "match_away_goals": 0,
           **{f"match_{side}_{s}": 0 for side in ("home", "away") for s in STATS}}
PAUSE = "f_INGAME_i_0200"
MATCH_LOOK, MATCH_BACKGROUND = "f_INGAME_i_0500", "f_INGAME_b_default"  # the options of the pause menu
AFTER_MATCH, RESULT = "f_INGAME_i_1000", TOOLS / "apt" / "menu_result.as"
# What happens in the game (tools/apt/menu_events.as), and what can be read then.
EVENT_NAMES = ("screen_opened", "screen_closed", "match_started", "match_paused", "match_resumed", "goal", "match_ended")
EVENT_WORDS = ("event_screen", "event_side", "event_home_goals", "event_away_goals")
ALIGN = {"left": 0, "right": 1, "centre": 2}
LANGUAGES = {"en": "LANGUAGE_FE_ENGLISH", "fr": "LANGUAGE_FE_FRENCH", "de": "LANGUAGE_FE_GERMAN", "es": "LANGUAGE_FE_SPANISH", "it": "LANGUAGE_FE_ITALIAN", "nl": "LANGUAGE_FE_DUTCH"}
# What the game knows, as script, and what each has to be told: a player's or a team's number. Stats go from 0 to 100 (tools/apt/menu_data.as).
PLAYER = ("speed", "shot", "tricks", "defence", "power", "rating")
TEAM = ("attack", "defence", "rating")
GAME_WORDS = {**{f"player_{k}": (f"mod_player_{k}", "player") for k in ("name", "position", *PLAYER)}, **{f"team_{k}": (f"mod_team_{k}", "team") for k in ("name", *TEAM)},
              **{f"setting_{k}": (f'modSetting("audio", {n})', "") for k, n in (("music", 0), ("effects", 1), ("ambience", 2), ("display", 3))},
              "setting_widescreen": ('modSetting("visual", 0)', ""),
              **{f"setting_{k}": (f'modRule("{v}")', "") for k, v in (("difficulty", "difficulty"), ("end", "endgame"), ("target", "goalstowin"), ("seconds", "matchtimesecs"), ("ball", "gameball"))}}
# The stats a card shows unless it says which, and the game's own words for them.
CARDS = {"player": {"speed": "~kPLAYER_STAT_SPEED", "shot": "~kPLAYER_STAT_SHOT", "tricks": "~kPLAYER_STAT_TRICKS", "defence": "~kPLAYER_STAT_DEFENCE", "power": "~kPLAYER_STAT_POWER"},
         "team": {"attack": "~kTEAM_OFFENSE", "defence": "~kTEAM_DEFENSE", "rating": "~kCT_SUB_TEAM_RATING"}}
DATA = "".join(f"function mod_{of}_{k}(n) {{ return mod{of.capitalize()}(n).{k}; }}\n" for of, stats in (("player", ("name", "position", *PLAYER)), ("team", ("name", *TEAM))) for k in stats)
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
    file = {"type": "string", "pattern": "^[^/\\\\].*$", "description": "a PNG file of the mod's folder, such as pictures/logo.png"}
    part = {"oneOf": [obj(("picture", "x", "y"), picture=shown, x=num(0, 640), y=num(0, 480), width=num(8, 640), height=num(8, 480), **{"if": expr}), obj(("text", "x", "y"), text=text, x=num(0, 640), y=num(0, 480), width=num(8, 640), size=num(8, 80), lines={"type": "integer", "minimum": 1, "maximum": 20}, colour=ink, align={"enum": list(ALIGN)}, **{"if": expr}),
        obj(("image", "x", "y"), image=file, x=num(0, 640), y=num(0, 480), width=num(8, 640), height=num(8, 480), **{"if": expr}),
        obj(("bar", "max", "x", "y"), bar=expr, max=expr, x=num(0, 640), y=num(0, 480), width=num(8, 640), height=num(4, 480), colour=ink, back=ink, **{"if": expr}),
        *(obj(("card", "x", "y"), card=obj((k,), **{k: thing}), x=num(0, 640), y=num(0, 480), width=num(120, 640), colour=ink,
              stats={"type": "array", "items": {"enum": list(of)}, "minItems": 1, "uniqueItems": True}, **{"if": expr}) for k, of in CARDS.items())]}
    screen = obj(("title",), title=text, in_match={"type": "boolean"}, like={"type": "string", "pattern": "^f_[A-Za-z0-9]+_i_[A-Za-z0-9]+$"}, background={"oneOf": [{"type": "string", "pattern": "^f_bg_"}, obj(("image",), image=file)]}, items=rows,
                 tabs={"type": "array", "items": obj(("text", "items"), text=text, items=rows), "minItems": 2, "maxItems": MAX_TABS, "description": "groups of rows in place of items; L1 and R1 change between them"},
                 rows=obj(columns={"type": "integer", "minimum": 1, "maximum": 6, "description": "above 1, a grid"}, column_step=num(40, 640), scroll_x=num(0, 640), tabs_y=num(0, 640), tabs_colour=ink, x=num(0, 640), y=num(0, 640), step=num(8, 200), count={"type": "integer", "minimum": 1, "maximum": 14}, value_x=num(0, 640)),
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


def own_background(owner: str, background) -> str:
    """The name a screen's `background` has in the game: one of the game's, or the package of the mod's own picture."""
    return "f_bg_mod_" + menu_pictures.key(owner, background["image"]) if isinstance(background, dict) else background


def files(data) -> set:
    """The picture files a menus section names, as far as it can be read."""
    screens = data.get("screens") if isinstance(data, dict) else None
    return {i["image"] for s in (screens.values() if isinstance(screens, dict) else ()) if isinstance(s, dict)
            for i in [s.get("background"), *(s["parts"] if isinstance(s.get("parts"), list) else ())] if isinstance(i, dict) and isinstance(i.get("image"), str)}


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
        if any(PAUSE in p.add or any(d.get("in_match") for d in p.screens.values()) or any(change_archive(n) == "IG" for n in p.change) for p in packs):
            archives["IG"] = Archive(self.layer, "IG")
        return archives

    def apply(self, owner: str, data, declared=(), file=None) -> None:
        """declared: the mods this one says it goes on top of. file(where, path): a file of the mod's folder, or a ValueError."""
        pack = Pack(owner, data, file)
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
        for p in self.packs: p.find, p.teams, p.actions, p.functions = find, teams, 0, 0
        archives = self.archives(self.packs)
        fe, added, owners, functions = archives["FE"], {}, {}, {}
        handlers = sum(len(p.on) + 1 for p in self.packs if p.on)
        def counted(name, packs):
            functions[name] = sum(p.functions for p in packs)
            for p in packs: p.functions = 0
        self.refuse_shared_labels(archives)
        for p in self.packs:
            for name, c in p.change.items():
                target = archives[change_archive(name)]
                s = target.read(name); change(name, s.movie, c, p); target.put(s); owners.setdefault(name, []).append(p.owner)
            if SHARED not in fe and any("picture" in x or "card" in x for d in p.screens.values() for x in d.get("parts", [])): fe.put(shared_parts(fe))
            for (name, most), im in p.images.items():
                if most == menu_pictures.PART: fe.put(menu_pictures.package(fe, p.image_name(name), im))
                else: fe.put(menu_pictures.background(fe, own_background(p.owner, {"image": name}), im))
            for key, d in p.screens.items():
                target = archives["IG"] if d.get("in_match") else fe
                for name, made in ((BARS, bar_parts), (ARROWS, arrow_parts)):
                    if name not in target: target.put(made(fe))
                s = new_screen(target, p, key, d); target.put(s); owners[s.name] = [p.owner]; counted(s.name, [p])
            for name, rows in p.add.items(): added.setdefault(name, []).append((p, rows))
        for name, more in added.items():
            target = archives[change_archive(name)]
            if ARROWS not in target: target.put(arrow_parts(fe))
            s = target.read(name); extend(name, s.movie, more); target.put(s); counted(name, [p for p, _ in more])
            owners[name] = list(dict.fromkeys(owners.get(name, []) + [p.owner for p, _ in more]))
        self.sizes = {}
        for target in archives.values():
            keep_loaded(target)
            sizes = target.save(); self.sizes.update(sizes)
            for name in sizes.keys() & owners.keys(): fits(name, owners[name], sizes[name], functions.get(name, 0) + handlers)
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


def keep_loaded(archive) -> None:
    """The shared parts stay loaded from the start, each in a clip of the screen manager, as the game loads its button icons. When a screen imports a
    package that is not there yet, the game puts it into no clip at all: it writes to address 0 and stops, at once or some screens later."""
    names = [n for n in (SHARED, BARS, ARROWS) if n in archive]
    if not names: return
    s = archive.read("CommonComponents"); m = s.movie
    m.characters.append(A.Sprite([[]])); empty = len(m.characters) - 1
    top = above(m)
    for n, name in enumerate(names): m.frames[0].append(place(top + n, empty, 0, 0, f"modKept_{name}"))
    m.frames[0].append(A.Action(actionscript.compile_script(m, "".join(f'command("{name}.swf", modKept_{name});' for name in names))))
    archive.put(s)


def fits(name, owners, size, functions) -> None:
    """Refuse a screen the game has no memory for: it would not open, or crash when it is left."""
    whose = f"the screen {name} of {' and '.join(owners)}"
    if size > SCREEN_BYTES:
        raise MenuError(f"menus: {whose} takes {size:,} bytes of the game's memory; the limit is {SCREEN_BYTES:,}. Use fewer or shorter texts and options, or several screens")
    if functions > SCREEN_FUNCTIONS:
        raise MenuError(f"menus: the rows of {whose} need {functions:,} functions; the limit is {SCREEN_FUNCTIONS:,}. A row needs one for its text and one each for if, value and do, "
                        "three for toggle, choice or slider; a row with \"each\" needs them for every thing it is repeated for. Use fewer rows, or several screens")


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


def image_size(p: dict, im) -> tuple:
    """How large a part shows a picture: as it is, or as it says; with one side given the other keeps the shape."""
    w, h = p.get("width"), p.get("height")
    return w or (h * im.width / im.height if h else im.width), h or (w * im.height / im.width if w else im.height)


def image(fe, movie, depth, name, pack, p):
    """An empty clip `image` the picture is loaded into (the second frame does), in one that has its place, size and _visible."""
    (wide, high), (width, height) = menu_pictures.side(fe), image_size(p, pack.images[p["image"], menu_pictures.PART])
    movie.characters.append(A.Sprite([[]])); empty = len(movie.characters) - 1
    movie.characters.append(A.Sprite([[place(1, empty, 0, 0, "image")]]))
    return place(depth, len(movie.characters) - 1, p["x"], p["y"], name, None, (width / wide, 0.0, 0.0, height / high))


# A flat quad for bars and marks, and the arrow of the game's scroll bar. Each in a small package of its own, as the pictures are.
BARS, FLAT, FLAT_COLOURS = "modbars", (0.65, -0.3, 20.85, 26.95), ("669999ff", "66ccccff")  # x, y, width and height; an outer and an inner quad
ARROWS, ARROW = "modarrows", (39.9, 31.5)


def shape_parts(fe, donor, name, shape, export):
    s = copy.deepcopy(fe.read(donor)); s.name = name
    m = s.movie
    m.characters.append(A.Sprite([[place(1, shape, 0, 0)]]))
    m.frames = [[A.Action([actionscript.I("stop"), actionscript.I("end")])]]
    m.exports, m.imports = [[export, len(m.characters) - 1]], []
    return s


def bar_parts(fe):
    s = shape_parts(fe, "custom_item", BARS, 1, "Flat")
    for c in map(bytes.fromhex, FLAT_COLOURS): s.shapes = s.shapes.replace(c, b"\xff" * 4)  # white, for any colour to be put on it
    return s


def arrow_parts(fe): return shape_parts(fe, "scrollbar", ARROWS, 8, "Arrow")


def flat(movie, depth, x, y, width, height, ink, name=None):
    p = place(depth, character(movie, "Flat", BARS), x, y, name)
    p.matrix = (width / FLAT[2], 0.0, 0.0, height / FLAT[3])
    p.x, p.y = x - FLAT[0] * p.matrix[0], y - FLAT[1] * p.matrix[3]
    p.colour, p.flags = ink, p.flags | A.Place.COLOUR
    return p


def bar(movie, depth, name, x, y, width, height, ink, back):
    """A clip with a back and a clip `fill` that starts at its left edge, so that its _xscale is the part that is full."""
    movie.characters.append(A.Sprite([[flat(movie, 1, 1, 1, width - 2, height - 2, ink)]])); fill = len(movie.characters) - 1
    movie.characters.append(A.Sprite([[flat(movie, 1, 0, 0, width, height, back), place(2, fill, 0, 0, "fill")]]))
    return place(depth, len(movie.characters) - 1, x, y, name)


def layout(d: dict) -> dict:
    """Where a screen's rows are: what it says, and the rest."""
    r = {"x": 153, "y": 177, "step": 31, "count": 4, "value_x": 420, "columns": 1, **d.get("rows", {})}
    r.setdefault("column_step", int((600 - r["x"]) / r["columns"]))
    r.setdefault("scroll_x", min(r["x"] + (r["columns"] * r["column_step"] if r["columns"] > 1 else 320), 610))
    r.setdefault("tabs_y", max(r["y"] - 50, 0))
    return r


def card(p: dict) -> list:
    """The parts a card is made of. Its texts and bars name a stat; `name` is the player's or the team's name."""
    (kind, what), = p["card"].items()
    x, y, width, ink = p["x"], p["y"], p.get("width", 200), {"colour": p.get("colour", "#202020")}
    side = min(64, int(width * 0.3))
    out = [{"picture": {kind: what}, "x": x, "y": y, "width": side}, {"text": "name", "x": x + side + 8, "y": y + side / 2 - 14, "width": width - side - 8, "size": 22, **ink}]
    words = int(width * 0.45)
    for n, stat in enumerate(p.get("stats", CARDS[kind])):
        line = y + side + 8 + n * 20
        out += [{"text": stat, "x": x, "y": line, "width": words - 6, "size": 16, **ink}, {"bar": stat, "x": x + words, "y": line + 4, "width": width - words, "height": 12}]
    return out


def above(movie) -> int:
    """The first depth over everything of a screen, also over what its masks cover: a row in there would not be seen."""
    return max((max(i.depth, getattr(i, "clip_depth", 0)) for items in movie.frames for i in items if isinstance(i, (A.Place, A.Remove))), default=0) + 1


def without_leftovers(frames) -> None:
    """Drops the later steps of clips that were taken out: the game stops when it is to move something that is not there."""
    there = set()
    for items in frames:
        kept = []
        for i in items:
            if isinstance(i, A.Place) and i.character >= 0: there.add(i.depth)
            elif isinstance(i, (A.Place, A.Remove)):
                if i.depth not in there: continue
                if isinstance(i, A.Remove): there.discard(i.depth)
            kept.append(i)
        items[:] = kept


# What is different in a match: the title is the screen's own, and Start goes back to the match as in the game's pause screens.
MATCH_SCREEN = """
_parent.mcLoadingText._visible = false;
modTitleSize = function (size) {};
modShowTitle = function (words) { modHeading.titleText = modFit(modHeading.title_top, words, 400, 38); };
function modResume() {
  modSound("kINGAME_KILL_PAUSE");
  _parent.Click("go:INGAME:0100:f_INGAME_b_default:INGAME");
  command("pause?gameControl=resume", modHere);
}
"""


def new_screen(fe, pack: Pack, key: str, d: dict):
    during = bool(d.get("in_match"))
    s = copy.deepcopy(fe.read(MATCH_LOOK if during else d.get("like", LOOK)))
    if during: heading = next(i for i in s.movie.items() if isinstance(i, A.Place) and i.name == "mcTitle")
    m, r = s.movie, layout(d)
    columns, wide, listed = r["columns"], r["column_step"], [i for t in d.get("tabs", [d]) for i in t.get("items", [])]
    s.name = screen_name(pack.owner, key)
    # Not its lists and boxes from other packages, nor its film: they need the script that is left out, and stop the game or the menus.
    film = lambda i: any(x.value == "MoviePlayer" for a in i.actions or [] for x in a.code)
    others = {i[2] for i in m.imports if i[0] != "CommonComponents"}
    m.imports = [i for i in m.imports if i[2] not in others]
    for frames in [m.frames, *(c.frames for c in m.characters if isinstance(c, A.Sprite))]:
        for items in frames: items[:] = [i for i in items if not (isinstance(i, A.Place) and (i.character in others or film(i)))]
        without_leftovers(frames)
    helps = {character(m, "Help Button")}
    for items in m.frames:  # its picture stays: shapes and the clips that move them, without its rows, prompts and script
        items[:] = [i for i in items if not isinstance(i, (A.Action, A.InitAction)) and not (isinstance(i, A.Place) and (i.name or i.character in helps))]
    without_leftovers(m.frames)
    m.exports = []
    top = above(m)
    row = character(m, "Menu Item")
    m.characters.append(A.Font("EAS SansCondensed", [])); font = len(m.characters) - 1
    first = m.frames[0]

    def field(*what):
        nonlocal top
        text_field(m, top, font, *what); top += 1
    places = [(r["x"] + c * wide, r["y"] + k * r["step"]) for k in range(r["count"]) for c in range(columns)]
    for k, (x, y) in enumerate(places):
        first.append(place(top, row, x, y, f"r_{k}", variables(m, cp_label='""', cp_bDynamicLabel="false"))); top += 1
    ends = (wide - 45 if columns > 1 else r["value_x"] - r["x"])  # where a value ends, from its row; the next column's button is behind it
    if any(k in i for i in listed for k in VALUES):
        for k, (x, y) in enumerate(places): field(f"modValue{k}", x + ends - 200, y - 14, 200, 22, "right", 0xFFB22222, 1, f"modValueText{k}")
    rooms, loads = [], ""
    for n, p in enumerate(q for p in d.get("parts", []) for q in (card(p) if "card" in p else [p])):
        rooms.append("0")
        if "picture" in p:
            first.append(picture(m, top, f"modPicture{n}", next(iter(p["picture"])), p["x"], p["y"], p.get("width", 64), p.get("height", p.get("width", 64)))); top += 1
        elif "image" in p:
            first.append(image(fe, m, top, f"modImage{n}", pack, p)); top += 1
            loads += f'command("{pack.image_name(p["image"])}.swf", modImage{n}.image); '
        elif "bar" in p:
            first.append(bar(m, top, f"modBar{n}", p["x"], p["y"], p.get("width", 160), p.get("height", 14), colour("", p.get("colour", "#ffcc00")), colour("", p.get("back", "#000000a0")))); top += 1
        else:
            width, size, lines = p.get("width", 640 - p["x"]), p.get("size", 22), p.get("lines", 1)
            rooms[-1] = f"[{width}, {size}, {lines}, {p['y']}]"
            field(f"modField{n}", p["x"], p["y"], width, size, p.get("align", "left"), colour("", p["colour"]) if "colour" in p else 0xFF202020, lines, f"modText{n}")
    m.characters.append(A.Font("FifaStreet_Title Leigh", [])); title = len(m.characters) - 1
    text_field(m, top, title, "modMeterWords", 0, 0, 640, 38, "left", 0x00FFFFFF, 1, "modMeter"); top += 1
    field("modRulerWords", 0, 0, 640, 22, "left", 0x00FFFFFF, 1, "modRuler")
    for name, x, y, turned in (("modAbove", r["scroll_x"], r["y"] + 4, -1), ("modBelow", r["scroll_x"], r["y"] + (r["count"] - 1) * r["step"] + 10, 1)):
        first.append(arrow(m, top, name, x, y, turned)); top += 1
    first.append(watcher(m, top)); top += 1
    tabs = d.get("tabs", [])
    if tabs:
        on = colour("", r.get("tabs_colour", "#202020"))
        x, y, end = r["x"] - 20, r["tabs_y"], (r["x"] + columns * wide - 20 if columns > 1 else r["scroll_x"] + 10)
        each = (end - x - 60) / len(tabs)
        for button, at in (("L1", x), ("R1", end - 26)):
            first.append(place(top, character(m, "Button Icon"), at, y, None, variables(m, m_button=quoted(button)))); top += 1
        for n in range(len(tabs)):
            at = x + 30 + n * each
            first.append(flat(m, top, at + 4, y + 25, each - 8, 3, 0xFFFFCC00, f"modTabMark{n}")); top += 1
            for state, ink in (("Off", on & 0xFFFFFF | 0x80000000), ("On", on)): field(f"modTab{state}{n}", at + 4, y, each - 8, 22, "centre", ink, 1, f"modTab{state}Text{n}")
    prompts = {"back": "~kBUTTON_BACK", **({"select": "~kBUTTON_SELECT"} if listed else {}), **d.get("prompts", {})}
    for k, (which, button, x) in enumerate((("back", "B", 80 if during else 71), ("select", "A", 440))):
        if which in prompts:
            first.append(place(top, character(m, "Help Button"), x, 383 if during else 419, None, variables(m, m_button=quoted(button), m_label=quoted(prompts[which]), m_position='"As Is"'))); top += 1
    # DefaultButtons presses "down" for each controller on what is there, so it comes before the list
    # and the events of opening it come before its values are read: a handler may change them
    script = f"""_parent.DefaultButtons();
_parent.SetScreenInfo("f_{section(pack.owner)}_{key}", "{key}");
{PARTS}{DATA}{HELPERS}
modSpots = {len(places)}; modColumns = {columns}; modGridStep = {wide}; modValueRoom = {ends}; modLabelRoom = {min(294, ends if columns > 1 else 640 - r["x"])};
modRowsY = [{", ".join(str(y - 14) for _, y in places)}]; modFieldRooms = [{", ".join(rooms)}]; modTabRoom = {int(each - 8) if tabs else 0};
modHome = "{BACK["INGAME" if during else "MAIN"]}";
{MATCH_SCREEN if during else ""}
{pack.screen(f"menus.screens.{key}", d)}
function TriggerButton(currentButton, buttonId) {{ {"if (buttonId == \"start\") { modResume(); return; } " if during else ""}modTrigger(buttonId); }}
function OnPressButton(currentButton, buttonId) {{ modPress(buttonId); }}
{"_parent.NowAtSection(1, 0, 0);" if during else "_parent.NowAtSection(0, 0, 0);"}
modShowTitle(modTitle);
{"" if during else '_parent.mcGameMode.gotoAndStop("BLANK");'}
modAbove._visible = false; modBelow._visible = false;
modReturn();
modStart();
"""
    if during: first.append(place(top, heading.character, heading.x, heading.y, "modHeading"))
    first.append(A.Action(compiled(f"menus.screens.{key}", m, script)))
    if len(m.frames) < 2: m.frames.append([])
    m.frames[1].append(A.Action(actionscript.compile_script(m, loads + 'modDraw(); command("mod?sub=ready", modHere);')))  # the rows are there from the second frame on
    m.frames[-1].append(A.Action([actionscript.I("stop"), actionscript.I("end")]))
    return s


VALUES = ("value", "toggle", "choice", "slider")


def text_field(movie, depth, font, variable, x, y, width, size, align, ink, lines=1, name=None) -> None:
    """A text that shows a variable of the screen's script; with more than one line it wraps between words."""
    movie.characters.append(A.EditText((-2.0, -2.0, float(width), size * 1.3 * lines), font, ALIGN[align], ink, float(size), 1, int(lines > 1), int(lines > 1), "", variable))
    movie.frames[0].append(place(depth, len(movie.characters) - 1, x, y, name))


def watcher(movie, depth):
    """An empty clip that calls modWatch every frame. Not the screen's own onEnterFrame: that stays when the next screen is loaded, which then stands 106 to the left."""
    movie.characters.append(A.Sprite([[A.Action(actionscript.compile_script(movie, "_parent.modWatch();"))], []]))
    return place(depth, len(movie.characters) - 1, 0, 0)


def arrow(movie, depth, name, x, y, turned):
    """The scroll bar's arrow, which points down, small, turned up (-1) or down (1), with its middle at x, y."""
    size = 0.5
    return place(depth, character(movie, "Arrow", ARROWS), x - size * ARROW[0] / 2, y - turned * size * ARROW[1] / 2, name, None, (size, 0.0, 0.0, turned * size))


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
    top = above(movie)
    for n, (hint, i, down) in enumerate((("modAbove", places[0], -1), ("modBelow", places[0], 1))):
        movie.frames[0].append(arrow(movie, top + n, hint, i.x + 320, i.y + (10 if down > 0 else 4), down))
    movie.frames[0].append(watcher(movie, top + 2))
    extra_depths = range(top, top + 3)
    if any(k in r for _, rows in more for r in rows for k in VALUES):
        top += 3
        movie.characters.append(A.Font("EAS SansCondensed", [])); font = len(movie.characters) - 1
        for k, i in enumerate(places): text_field(movie, top + k, font, f"modValue{k}", i.x + 67, i.y - 14, 200, 22, "right", 0xFFB22222, 1, f"modValueText{k}")
        extra_depths = range(top - 3, top + len(places))
    script = ["modNativeTrigger = TriggerButton; modNativePress = OnPressButton; modSpots = kNUM_SLOTS; modFields = []; modPictures = []; modRows = [];",
              "modNativeRow = function (k) { return {text: function () { return this.label; }, label: this[\"r_\" + k].cp_label, act: undefined, native: k + 1}; };",
              "for (var k = 0; k < kNUM_SLOTS; k++) { modRows[k] = modNativeRow(k); }",
              "modBelow._y = modBelow._y + this[\"r_\" + (kNUM_SLOTS - 1)]._y - this.r_0._y;"]  # a menu can have more rows than it uses
    for n, (p, rows) in enumerate(more):
        p.results, p.scope = set(), f"m{n}_"
        more_rows = p.pause_rows(f"menus.add.{name}", name, rows)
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
        draw = f"if (!isJugglingMinigame) {{ {draw} }} else {{ modAbove._visible = false; modBelow._visible = false; }}"
        # The disconnect screen replaces TriggerButton and removes the native rows.
        for frame in movie.frames:
            if any(isinstance(i, A.Label) and i.name == "unplug" for i in frame):
                frame.extend(A.Remove(depth) for depth in extra_depths)
                frame.append(A.Action(actionscript.compile_script(movie, "if (!isJugglingMinigame) { OnPressButton = modNativePress; }")))
    script = [PARTS, DATA, HELPERS, *script]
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
