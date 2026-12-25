"""tools/menu_templates.py, menu-tour: a three-stage career that a pack accepts and a test walks without playing a match."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "apt"), str(ROOT / "tests")]
import menu_content as M  # noqa: E402
import menu_templates  # noqa: E402
from test_menu_content import Game  # noqa: E402


class Tour(unittest.TestCase):
    def setUp(self):
        menus, self.steps = menu_templates.KINDS["menu-tour"]("my-tour", "My Tour")
        self.pack = M.Pack("my-tour", menus)

    def test_progress(self):
        self.assertIn("stage", self.pack.saved)
        self.assertNotIn("pending", self.pack.saved)
        kept = {}
        for stage in range(3):
            hub = Game(self.pack, "tour", kept, rows=5)
            if stage < 2:
                hub.press(*(["down"] * (stage + 1)), "next")
                self.assertEqual(hub.clicks, [])
                self.assertEqual(hub.clip["modV"]["pending"], 0)
                hub.press("up")
            else:
                hub.press("down", "down")
            hub.press("next")
            self.assertEqual(hub.clicks, ["next"])
            self.assertEqual(hub.clip["modV"]["pending"], stage + 1)
            for state, winner in (("left", "home"), ("finished", "away"), ("finished", "draw"), ("finished", "home")):
                result = Game(self.pack, "result", {**hub.kept, "match.state": state, "match.winner": winner})
                self.assertEqual("Score" in result.labels(), state == "finished")
                expected = stage + int(state == "finished" and winner == "home")
                for screen in (result, Game(self.pack, "result", result.kept)):
                    values = screen.clip["modV"]
                    self.assertEqual((values["stage"], values["wins"], values["pending"]), (expected, expected, 0))
            result.press("next")
            self.assertEqual(result.manager["modDepth"], 0)
            self.assertEqual(result.clicks, ["go:XMYTOUR:tour:f_bg_RTS:MAIN"])
            kept = result.kept
        hub = Game(self.pack, "tour", kept, rows=5).press("up", "next")
        hub.clip["call"]("modAnswered", 0)
        self.assertEqual(hub.clip["modV"]["stage"], 3)
        hub.press("next")
        hub.clip["call"]("modAnswered", 1)
        self.assertEqual(hub.clip["modV"]["stage"], 0)

    def test_team_picker_excludes_opponents_and_previews_before_selecting(self):
        self.pack.teams = lambda: [(10, "England"), (0, "Australia"), (30, "France"), (120, "Argentina"), (50, "Italy")]
        g = Game(self.pack, "pick", rows=8)
        self.assertEqual(g.labels(), ["Australia", "Argentina"])
        self.assertEqual(g.clip["modFocusItem"], 0)
        g.press("right")
        self.assertEqual((g.clip["modField1"], g.clip["modV"]["team"]), ("Argentina", 20))
        g.press("next")
        self.assertEqual(g.clip["modV"]["team"], 120)
