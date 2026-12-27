"""tools/apt/aptfile.py and decompile.py on movies made here: read, written and read again they are the same, and damage is refused."""
import random
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tools" / "apt")]
import aptfile as A  # noqa: E402
from decompile import script  # noqa: E402

C = A.CODES


def I(name, value=None, to=None, **more): return A.Ins(C[name], value, to, **more)


def sample():
    m = A.Movie(640, 480, 16, [], [None], [["CommonComponents", "Menu Item", 1]], [["Mine", 4]], [])
    pool = [m.constant(s) for s in ("OnPressButton", "buttonId", "up", "mCurSlot", "sound?name=kFOCUS")]
    register = m.constant(1, A.REGISTER_CONSTANT)
    end, after, skip = I("end"), I("push_one"), I("pop")
    code = [I("constants", pool), I("push_constant", 0),
            I("function2", "", after, params=[(1, "currentButton"), (0, "buttonId")], flags=0x2A0002),
            I("get_named_variable", 1), I("push_constant", 2), I("equals"), I("not"), I("branch_if_true", None, skip),
            I("push_constant", 4), I("push", [register]), I("command"), I("push_constant", 3), I("get_named_variable", 3), I("push_byte", 7), I("add"),
            I("set_variable"), I("push_float", 0.5), skip, after, I("pop"), I("push_string", "déjà"), I("set_string_variable", "x"),
            I("get_url", ("a", "b")), I("goto_label", "over"), I("branch", None, end), I("set_register", 2), end]
    place = A.Place(38, 5, 1, x=12.5, y=-3.0, colour=0x80FFFFFF, name="r_0", actions=[A.ClipAction(0x40000, 0, [I("stop"), I("end")])])
    m.frames = [[A.Background(0xFF000000), A.Action(code), place, A.Label("start", 0)], [], [A.Remove(5), A.InitAction(4, [I("end")])]]
    m.characters += [None, A.Font("EAS", []), A.EditText((0.0, 0.0, 9.0, 9.0), 2, 2, 0xFFFFFFFF, 12.0, 1, 0, 0, "hi", "displayText"),
                     A.Sprite([[A.Place(6, 1, 5)]]), A.Shape((0.0, 0.0, 4.0, 4.0), 3), A.Image(2), A.Sprite([]),
                     A.StaticText((0.0, 0.0, 1.0, 1.0), (1.0, 0.0, 0.0, 1.0), 2.0, 3.0, [A.TextRun(2, (0.0,) * 4 + (1.0,) * 4, 1.0, 2.0, 12.0, [(4, 100), (5, 90)])])]
    return m


class AptFile(unittest.TestCase):
    def test_survives_write_and_read(self):
        m = sample()
        apt, const = A.write(m)
        back = A.read(apt, const)
        self.assertEqual(A.describe(back), A.describe(m))
        self.assertEqual(back.constants, m.constants)
        self.assertEqual(A.write(back), (apt, const))

    def test_a_branch_follows_its_instruction(self):
        m = A.read(*A.write(sample()))
        code = m.frames[0][1].code
        at = next(k for k, i in enumerate(code) if i.name == "command")
        code[at + 1:at + 1] = [I("push_string", "a longer text"), I("pop"), I("push_float", 1.0), I("pop")]
        back = A.read(*A.write(m)).frames[0][1].code
        branch = next(i for i in back if i.name == "branch_if_true")
        self.assertEqual(back[back.index(branch.to) + 1].name, "push_one")
        body = next(i for i in back if i.name == "function2")
        self.assertEqual(back[back.index(body.to) + 2].value, "déjà")

    def test_script(self):
        m = sample()
        text = "\n".join(script(m, m.frames[0][1].code))
        self.assertIn('if (buttonId == "up") {', text)
        self.assertIn("mCurSlot = mCurSlot + 7;", text)
        self.assertIn('déjà = "x";', text)

    def test_bad_actions_are_not_written(self):
        for code in ([], [I("stop")], [I("branch", None, I("stop")), I("end")], [I("constants", [99]), I("end")]):
            m = sample(); m.frames[1].append(A.Action(code))
            with self.assertRaises(A.AptError): A.write(m)

    def test_damage_is_refused_or_read(self):
        """Nothing but AptError comes out of a damaged movie, whatever is wrong with it, and what is read can be written."""
        apt, const = A.write(sample())
        r = random.Random(7)
        refused = 0
        for n in range(3000):
            a, c = bytearray(apt), bytearray(const)
            for _ in range(r.randint(1, 4)):
                b = a if r.random() < 0.8 else c
                b[r.randrange(len(b))] = r.choice((0, 1, 4, 0x7F, 0xFF, r.randrange(256)))
            if r.random() < 0.2: del a[r.randrange(len(a)):]
            try: m = A.read(a, c)
            except A.AptError: refused += 1; continue
            A.describe(m)
            for code in m.streams(): script(m, code)
        self.assertGreater(refused, 500)


if __name__ == "__main__":
    unittest.main()
