"""Preview routes use the screen manager that owns the requested screen."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import menu_sweep
import menu_test
import sdk_menu


class Preview(unittest.TestCase):
    def test_front_end_and_mod_routes(self):
        for name in ("f_MAIN_i_0350", "f_MAIN_0350"):
            self.assertEqual(sdk_menu.preview_steps(name),
                             [*menu_test.TO_MAIN, "go MAIN 0350 f_bg_default MAIN", "wait 150", "shot screen"])
        self.assertIn("go XCLUB team f_bg_club CLUB", sdk_menu.preview_steps("f_XCLUB_team", "f_bg_club", "CLUB"))

    def test_every_input_keeps_its_own_picture(self):
        buttons = ["down", "down", "p2.down", "l1+r1", "down", "p2.down"]
        steps = sdk_menu.preview_steps("f_MAIN_i_0350", press=buttons)
        self.assertEqual(steps[-3 * len(buttons)::3], [f"press {b}" for b in buttons])
        self.assertEqual([s for s in steps if s.startswith("shot ")],
                         ["shot screen", "shot after-down", "shot after-down-2", "shot after-p2-down",
                          "shot after-l1-r1", "shot after-down-3", "shot after-p2-down-2"])

    def test_natural_match_screens(self):
        for sub in ("1400", "0100"):
            steps = sdk_menu.preview_steps("f_INGAME_i_" + sub)
            self.assertEqual(steps, [*menu_test.TO_MAIN, *menu_sweep.PLAY_NOW, f"screen f_INGAME_{sub} 3000", "wait 150", "shot screen"])
        steps = sdk_menu.preview_steps("f_INGAME_0200", press=["down"])
        self.assertEqual(steps, [*menu_test.TO_MAIN, *menu_sweep.TO_PAUSE, "wait 150", "shot screen",
                                 "press down", "wait 60", "shot after-down"])

    def test_match_context_from_navigation_and_explicit_overrides(self):
        with patch.object(sdk_menu, "Menus") as menus:
            menus.return_value.names.return_value = [("f_INGAME_i_9999", ["IG"])]
            menus.return_value.links = [{"to": "f_INGAME_9999", "to_context": "ENDGAME"}]
            steps = sdk_menu.preview_steps("f_INGAME_i_9999")
            self.assertEqual(steps, [*menu_test.TO_MAIN, *menu_sweep.TO_PAUSE,
                                     "go INGAME 9999 f_INGAME_b_default ENDGAME",
                                     "screen f_INGAME_9999", "wait 150", "shot screen"])
            self.assertIn("go INGAME 9999 f_custom CUSTOM", sdk_menu.preview_steps("f_INGAME_9999", "f_custom", "CUSTOM"))
            menus.assert_called_once()
