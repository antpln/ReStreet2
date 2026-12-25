"""Street Run's buying habits on a fixed set of deals."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import crew_balance as B  # noqa: E402
import crew_run as C  # noqa: E402


class Balance(unittest.TestCase):
    def test_routes_and_rosters(self):
        routes, styles, formats, stars = set(), set(), set(), set()
        for frame in range(200):
            v, route, met = B.start(frame), [], set()
            previous = None, None
            for _ in range(C.WINS):
                route.append(v["ground"])
                self.assertNotEqual(previous[0], v["style"])
                self.assertNotEqual(previous[1], v["format"])
                previous = v["style"], v["format"]
                if v["boss"]:
                    styles.add(v["style"])
                    formats.add(v["format"])
                    stars.add(v["star"])
                for p in C.RIVAL:
                    self.assertNotIn(v[p + "n"], met)
                    met.add(v[p + "n"])
                B.act(v, "win")
                if v["active"]: B.act(v, 4)
            self.assertEqual(len(set(route[:10])), 10)
            self.assertEqual(len(set(route[10:])), 5)
            self.assertNotEqual(route[9], route[10])
            self.assertNotEqual(route[:5], route[10:])
            routes.add(tuple(route))
        self.assertGreater(len(routes), 150)
        self.assertEqual(styles, set(C.BOSS_STYLES))
        self.assertEqual(formats, set(C.BOSS_FORMATS))
        self.assertEqual(len(stars), len(C.STARS))

    def test_three_offers_even_for_a_fully_trained_crew(self):
        for frame in range(20):
            v = B.start(frame)
            v.update({p + s: 99 for p in C.CREW for s in C.S})
            B.act(v, "win")
            for d in C.CARDS:
                self.assertIn(v[d + "kind"], (C.TRADE, C.UNKNOWN))

    def test_buyers(self):
        n = 80
        results = {h: B.runs(n, h) for h in B.HABITS}
        careful, cash, bought, _ = results["careful"]
        saving, saved, reserved, _ = results["saving"]
        careless = results["careless"][0]
        gambling, _, risks, _ = results["gambling"]
        self.assertLess(max(abs(x) for x in careful[5:]), 4)
        self.assertLess(careless[-1], careful[-1] - 5)
        self.assertGreater(saved, cash)
        self.assertLess(saving[4], careful[4])
        self.assertGreater(saving[5], careful[5])
        self.assertGreater(reserved["Star"], n)
        self.assertGreater(risks["Unknown"], bought["Unknown"])
        self.assertLess(abs(gambling[-1]), 4)
        self.assertGreater(risks["better"], n)
        self.assertGreater(risks["worse"], n)
        for kind in C.KINDS[1:5]:
            self.assertGreater(bought[kind], n)
            self.assertLess(bought[kind], .95 * bought["affordable " + kind])
            self.assertLess(bought[kind], sum(bought[k] for k in C.KINDS[1:]) / 2)
