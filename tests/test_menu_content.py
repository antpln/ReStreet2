"""tools/menu_content.py: what a pack may say, what it is told when it is wrong, and what its menus do in a small machine."""
import copy
import functools
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "apt"), str(ROOT / "tests")]
import actionscript  # noqa: E402
import aptfile as A  # noqa: E402
import archive  # noqa: E402
import disc_layer  # noqa: E402
import menu_content as M  # noqa: E402
import restreet_mods  # noqa: E402
from apt_machine import Clip, run  # noqa: E402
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
    frame = 1000
    def __init__(self, pack, key, kept=None, rows=14):
        self.kept, self.clicks, self.asked, self.pictures = dict(kept or {}), [], [], []
        self.manager = Clip({"setSection": "MAIN", "setSubSection": "0350", "setBackground": "bg", "setContext": "MAIN", "setLanguage": 0,
                             **{n: k for k, n in enumerate(("LANGUAGE_FE_ENGLISH", "LANGUAGE_FE_FRENCH", "LANGUAGE_FE_GERMAN", "LANGUAGE_FE_SPANISH", "LANGUAGE_FE_ITALIAN", "LANGUAGE_FE_DUTCH"))}},
                            Click=self.clicks.append, ShowPopup=lambda *a: self.asked.append(a))
        self.clip = Clip({"_parent": self.manager})
        for k in range(rows): self.clip[f"r_{k}"] = Clip({"topText": Clip()}, gotoAndPlay=lambda f: None, gotoAndStop=lambda f: None)
        script = M.PARTS + M.HELPERS + f"modSpots = {rows}; modHome = \"HOME\";\n" + pack.screen("s", pack.screens[key]) + "\nmodReturn(); modStart(); modDraw();"
        movie = self.movie(script)
        run(movie, movie.frames[0][0].code, self.clip, self.answer, limit=6_000_000)

    @staticmethod
    @functools.lru_cache(16)
    def movie(script):
        movie = A.Movie(1, 1, 16, [[]], [None], [], [], [])
        movie.frames[0].append(A.Action(actionscript.compile_script(movie, script)))
        return A.read(*A.write(movie))

    def answer(self, text):
        name, _, rest = text.partition("?")
        a = dict(p.partition("=")[::2] for p in rest.split("&"))
        if name == "mod" and a["sub"] == "get": return f"value={self.kept.get(a['key'], '')}&has={int(a['key'] in self.kept)}"
        if name == "mod" and a["sub"] == "set": self.kept[a["key"]] = a["value"]; return "ok=1"
        if name == "mod" and a["sub"] in ("random", "shuffle"):  # as menu_link.cpp does
            row = a["key"] if a.get("own") == "1" else "random:" + a["key"]
            x = int(self.kept.get(row) or 0)
            if a["sub"] == "shuffle": self.kept[row] = str(((x * 31 + self.frame) ^ 0x9E3779B9) * 2654435761 % 2**32 or 1); return "ok=1"
            x = x or (0x9E3779B9 * 2654435761) % 2**32
            for by in (13, -17, 5): x = (x ^ (x << by if by > 0 else x >> -by)) % 2**32
            self.kept[row] = str(x)
            return f"value={x * int(a['n']) >> 32}"
        if name == "thumb": self.pictures.append((a["name"], int(a["index"])))
        if text == "stadium?sub=venuelist": return "count=3&venueid0=4&venuestate0=0&venueid1=5&venuestate1=1&venueid2=9&venuestate2=0"
        if a.get("sub") == "details": return f"city=City {a['venueid']}&country=x"

    def press(self, *buttons):
        for b in buttons: self.clip["call"]("modPress" if b in ("up", "down", "left", "right") else "modTrigger", b)
        return self

    def labels(self): return [self.clip[f"r_{k}"]["topText"].get("text") for k in range(self.clip["modSpots"]) if self.clip[f"r_{k}"].get("_visible")]


class MenuArt(unittest.TestCase):
    def test_shared_art_keeps_later_frames(self):
        from types import SimpleNamespace
        chars = [None, A.Shape((0, 0, 4, 4), 1), A.Shape((0, 0, 4, 4), 2), None,
                 A.Sprite([[], [A.Place(A.Place.CHARACTER, 1, 2)]])]
        screen = SimpleNamespace(movie=SimpleNamespace(characters=chars), pictures=b"SHPS" + bytes(12))
        art = M.menu_art
        shared = art.shared(SimpleNamespace(read=lambda name: screen), art.SKILLS, ["panel"])
        self.assertIsInstance(shared.movie.characters[2], A.Shape)
        self.assertIsInstance(shared.movie.characters[1], A.Sprite)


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
        every = list(spots(GOOD))
        for _ in range(4000):
            data = copy.deepcopy(GOOD)
            for path in rng.sample(every, rng.randint(1, 3)):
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

    def test_grid_wrap_scroll_and_filter(self):
        screen = {"title": "Grid", "rows": {"count": 4, "columns": 2},
                  "items": [{"text": str(i), "if": "shown", "do": [{"set": {"shown": False}}]} for i in range(7)],
                  "parts": [{"text": "{cursor}/{focus_name}", "x": 1, "y": 1}]}
        g = Game(M.Pack("grid", {"values": {"shown": True}, "screens": {"grid": screen}}), "grid", rows=4)
        for button, cursor, top in [("left", 1, 0), ("up", 5, 2), ("down", 1, 0), ("right", 0, 0),
                                    ("up", 6, 4), ("left", 6, 4), ("down", 0, 0)]:
            g.press(button)
            self.assertEqual((g.clip["modField0"], g.clip["modTop"]), (f"{cursor}/{cursor}", top))
        g.press("up", "next")
        self.assertEqual((g.labels(), g.clip["modTop"], g.clip["modField0"]), ([], 0, "0/"))

    def test_grid_errors_and_preview_scope(self):
        for cols in (0, True, 1.5, 3, 5):
            Packs.bad(self, ("screens", "club", "rows"), {"columns": cols}, "columns must")
        Packs.bad(self, ("screens", "club", "rows"), {"columns": 2}, "need a single column")
        Packs.bad(self, ("screens", "club", "rows"), {"column_step": 0}, "column_step")
        Packs.bad(self, ("screens", "club", "items", 0, "if"), "cursor", "no value")
        # Existing mods can already have values of these names.
        data = {"values": {"cursor": 8}, "screens": {"a": {"title": "A", "parts": [{"text": "{cursor}", "x": 0, "y": 0}]}}}
        self.assertEqual(Game(M.Pack("a", data), "a").clip["modField0"], "8")

    def test_focus_hides_missing_thumbnails_and_translates_native_labels(self):
        class LocalGame(Game):
            def answer(self, text):
                if text == "options?sub=getstringbykstring&kstring=kMENU_YES": return "stringvalue=Oui"
                return super().answer(text)

        screen = {"title": "Teams", "items": [{"each": "teams", "text": "{item_name}"}, {"text": "~kMENU_YES"}],
                  "parts": [{"picture": {"team": {"value": "focus_item"}}, "x": 10, "y": 10},
                            {"text": "Selection: {focus_name}", "x": 10, "y": 100}]}
        pack = M.Pack("a", {"screens": {"a": screen}})
        pack.teams = lambda: [(0, "Australia")]
        g = LocalGame(pack, "a")
        g.clip["modPicture0"] = Clip()
        g.clip["call"]("OnCreateComponent", "ThumbNail", "image")
        g.press("down")
        self.assertEqual(g.clip["modField1"], "Selection: Oui")
        self.assertFalse(g.clip["modPicture0"]["_visible"])
        g.press("up")
        self.assertTrue(g.clip["modPicture0"]["_visible"])
        self.assertEqual(g.pictures, [("/interactive/modPicture0/image", 0)])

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
        Packs.bad(self, at, {"picture": {"team": 1, "player": 2}, "x": 1, "y": 1}, "must be one of team, player, face, stadium")
        Packs.bad(self, at, {"picture": {"flag": 1}, "x": 1, "y": 1}, "unknown field 'flag'")
        Packs.bad(self, at, {"picture": {"team": 1}, "x": 1, "y": 1, "size": 3}, "unknown field 'size'")

    def test_cards_and_the_list_below(self):
        rows = [{"text": f"c{k}", "if": f"gone != {k}", "do": [{"set": {"gone": k}}]} for k in range(3)] + [{"text": "A", "turn": [{"set": {"page": "page + by"}}]}, {"text": "B"}]
        data = {"values": {"gone": 9, "page": 0}, "screens": {"s": {"title": "S", "rows": {"cards": 3, "count": 2}, "items": rows,
                "parts": [{"group": [{"text": "x{cursor}", "x": 0, "y": 0}, {"bar": "page * 10", "from": 5, "x": 0, "y": 0}], "x": {"value": "10 + page"}, "y": 5, "if": "gone != 1"}, {"art": "tape", "x": 1, "y": 1}]}}}
        g = Game(M.Pack("a", data), "s", rows=2)
        at = lambda *b: g.press(*b).clip["modCursor"]
        self.assertEqual((g.labels(), at()), (["A", "B"], 0))
        self.assertEqual([at(b) for b in ("right", "right", "right", "left", "down", "down", "down", "up", "up")], [1, 2, 0, 2, 3, 4, 2, 4, 3])
        self.assertEqual((at("left"), g.clip["modV"]["page"], at("right", "right"), g.clip["modV"]["page"]), (3, -1, 3, 1))
        self.assertEqual((at("up"), at("next"), g.clip["modV"]["gone"]), (2, 0, 2))  # the card that went, and the next one there
        self.assertEqual([at(b) for b in ("left", "right", "down", "up")], [1, 0, 3, 0])
        shop = ("screens", "s")
        Packs.bad(self, (*shop, "rows"), {"cards": 5, "count": 2}, "every row has its place", data)
        Packs.bad(self, (*shop, "items", 3, "if"), "gone", "no row has each", data)
        Packs.bad(self, (*shop, "items", 0, "turn"), [], "a card has no value", data)
        Packs.bad(self, (*shop, "items", 3, "do"), [{"set": {"page": "by"}}], "there is no value 'by'", data)
        for part, why in (({"art": "sofa", "x": 0, "y": 0}, "art must be one of"), ({"bar": "page"}, "x is missing"), ({"group": [], "x": 0, "y": 0}, "list of parts"),
                          ({"group": [{"group": [{"text": "", "x": 0, "y": 0}], "x": 0, "y": 0}], "x": 0, "y": 0}, "cannot hold another"), ({"text": "x", "in": "a/b/c"}, "must name a text"),
                          ({"art": "tape", "x": {"value": "page"}, "y": 0}, "must be a number")):
            Packs.bad(self, (*shop, "parts"), [part], why, data)

    def test_the_first_row_and_a_save_on_the_way(self):
        rows = [{"text": "card"}, {"text": "Go", "do": [{"open": "s", "replace": True, "save": True}]}, {"text": "B"}]
        data = {"values": {}, "screens": {"s": {"title": "S", "rows": {"cards": 1, "count": 2, "first": 1}, "items": rows}}}
        g = Game(M.Pack("a", data), "s", rows=2)
        self.assertEqual(g.clip["modCursor"], 1)
        g.press("next")
        self.assertIn("go:BOOT:0100:f_bg_bootdefault:TB", str(g.clicks))
        self.assertTrue(g.kept["menu.saved"].startswith("XA:s:"), g.kept)
        row = ("screens", "s", "items", 1, "do")
        Packs.bad(self, row, [{"open": "f_MAIN_i_0300", "save": True}], "save goes on to a screen of yours", data)
        Packs.bad(self, row, [{"open": "s", "save": 1}], "must be true or false", data)
        Packs.bad(self, ("screens", "s", "rows"), {"cards": 1, "count": 2, "first": 3}, "must be the number of a row", data)

    def test_a_picture_in_a_hidden_group_does_not_hold_up_the_others(self):
        data = {"values": {"on": 0}, "screens": {"s": {"title": "S", "items": [{"text": "Go", "do": [{"set": {"on": 1}}]}], "parts": [
            {"group": [{"picture": {"player": 5}, "x": 0, "y": 0}], "x": 0, "y": 0, "if": "on"}, {"picture": {"player": 6}, "x": 9, "y": 9}]}}}
        g = Game(M.Pack("a", data), "s")
        group = g.clip["modPart0"] = Clip({"modPicture1": Clip()}); g.clip["modPicture2"] = Clip()
        g.clip["call"]("modDraw")
        self.assertEqual((group["_visible"], group["_alpha"], g.pictures), (True, 0, []))  # there for the game to make its clip, and unseen
        for _ in (1, 2): g.clip["call"]("OnCreateComponent", "ThumbNail", "image")
        self.assertEqual((group["_visible"], group["_alpha"]), (False, 100))
        self.assertIn(("/interactive/modPicture2/image", 0), g.pictures)
        g.press("next")
        self.assertEqual((group["_visible"], group["_alpha"]), (True, 100))

    def test_random_numbers_that_go_with_the_save(self):
        data = {"values": {"seed": "", "n": 0}, "screens": {"s": {"title": "S", "items": [{"text": "Draw", "do": [{"random": "n", "of": 1000, "stream": "seed"}]}, {"text": "New", "do": [{"shuffle": "seed"}]}]}}}
        g = Game(M.Pack("a", data), "s").press("next", "next")
        kept, first = dict(g.kept), g.press("next").clip["modV"]["n"]
        self.assertEqual(Game(M.Pack("a", data), "s", kept).press("next").clip["modV"]["n"], first)
        self.assertNotEqual(Game(M.Pack("a", data), "s", kept).press("down", "next", "up", "next").clip["modV"]["n"], first)
        Packs.bad(self, ("screens", "s", "items", 0, "do"), [{"random": "n", "of": 6, "stream": "n"}], "starts as a text", data)

        Packs.bad(self, ("screens", "s", "items", 0, "do"), [{"random": "seed", "of": 6, "stream": "seed"}], "separately", data)

    def test_only_a_mods_own_players_become_others(self):
        dress = {"player": "mine", "like": 22, "last_name": "N{n}", "number": "n * 200", "position": 9, "stats": dict.fromkeys(M.DRESS_STATS, "n * 60")}
        data = {"values": {"n": 1}, "screens": {"s": {"title": "S", "items": [{"text": "Go", "do": [{"dress": dress}, {"set": {"n": 2}}, {"dress": {**dress, "kit": 7}}]}]}}}
        pack = M.Pack("a", data, {"mine": {}}); pack.find = lambda kind, where, v: 616 if v == "mine" else v
        class Refused(Game):
            def answer(self, text):
                if "sub=dress" in text and "last=N1" in text: return "error=no room for the name"
                return super().answer(text)
        skills = [c for c in Refused(pack, "s").press("next").clip["commands"] if "singleplayer" in c]
        self.assertEqual(len(skills), 1)
        self.assertIn("playerspeed=99", skills[0])
        sent = [c for c in Game(pack, "s").press("next").clip["commands"] if "sub=dress" in c or "singleplayer" in c]
        self.assertEqual(sent, ["mod?sub=dress&player=616&like=22&number=99&position=3&last=N1&first=N1",
                                "Rewards?sub=setsingleplayerskills&playerid=616&playerspeed=60&playershot=60&playertricks=60&playerdefence=60&playerpower=60",
                                "mod?sub=dress&player=616&like=22&kit=7&number=99&position=3&last=N2&first=N2",
                                "Rewards?sub=setsingleplayerskills&playerid=616&playerspeed=99&playershot=99&playertricks=99&playerdefence=99&playerpower=99"])
        with self.assertRaisesRegex(M.MenuError, "not one of your players"): M.Pack("a", data, {"other": {}})
        with self.assertRaisesRegex(M.MenuError, "only yours"): M.Pack("a", {**data, "screens": {"s": {"title": "S", "open": [{"dress": {**dress, "player": 22}}]}}})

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

    def test_a_match(self):
        g = Game(self.pack, "club"); g.press("up", "next")
        self.assertEqual((g.kept["match.state"], g.kept["match.then"], g.clicks), ("started", "XAMOD:more:f_bg_default:MAIN", ["next"]))
        self.assertIn("teaminfo?sub=setteam&side=0&teamid=0", g.clip["commands"])  # names are looked up when the mods are put together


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
        run(movie, code, manager, answer, limit=6_000_000)

        def screen(name): manager["call"]("SetScreenInfo", name, "t")
        screen("f_INGAME_1400"); screen("f_INGAME_0100"); own = lambda: {k: v for k, v in kept.items() if not k.startswith("match.")}
        self.assertEqual((own(), kept["match.watch"]), ({}, "1"))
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
            M.Pack("a.mod", {"values": {"wins": 0, "luck": 0}, "screens": {"club": {"title": "x", "open": [json.loads(action)]}}}); found += 1
        self.assertEqual(found, 15)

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
            if isinstance(i, A.Action): run(movie, i.code, clip, answer, limit=6_000_000)
        press = lambda b: clip["call"]("OnPressButton", None, b)
        for _ in range(3): press("down")
        clip["call"]("TriggerButton", None, "next")
        self.assertEqual(kept, {"one:wins": "2"})
        press("down"); press("right"); self.assertEqual((kept, clip["modValue2"]), ({"one:wins": "3"}, "3"))  # a slider in a native menu turns and shows
        press("down"); clip["call"]("TriggerButton", None, "next"); self.assertEqual(kept, {"one:wins": "3", "two:wins": "51"})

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

    def test_damaged_menus_reach_the_checks(self):
        for c in ([1], 5, "x", {"clips": [1]}, {"clips": 3, "texts": [2]}, {"clips": {"a": 1}}): M.resources("a", {"change": {"f_A_i_1": c}, "screens": []})

    def test_saved_values(self):
        data = copy.deepcopy(GOOD); data["saved"] = ["wins", "name"]
        menus = M.Menus(None); menus.packs = [M.Pack("a.mod", data), M.Pack("b", copy.deepcopy(GOOD))]
        self.assertEqual(menus.saved(), {"a.mod": ["a.mod:wins", "a.mod:name"]})
        for bad in ("wins", [1], ["nothing"]):
            data["saved"] = bad
            with self.assertRaisesRegex(M.MenuError, "menus.saved"): M.Pack("a.mod", data)


class PauseMenus(unittest.TestCase):
    def test_nested_screens_keep_the_match_context(self):
        pack = M.Pack("a", {"screens": {
            "a": {"title": "A", "pause": True, "items": [{"text": "B", "do": [{"open": "b"}]}]},
            "b": {"title": "B", "pause": True}}})
        self.assertEqual(Game(pack, "a").press("next").clicks, ["go:XA:b:f_INGAME_b_default:INGAME"])

    def test_reject_unavailable_actions_and_destinations(self):
        for bad in ({"match": {"home": 20, "away": 10, "then": "home"}}, {"open": "home"},
                    {"ask": "Yes?", "answers": [{"text": "Yes"}]}, {"open": "brief", "context": "MAIN"}):
            row = {"text": "Next", "do": [{"if": True, "then": [bad]}]}
            for data in ({"add": {M.PAUSE: [row]}}, {"screens": {"brief": {"pause": True, "title": "B", "items": [row]}}}):
                data.setdefault("screens", {})["home"] = {"title": "Home"}
                with self.subTest(bad=bad), self.assertRaisesRegex(M.MenuError, "paused"):
                    M.Pack("a", data)
        for destination in ({"open": "brief"}, {"match": {"home": 20, "away": 10, "then": "brief"}}):
            with self.assertRaisesRegex(M.MenuError, "only open while paused"):
                M.Pack("a", {"screens": {"brief": {"title": "B", "pause": True}, "home": {"title": "H", "open": [destination]}}})

    def test_pause_layout_uses_its_own_row_and_font(self):
        from unittest.mock import Mock
        m = A.Movie(640, 480, 16, [[], [], []], [None, A.Sprite([[]]), A.Font("Title", [])], [], [], [])
        m.frames[0].append(M.place(1, 1, 110, 150, "r_0"))
        M.text_field(m, 2, 2, "", 100, 70, 410, 40, "left", 0xffffffff)
        m.frames[0].append(A.Action(actionscript.compile_script(m, "mCurSlot = 0; kNUM_SLOTS = 1;")))
        original = archive.Screen(M.PAUSE, m, b"paper")
        ig = Mock()
        ig.read.return_value = original
        pack = M.Pack("a", {"screens": {"brief": {"title": "Guide", "pause": True, "items": [{"text": "OK"}]}}})
        out = M.new_screen(ig, pack, "brief", pack.screens["brief"])
        ig.read.assert_called_once_with(M.PAUSE)
        copy = archive.Screen.unpack(out.name, out.pack())
        self.assertEqual((copy.shapes, len(copy.movie.frames), len(m.frames)), (b"paper", 2, 3))
        self.assertEqual(copy.movie.characters[3].variable, "modPauseTitle")
        self.assertEqual(copy.movie.imports, [])
        self.assertEqual([i.character for i in copy.movie.frames[0] if isinstance(i, A.Place) and i.name], [1] * 4)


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

    def test_no_menus_leave_the_disc_alone(self):
        with tempfile.TemporaryDirectory() as t:
            layer = disc_layer.Layer(disc(Path(t)))
            M.Menus(layer).finish(); self.assertFalse(layer.changed or layer.attached)


if __name__ == "__main__":
    unittest.main()
