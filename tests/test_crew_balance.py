"""Street Run's buying habits on a fixed set of deals."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import crew_balance as B  # noqa: E402
import crew_run as C  # noqa: E402


class Balance(unittest.TestCase):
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
        for kind in C.KINDS[1:5]:
            self.assertGreater(bought[kind], n)
            self.assertLess(bought[kind], sum(bought[k] for k in C.KINDS[1:]) / 2)
