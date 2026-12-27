"""Sweep coverage on a made-up menu inventory, without the game."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import menu_sweep
import sdk_menu


class Sweep(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.menus = menus = Mock()
        menus.names.return_value = [
            ("f_MAIN_i_ONE_TWO", ["FE"]), ("f_LOADING_i_3333", ["FE", "IG"]),
            ("f_INGAME_i_0100", ["IG"]), ("common", ["FE"])]
        menus.links = [dict(to="f_MAIN_ONE_TWO", background="f_bg_default", to_context="MAIN")]
        inventory = patch.object(sdk_menu, "Menus", return_value=menus)
        inventory.start()
        self.addCleanup(inventory.stop)
        game = patch.object(menu_sweep.menu_test, "run")
        self.run_game = game.start()
        self.addCleanup(game.stop)

    def test_counts_failures_and_explains_missing_routes(self):
        self.run_game.return_value = {"log": __file__, "shots": {}, "why": "timeout"}
        r = menu_sweep.sweep(self.out)
        self.assertEqual((r["inventory"], r["selected"], r["of"], r["opened"]), (3, 3, 1, 0))
        self.assertFalse(r["ok"])
        self.assertEqual(r["screens"]["f_MAIN_ONE_TWO"]["why"], "timeout")
        self.assertIn("at random", r["left out"]["f_LOADING_3333"])
        self.assertIn("pause", r["left out"]["f_INGAME_0100"])
        self.assertEqual(json.loads((self.out / "sweep.json").read_text()), r)

    def test_filtered_success(self):
        log, shot = self.out / "game.log", self.out / "shot.png"
        log.write_text("[menu] frame 123 load f_MAIN_i_ONE_TWO\n")
        shot.touch()
        self.run_game.return_value = {"log": log, "shots": {"f_MAIN_ONE_TWO": shot}}
        r = menu_sweep.sweep(self.out, only="MAIN")
        self.assertTrue(r["ok"])
        self.assertEqual((r["selected"], r["opened"], r["left out"]), (1, 1, {}))

    def test_missing_earlier_picture_does_not_fail_the_next_screen(self):
        self.menus.names.return_value.append(("f_MAIN_i_FIRST", ["FE"]))
        self.menus.links.append(dict(to="f_MAIN_FIRST", background="f_bg_default", to_context="MAIN"))
        log, shot = self.out / "game.log", self.out / "shot.png"
        log.write_text("[menu] frame 123 load f_MAIN_i_ONE_TWO\n")
        shot.touch()
        self.run_game.return_value = {"log": log, "shots": {"f_MAIN_ONE_TWO": shot}, "why": ""}
        r = menu_sweep.sweep(self.out, only="MAIN")
        self.assertEqual((r["of"], r["opened"]), (2, 1))
        self.assertIn("picture", r["screens"]["f_MAIN_FIRST"]["why"])
        self.assertTrue(r["screens"]["f_MAIN_ONE_TWO"]["ok"])

    def test_walks_count_for_the_screens_on_their_way(self):
        self.menus.names.return_value = [(n, ["FE"]) for n in ("f_CPITCH_i_0300", "f_CPITCH_i_TRANSITIONIN", "f_LOADING_i_0007", "f_LOADING_i_0008")]
        self.menus.links = [dict(to="f_CPITCH_0300", background="f_bg_default", to_context="CPITCH")]
        log = self.out / "game.log"
        log.write_text("[menu] frame 1 load f_CPITCH_i_0300\n[menu] frame 2 load f_LOADING_i_0007\n[menu] frame 3 > createpitch?sub=config&mode=edit\n")
        self.run_game.return_value = {"ok": True, "log": log, "shots": {}, "why": ""}
        r = menu_sweep.sweep(self.out)
        self.assertEqual(self.run_game.call_count, 1)  # never by a jump: the game stops
        self.assertTrue(r["screens"]["f_CPITCH_0300"]["ok"] and r["screens"]["f_LOADING_0007"]["ok"])
        self.assertIn("not loaded", r["screens"]["f_CPITCH_TRANSITIONIN"]["why"])
        self.assertEqual((list(r["left out"]), r["commands"]), (["f_LOADING_0008"], ["createpitch?sub=config"]))
        self.run_game.return_value = {"ok": False, "log": log, "shots": {}, "why": "stopped"}
        r = menu_sweep.sweep(self.out, only="CPITCH_0300")
        self.assertEqual((r["ok"], r["walks"]["pitch editor"]["why"], r["screens"]["f_CPITCH_0300"]["ok"]), (False, "stopped", False))

    def test_the_walks_are_steps_a_test_knows(self):
        import re
        for name, (screens, steps) in menu_sweep.WALKS.items():
            shots = [s for s in steps if s.startswith("shot ")]
            self.assertEqual((len(set(shots)), bool(shots)), (len(shots), True), name)
            for s in steps: self.assertRegex(s, r"\A(go( \S+){4}|screen f_\w+( \d+)?|wait \d+|press \w+|shot \w+)\Z")
            for s in screens: self.assertTrue(re.fullmatch(r"f_[A-Z]+_\w+", s))

    def test_empty_selection_and_only_skipped_screens_fail(self):
        for pattern, count in (("NOT_HERE", 0), ("LOADING", 1)):
            r = menu_sweep.sweep(self.out, only=pattern)
            self.assertFalse(r["ok"])
            self.assertTrue(r["why"])
            self.assertEqual(len(r["left out"]), count)
        with self.assertRaisesRegex(ValueError, "--only"):
            menu_sweep.sweep(self.out, only="[")
        self.run_game.assert_not_called()
