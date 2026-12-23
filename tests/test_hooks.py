"""game/hooks.inc compiled and linked the way the generated code uses it, without the game.

RESTREET_HOOKS_CXX names the compiler (CI: llvm-mingw's, because the hooks may only use what Windows' C library has); otherwise clang++.
"""
import os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import game_edits

CXX = os.environ.get("RESTREET_HOOKS_CXX") or (None if sys.platform == "win32" else shutil.which("clang++"))


def unit(hooks):
    """A generated file's top (recomp/codegen.cpp) with the hooks where game_edits.py puts them, and every hook used."""
    names = re.findall(r"^static inline [\w:]+ \*?(\w+)\(", hooks, re.M)
    text = '#include "ps2/generated.hpp"\n\nnamespace gen {\n\n' + game_edits.MARK + "\nL_1:\nold\nL_2:\n"
    entry = {"unit": "test", "after": "L_1:", "before": "L_2:",
             "edits": [["old", "extern void *const used[];\nvoid *const used[] = {" + ", ".join(f"(void *)&{n}" for n in names) + "};"]]}
    text = game_edits.edit_unit(text, entry, hooks).replace("L_1:\n", "").replace("L_2:\n", "")
    return names, text + "}\nint main() { return gen::used[0] == nullptr; }\n"


@unittest.skipUnless(CXX, "no clang++")
class Hooks(unittest.TestCase):
    def build(self, hooks):
        names, text = unit(hooks)
        self.assertIn("venue_pick", names)
        with tempfile.TemporaryDirectory() as t:
            src, obj = Path(t) / "unit.cpp", Path(t) / "unit.o"
            src.write_text(text, encoding="utf-8")
            r = subprocess.run([CXX, "-std=gnu++20", "-I", str(ROOT / "engine/runtime/include"), "-c", str(src), "-o", str(obj)], capture_output=True, text=True)
            if r.returncode: return r.stderr
            # the engine is not linked, so its own names (ps2::, ps2_) are missing here; anything else missing is missing in the game too
            r = subprocess.run([CXX, str(obj), "-o", str(Path(t) / "unit.exe")], capture_output=True, text=True)
            missing = re.findall(r'undefined symbol: (.+)|undefined reference to [`\'"](.+?)[\'"]|^  "(.+?)", referenced from', r.stderr, re.M)
            missing = {next(filter(None, m)) for m in missing}
            if r.returncode and not missing: return r.stderr
            return "\n".join(sorted(m for m in missing if not re.match(r"(thread-local \w+ routine for )?_?ps2(::|_)", m)))

    def test_compile_and_link(self):
        self.assertEqual(self.build((ROOT / "game/hooks.inc").read_text(encoding="utf-8")), "")

    def test_a_missing_function_is_found(self):
        hooks = (ROOT / "game/hooks.inc").read_text(encoding="utf-8")
        bad = hooks + 'extern "C" int not_in_any_library(int);\nstatic inline int bad_hook(int a) { return not_in_any_library(a); }\n'
        self.assertIn("not_in_any_library", self.build(bad))


if __name__ == "__main__":
    unittest.main()
