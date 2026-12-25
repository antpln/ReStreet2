"""Menu tests need both the script outcome and the frames saved by this run."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import menu_test

PASS = "[menu-test] PASS"


class MenuShots(unittest.TestCase):
    def test_logged_shot_without_frame(self):
        log = "[menu-test] shot early frame 1\n[menu-test] shot main frame 100\n" + PASS
        why = menu_test.failure_reason(log, 0, ["  shot early", "wait 99", "shot main"], ["main"], "game.log")
        self.assertEqual(why, "no picture was captured for early; read game.log")

    def test_each_request_needs_a_frame(self):
        steps = ["shot menu", "press down", "shot menu"]
        self.assertIn("for menu", menu_test.failure_reason(PASS, 0, steps, ["menu"], "game.log"))
        self.assertFalse(menu_test.failure_reason(PASS, 0, steps, ["menu", "menu"], "game.log"))
        self.assertFalse(menu_test.failure_reason(PASS, 0, ["", "# shot a", "wait 1"], [], "game.log"))

    def test_game_errors_take_priority(self):
        for text, code, reason in (("[menu-test] FAIL wrong screen", 1, "wrong screen"),
                                   ("", 124, "exit 124"), (PASS, 1, "code 1")):
            self.assertIn(reason, menu_test.failure_reason(text, code, ["shot later"], [], "game.log"))
