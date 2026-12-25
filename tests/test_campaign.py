"""Play the compiled Last Stop menus and simulate the match results, without a disc."""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools"), str(Path(__file__).parent)]
import campaign as C  # noqa: E402
import menu_content as M  # noqa: E402
from test_menu_content import Game  # noqa: E402


class Campaign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = C.build("last-stop", "Last Stop")
        cls.pack = M.Pack("last-stop", cls.content["menus"])
        ids = {k: n for n, k in enumerate(cls.content["players"], 616)}
        cls.pack.find = lambda kind, where, key: ids[key] if kind == "player" else 2

    def play(self, screen, kept=None, *buttons, **start):
        data = dict(kept or {})
        data.update({self.pack.key(k): str(v) for k, v in start.items()})
        self.pack.actions = 0  # one screen compiled per simulation, as often as the test visits it
        return Game(self.pack, screen, data, rows=5).press(*buttons)

    def draft(self, runs=0):
        g = self.play("start", None, "next", runs=runs)
        for i in range(4):
            g = self.play("draft" + (str(i) if i else ""), g.kept, "next")
        return g.kept

    def finish(self, kept, winner="home", state="finished"):
        return self.play("result", {**kept, "match.state": state, "match.winner": winner,
                                    "match.home_score": "4", "match.away_score": "0", "match.home_goals": "4",
                                    "match.away_goals": "0", "match.home_shots": "6"}, pending=1)

    def test_generation_and_actual_lineup(self):
        self.assertEqual(C.build("last-stop", "Last Stop"), self.content)
        self.assertNotEqual(C.build("other", "Other")["players"], self.content["players"])
        k = self.draft()
        self.assertEqual(k, self.draft())
        self.assertNotEqual(k["last-stop:seed"], self.draft(1)["last-stop:seed"])
        g = self.play("player0", k, "next", xp=3)
        self.assertEqual((g.clip["modV"]["xp"], g.clip["modV"]["r0"]), (0, 1))
        f = self.play("fixtures", g.kept, "next", energy=0, trust=6)
        commands = f.clip["commands"]
        self.assertTrue(any("player0=617&" in c for c in commands))
        self.assertTrue(any("headstarthome=1&headstartaway=1" in c for c in commands))
        g.press("down", "next", "next")
        self.assertEqual((g.clip["modV"]["s0"], g.clip["modV"]["r0"]), (1, 0))

    def test_from_alley_to_champions(self):
        k = self.draft()
        for n in range(1, 16):
            g = self.finish(k)
            v = g.clip["modV"]
            self.assertEqual(v["wins"], n)
            self.assertEqual(v["pending"], 0)
            self.assertEqual(self.play("result", g.kept).kept, g.kept)
            if n == 15: break
            self.assertEqual(v["tier"], n // 3)
            self.assertEqual(v["boss"], int(n % 3 == 2))
            self.assertNotIn(v["recruit"], (v[f'p{v["offer"]}'], v[f'b{v["offer"]}']))
            self.assertNotEqual(v["pitch"], v["second"])
            k = g.kept
            if n % 3 == 0:
                self.assertEqual(v["prize"], 1)
                k = self.play("prize", k, "next").kept
            k = self.play("deal", k, "next").kept
        self.assertEqual((g.clip["modTitle"], v["titles"], v["active"], v["doctor"]), ("Champions", 1, 0, 4))
        new = self.play("start", g.kept, "next").clip["modV"]
        self.assertEqual((new["runs"], new["titles"], new["cash"], new["wins"], new["doctor"]), (2, 1, 8, 0, 0))

    def test_ending_an_attempt(self):
        k = self.draft()
        for winner, state in (("away", "finished"), ("draw", "finished"), ("home", "left")):
            g = self.finish(k, winner, state)
            k = g.kept
        self.assertEqual((g.clip["modTitle"], g.clip["modV"]["active"]), ("Run over", 0))
        self.assertIn("Forfeit", g.labels())
        self.assertEqual(g.clip["modV"]["bonus"], 0)

    def test_encounter_costs_and_free_exits(self):
        for i, (_, _, choices) in enumerate(C.encounters()):
            for stake in (1, 3):
                g = self.play(f"e{i}", due=1, stake=stake, energy=0, cash=0, trust=0, rep=0)
                self.assertNotIn("undefined", g.clip["modField0"])
                free = next(n for n, (_, _, test, _) in enumerate(choices) if test is True)
                g.press(*(["down"] * free), "next")
                self.assertEqual(g.clip["modV"]["due"], 0, i)
        self.assertNotEqual(self.play("e0", actor=0, pitch=0).clip["modField0"],
                            self.play("e0", actor=2, pitch=1).clip["modField0"])

    def test_contact_remembers_a_promise(self):
        signed = self.play("deal", None, "down", "next", task=3, payout=4, contact=0)
        for route, expected in [(0, (0, 0)), (1, (8, 1))]:
            k = self.play("fixtures", signed.kept, *(["down"] * route), "next").kept
            result = self.finish(k).clip["modV"]
            self.assertEqual((result["paid"], result["bond0"]), expected)

    def test_a_hurt_player_recovers_only_on_the_bench(self):
        k = self.draft()
        hurt = {}
        for seed in range(0, 8192, 97):  # a tired team against bruisers: some games hurt somebody, and never without a cost
            v = self.play("result", {**k, "match.state": "finished", "match.winner": "home", "match.home_score": "4", "match.away_score": "0",
                                     "match.home_goals": "4", "match.away_goals": "0", "match.home_shots": "6"}, pending=1, seed=seed, energy=1, style=3).clip["modV"]
            self.assertEqual([v[f"h{i}"] for i in range(4)], [C.KNOCK * int(v["knock"] and v["hurt"] == i) for i in range(4)])
            hurt[v["knock"]] = hurt.get(v["knock"], 0) + 1
        self.assertTrue(hurt[0] > 10 and hurt[1] > 10, hurt)
        k = self.play("start", k, h1=2, energy=6, trust=0, cash=2, style=0).kept
        self.assertIn("headstarthome=0&headstartaway=1", " ".join(self.play("fixtures", k, "next").clip["commands"]))
        treated = self.play("camp", k, "next").clip["modV"]
        self.assertEqual((treated["h1"], treated["cash"]), (0, 0))
        g = self.play("player1", k, "down", "next")
        self.assertEqual((g.clip["modV"]["h1"], g.clip["modV"]["k1"]), (0, 2))
        self.assertIn("headstarthome=0&headstartaway=0", " ".join(self.play("fixtures", g.kept, "next").clip["commands"]))
        for left in (1, 0):
            g = self.finish(g.kept)
            self.assertEqual(g.clip["modV"]["k1"], left)

    def test_the_captain_answers_the_rivals_style(self):
        k = self.draft()
        kind = self.play("scout", k).clip["modV"]["slot"]
        def after(style, winner="home"): return self.play("result", {**k, "match.state": "finished", "match.winner": winner}, pending=1, style=style, energy=6).clip["modV"]
        other = [after(s) for s in range(4) if s != kind]
        self.assertTrue(all(after(kind)["xp"] == v["xp"] + 1 for v in other))
        for style, field, winner in ((0, "energy", "home"), (1, "cash", "home"), (2, "trust", "away")):
            if style != kind: self.assertEqual(after(style, winner)[field], after(3 if kind != 3 else (style + 1) % 3, winner)[field] - 1)

    def test_refuse_unsafe_tables(self):
        for key, values in (("a", []), ("true", [1]), ("a", [{"player": {"value": "3"}}]),
                            ("bad.key", [0]), ("a", ["a&b"]), ("a", [None])):
            with self.assertRaises(M.MenuError):
                M.Pack("bad", {"tables": {key: values}})
