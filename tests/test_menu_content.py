"""tools/menu_content.py: what a pack may say, what it is told when it is wrong, and what its menus do in a small machine."""
import copy
import json
import random
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "apt"), str(ROOT / "tests")]
import actionscript  # noqa: E402
import aptfile as A  # noqa: E402
import archive  # noqa: E402
import disc_layer  # noqa: E402
import menu_content as M  # noqa: E402
import restreet_mods  # noqa: E402
from apt_machine import Clip, run  # noqa: E402
import test_sdk_menu  # noqa: E402
from test_sdk_menu import disc  # noqa: E402

GOOD = {
    "version": 1,
    "values": {"wins": 3, "sound": True, "level": 1, "speed": 50, "name": "Ann"},
    "texts": {"hello": {"en": "Hello {name}", "fr": "Salut {name}, ça va ?"}},
    "screens": {
        "club": {"title": "CLUB", "items": [
            {"text": "Win", "do": [{"set": {"wins": "wins + 1"}}]},
            {"text": "Sound", "toggle": "sound"},
            {"text": "Level", "choice": {"value": "level", "options": ["Easy", "Normal", "Hard"]}},
            {"text": "Speed", "slider": {"value": "speed", "min": 0, "max": 60, "step": 5}},
            {"text": "Secret", "if": "wins > 4", "do": [{"open": "more"}]},
            {"text": "More", "do": [{"if": "wins > 100", "then": [{"back": True}], "else": [{"open": "more"}]}]},
            {"text": "Play", "do": [{"match": {"home": 20, "away": 10, "then": "more"}}]}],
            "parts": [{"text": "@hello", "x": 10, "y": 10}, {"text": "Many", "x": 10, "y": 40, "if": "wins >= 5"}]},
        "more": {"title": "MORE", "items": [{"each": "stadiums", "text": "{item_name}", "do": [{"set": {"level": "item"}}]}, {"text": "Shots {match_home_shots}"}]}},
    "add": {"f_MAIN_i_0350": [{"text": "Club", "do": [{"open": "club"}]}]},
    "change": {"f_MAIN_i_0350": {"clips": {"r_1": {"text": "Lessons", "x": 10}}}}}


class Game:
    """The clip a screen runs in, with the parts of the game its script talks to."""
    def __init__(self, pack, key, kept=None, rows=14):
        self.kept, self.clicks, self.asked, self.pictures = dict(kept or {}), [], [], []
        self.manager = Clip({"setSection": "MAIN", "setSubSection": "0350", "setBackground": "bg", "setContext": "MAIN", "setLanguage": 0,
                             **{n: k for k, n in enumerate(("LANGUAGE_FE_ENGLISH", "LANGUAGE_FE_FRENCH", "LANGUAGE_FE_GERMAN", "LANGUAGE_FE_SPANISH", "LANGUAGE_FE_ITALIAN", "LANGUAGE_FE_DUTCH"))}},
                            Click=self.clicks.append, ShowPopup=lambda *a: self.asked.append(a))
        self.clip = Clip({"_parent": self.manager})
        for k in range(rows): self.clip[f"r_{k}"] = Clip({"topText": Clip()}, gotoAndPlay=lambda f: None, gotoAndStop=lambda f: None)
        movie = A.Movie(1, 1, 16, [[]], [None], [], [], [])
        script = M.PARTS + M.DATA + M.HELPERS + f"modSpots = {rows}; modHome = \"HOME\";\n" + pack.screen("s", pack.screens[key]) + "\nmodReturn(); modStart(); modDraw();"
        code = actionscript.compile_script(movie, script)
        movie.frames[0].append(A.Action(code))
        movie = A.read(*A.write(movie))
        run(movie, movie.frames[0][0].code, self.clip, self.answer, limit=2_000_000)

    def answer(self, text):
        name, _, rest = text.partition("?")
        a = dict(p.partition("=")[::2] for p in rest.split("&"))
        if name == "mod" and a["sub"] == "get": return f"value={self.kept.get(a['key'], '')}&has={int(a['key'] in self.kept)}"
        if name == "mod" and a["sub"] == "set": self.kept[a["key"]] = a["value"]; return "ok=1"
        if a.get("sub") == "playername": return f"playername=Player {a['player']}"
        if a.get("sub") == "singleplayerskills": return "playerspeed=0.5&playerpower=0.25"
        if a.get("sub") == "getteam": return "teamid=20"
        if a.get("sub") == "getlineup": return "count=4&player0=1&player1=2&player2=3&player3=4"
        if a.get("sub") == "setteam": self.team = a["teamid"]
        if a.get("sub") == "teamname": return f"teamName=Team {self.team}"
        if name == "teaminfo" and a["sub"] == "details": return "offense=80&defense=70&overall=75"
        if name == "audiooptions": return "value=8"
        if a.get("sub") == "getrules": return "matchtimesecs=240&difficulty=1"
        if name == "thumb": self.pictures.append((a["name"], int(a["index"])))
        if text == "stadium?sub=venuelist": return "count=3&venueid0=4&venuestate0=0&venueid1=5&venuestate1=1&venueid2=9&venuestate2=0"
        if a.get("sub") == "details": return f"city=City {a['venueid']}&country=x"

    def press(self, *buttons):
        for b in buttons: self.clip["call"]("modPress" if b in ("up", "down", "left", "right") else "modTrigger", b)
        return self

    def labels(self): return [self.clip[f"r_{k}"]["topText"].get("text") for k in range(self.clip["modSpots"]) if self.clip[f"r_{k}"].get("_visible")]


class Packs(unittest.TestCase):
    def bad(self, path, value, message, base=GOOD):
        data = copy.deepcopy(base); at = data
        for k in path[:-1]: at = at[k]
        at[path[-1]] = value
        with self.assertRaisesRegex(M.MenuError, message): M.Pack("a.mod", data)

    def test_a_good_pack(self): M.Pack("a.mod", copy.deepcopy(GOOD))

    def test_errors_name_the_place_and_the_fix(self):
        club = ("screens", "club")
        self.bad(("version",), 2, "update ReStreet")
        self.bad(("colour",), 1, "menus: unknown field 'colour'; it can have add")
        self.bad((*club, "items", 0, "txt"), "x", r"menus\.screens\.club\.items\[0\]: unknown field 'txt'")
        self.bad((*club, "items", 0, "do"), [{"set": {"wins": "win + 1"}}], "no value 'win'; menus.values has level, name")
        self.bad((*club, "items", 0, "do"), [{"set": {"wins": "wins ="}}], "compare with ==")
        self.bad((*club, "items", 0, "do"), [{"open": "nowhere"}], "no screen 'nowhere'; menus.screens has club, more")
        self.bad((*club, "items", 0, "do"), [{"jump": 1}], "unknown action 'jump'; there are open")
        self.bad((*club, "items", 1, "toggle"), "name", "must start as a number")
        self.bad((*club, "parts", 0, "text"), "@nothing", "menus.texts has no 'nothing'")
        self.bad((*club, "title"), "日本", "fonts have no '日'")
        self.bad((*club, "title"), "a&b", "without &")
        self.bad(("values", "match_x"), 1, "does not start with match_")
        self.bad(("values", "wins"), float("nan"), "must be a number")
        self.bad(("screens", "Club!"), {"title": "x"}, "lowercase letters and digits")
        self.bad((*club, "items", 0, "text"), "{item}", "no value 'item'")

    def test_no_script_gets_in(self):
        for e in ('1); command("mc?cmd=delete", this); (1', "wins; wins", "_root.Click(1)", "wins[0]", "{}", "wins = 3", "function () {}", "a.b", "this", "eval(1)", "1 // x", "1 /* x",
                  "(1", "1)", "1) + (1", "", " ", "wins++", "modBack()", "new Object()", '"a', "'a'", "`", "\\", "min(1", "1,2"):
            data = copy.deepcopy(GOOD); data["screens"]["club"]["items"][4]["if"] = e
            if e in ("1) + (1", "1,2"):  # brackets that open and close nothing
                with self.assertRaises(M.MenuError, msg=e): M.Pack("a.mod", data)
                continue
            with self.assertRaises(M.MenuError, msg=e): M.Pack("a.mod", data)
        data = copy.deepcopy(GOOD); text = 'a"); command("x", this); ("\\'
        data["screens"]["club"]["items"][0]["text"] = text
        self.assertEqual(Game(M.Pack("a.mod", data), "club").labels()[0], text)

    def test_damaged_packs_are_refused_or_work(self):
        rng = random.Random(5)
        junk = [None, True, -1, 1e400, 10**40, "", "x" * 5000, "{", "}", "{wins", "@", "~k", [], {}, [[]], {"a": {}}, "f_MAIN_i_0350", "\0", "\ud800", ["back"], {"value": "wins"}, float("nan")]

        def spots(d, at=()):
            for k in (list(d) if isinstance(d, dict) else range(len(d))):
                yield (*at, k)
                if isinstance(d[k], (dict, list)): yield from spots(d[k], (*at, k))
        rich = {"values": {"wins": 1}, "screens": {"s": {"title": "t", "rows": {"columns": 2, "column_step": 200, "tabs_y": 100, "tabs_colour": "#ffffff"},
                "tabs": [{"text": "a", "items": [{"text": "b", "toggle": "wins"}]}, {"text": "c", "items": [{"each": "teams", "text": "{team_name(item)}"}]}],
                "parts": [{"card": {"team": 1}, "x": 1, "y": 1, "stats": ["attack"]}, {"bar": "wins", "max": 5, "x": 1, "y": 1, "colour": "#ffffff"}]}}}
        every = {id(d): list(spots(d)) for d in (GOOD, rich)}
        for turn in range(6000):
            base = rich if turn % 3 == 2 else GOOD
            data = copy.deepcopy(base)
            for path in rng.sample(every[id(base)], rng.randint(1, 3)):
                at = data
                try:
                    for k in path[:-1]: at = at[k]
                    if rng.random() < .2: del at[path[-1]]
                    else: at[path[-1]] = copy.deepcopy(rng.choice(junk))
                except (KeyError, IndexError, TypeError): pass
            try: M.Pack("a.mod", data)
            except M.MenuError: pass


class Behaviour(unittest.TestCase):
    def setUp(self): self.pack = M.Pack("a.mod", copy.deepcopy(GOOD))

    def test_rows_values_and_conditions(self):
        g = Game(self.pack, "club")
        self.assertEqual(g.labels(), ["Win", "Sound", "Level", "Speed", "More", "Play"])
        g.press("next", "next")
        self.assertEqual((g.kept["a.mod:wins"], g.labels()[4], g.clip["modField1"]), ("5", "Secret", "Many"))
        g.press("down", "right"); self.assertEqual((g.kept["a.mod:sound"], g.clip["modValue1"]), ("0", "~kMENU_OFF"))
        g.press("down", "left", "left"); self.assertEqual((g.kept["a.mod:level"], g.clip["modValue2"]), ("2", "Hard"))
        g.press("down", "right", "right", "right", "right"); self.assertEqual(g.kept["a.mod:speed"], "60")

    def test_a_question(self):
        ask = {"ask": "Lose {wins}?", "answers": [{"text": "~kMENU_NO"}, {"text": "~kMENU_YES", "do": [{"set": {"wins": "item"}}, {"open": "more"}]}]}
        data = copy.deepcopy(GOOD); data["screens"]["club"]["items"] = [{"each": "stadiums", "text": "{item_name}", "do": [ask]}]
        g = Game(M.Pack("a.mod", data), "club").press("down", "next")
        self.assertEqual((g.asked, g.kept.get("a.mod:wins")), ([("Lose 3?", "~kMENU_NO|~kMENU_YES", "modAnswered")], None))
        g.clip["call"]("modAnswered", 0); self.assertEqual((g.kept.get("a.mod:wins"), g.clicks), (None, []))
        g.clip["call"]("modAnswered", 1); self.assertEqual((g.kept["a.mod:wins"], len(g.clicks)), ("9", 1))
        at = ("screens", "club", "items", 0, "do")
        Packs.bad(self, at, [ask, {"back": True}], "would not wait")
        Packs.bad(self, at, [{"ask": "a", "answers": [{"text": "b", "do": [ask]}]}], "cannot ask again")
        Packs.bad(self, at, [{"ask": "a", "answers": []}], "one to three")
        Packs.bad(self, at, [{"ask": "a", "answers": [{"text": "b|c"}]}], "cannot have a |")
        for branch in ("then", "else"):  # nor behind an if that may ask
            Packs.bad(self, at, [{"if": "wins", "then": [], branch: [{"if": "wins", "then": [ask]}]}, {"back": True}], "would not wait")
        data["texts"]["either"] = {"en": "This | that"}
        data["screens"]["club"]["items"] = [{"text": "A", "do": [{"ask": "a", "answers": [{"text": "@either"}, {"text": "No"}]}]}]
        self.assertEqual(Game(M.Pack("a.mod", data), "club").press("next").asked[0][1], "This / that|No")
        Packs.bad(self, ("on",), {"goal": [ask]}, "an event can only")

    def test_every_text_goes_in_as_utf8(self):
        self.assertEqual(M.quoted('é"'), '"\u00c3\u00a9\\""')
        movie = A.Movie(1, 1, 16, [[]], [], [], [], [(A.STRING_CONSTANT, "old \u00c3\u00a9")])
        M.change("s", movie, {"texts": {"old é": "neu ü"}}, None)
        self.assertEqual(movie.constants[0][1].encode("latin-1").decode("utf-8"), "neu ü")

    def test_long_texts_wrap(self):
        movie = A.Movie(1, 1, 16, [[]], [None], [], [], [])
        for lines in (1, 3): M.text_field(movie, lines, 0, "v", 0, 0, 200, 20, "left", 0, lines)
        one, three = movie.characters[1:]
        self.assertEqual([(t.multiline, t.word_wrap, t.bounds[3]) for t in (one, three)], [(0, 0, 26.0), (1, 1, 78.0)])
        for lines in (0, 21, 1.5, True, "2"): Packs.bad(self, ("screens", "club", "parts", 0), {"text": "a", "x": 1, "y": 1, "lines": lines}, "lines must be a whole number")

    def test_pictures(self):
        parts = [{"text": "One", "x": 1, "y": 1}, {"picture": {"team": {"value": "wins"}}, "x": 1, "y": 1}, {"picture": {"player": 0}, "x": 1, "y": 1, "if": "wins > 3"}, {"text": "Two", "x": 1, "y": 1}]
        data = copy.deepcopy(GOOD); data["screens"]["club"]["parts"] = parts
        g = Game(M.Pack("a.mod", data), "club")
        for n in (1, 2): g.clip[f"modPicture{n}"] = Clip()
        self.assertEqual((g.pictures, g.clip["modField0"], g.clip["modField3"]), ([], "One", "Two"))  # not before the game has made both clips
        for _ in (1, 2): g.clip["call"]("OnCreateComponent", "ThumbNail", "image")
        g.press("next", "down")
        one = "/interactive/modPicture1/image"
        self.assertEqual(g.pictures, [(one, 3), (one, 4), ("/interactive/modPicture2/image", 0)])
        at = ("screens", "club", "parts", 0)
        Packs.bad(self, at, {"picture": {"team": 1, "player": 2}, "x": 1, "y": 1}, "must be one of team, player, stadium")
        Packs.bad(self, at, {"picture": {"flag": 1}, "x": 1, "y": 1}, "unknown field 'flag'")
        Packs.bad(self, at, {"picture": {"team": 1}, "x": 1, "y": 1, "size": 3}, "unknown field 'size'")
        one, card = {"picture": {"team": 1}, "x": 1, "y": 1}, {"card": {"player": 0}, "x": 1, "y": 1}
        data["screens"]["club"]["parts"] = [one] * 15 + [card] * 5 + [{"text": "a", "x": 1, "y": 1}]; M.Pack("a.mod", data)
        Packs.bad(self, at[:-1], [one] * 15 + [card] * 6, r"menus\.screens\.club\.parts: this screen of a\.mod has 21 pictures, .* the limit is 20")

    def test_kept_values_come_back(self):
        g = Game(self.pack, "club", {"a.mod:wins": "7", "a.mod:name": "Zoë"})
        self.assertIn("Secret", g.labels()); self.assertEqual(g.clip["modField0"], "Hello Zoë")

    def test_language(self):
        g = Game(self.pack, "club"); g.manager["setLanguage"] = 1; g.press("down"); self.assertEqual(g.clip["modField0"], "Salut Ann, ça va ?".encode().decode("latin-1"))  # UTF-8 in the movie
        g.manager["setLanguage"] = 2; g.press("down"); self.assertEqual(g.clip["modField0"], "Hello Ann")

    def test_the_cursor_goes_round_and_the_list_scrolls(self):
        g = Game(self.pack, "club", rows=3)
        g.press("up"); self.assertEqual((g.clip["modCursor"], g.labels()), (5, ["Speed", "More", "Play"]))
        g.press("down"); self.assertEqual((g.clip["modCursor"], g.labels()), (0, ["Win", "Sound", "Level"]))

    def test_there_and_back(self):
        g = Game(self.pack, "club"); g.press("up", "up", "next")
        self.assertEqual(g.clicks, ["go:XAMOD:more::MAIN"])
        g.press("prev"); self.assertEqual(g.clicks[-1], "go:MAIN:0350:bg:MAIN"); self.assertEqual(g.manager["modBackTo"]["row"], 4)
        g.press("prev"); self.assertEqual(g.clicks[-1], "go:HOME")  # nothing left to go back to

    def test_a_long_chain_of_screens_does_not_grow_for_ever(self):
        g = Game(self.pack, "club"); g.press("up", "up", *["next"] * 40); self.assertEqual(g.manager["modDepth"], 16)

    def test_lists_leave_out_what_is_locked(self):
        g = Game(self.pack, "more", {"match.home_shots": "4"}); self.assertEqual(g.labels(), ["City 4", "City 9", "Shots 4"])
        g.press("down", "next"); self.assertEqual(g.kept["a.mod:level"], "9")

    def test_rulesets_resolve_at_launch_and_keep_match_overrides_local(self):
        preset = {"end": "time", "seconds": 90, "difficulty": {"value": "min(stage, 3)"}, "ball": 2}
        setup = {"home": 1, "away": 2, "then": "cup"}
        data = {"values": {"stage": 0}, "rulesets": {"quick": preset}, "screens": {"cup": {"title": "Cup", "items": [
            {"text": "Play", "do": [{"set": {"stage": "stage + 1"}}, {"match": {**setup, "ruleset": "quick", "seconds": 60}}]},
            {"text": "Again", "do": [{"match": {**setup, "ruleset": "quick"}}]}]}}}
        pack = M.Pack("cup", data)
        game = Game(pack, "cup", {"cup:stage": "1"})
        game.press("next", "down", "next")
        rules = [c for c in game.clip["commands"] if c.startswith("rules?sub=setrules")]
        self.assertEqual(rules, [f"rules?sub=setrules&difficulty=2&headstarthome=0&headstartaway=0&endgame=0&matchtimesecs={s}&goalstowin=5&gameball=2"
                                 for s in (60, 90)])
        self.assertEqual(pack.match("m", {**setup, "ruleset": "quick"}), pack.match("m", {**setup, **preset}))
        self.assertEqual(preset["seconds"], 90)

    def test_changing_end_condition_does_not_reuse_another_unit(self):
        pack = M.Pack("cup", {"rulesets": {"skills": {"end": "trick points", "target": 9000}},
                              "screens": {"result": {"title": "Result"}}})
        setup = {"home": 1, "away": 2, "then": "result", "ruleset": "skills"}
        self.assertIn("target: 5,", pack.match("m", {**setup, "end": "goals"}))
        self.assertIn("target: 2,", pack.match("m", {**setup, "end": "goals", "target": 2}))
        self.assertIn("target: 9000,", pack.match("m", setup))
        schema = M.schema()["properties"]["rulesets"]["additionalProperties"]
        self.assertEqual(set(schema["properties"]), M.RULE_FIELDS)
        self.assertFalse(schema["additionalProperties"])

    def test_bad_rulesets_fail_even_when_unused(self):
        for name, rules in (("bad name", {}), ("a", {"ruleset": "a"}), ("a", {"then": "x"}), ("a", {"end": []}),
                            ("a", {"seconds": 9}), ("a", {"difficulty": {"value": "missing"}}), ("a", {"ball": 14})):
            with self.subTest(name=name, rules=rules), self.assertRaisesRegex(M.MenuError, "menus.rulesets"):
                M.Pack("cup", {"rulesets": {name: rules}})
        for name in ("missing", [], 0):
            with self.assertRaisesRegex(M.MenuError, "match.ruleset"):
                M.Pack("cup", {}).match("match", {"home": 0, "away": 1, "then": "result", "ruleset": name})

    def test_a_match(self):
        g = Game(self.pack, "club"); g.press("up", "next")
        self.assertEqual((g.kept["match.state"], g.kept["match.then"], g.clicks), ("started", "XAMOD:more:f_bg_default:MAIN", ["next"]))
        self.assertIn("teaminfo?sub=setteam&side=0&teamid=0", g.clip["commands"])  # names are looked up when the mods are put together


class GoalHooks(unittest.TestCase):
    def setUp(self):
        self.goal = {"side": "scoring", "home": "home_slots", "away": "away_slots", "add": -1, "min": 2, "max": 4}
        self.data = {"values": {"home_slots": 4, "away_slots": 4},
                     "rulesets": {"slots": {"hooks": {"goal": self.goal}}},
                     "screens": {"cup": {"title": "Cup", "items": [{"text": "Play", "do": [
                         {"match": {"home": 1, "away": 2, "then": "cup", "ruleset": "slots"}}]}]}}}

    def test_launch_binds_counters_to_owner_without_an_event_listener(self):
        pack = M.Pack("my cup", self.data)
        self.assertTrue(pack.live_goals)
        game = Game(pack, "cup").press("next")
        self.assertEqual(game.kept["match.goal_hook"], "scoring my%20cup:home_slots my%20cup:away_slots -1 2 4 4 4")
        del self.data["screens"]["cup"]["items"][0]["do"][0]["match"]["ruleset"]
        plain = M.Pack("my cup", self.data)
        self.assertFalse(plain.live_goals)
        self.assertEqual(Game(plain, "cup").press("next").kept["match.goal_hook"], "")  # one left by a match before it goes

    def test_reject_invalid_hooks_even_before_launch(self):
        for key, value in (("home", "unknown"), ("away", "home_slots"), ("add", True), ("max", 3),
                           ("min", 4), ("add", 1000001), ("side", "everyone"), ("script", "foo")):
            with self.subTest(key=key, value=value), self.assertRaisesRegex(M.MenuError, "menus.rulesets.slots.hooks.goal"):
                M.Pack("example", {**self.data, "rulesets": {"slots": {"hooks": {"goal": {**self.goal, key: value}}}}})


class Decisions(unittest.TestCase):
    def result(self, order, stats, state="started", count=None):
        movie = A.Movie(1, 1, 16, [[]], [None], [], [], [])
        code = M.compiled("result", movie, M.RESULT.read_text(encoding="utf-8"))
        kept = {"match.state": state, "match.decide": order}
        ended = []
        manager = Clip({"modEvent": True}, modEnded=lambda: ended.append(kept.copy()))

        def answer(text):
            if text.startswith("mod?"):
                args = dict(x.split("=", 1) for x in text.split("?")[1].split("&"))
                if args["sub"] == "get": return "value=" + kept[args["key"]]
                kept[args["key"]] = args["value"]
            if text == "gamestats?sub=finalscore": return "winTeam=away&score_0=0&score_1=1&matchtime=01:00"
            if text == "gamestats":
                pairs = [stats.get(name, (0, 0)) for name in M.STATS]
                return "&".join([f"MAX_NUM_STAT={count if count is not None else len(pairs)}",
                                 *(f"stat_h_{i}={h}&stat_a_{i}={a}" for i, (h, a) in enumerate(pairs))])
            if text.startswith("controller?"): return "selectedside=1"

        run(movie, code, Clip({"_parent": manager}), answer)
        self.assertEqual(len(ended), 1)
        self.assertEqual(ended[0]["match.state"], "finished")
        self.assertEqual(ended[0]["match.winner"], "away")
        return ended[0]["match.rule_winner"]

    def test_compare_in_order_before_match_ended(self):
        stats = {"shots": (2, 2), "beats": (12, 9), "points": (45, 50)}
        self.assertEqual(self.result("shots,beats,points", stats), "home")
        self.assertEqual(self.result("points,beats", stats), "away")
        self.assertEqual(self.result("shots", stats), "draw")

    def test_default_native_and_missing_table_use_native_winner(self):
        self.assertEqual(self.result("", {}), "away")
        self.assertEqual(self.result("shots", {"shots": (3, 1)}, state="finished"), "away")
        self.assertEqual(self.result("shots", {}, count=0), "away")

    def test_preset_and_override(self):
        data = {"rulesets": {"cup": {"decide_by": ["beats", "points"]}},
                "screens": {"cup": {"title": "Cup", "items": [{"text": "Play", "do": [
                    {"match": {"home": 1, "away": 2, "then": "cup", "ruleset": "cup"}}]}]}}}
        def start():
            g = Game(M.Pack("example", data), "cup", {"match.rule_winner": "home"}).press("next")
            self.assertEqual(g.kept["match.rule_winner"], "")
            return g.kept["match.decide"]
        self.assertEqual(start(), "beats,points")
        data["screens"]["cup"]["items"][0]["do"][0]["match"]["decide_by"] = ["shots"]
        self.assertEqual(start(), "shots")

    def test_bad_decisions(self):
        for invalid in ("points", [], ["invalid"], ["beats", "beats"], [[]], None):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(M.MenuError, "menus.rulesets.cup.decide_by"):
                M.Pack("example", {"rulesets": {"cup": {"decide_by": invalid}}})


class Field(Clip):
    """A text of the game as far as fitting needs it: ten wide for a letter of size 20."""
    def __init__(self):
        super().__init__(text=""); self.native = {"setTextFormat": lambda look: self.update(size=look["size"])}
    def get(self, name, other=None): return len(super().get("text") or "") * self["size"] // 2 if name == "textWidth" else super().get(name, other)


class Layout(unittest.TestCase):
    """Texts that fit, grids, tabs, bars, cards and what the game knows."""
    def fit(self, words, room, size=20):
        g = Game(M.Pack("a", {"screens": {"s": {"title": "t"}}}), "s"); field = Field(); field["size"] = size
        return g.clip["call"]("modFit", field, words, room, size), field["size"]

    def test_long_texts_shrink_then_are_shortened(self):
        self.assertEqual(self.fit("a" * 20, 200), ("a" * 20, 20))
        self.assertEqual(self.fit("a" * 25, 200), ("a" * 25, 16))
        self.assertEqual(self.fit("a" * 60, 210), ("a" * 27 + "...", 14))
        self.assertEqual(self.fit("\u00e9" * 60, 210), ("\u00e9" * 27 + "...", 14))  # letters, not bytes

    def test_lines_are_counted_by_their_words(self):
        g = Game(M.Pack("a", {"screens": {"s": {"title": "t"}}}), "s"); g.clip["modRuler"], field = Field(), Field()
        g.clip["modRuler"]["size"] = 20
        lines = lambda words, *room: (g.clip["call"]("modFitLines", len(g.clip["modLinesOf"]), field, words, list(room)), field["size"])
        self.assertEqual(lines("aaaa bbbb cccc", 100, 20, 2), ("aaaa bbbb cccc", 20))
        self.assertEqual(lines("a " * 511 + "a", 50, 20, 2)[0][-3:], "...")  # the longest value: one pass, not one for each word
        self.assertEqual(lines("aaaa bbbb cccc", 100, 20, 1), ("aaaa bbbb cccc", 14))
        self.assertEqual(lines("aaaa bbbb cccc dddd eeee", 100, 20, 1), ("aaaa bbbb...", 14))
        self.assertEqual(lines("a\nb\nc", 100, 20, 2), ("a\nb...", 14))

    def test_a_value_and_its_row_share_the_line(self):
        data = {"screens": {"s": {"title": "t", "items": [{"text": "w" * 40, "value": "v" * 40}, {"text": "Short", "value": "9"}]}}}
        g = Game(M.Pack("a", data), "s")
        for k in range(2):
            g.clip[f"r_{k}"]["topText"], g.clip[f"modValueText{k}"] = Field(), Field()
        g.clip["call"]("modDraw")
        wide = g.clip["r_0"]["topText"].get("textWidth") + g.clip["modValueText0"].get("textWidth")
        self.assertLessEqual(wide, 267); self.assertTrue(g.labels()[0].endswith("...")); self.assertTrue(g.clip["modValue0"].endswith("..."))
        self.assertEqual((g.labels()[1], g.clip["modValue1"], g.clip["r_1"]["topText"]["size"]), ("Short", "9", 25))

    def test_a_grid_moves_every_way(self):
        data = {"values": {"on": 0}, "screens": {"s": {"title": "t", "rows": {"columns": 3, "count": 2}, "items": [{"text": str(n)} for n in range(10)] + [{"text": "x", "toggle": "on"}]}}}
        g = Game(M.Pack("a", data), "s", rows=6); g.clip["modColumns"] = 3
        def at(*buttons): g.press(*buttons); return g.clip["modCursor"]
        self.assertEqual([at("right"), at("right"), at("right"), at("left"), at("down")], [1, 2, 0, 2, 5])
        self.assertEqual((at("down"), g.labels()), (8, [str(n) for n in range(3, 9)]))
        self.assertEqual((at("down"), g.labels()), (10, ["6", "7", "8", "9", "x"]))  # the last line is shorter
        self.assertEqual([at("right"), at("left"), at("down"), at("up"), at("up")], [9, 10, 1, 10, 7])
        at("down"); g.press("next"); self.assertEqual(g.kept["a:on"], "1")  # the select button changes it
        self.assertEqual(at("down"), 1)

    def test_a_grid_says_what_it_cannot_have(self):
        base = {"values": {"n": 0}, "screens": {"s": {"title": "t", "rows": {"columns": 2}, "items": [{"text": "a"}]}}}; rows = ("screens", "s", "rows"); item = ("screens", "s", "items", 0)
        Packs.bad(self, item, {"text": "a", "slider": {"value": "n", "min": 0, "max": 5}}, r"items\[0\]\.slider: in a grid left and right move the cursor; use a choice", base)
        Packs.bad(self, item, {"text": "a", "toggle": "n", "do": []}, "the select button changes a toggle", base)
        Packs.bad(self, rows, {"columns": 7}, "columns must be a whole number from 1 to 6", base)
        Packs.bad(self, rows, {"columns": 4, "count": 7}, "more than the 24 rows", base)
        Packs.bad(self, rows, {"columns": 3, "column_step": 200}, "go over the right edge", base)
        Packs.bad(self, rows, {"column_step": 200}, "say how many with columns", base)
        Packs.bad(self, rows, {"columns": 2, "value_x": 300}, "use column_step", base)

    def test_tabs_keep_their_place(self):
        tabs = [{"text": "One", "items": [{"text": "a"}, {"text": "b", "do": [{"open": "s"}]}]}, {"text": "Two", "items": [{"each": "stadiums", "text": "{item_name}"}]}]
        data = {"screens": {"s": {"title": "t", "tabs": tabs}}}
        g = Game(M.Pack("a", data), "s")
        self.assertFalse([c for c in g.clip["commands"] if "venuelist" in c])  # a tab's rows are made when it is shown
        g.press("down"); g.clip["call"]("modPress", "r1")
        self.assertEqual((g.labels(), g.clip["modCursor"], g.clip["modTabOn1"], g.clip["modTabOff0"], g.clip["modTabOn0"]), (["City 4", "City 9"], 0, "Two", "One", ""))
        g.press("down"); g.clip["call"]("modPress", "r1"); self.assertEqual((g.labels(), g.clip["modCursor"]), (["a", "b"], 1))  # around, and where it was
        g.clip["call"]("modPress", "l1"); self.assertEqual((g.clip["modTab"], g.clip["modCursor"]), (1, 1))
        g.clip["call"]("modPress", "l1"); g.press("next")
        self.assertEqual({k: g.manager["modStack"][0][k] for k in ("tab", "row")}, {"tab": 0, "row": 1})
        g.press("down"); g.clip["call"]("modPress", "l1"); g.press("next")  # the other tab is at its second row now; this one opens a screen
        places = [(t["cursor"], t["top"]) for t in g.manager["modStack"][g.manager["modDepth"] - 1]["tabs"]]
        self.assertEqual(places[1][0], 1)  # comes back too
        at = ("screens", "s", "tabs")
        Packs.bad(self, at, tabs[:1], "a list of 2 to 6 tabs", data)
        Packs.bad(self, at, [tabs[0], {"text": "x"}], r"tabs\[1\]: items is missing", data)
        Packs.bad(self, ("screens", "s", "items"), [], "has items or tabs", data)

    def test_what_a_mistake_says(self):
        self.assertIn('"\u00c3\u00a9"', M.Pack("a", {}).expression("w", '"\u00e9"'))  # as every other text: UTF-8
        with self.assertRaisesRegex(M.MenuError, "w: 2147483648 is too large"): M.Pack("a", {}).expression("w", 2147483648)
        with self.assertRaisesRegex(M.MenuError, "w: .* is too large"): M.Pack("a", {}).expression("w", "1 + 99999999999")
        data = {"texts": {"hi": {"en": "OK", "nl": "{oops}"}}, "screens": {"s": {"title": "@hi"}}}
        with self.assertRaisesRegex(M.MenuError, r"menus.texts.hi.nl: there is no value 'oops'"): Game(M.Pack("a", data), "s")

    def test_a_hidden_bar_asks_nothing(self):
        data = {"screens": {"s": {"title": "t", "parts": [{"card": {"team": 3}, "x": 1, "y": 1, "stats": ["attack"], "if": False}]}}}
        self.assertFalse([c for c in Game(M.Pack("a", data), "s").clip["commands"] if "setteam" in c])

    def test_bars(self):
        data = {"values": {"n": 30}, "screens": {"s": {"title": "t", "items": [{"text": "a", "do": [{"set": {"n": "n + 60"}}]}], "parts": [{"bar": "n", "max": 60, "x": 1, "y": 1, "if": "n < 100"}]}}}
        g = Game(M.Pack("a", data), "s"); g.clip["modBar0"] = Clip({"fill": Clip()}); shown = lambda: (g.clip["modBar0"]["_visible"], g.clip["modBar0"]["fill"].get("_xscale"))
        g.clip["call"]("modDraw"); self.assertEqual(shown(), (True, 50))
        g.press("next"); self.assertEqual(shown(), (True, 100))
        g.press("next"); self.assertEqual(shown()[0], False)
        at = ("screens", "s", "parts", 0)
        Packs.bad(self, at, {"bar": "n", "x": 1, "y": 1}, r"parts\[0\]: max is missing", data)
        Packs.bad(self, at, {"bar": "n", "max": 0, "x": 1, "y": 1}, "max must be above 0", data)
        Packs.bad(self, at, {"bar": "m", "max": 5, "x": 1, "y": 1}, r"parts\[0\]\.bar: there is no value 'm'", data)

    def test_cards(self):
        data = {"screens": {"s": {"title": "t", "parts": [{"card": {"player": {"value": 7}}, "x": 1, "y": 1, "stats": ["speed", "power"]}, {"text": "After", "x": 1, "y": 1}]}}}
        pack = M.Pack("a", data); g = Game(pack, "s")
        self.assertEqual([len(M.card(p)) for p in data["screens"]["s"]["parts"][:1]], [6])
        self.assertEqual([g.clip[f"modField{n}"] for n in range(7)], ["", "Player 7", "~kPLAYER_STAT_SPEED", "", "~kPLAYER_STAT_POWER", "", "After"])
        self.assertEqual([(b["clip"], b["part"]) for b in g.clip["modBars"]], [("modBar3", .5), ("modBar5", .25)])
        self.assertEqual([p["clip"] for p in g.clip["modPictures"]], ["modPicture0"])
        self.assertEqual(sum("singleplayerskills" in c for c in g.clip["commands"]), 1)  # asked for once
        at = ("screens", "s", "parts", 0)
        Packs.bad(self, at, {"card": {"stadium": 1}, "x": 1, "y": 1}, "unknown field 'stadium'; it can have player, team", data)
        Packs.bad(self, at, {"card": {"team": 1}, "x": 1, "y": 1, "stats": ["speed"]}, "stats must be a list of attack, defence, rating", data)

    def test_what_the_game_knows(self):
        text = "{player_speed(7)} {team_name(3)} {team_attack(3)} {setting_music} {setting_seconds}"
        data = {"values": {}, "screens": {"s": {"title": "t", "items": [{"text": text}]}}}
        g = Game(M.Pack("a", data), "s"); self.assertEqual(g.labels(), ["50 Team 3 80 8 240"])
        sent = [c for c in g.clip["commands"] if "setteam" in c or "setlineup" in c]
        self.assertEqual(sent, ["teaminfo?sub=setteam&side=0&teamid=3", "teaminfo?sub=setteam&side=0&teamid=20",  # the side is as it was
                                "playerinfo?sub=setlineup&side=0&count=4&player0=1&player1=2&player2=3&player3=4"])
        at = ("screens", "s", "items", 0, "text")
        Packs.bad(self, at, "{player_speed}", r"say which player, such as player_speed\(20\)", data)
        Packs.bad(self, ("on",), {"goal": [{"sound": "kA_B"}, {"if": "setting_music", "then": []}]}, "not in menus.on", data)
        mine = {"values": {"team_name": "Mine"}, "screens": {"s": {"title": "t", "items": [{"text": "{team_name}"}]}}}
        self.assertEqual(Game(M.Pack("a", mine), "s").labels(), ["Mine"])  # a mod's own value of that name comes first

    def test_each_language_and_the_one_left_out(self):
        data = {"texts": {"hi": {"en": "Hello", "nl": "Hallo", "es": "Hola"}}, "screens": {"s": {"title": "t", "items": [{"text": "@hi"}]}}}
        g = Game(M.Pack("a", data), "s"); said = []
        for n in range(6): g.manager["setLanguage"] = n; g.clip["call"]("modDraw"); said += g.labels()
        self.assertEqual(said, ["Hello", "Hello", "Hello", "Hola", "Hello", "Hallo"])
        Packs.bad(self, ("texts", "hi"), {"nl": "Hallo"}, r"texts\.hi: en is missing", data)

    def test_a_scrolling_list_says_so(self):
        g = Game(M.Pack("a", {"screens": {"s": {"title": "t", "items": [{"text": str(n)} for n in range(4)]}}}), "s", rows=2)
        for n in ("modAbove", "modBelow"): g.clip[n] = Clip()
        shown = lambda: (g.clip["modAbove"]["_visible"], g.clip["modBelow"]["_visible"])
        g.clip["call"]("modDraw"); seen = [shown()]
        for _ in range(3): g.press("down"); seen.append(shown())
        self.assertEqual(seen, [(False, True), (False, True), (True, True), (True, False)])

    def test_a_screen_is_built(self):
        from test_aptfile import sample
        class Front:
            def read(self, name): return archive.Screen(name, sample(), b"..\x66\x99\x99\xff..\x66\xcc\xcc\xff")
        data = {"screens": {"s": {"title": "t", "rows": {"columns": 2, "count": 3}, "tabs": [{"text": "A", "items": [{"text": "a", "value": "b"}]}, {"text": "B", "items": []}],
                                  "parts": [{"card": {"team": 1}, "x": 1, "y": 1}, {"bar": 1, "max": 2, "x": 1, "y": 1}, {"text": "a", "x": 1, "y": 1, "lines": 2}]}}}
        s = M.new_screen(Front(), M.Pack("a", data), "s", data["screens"]["s"])
        names = [i.name for i in s.movie.frames[0] if isinstance(i, A.Place) and i.name]
        for name in ("r_5", "modValueText5", "modPicture0", "modText1", "modBar3", "modBar8", "modText9", "modAbove", "modBelow", "modMeter", "modRuler", "modTabOnText1", "modTabMark1"): self.assertIn(name, names)
        self.assertNotIn("r_6", names)
        depths = [i.depth for i in s.movie.frames[0] if isinstance(i, A.Place)]; self.assertEqual(len(depths), len(set(depths)))
        A.read(*A.write(s.movie))
        self.assertEqual(M.bar_parts(Front()).shapes, b".." + b"\xff" * 4 + b".." + b"\xff" * 4)


class Events(unittest.TestCase):
    def test_what_happens_reaches_every_mod(self):
        one = M.Pack("one", {"values": {"goals": 0, "last": "", "seen": 0, "paused": 0, "ended": 0}, "on": {
            "goal": [{"set": {"goals": "goals + 1", "last": "event_side"}}, {"if": "event_home_goals > 1", "then": [{"set": {"goals": 100}}]}],
            "screen_opened": [{"if": "event_screen == \"f_INGAME_i_0200\"", "then": [{"set": {"seen": "seen + 1"}}]}],
            "match_paused": [{"set": {"paused": 1}}], "match_resumed": [{"set": {"paused": 2}}], "match_ended": [{"set": {"ended": "match_home_goals"}}]}})
        two = M.Pack("two", {"values": {"goals": 5}, "on": {"goal": [{"set": {"goals": "goals - 1"}}]}})
        handlers = []
        for n, p in enumerate((one, two)): p.scope = f"m{n}_"; handlers.append(p.events_script())
        movie = A.Movie(1, 1, 16, [[]], [None], [], [], [])
        kept, calls = {}, []

        def answer(text):
            a = dict(p.partition("=")[::2] for p in text.partition("?")[2].split("&"))
            if a.get("sub") == "get": return f"value={kept.get(a['key'], '')}&has={int(a['key'] in kept)}"
            if a.get("sub") == "set": kept[a["key"]] = a["value"]; return "ok=1"
        manager = Clip({"SetScreenInfo": lambda args, me: calls.append(args[0])})
        code = actionscript.compile_script(movie, M.EVENTS + M.HELPERS + f"modHandlers = [{', '.join(handlers)}];")
        run(movie, code, manager, answer, limit=2_000_000)

        def screen(name): manager["call"]("SetScreenInfo", name, "t")
        kept["match.rule_winner"] = "away"  # from a match of a mod before this one
        screen("f_INGAME_1400"); screen("f_INGAME_0100"); own = lambda: {k: v for k, v in kept.items() if not k.startswith("match.")}
        self.assertEqual((own(), kept["match.watch"], kept["match.rule_winner"]), ({}, "1", ""))
        kept["match.scored"] = "a0001"; screen("f_INGAME_0200")
        self.assertEqual(own(), {"one:goals": "1", "one:last": "away", "two:goals": "4", "one:paused": "1", "one:seen": "1"})
        screen("f_INGAME_0100"); self.assertEqual((kept["one:paused"], kept["one:goals"]), ("2", "1"))  # told once
        kept.update({"match.scored": "h0101h0201", "match.home_goals": "2"}); manager["call"]("modEnded")
        self.assertEqual((kept["one:goals"], kept["one:last"], kept["two:goals"], kept["one:ended"], kept["match.watch"]), ("100", "home", "2", "2", "0"))
        self.assertEqual(calls, ["f_INGAME_1400", "f_INGAME_0100", "f_INGAME_0200", "f_INGAME_0100"])

    def test_what_an_event_may_do(self):
        for on, message in (({"kick": []}, "it can have goal"), ({"goal": [{"open": "f_MAIN_i_0100"}]}, "an event can only"), ({"goal": [{"back": True}]}, "an event can only")):
            with self.assertRaisesRegex(M.MenuError, message): M.Pack("a", {"on": on})
        with self.assertRaisesRegex(M.MenuError, "known only in menus.on"): M.Pack("a", {"screens": {"s": {"title": "{event_side}"}}})


class Guide(unittest.TestCase):
    def test_the_examples_of_the_guide_are_good_packs(self):
        import re
        text, found = (ROOT / "docs" / "menus.md").read_text(encoding="utf-8"), 0
        for block in re.findall(r"```json\n(.*?)```", text, re.S):
            data = json.loads(block)
            if "match" in data: data = {"menus": {"screens": {"result": {"title": "x", "open": [data]}}}}
            M.Pack("a.mod", data["menus"]); found += 1
        for action in re.findall(r"^\| `(\{\"(?:open|back|set|random|sound|if)\".*?\})` \|", text, re.M):
            M.Pack("a.mod", {"values": {"wins": 0, "luck": 0}, "screens": {"club": {"title": "x", "items": [{"text": "x", "do": [json.loads(action)]}]}}}); found += 1
        self.assertEqual(found, 19)

    def test_roundtrip_fixture_uses_the_watch_match_and_saves_only_after_results(self):
        import contextlib
        import io
        import menu_roundtrip
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            mod = menu_roundtrip.fixture(Path(t))
            data = json.loads((mod / "content.json").read_text(encoding="utf-8"))["menus"]
            pack = M.Pack(mod.name, data)
            self.assertEqual(pack.saved, ["played"])
            cup = Game(pack, "cup").press("down", "next")
            self.assertNotIn("mode-rules:played", cup.kept)
            self.assertIn("matchtimesecs=20", next(c for c in cup.clip["commands"] if c.startswith("rules?sub=setrules")))
            result = Game(pack, "result", cup.kept)
            self.assertEqual(result.kept["mode-rules:played"], "1")
            self.assertIn(M.section(mod.name), menu_roundtrip.RELOAD)

    def test_the_templates_are_good_packs(self):
        import menu_templates
        for kind, make in menu_templates.KINDS.items():
            menus, steps = make("my-mod", "My Mod")
            M.Pack("my-mod", menus); self.assertTrue(steps.startswith("main menu\n"), kind)


class Findings(unittest.TestCase):
    """What a review found."""
    def test_mods_in_one_native_menu_do_not_share_values(self):
        packs = []
        for owner, start in (("one", 1), ("two", 50)):
            packs.append((M.Pack(owner, {"values": {"wins": start}, "add": {"f_A_i_1": [
                {"text": "{wins}", "do": [{"set": {"wins": "wins + 1"}}]}, {"text": "S", "slider": {"value": "wins", "min": 0, "max": 90, "step": 1}}]}}),))
        movie = A.Movie(1, 1, 16, [[], []], [None], [], [], [])
        def row(k): return A.Place(A.Place.CHARACTER | A.Place.MATRIX | A.Place.NAME, k + 1, 0, (1.0, 0.0, 0.0, 1.0), 10.0, 20.0, name=f"r_{k}")
        movie.frames[0] += [row(0), row(1), row(2), A.Action(actionscript.compile_script(movie, "kNUM_SLOTS = 3; mCurSlot = 0; TriggerButton = function (c, b) { native = b; }; OnPressButton = function (c, b) { native = b; };"))]
        M.extend("f_A_i_1", movie, [(p, p.add["f_A_i_1"]) for p, in packs])
        kept, manager = {}, Clip({"setSection": "A", "setSubSection": "1", "setBackground": "b", "setContext": "c"}, Click=lambda t: None)
        clip = Clip({"_parent": manager})
        for k in range(3): clip[f"r_{k}"] = Clip({"topText": Clip(), "cp_label": f"native {k}"}, gotoAndPlay=lambda f: None, gotoAndStop=lambda f: None)

        def answer(text):
            a = dict(p.partition("=")[::2] for p in text.partition("?")[2].split("&"))
            if a.get("sub") == "get": return f"value={kept.get(a['key'], '')}&has={int(a['key'] in kept)}"
            if a.get("sub") == "set": kept[a["key"]] = a["value"]; return "ok=1"
        for i in movie.frames[0] + movie.frames[1]:
            if isinstance(i, A.Action): run(movie, i.code, clip, answer, limit=2_000_000)
        press = lambda b: clip["call"]("OnPressButton", None, b)
        for _ in range(3): press("down")
        clip["call"]("TriggerButton", None, "next")
        self.assertEqual(kept, {"one:wins": "2"})
        press("down"); press("right"); self.assertEqual((kept, clip["modValue2"]), ({"one:wins": "3"}, "3"))  # a slider in a native menu turns and shows
        press("down"); clip["call"]("TriggerButton", None, "next"); self.assertEqual(kept, {"one:wins": "3", "two:wins": "51"})

    def test_pause_entries_keep_native_resume_and_disconnect_controls(self):
        pack = M.Pack("example", {"values": {"tips": 0}, "add": {M.PAUSE: [{"text": "Tips", "toggle": "tips"}]}})
        movie = A.Movie(1, 1, 16, [[], [], [A.Label("unplug", 2)]], [None], [], [], [])
        movie.frames[0] = [M.place(1, 0, 0, 0, "r_0"), A.Action(actionscript.compile_script(movie, """
            kNUM_SLOTS = 1; mCurSlot = 0;
            TriggerButton = function (c, b) { selected = b; };
            OnPressButton = function (c, b) { pressed = b; };
        """))]
        M.extend(M.PAUSE, movie, [(pack, pack.add[M.PAUSE])])
        self.assertEqual([i.depth for i in movie.frames[2] if isinstance(i, A.Remove)], [2, 3, 4, 5])  # the arrows, the watching clip and the value
        for juggling in (True, False):
            clip = Clip({"_parent": Clip(), "isJugglingMinigame": juggling,
                         "r_0": Clip({"topText": Clip(), "cp_label": "Resume"}, gotoAndPlay=lambda f: None, gotoAndStop=lambda f: None)})
            def play(frame):
                for action in frame:
                    if isinstance(action, A.Action): run(movie, action.code, clip, lambda text: "has=0")
            play(movie.frames[0]); play(movie.frames[1])
            clip["call"]("OnPressButton", None, "up")
            if juggling:
                self.assertEqual(clip["pressed"], "up")
                self.assertNotIn("modSpots", clip)
                continue
            self.assertEqual(clip["modCursor"], 1)
            clip["call"]("TriggerButton", None, "next")
            self.assertEqual(clip["modV"]["m0_tips"], 1)
            for button in ("prev", "start"):
                clip["call"]("TriggerButton", None, button)
                self.assertEqual(clip["selected"], button)
            play(movie.frames[2])
            clip["call"]("OnPressButton", None, "right")
            self.assertEqual(clip["pressed"], "right")
            self.assertEqual(clip["modV"]["m0_tips"], 1)

    def test_pause_rejects_navigation_even_inside_conditions(self):
        for action in ("open", "back", "match", "ask"):
            with self.assertRaisesRegex(M.MenuError, "pause rows|during a match"):
                M.Pack("example", {"add": {M.PAUSE: [{"text": "A", "do": [{"if": "1", "then": [{action: "f_MAIN_i_0350"}]}]}]}})
        with self.assertRaisesRegex(M.MenuError, "individual rows"):
            M.Pack("example", {"add": {M.PAUSE: [{"text": "A", "each": "teams"}]}})
        with self.assertRaisesRegex(M.MenuError, M.PAUSE):
            M.Pack("example", {"add": {"f_INGAME_i_0100": [{"text": "A"}]}})

    def test_new_clips_are_over_the_masks(self):
        m = A.Movie(1, 1, 16, [[A.Place(2, 5, 1), A.Place(2 | A.Place.CLIP_DEPTH, 3, 1, clip_depth=9)], [A.Remove(5)]], [None], [], [], [])
        self.assertEqual(M.above(m), 10); m.frames[1].append(A.Remove(12)); self.assertEqual(M.above(m), 13)
        self.assertEqual(M.above(A.Movie(1, 1, 16, [[]], [None], [], [], [])), 1)

    def test_the_look_of_a_screen_comes_without_what_needs_its_script(self):
        gone, stays, film = A.Place(2, 5, 1), A.Place(2, 6, 1), A.Place(2 | A.Place.ACTIONS, 7, 1)
        frames = [[gone, stays], [A.Place(1, 5), A.Place(1, 6), A.Remove(6)], [A.Place(1, 6), A.Remove(5), A.Place(2, 5, 1)], [A.Place(1, 5)]]
        frames[0].remove(gone); M.without_leftovers(frames)
        self.assertEqual([[(type(i).__name__, i.depth) for i in f] for f in frames], [[("Place", 6)], [("Place", 6), ("Remove", 6)], [("Place", 5)], [("Place", 5)]])
        with tempfile.TemporaryDirectory() as t:
            fe = archive.Archive(disc_layer.Layer(disc(Path(t), (M.LOOK,)))); m = fe.read(M.LOOK).movie
            film.actions = [A.ClipAction(0x40000, 0, M.variables(m, _type='"MoviePlayer"'))]
            m.frames[0][:0] = [film, A.Place(2, 90, M.character(m, "List", "item_scroller")), A.Place(2, 91, 1)]; m.frames.append([A.Place(1, 7), A.Place(1, 90), A.Place(1, 91)])
            fe.changed[M.LOOK] = type(fe.read(M.LOOK))(M.LOOK, m, b"")
            p = M.Pack("a", {"screens": {"s": {"title": "t"}}}); made = M.new_screen(fe, p, "s", p.screens["s"]).movie
            self.assertNotIn("item_scroller", [i[0] for i in made.imports])
            old = [i.depth for f in made.frames for i in f if isinstance(i, A.Place) and not i.name and i.depth in (7, 90, 91)]; self.assertEqual(old, [91, 91])

    def test_a_screen_during_a_match(self):
        def pack(screen=None, row=None, **more):
            return M.Pack("a.mod", {"values": {"v": 0}, "add": {M.PAUSE: [{"text": "A", "do": [row or {"open": "s"}]}]},
                                    "screens": {"s": {"in_match": True, "title": "t", **(screen or {})}, "menu": {"title": "m"}}, **more})
        p = pack({"items": [{"text": "B", "do": [{"open": "s"}]}]})
        self.assertIn('modOpen("XAMOD:s:f_INGAME_b_default:INGAME", 1)', p.pause_rows("w", M.PAUSE, p.add[M.PAUSE]))
        self.assertIn('modOpen("XAMOD:s:f_INGAME_b_default:INGAME", 0)', p.screen("s", p.screens["s"]))
        self.assertFalse(p.in_match)
        for wrong, why in ((dict(row={"open": "menu"}), 'give it "in_match": true'), (dict(row={"open": "f_MAIN_i_0300"}), "only the mod's own screens"),
                           (dict(row={"open": "s", "context": "MAIN"}), "no background or context"), (dict(screen={"in_match": 1}), "true or false"),
                           (dict(screen={"like": "f_MAIN_i_0350"}), "leave this out"), (dict(screen={"background": "f_bg_default"}), "leave this out"),
                           (dict(screen={"parts": [{"picture": {"team": 1}, "x": 1, "y": 1}]}), "use texts and bars"),
                           (dict(screen={"parts": [{"card": {"team": 1}, "x": 1, "y": 1}]}), "use texts and bars"),
                           (dict(screen={"parts": [{"text": "{team_name(1)}", "x": 1, "y": 1}]}), "teams of the match"),
                           (dict(screen={"items": [{"each": "stadiums", "text": "x"}]}), "the only list"),
                           (dict(screen={"items": [{"text": "x", "do": [{"match": {"home": 1, "away": 2}}]}]}), "during another one"),
                           (dict(screen={"items": [{"text": "x", "do": [{"ask": "?", "answers": [{"text": "y", "do": [{"open": "menu"}]}]}]}]}), 'give it "in_match": true'),
                           (dict(add={"f_MAIN_i_0350": [{"text": "A", "do": [{"open": "s"}]}]}), "open it from a row of the pause menu")):
            with self.subTest(why=why, wrong=wrong), self.assertRaisesRegex(M.MenuError, why): pack(**wrong)

    def test_screens_that_cannot_be_opened(self):
        def pack(to, **screens): return M.Pack("a.mod", {"add": {"f_MAIN_i_0350": [{"text": "A", "do": [{"open": to}]}]}, "screens": {"s": {"title": "t"}, **screens}})
        for to, why in ((["s"], "must be the name of a screen"), ({"s": 1}, "must be the name of a screen"), ("f_INGAME_i_0200", "a screen of the match"),
                        ("f_XAMOD_i_s", "name your own as in"), ("f_XOTHER_i_s", "those of other mods")):
            with self.subTest(to=to), self.assertRaisesRegex(M.MenuError, why): pack(to)
        opens = lambda to, **more: {"title": "t", "open": [{"set": {}}, {"open": to}], **more}
        with self.assertRaisesRegex(M.MenuError, "a opens b opens a as soon as"): pack("a", a=opens("b"), b=opens("a"))
        with self.assertRaisesRegex(M.MenuError, "a opens a as soon as"): pack("a", a=opens("a"))
        pack("a", a=opens("b"), b=opens("s"))
        pack("a", a=opens("b"), b={"title": "t", "open": [{"if": "0", "then": [{"open": "a"}]}]})

    def test_a_mod_for_the_match_leaves_the_menus_alone(self):
        with tempfile.TemporaryDirectory() as t:
            layer = disc_layer.Layer(disc(Path(t), (M.PAUSE,), match=True)); put = []
            with mock.patch.multiple(M, bar_parts=lambda fe: put.append("bars"), arrow_parts=lambda fe: put.append("arrows"), new_screen=lambda *a: mock.Mock()), \
                 mock.patch.object(archive.Archive, "put", lambda self, s: put.append(self.big[-6:-4])), mock.patch.object(M, "keep_loaded"):
                menus = M.Menus(layer); menus.packs = [M.Pack("a", {"screens": {"s": {"title": "t", "in_match": True}}})]; menus.finish()
            self.assertEqual(put, ["bars", "IG", "arrows", "IG", "IG"])

    def test_shared_parts_stay_loaded(self):
        """A screen that imports a package which is not there yet makes the game write to address 0."""
        with tempfile.TemporaryDirectory() as t:
            layer = disc_layer.Layer(disc(Path(t), ("CommonComponents", "f_MAIN_i_0100"), match=True))
            a = archive.Archive(layer, "IG"); before = a.read("CommonComponents").pack()
            M.keep_loaded(a); self.assertEqual(a.read("CommonComponents").pack(), before)  # nothing to keep
            for name in (M.BARS, M.ARROWS):
                s = copy.deepcopy(a.read("f_MAIN_i_0100")); s.name = name; a.put(s)
            M.keep_loaded(a)
            m = a.read("CommonComponents").movie
            held = [i.name for i in m.frames[0] if isinstance(i, A.Place) and (i.name or "").startswith("modKept_")]
            self.assertEqual(held, ["modKept_modbars", "modKept_modarrows"])
            depths = [i.depth for i in m.frames[0] if isinstance(i, A.Place)]; self.assertEqual(len(depths), len(set(depths)))
            code = [x.value for i in m.frames[0] if isinstance(i, A.Action) for x in i.code]
            for name in (M.BARS, M.ARROWS): self.assertIn(name + ".swf", str(code) + str(m.constants if hasattr(m, "constants") else ""))

    def test_a_folders_name_cannot_become_script(self):
        for owner in ('a"); command("x', "back\\slash", "Street Team", "é&=:%", "x" * 300):
            pack = M.Pack(owner, copy.deepcopy(GOOD)); key = pack.key("wins")
            self.assertRegex(key, r"\A[A-Za-z0-9._%~-]+:wins\Z"); self.assertLess(len("random:" + pack.key("w" * 32)), 96)
            self.assertEqual(Game(pack, "club").press("next").kept, {key: "4"})
        self.assertNotEqual(M.storage("x" * 300), M.storage("x" * 301))

    def test_a_mod_named_match_is_apart_from_the_match(self):
        pack = M.Pack("match", {"values": {"state": 1}, "screens": {"s": {"title": "t"}}}); self.assertNotEqual(pack.key("state"), "match.state")

    def test_pictures_stay_in_their_folder(self):
        import menu_test
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "a.menu"
            for name in ("../x", "/tmp/x", "a/b", "", "a b", ".x"):
                p.write_text(f"wait 1\nshot {name}\n")
                with self.assertRaisesRegex(ValueError, "line 2: a picture's name"): menu_test.read_steps(p)

    def test_a_test_can_send_a_command(self):
        import menu_test
        self.assertEqual(menu_test.sending("send rts?sub=setActiveWorld&worldIndex=-1"), "value modSend.rts.sub.setActiveWorld.worldIndex.-1")
        self.assertEqual(menu_test.sending("send Playgame # starts it"), "value modSend.Playgame")
        for bad in ("send", "send rts?sub", "send rts?sub=a b", "send rts?sub=a.b", "send ?sub=a"):
            with self.assertRaisesRegex(ValueError, "send a command as"): menu_test.sending(bad)

    def test_damaged_menus_reach_the_checks(self):
        for c in ([1], 5, "x", {"clips": [1]}, {"clips": 3, "texts": [2]}, {"clips": {"a": 1}}): M.resources("a", {"change": {"f_A_i_1": c}, "screens": []})

    def test_saved_values(self):
        data = copy.deepcopy(GOOD); data["saved"] = ["wins", "name"]
        menus = M.Menus(None); menus.packs = [M.Pack("a.mod", data), M.Pack("b", copy.deepcopy(GOOD))]
        self.assertEqual(menus.saved(), {"a.mod": ["a.mod:wins", "a.mod:name"]})
        for bad in ("wins", [1], ["nothing"]):
            data["saved"] = bad
            with self.assertRaisesRegex(M.MenuError, "menus.saved"): M.Pack("a.mod", data)


class Together(unittest.TestCase):
    def test_overlaps(self):
        def pack(key, menus, over=()): return {"key": key, "folder": key, "content": {"menus": menus}, "files": {}, "rows": {}, "declares": set(over), "priority": 1}
        add = {"add": {"f_MAIN_i_0350": [{"text": "x"}]}}
        self.assertEqual(restreet_mods.overlaps([pack("a", add), pack("b", add)]), [])
        change = lambda k: {"change": {"f_MAIN_i_0350": {"clips": {"r_1": {k: 5}}}}}
        found = restreet_mods.overlaps([pack("a", change("x")), pack("b", change("x"))])
        self.assertEqual(len(found), 1); self.assertIn("the x of r_1 in the menu f_MAIN_i_0350 is also changed by a", found[0]["text"])
        self.assertEqual(restreet_mods.overlaps([pack("a", change("x")), pack("b", change("y"))]), [])
        self.assertEqual(restreet_mods.overlaps([pack("a", change("x")), pack("b", change("x"), {"a"})]), [])
        screens = {"screens": {"s": {"title": "t"}}}
        self.assertEqual(len(restreet_mods.overlaps([pack("a.b", screens), pack("ab", screens)])), 1)

    def test_front_and_match_edits_use_separate_archives(self):
        front, pause = "f_MAIN_i_0100", "f_INGAME_i_0200"
        with tempfile.TemporaryDirectory() as t:
            layer = disc_layer.Layer(disc(Path(t), (front, pause), match=True))
            menus = M.Menus(layer)
            menus.apply("both", {"change": {front: {"texts": {"hi": "Lobby"}}, pause: {"texts": {"hi": "Pause"}}}})
            menus.apply("second", {"change": {pause: {"clips": {"r_0": {"x": 75}}}}})
            menus.finish()
            self.assertEqual(set(menus.sizes), {front, pause})
            for which, expected in (("FE", ["Lobby", "hi"]), ("IG", ["hi", "Pause"])):
                movies = [archive.Archive(layer, which).read(n).movie for n in (front, pause)]
                self.assertEqual([m.characters[3].text for m in movies], expected)
                self.assertEqual(next(i.x for i in movies[1].items() if isinstance(i, A.Place) and i.name == "r_0"),
                                 75 if which == "IG" else 12.5)
            with self.assertRaisesRegex(M.MenuError, "menus.change.f_INGAME_i_missing"):
                menus.apply("bad", {"change": {"f_INGAME_i_missing": {}}})

    def test_one_label_by_its_clip_and_by_its_words(self):
        pause = "f_INGAME_i_0200"
        def menus(declared=(), words="hi"):
            layer = disc_layer.Layer(disc(Path(t), (pause,), match=True))
            s = (a := archive.Archive(layer, "IG")).read(pause)
            spot = next(i for i in s.movie.items() if isinstance(i, A.Place) and i.name == "r_0")
            spot.flags |= A.Place.ACTIONS
            spot.actions = [A.ClipAction(0x40000, 0, M.variables(s.movie, cp_label='"Resume"'))]
            a.put(s); a.save()
            m = M.Menus(layer)
            m.apply("a", {"change": {pause: {"texts": {words: "Play"}}}})
            m.apply("b", {"change": {pause: {"clips": {"r_0": {"text": "Go on"}}}}}, declared)
            return m
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaisesRegex(M.MenuError, "b and a both change the text 'Resume' of r_0 in the menu f_INGAME_i_0200"): menus(words="Resume").finish()
        with tempfile.TemporaryDirectory() as t: menus().finish()  # other words
        with tempfile.TemporaryDirectory() as t: menus({"a"}, "Resume").finish()  # b says it goes on top of a
        with tempfile.TemporaryDirectory() as t:  # a says so, but b comes later
            m = menus((), "Resume"); m.packs[0].declared = {"b"}
            with self.assertRaisesRegex(M.MenuError, "both change"): m.finish()

    def finished(self, *mods, teams=()):
        def listing(name, plain=test_sdk_menu.movie):
            movie = plain(name); movie.frames[0].append(A.Action(actionscript.compile_script(movie, "kNUM_SLOTS = 1; mCurSlot = 0;")))
            return movie
        def parts(fe):  # the disc of the tests has no scroll bar to take the arrow from
            made = copy.deepcopy(fe.read("f_MAIN_i_0350")); made.name = M.ARROWS
            made.movie.exports = [["Arrow", next(n for n, c in enumerate(made.movie.characters) if c)]]
            return made
        with tempfile.TemporaryDirectory() as t, mock.patch.object(test_sdk_menu, "movie", listing), mock.patch.object(M, "arrow_parts", parts), mock.patch.object(M, "keep_loaded"):
            menus = M.Menus(disc_layer.Layer(disc(Path(t), ("f_MAIN_i_0350", "f_INGAME_i_0200"), match=True)))
            for owner, data in mods: menus.apply(owner, data)
            menus.finish(None, lambda: list(teams))
            return menus.sizes

    def test_a_screen_the_memory_does_not_hold(self):
        def edit(name, text): return {"change": {name: {"texts": {"hi": text}}}}
        front, pause = "f_MAIN_i_0350", "f_INGAME_i_0200"
        size = self.finished(("a.mod", edit(front, "x" * 200)))[front]
        with mock.patch.object(M, "SCREEN_BYTES", size): self.finished(("a.mod", edit(front, "x" * 200)))
        with mock.patch.object(M, "SCREEN_BYTES", size - 1):
            with self.assertRaisesRegex(M.MenuError, rf"the screen {front} of a\.mod takes {size:,} bytes .* the limit is {size - 1:,}\."): self.finished(("a.mod", edit(front, "x" * 200)))
        size = self.finished(("a.mod", edit(pause, "x" * 200)))[pause]
        with mock.patch.object(M, "SCREEN_BYTES", size - 1):
            with self.assertRaisesRegex(M.MenuError, rf"the screen {pause} of a\.mod and b takes .* {size - 1:,}"):
                self.finished(("a.mod", edit(pause, "x" * 200)), ("b", {"change": {pause: {"clips": {"r_0": {"x": 75}}}}}))

    def test_a_list_with_more_functions_than_the_game_can_count(self):
        teams = [(n, f"T{n}") for n in range(30)]
        def rows(n, **more): return {"values": {"v": 0}, "add": {"f_MAIN_i_0350": [{"each": "teams", "text": "{item_name}", **more}] * n}}
        do = {"do": [{"set": {"v": "item"}}]}
        self.finished(("a.mod", rows(60)), teams=teams)  # 60 x 30 rows of one function
        self.finished(("a.mod", rows(30, **do)), teams=teams)
        tab = lambda n: {"text": "x", "items": [{"text": "o", "toggle": "v"}] * n}  # 4 functions each; two tabs are there at once at most
        count = lambda *tabs: (p := M.Pack("a", {"values": {"v": 0}, "screens": {"s": {"title": "t", "tabs": [tab(n) for n in tabs]}}})).functions
        self.assertEqual((count(120, 120, 120, 120), count(5, 120, 3, 90)), (960, 840))
        with self.assertRaisesRegex(M.MenuError, r"the rows of the screen f_MAIN_i_0350 of a\.mod need 1,860 functions; the limit is 1,800"): self.finished(("a.mod", rows(31, **do)), teams=teams)
        with self.assertRaisesRegex(M.MenuError, r"of a\.mod and b need 1,830"): self.finished(("a.mod", rows(30, **do)), ("b", rows(1)), teams=teams)
        with self.assertRaisesRegex(M.MenuError, "the limit is 1,800"): self.finished(("a.mod", {"values": {"t": 0}, "add": {"f_MAIN_i_0350": [{"each": "stadiums", "text": "x", "toggle": "t"}] * 12}}))

    def test_replace_inline_labels_preserves_variable_lookups(self):
        from test_aptfile import I
        code = [I(op, "Label") for op in ("set_string_variable", "set_string_member", "get_string_variable")]
        movie = A.Movie(1, 1, 16, [[A.Action(code)]], [None], [], [], [])
        M.change("s", movie, {"texts": {"Label": "New"}}, None)
        self.assertEqual([i.value for i in code], ["New", "New", "Label"])

    def test_no_menus_leave_the_disc_alone(self):
        with tempfile.TemporaryDirectory() as t:
            layer = disc_layer.Layer(disc(Path(t)))
            M.Menus(layer).finish(); self.assertFalse(layer.changed or layer.attached)


if __name__ == "__main__":
    unittest.main()
