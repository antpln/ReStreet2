"""Street Run without a disc: whole runs played through the compiled menus, with matches decided here."""
import random
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "tools"), str(Path(__file__).parent)]
import crew_run as C  # noqa: E402
import menu_content as M  # noqa: E402
from test_menu_content import Game  # noqa: E402

FOUR = [*C.CREW, *C.RIVAL]


class Run:
    """A player with a pad: opens the screens the menus lead to, and wins or loses when told."""
    def __init__(self, case, frame):
        self.case, self.frame, self.kept, self.commands = case, frame, {}, []
        self.open("start")

    def open(self, screen):
        self.case.pack.actions = 0
        Game.frame = self.frame
        self.screen, self.game = screen, Game(self.case.pack, screen, self.kept, rows=1 if screen in ("match", "result", "reveal") else 2)
        self.follow()
        return self

    def follow(self):
        g = self.game
        self.kept = g.kept
        self.commands += g.clip["commands"]
        g.clip["commands"] = []

    def press(self, *buttons):
        self.game.press(*buttons); self.follow()
        return self

    def __getitem__(self, name): return self.game.clip["modV"][name]
    def person(self, p): return (self[p + "n"], self[p + "l"], *(self[p + s] for s in C.S))
    def to(self, row):
        """The cursor on a row, as `cursor` counts them."""
        for _ in range(12):
            at = self.game.clip["modCursor"]
            if at == row: return self
            cards = self.game.clip["modCards"]
            self.press("right" if at < cards and row < cards else "up" if at > row else "down")
        raise AssertionError(f"{self.screen}: no way to row {row}")

    def match(self, won, points=5000, state="finished"):
        self.open("match").press("next")
        self.kept.update({"match.state": state, "match.winner": "home" if won else "away", "match.home_score": "3", "match.away_score": "1", "match.home_points": str(points)})
        return self.open("result")


class StreetRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = C.build("street-run", "Street Run")
        cls.pack = M.Pack("street-run", cls.content["menus"], cls.content["players"])
        ids = {k: n for n, k in enumerate(cls.content["players"], 616)}
        cls.pack.find = lambda kind, where, key: ids[key] if kind == "player" and key in ids else 2

        made, screen = {}, cls.pack.screen  # each screen's script is the same every time it opens
        cls.pack.screen = lambda where, s: made.setdefault(id(s), None) or made.update({id(s): screen(where, s)}) or made[id(s)]

    def check(self, r):
        for p in FOUR:
            name, look, *stats = r.person(p)
            self.assertTrue(name and look in C.LOOKS or look >= 600, (p, name, look))
            self.assertTrue(all(5 <= x <= 99 and x == int(x) for x in stats), (p, stats))
            self.assertLessEqual(len(name), 13)
        everybody = [r.person(p)[:2] for p in FOUR]
        self.assertEqual(len({n for n, _ in everybody}), 8, everybody)
        self.assertEqual(len({k for _, k in everybody}), 8, everybody)
        self.assertNotEqual(C.SIDES[r["home"]][3], C.SIDES[r["side"]][3], "both crews in one colour")
        self.assertGreaterEqual(r["bills"], 0)

    def new(self, frame=1000): return Run(self, frame).press("next")

    def test_a_run_is_dealt(self):
        r = self.new()
        self.check(r)
        self.assertEqual((r["active"], r["lives"], r["wins"], r["bills"]), (1, C.LIVES, 0, 0))
        self.assertEqual(self.new().kept, self.new().kept)
        self.assertNotEqual([self.new(1001).person(p) for p in FOUR], [r.person(p) for p in FOUR])
        self.assertEqual(r.game.labels(), ["Continue", "Give up"])

    def test_the_line_up_becomes_players(self):
        r = self.new(); r.commands.clear()
        crew = [r.person(p) for p in C.CREW]
        r.open("match").press("next")
        dress = [c for c in r.commands if "sub=dress" in c]
        self.assertEqual(len(dress), 8)
        for i, (name, look, *_) in enumerate(crew):
            self.assertIn(f"player={616 + i}&like={look}&", dress[i]); self.assertIn(f"&position={i}&last={name}&first=", dress[i])
        abilities = [c for c in r.commands if "setsingleplayerskills" in c]
        self.assertIn("playerspeed=%d&playershot=%d&playertricks=%d&playerdefence=%d&playerpower=%d" % tuple(crew[1][2:]), abilities[1])
        self.assertTrue(any("player0=616&player1=617&player2=618&player3=619" in c for c in r.commands), r.commands[-12:])

    def test_a_win_pays_once_and_a_defeat_costs_a_life(self):
        r = self.new().match(True)
        paid = r["bills"]
        self.assertEqual((r["wins"], r["lives"], paid), (1, 2, r["pay"] + r["flair"]))
        self.assertGreater(r["flair"], 0)
        self.assertEqual(r.open("result")["bills"], paid)
        before = [r.person(p) for p in C.RIVAL]
        r.match(False)
        self.assertEqual((r["wins"], r["lives"], r["bills"], r["active"]), (1, 1, paid, 1))
        self.assertNotEqual([r.person(p) for p in C.RIVAL], before)
        self.assertEqual(r.game.labels(), ["Next match"])
        r.match(True, state="left")
        self.assertEqual((r["lives"], r["active"], r.game.clip["modTitle"], r["best"]), (0, 0, "Run over", 1))
        r.press("next").open("start")
        self.assertEqual(r.game.labels(), ["New run", "How to play"])

    def test_leaving_with_a_lead(self):
        r = self.new().match(True)
        paid = r["bills"]
        r.open("shop").to(4).press("next").match(True, state="left")
        self.assertEqual((r["wins"], r["lives"], r["bills"], r["pay"], r["flair"], r["at"]), (1, 1, paid, 0, 0, 0))
        self.assertEqual(r.game.labels(), ["Next match"])
        self.assertEqual(r.open("result")["lives"], 1)
        shown = [t["shown"]([], r.game.clip) for t in r.game.clip["modThings"]]
        self.assertEqual(shown[:2], [False, True])

    def boss(self):
        r = self.new()
        r.kept[self.pack.key("wins")] = str(C.BOSS - 2)
        r.match(True).open("shop").to(4).press("next")
        self.assertEqual(r["boss"], 1)
        return r

    def test_a_lost_boss_is_still_a_boss(self):
        r = self.boss()
        before = r["bills"], r["wins"]
        r.match(False)
        self.assertEqual((r["bills"], r["wins"]), before)
        self.assertEqual((r["at"], r["lives"], r["boss"]), (0, 1, 1))
        self.assertEqual(r.game.labels(), ["Next match"])
        star = r.person("r1")
        r.match(True)
        self.assertEqual((r["d2kind"], r.person("d2")), (C.STAR, star))

    def test_a_long_star_name_and_price_fit_the_result_tape(self):
        r = self.boss()
        r.kept[self.pack.key("r1n")] = "Beckenbauer"
        r.match(True)
        fields = [f([], r.game.clip) for f in r.game.clip["modFields"]]
        at = fields.index("Beckenbauer")
        self.assertEqual(str(fields[at + 1]), str(r["d2cost"]))
        self.assertLessEqual(len(str(fields[at + 1])), 4)

    def test_a_star_waits_for_rerolls_but_only_in_one_shop(self):
        r = self.boss().match(True).open("shop")
        star, price, money = r.person("d2"), r["d2cost"], r["bills"]
        for fee in (C.REROLL, 2 * C.REROLL):
            r.to(3).press("next")
            money -= fee
            self.assertEqual((r["bills"], r["d2kind"], r.person("d2"), r["d2cost"]), (money, C.STAR, star, price))
        r.to(4).press("next").match(True).open("shop")
        self.assertNotEqual(r["d2kind"], C.STAR)
        self.assertNotIn(star, [r.person(p) for p in C.CREW])

    def test_resume_a_shop_and_its_next_draws(self):
        r = self.boss().match(True).open("shop").to(3).press("next")
        saved = {self.pack.key(k): r.kept[self.pack.key(k)] for k in self.pack.saved if self.pack.key(k) in r.kept}
        restored = Run(self, 9876)
        restored.kept = saved
        restored.open("start").to(4).press("next")
        self.assertIn("shop", str(restored.game.clicks))
        for game in (r, restored):
            game.open("shop").to(3).press("next").to(4).press("next")
        for k in self.pack.saved:
            self.assertEqual(r.kept.get(self.pack.key(k)), restored.kept.get(self.pack.key(k)), k)

    def shop(self, kind, **more):
        r = self.new().match(True)
        d = C.CARDS[0]
        key = lambda n: self.pack.key(n)
        r.kept.update({key("bills"): "5000", key(d + "kind"): str(kind), key(d + "cost"): "300", **{key(k): str(v) for k, v in more.items()}})
        return r.open("shop")

    def test_an_upgrade(self):
        r = self.shop(C.UPGRADE, d0who=2, d0stat=1, d0gain=10, d0a=1, d0b=77, d0c=3, d0d=4, d0e=5)
        r.to(0).press("next")
        self.assertEqual((r["c2b"], r["bills"], r["d0kind"]), (77, 4700, 0))
        self.assertNotEqual(r.game.clip["modCursor"], 0)

    def test_two_cards_for_the_same_ability(self):
        r = self.shop(C.UPGRADE, d0who=0, d0stat=4, d0e=99, d0d=68,
                      d1kind=C.RESHAPE, d1who=0, d1stat=4, d1gain=22,
                      d2kind=C.UPGRADE, d2who=0, d2stat=4, d2gain=8)
        r.to(0).press("next")
        self.assertEqual((r["d1stat"], r["d1d"], r["d2stat"], r["d2d"]), (3, 90, 3, 76))
        r.to(2).press("next")
        self.assertEqual((r["c0d"], r["d1d"]), (76, 98))

    def test_a_keeper_with_both_abilities_at_the_limit(self):
        r = self.shop(C.UPGRADE, d0who=0, d0e=99, d0d=99, d1kind=C.RESHAPE, d1who=0, d1stat=3, d1gain=22)
        r.to(0).press("next")
        self.assertEqual(r["d1kind"], 0)
        self.assertEqual(r["bills"], 4700)

    def test_a_card_nobody_can_pay_for(self):
        r = self.shop(C.UPGRADE, bills=299)
        before = [r.person(p) for p in C.CREW]
        r.to(0).press("next")
        self.assertEqual((r["bills"], r["d0kind"], [r.person(p) for p in C.CREW]), (299, C.UPGRADE, before))
        r.to(3).press("next")
        self.assertEqual((r["bills"], r["roll"]), (199, 200))
        r.press("next")
        self.assertEqual((r["bills"], r["roll"]), (199, 200))

    def test_a_trade_lets_the_player_choose(self):
        r = self.shop(C.TRADE, d0n="Newcomer", d0l=7)
        r.to(0).press("next").open("swap")
        r.press("right", "right")
        self.assertEqual(r["drop"], 3)
        r.press("down", "next")
        self.assertEqual((r["bills"], r["d0kind"]), (5000, C.TRADE), "Don't swap pays nothing")
        gone = r.open("swap").press("left")
        self.assertEqual(gone["drop"], 2)
        r.press("next")
        self.assertEqual((r["bills"], r["d0kind"], r["c2n"], r["c2l"]), (4700, 0, "Newcomer", 7))

    def test_an_unknown_is_seen_after_paying(self):
        r = self.shop(C.UNKNOWN, d0n="Secret", d0l=7)
        fields = lambda: [f([], r.game.clip) for f in r.game.clip["modFields"]]
        self.assertNotIn("Secret", fields())
        r.to(0).press("next").open("swap")
        self.assertNotIn("Secret", fields())
        r.press("next")
        self.assertEqual(r["c1n"], "Secret")
        self.assertIn("Secret", [f([], r.game.clip) for f in r.open("reveal").game.clip["modFields"]])

    def test_simulation_matches_the_compiled_menus(self):
        import crew_balance as B
        r, v = self.new(1234), B.start(1234)
        for step in ("start", "win", "3", "4"):
            if step == "win": r.match(True, points=4000).open("shop")
            elif step != "start": r.to(int(step)).press("next")
            if step != "start": B.act(v, step)
            for name in self.pack.saved:
                if name == "seed": self.assertEqual(str(v[name]), r.kept[self.pack.key(name)])
                elif isinstance(v[name], float): self.assertAlmostEqual(v[name], r[name], places=4)
                else: self.assertEqual(v[name], r[name], (step, name))

    def test_whole_runs(self):
        """Every screen of runs with a careless player: nobody twice, no money from nowhere, a star behind every boss."""
        kinds, crews, formats, grounds = set(), set(), set(), set()
        for frame in range(2000, 2004):
            rng, r = random.Random(frame), self.new(frame)
            while r["active"]:
                self.check(r)
                crews.add(r["foe"]); formats.add(r["format"]); grounds.add(r["ground"])
                boss = r["boss"]
                self.assertEqual(boss, int(r["wins"] % C.BOSS == C.BOSS - 1))
                r.match(rng.random() < 0.97)
                if r["active"] and r["won"]:
                    r.open("shop")
                    if boss: self.assertEqual(r["d2kind"], C.STAR)
                    for _ in range(4):
                        k = rng.randrange(4)
                        if k < 3 and not r[f"d{k}kind"]: continue
                        kind, bills = r[f"d{k}kind"] if k < 3 else 0, r["bills"]
                        kinds.add(kind)
                        r.to(k).press("next")
                        if kind in (C.TRADE, C.UNKNOWN, C.STAR) and r[f"d{k}cost"] <= bills:
                            r.open("swap").press(*["right"] * rng.randrange(4), "next").open("shop")
                        self.assertLessEqual(r["bills"], bills)
                    r.to(4).press("next")
            self.assertTrue(r["wins"] == C.WINS or r["lives"] == 0)
        self.assertTrue(kinds >= {C.UPGRADE, C.TRADE, C.RESHAPE, C.UNKNOWN, C.STAR}, kinds)
        self.assertGreater(len(crews), 25); self.assertEqual((len(formats), len(grounds)), (len(C.FORMATS), len(C.GROUNDS)))

    def test_words(self):
        import crew_names as N
        for words in (N.PEOPLE, N.GANGS, [w for line in N.CREWS for w in line]): self.assertEqual(len(words), len(set(words)) if words is not N.CREWS else 0)
        self.assertEqual((len(N.CREWS), {len(line) for line in N.CREWS}), (len(C.STYLES), {8}))
        self.assertLessEqual(max(map(len, self.content["menus"]["tables"].values())), 200)
        self.assertLessEqual(max(map(len, N.PEOPLE)) + 1 + max(map(len, N.FRONT)), 11)
        self.assertLessEqual(max(len(n) for _, n, _ in C.STARS), 11)
        self.assertTrue(set(N.PEOPLE).isdisjoint(n for _, n, _ in C.STARS))
        self.assertEqual(len(C.STARS), C.prime(len(C.STARS)))
        self.assertEqual({len(t) for t in C.TYPES} | {len(t) for t, _ in C.STYLES}, {5})


if __name__ == "__main__":
    unittest.main()
