"""`sdk menu preview --watch`: when a preview may go on from the main menu, and that a mistake in a mod does not end it. No game needed."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import menu_test  # noqa: E402


class Fake:
    """As much of a layer and its archive as `resident` reads."""
    names = ["f_A", "f_B"]
    manager = b"manager"

    def read(self, name): return b"index" if name.endswith("FE.BH") else self

    def pack(self): return self.manager


class Watch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.mod = Path(t.name) / "mod"; self.mod.mkdir()
        self.content = self.mod / "content.json"

    def resident(self, content, fake=None):
        self.content.write_text(json.dumps(content))
        with mock.patch.object(menu_test, "Archive", lambda view, which: view): return menu_test.resident(fake or Fake(), [self.mod])

    def test_only_a_screen_may_change(self):
        s = menu_test.Session(self.mod.parent)
        first = self.resident({"menus": {"screens": {"a": 1}}})
        self.assertFalse(s.fits(first))  # nothing kept yet
        s.was = first
        self.assertFalse(s.fits(first)); s.state.write_bytes(b"x")
        self.assertTrue(s.fits(self.resident({"menus": {"screens": {"a": 2}}})))
        self.assertFalse(s.fits(self.resident({"menus": {}, "teams": {}})))
        self.assertFalse(s.fits((first[0], b"a longer index")))
        other = Fake(); other.manager = b"with events"
        self.assertFalse(s.fits(self.resident({"menus": {"screens": {"a": 1}}}, other)))
        more = Fake(); more.names = ["f_A", "f_B", "f_C"]
        self.assertFalse(s.fits(self.resident({"menus": {"screens": {"a": 1}}}, more)))
        (self.mod / "shirt.png").write_bytes(b"1")
        self.assertFalse(s.fits(self.resident({"menus": {"screens": {"a": 1}}})))

    def test_a_picture_of_a_screen_may_change_but_not_a_flag(self):
        s, menus = menu_test.Session(self.mod.parent), {"screens": {"a": {"parts": [{"image": "logo.png"}]}}}
        s.state.write_bytes(b"x"); (self.mod / "logo.png").write_bytes(b"1")
        for more, fits in (({}, True), ({"teams": {"x": {"flag": "logo.png"}}}, False)):
            s.was = self.resident({"menus": menus, **more}); (self.mod / "logo.png").write_bytes(b"1" * (2 + fits))
            self.assertEqual(s.fits(self.resident({"menus": menus, **more})), fits)

    def test_a_screen_is_opened_on_its_own_background(self):
        (self.mod / "mod.json").write_text('{"id": "my-mod"}')
        self.content.write_text(json.dumps({"menus": {"screens": {"a": {"background": "f_bg_main"}, "b": {"background": {"image": "x.png"}}, "c": {}}}}))
        steps = menu_test.with_backgrounds(["wait 3", *(f"go XMYMOD {k} own MAIN" for k in "abc"), "go XMYMOD a f_bg_press MAIN"], [self.mod])
        self.assertEqual([s.split()[3] for s in steps[1:]], ["f_bg_main", menu_test.menu_content.own_background("my-mod", {"image": "x.png"}), "f_bg_default", "f_bg_press"])
        self.assertEqual(steps[0], "wait 3")

    def test_a_mistake_is_said_and_the_next_change_tried(self):
        self.content.write_text("1"); said, runs, kept = [], [], []

        def run(*args, **options):
            runs.append(options["session"])
            if len(runs) == 5: kept.append(options["session"].was)
            options["session"].was = (len(runs), b"")
            if len(runs) == 2: raise ValueError("content.json: a mistake")
            if len(runs) == 3: return {"ok": False, "why": menu_test.LOST}
            if len(runs) == 4: self.content.write_text("saved while the game ran")
            return {"ok": True, "why": ""}

        def wait(_):
            if len(runs) >= 5: raise KeyboardInterrupt
            self.content.write_text("1" * (len(runs) + 1))
        with mock.patch.object(menu_test, "run", run), mock.patch.object(menu_test.paths, "HOME", self.mod.parent), self.assertRaises(KeyboardInterrupt):
            menu_test.watch([], self.mod.parent / "out", [self.mod], say=said.append, wait=wait)
        self.assertEqual([s.split()[0] for s in said], ["ok", "error", "ok", "ok"])
        self.assertEqual((len(runs), len(set(map(id, runs)))), (5, 1))  # the lost one again, and the one saved over while it ran
        self.assertEqual(kept, [None])  # that one starts the game

    def test_what_the_player_would_be_told_fails_a_test(self):
        text = "[menu] TROUBLE Mod a: b was not kept: too long\n[menu-test] PASS 3 steps"
        self.assertEqual(menu_test.failure_reason(text, 0, [], [], "log"), "Mod a: b was not kept: too long")


if __name__ == "__main__":
    unittest.main()
