"""tools/apt/actionscript.py: what is compiled reads back as the same script, and does what it says in a small machine."""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tools" / "apt"), str(Path(__file__).resolve().parent)]
import aptfile as A  # noqa: E402
from actionscript import ScriptError, compile_script  # noqa: E402
from apt_machine import run  # noqa: E402


def empty(): return A.Movie(640, 480, 16, [[]], [None], [], [], [])


def result(source, **variables):
    m = empty()
    code = compile_script(m, source)
    m.frames[0].append(A.Action(code))
    m = A.read(*A.write(m))  # through the file, as the game reads it
    return run(m, m.frames[0][0].code, variables)


class Script(unittest.TestCase):
    def test_arithmetic_and_order(self):
        v = result("a = 2 + 3 * 4 - 1; b = (2 + 3) * 4; c = 7 % 4; d = -3 + 1; e = 1.5 * 2; f = 10 - 3 - 2;")
        self.assertEqual([v[k] for k in "abcdef"], [13, 20, 3, -2, 3, 5])

    def test_texts(self):
        self.assertEqual(result('a = "x" + 1 + 2; b = "say \\"hi\\"";')["a"], "x12")

    def test_conversions_are_instructions(self):
        v = result('a = Number("4") + 1; b = String(4) + 1; c = int(7 / 2);')
        self.assertEqual((v["a"], v["b"], v["c"]), (5, "41", 3))

    def test_conditions(self):
        v = result('a = 1 < 2 && 3 >= 3; b = false || 5; c = 0 && boom(); d = x > 3 ? "big" : "small"; e = !(1 == 2); f = 2 != 2;', x=4)
        self.assertEqual([v[k] for k in "abcdef"], [True, 5, 0, "big", True, False])

    def test_loops(self):
        v = result("n = 0; for (i = 0; i < 10; i++) { if (i == 3) continue; if (i == 6) break; n += i; } k = 5; while (k > 0) { k -= 2; }")
        self.assertEqual((v["n"], v["k"]), (0 + 1 + 2 + 4 + 5, -1))

    def test_a_loop_with_its_own_variable(self):
        v = result("function sum(l) { var t = 0; for (var i = 0, n = l.length; i < n; i++) { t += l[i]; } return t; } a = sum([3, 4, 5]); b = sum([]);")
        self.assertEqual((v["a"], v["b"], "i" in v), (12, 0, False))

    def test_functions_and_objects(self):
        v = result("""function add(a, b) { var c = a + b; return c; }
            o = {x: 1, y: [4, 5, 6]}; o.x = add(o.x, o.y[2]); o.y[0] += 10; r = o.y[0]; s = o.x; t = o.y.length; f = function (n) { return n * 2; }; u = f(21);""")
        self.assertEqual((v["r"], v["s"], v["t"], v["u"]), (14, 7, 3, 42))
        self.assertNotIn("c", v)

    def test_commands(self):
        v = result('command("stadium?sub=" + what, this);', what="getcount")
        self.assertEqual(v["commands"], ["stadium?sub=getcount"])

    def test_errors_name_the_line(self):
        for source, line in (("a = 1;\nb = ;", 2), ("a = 1 +", 1), ("\n\nif (a { }", 3), ("break;", 1), ("1 = 2;", 1), ("a = #;", 1), ("a = " + "(" * 200, 1)):
            with self.assertRaisesRegex(ScriptError, f"line {line}:"): compile_script(empty(), source)


if __name__ == "__main__":
    unittest.main()
