"""What the guides say exists: links and anchors, commands and their options, scripts, environment variables, and the version table."""
import argparse, functools, json, re, shlex, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

DOCS = sorted([ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "launcher/README.md",
               *(ROOT / "docs").rglob("*.md"), *(ROOT / "launcher/docs").rglob("*.md")])
SOURCES = ("restreet", "tools", "game", "examples", ".github", "launcher/scripts", "launcher/src-tauri/src",
           "engine/CMakeLists.txt", "engine/cmake", "engine/host", "engine/recomp", "engine/runtime", "engine/scripts", "engine/tests")  # not engine/third_party
CODE = {"", ".py", ".cpp", ".hpp", ".inc", ".wgsl", ".txt", ".cmake", ".sh", ".rs", ".yml", ".json"}
OUR_FILES = re.compile(r"https://github\.com/antpln/ReStreet2/(?:blob|tree)/main/(.*)")  # the wiki links the other guides this way
FENCE = re.compile(r"^ *```.*?^ *```", re.M | re.S)
ENDS = {"|", "||", "&", "&&", ";", ">", "<"}


@functools.cache
def read(path):
    return path.read_text(encoding="utf-8")


@functools.cache
def source_words():
    """Every environment variable's name and long option the code has."""
    words = set()
    for top in SOURCES:
        top = ROOT / top
        for f in [top] if top.is_file() else top.rglob("*"):
            if f.suffix in CODE and f.is_file() and "__pycache__" not in f.parts:
                words.update(re.findall(r"\b(?:PS2|RESTREET)_[A-Z0-9_]+|--[a-z][a-z0-9-]+", f.read_text(encoding="utf-8", errors="replace")))
    return words


@functools.cache
def anchors(path):
    """GitHub's: the heading in lower case, without punctuation, spaces as dashes, a repeated one numbered."""
    found = set()
    for heading in re.findall(r"^#+ +(.+?) *$", FENCE.sub("", read(path)), re.M):
        text = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", heading)
        slug = base = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
        n = 0
        while slug in found:
            n += 1; slug = f"{base}-{n}"
        found.add(slug)
    return found


def code(path):
    """The commands a guide shows: the lines of its blocks (continued ones joined, comments cut) and its inline code."""
    text = read(path)
    for block in FENCE.findall(text):
        for line in block.replace("\\\n", " ").splitlines()[1:-1]:
            yield re.split(r"\s#\s", line)[0].strip()
    yield from (" ".join(c.split()) for c in re.findall(r"`([^`]+)`", FENCE.sub("", text)))


def arguments(text):
    try: words = shlex.split(text)
    except ValueError: words = text.split()  # `...` in the middle of a quote
    out = []
    for w in words:
        if w in ENDS: break
        out.append(w.rstrip(");,"))
        if w[-1:] in (";", ")"): break
    return out


def parser_of(module):
    """The argparse parser a tool's main() makes, without running the rest of it."""
    class Made(Exception): pass
    def stop(self, *_a, **_k): raise Made(self)
    with mock.patch.object(argparse.ArgumentParser, "parse_args", stop):
        try: module.main(["-"])
        except Made as made: return made.args[0]
    raise AssertionError(f"{module.__name__}.main() reads no arguments")


def subcommands(parser):
    return next((a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction)), {})


@functools.cache
def cli():
    """./restreet's commands (dispatch) and those that take --json; the parsers of the commands that have options."""
    import restreet_bench, restreet_play, sdk
    text = read(ROOT / "restreet")
    commands = set(re.findall(r'\bcmd == "([a-z-]+)"', text[text.index("def dispatch("):]))
    with_json = set(re.findall(r'"([a-z-]+)"', re.search(r"^JSON_COMMANDS = \{(.*?)\}", text, re.M | re.S)[1]))
    return commands, with_json, {"play": parser_of(restreet_play), "bench": parser_of(restreet_bench), "sdk": parser_of(sdk)}


def command_problem(words):
    """What is wrong with `./restreet WORDS`, or None."""
    commands, with_json, parsers = cli()
    if not words or words[0] == "...": return None
    name, rest = words[0], words[1:]
    if name in ("COMMAND", "--help"): return None  # "./restreet COMMAND --json"
    if name not in commands: return f"no command {name}"
    known, parser = {"--help"}, parsers.get(name)
    if name in with_json: known.add("--json")
    if name == "remaster": known.update(re.findall(r'"(--[a-z-]+)"', read(ROOT / "tools/restreet_remaster.py")))
    while parser and (subs := subcommands(parser)) and rest and rest[0] != "..." and not rest[0].startswith("-"):
        if rest[0] not in subs: return f"no command {name} {rest[0]}"
        name, parser, rest = f"{name} {rest[0]}", subs[rest[0]], rest[1:]
    if parser: known.update(parser._option_string_actions)
    unknown = [w for w in (r.strip("[]").split("=")[0] for r in rest) if re.match(r"--[a-z]", w) and w not in known]
    return f"{name} has no {', '.join(unknown)}" if unknown else None


class Docs(unittest.TestCase):
    def report(self, problems):
        if problems: self.fail("\n" + "\n".join(f"{p.relative_to(ROOT).as_posix()}: {what}" for p, what in problems))

    def test_links_and_anchors(self):
        bad = []
        for doc in DOCS:
            text = re.sub(r"`[^`]*`", "", FENCE.sub("", read(doc)))
            links = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r"(?<!\()https://github\.com/antpln/ReStreet2/(?:blob|tree)/main/[^\s)]+", text)
            for link in links:
                ours = OUR_FILES.fullmatch(link.rstrip(".,"))
                if not ours and re.match(r"[a-z]+:", link): continue
                rel, _, anchor = (ours[1] if ours else link).partition("#")
                to = ((ROOT if ours else doc.parent) / rel).resolve() if rel else doc
                if not to.exists(): bad.append((doc, f"{link}: no such file"))
                elif anchor and anchor not in anchors(to): bad.append((doc, f"{link}: no such heading"))
        self.report(bad)

    def test_commands_and_options(self):
        bad, seen = [], 0
        for doc in DOCS:
            for text in code(doc):
                for m in re.finditer(r"(?:^|[\s(])(?:\./|python )restreet (?=\S)|^(?=sdk [a-z])", text):
                    seen += 1
                    if problem := command_problem(arguments(text[m.end():])): bad.append((doc, f"`{text}`: {problem}"))
                for script, rest in re.findall(r"(?:^|\s)python3? (?:-\S+ )*((?:tools|engine|launcher)/\S+\.py)(.*)", text):
                    if not (ROOT / script).is_file(): bad.append((doc, f"`{text}`: no {script}")); continue
                    options = re.findall(r"\s(--[a-z][a-z0-9-]*)", " " + " ".join(arguments(rest)))
                    bad += [(doc, f"`{text}`: {script} has no {o}") for o in options if o not in read(ROOT / script)]
                if (option := re.match(r"--[a-z][a-z0-9-]+", text)) and option[0] not in source_words():
                    bad.append((doc, f"`{text}`: no such option in the code"))
        self.report(bad)
        self.assertGreater(seen, 100, "the guides' commands were not found")

    def test_the_check_finds_what_is_wrong(self):
        for line in ("instal x", "sdk chek MOD", "sdk check MOD --instaled", "play --no-mod", "test --json", "sdk import players a b"):
            self.assertIsNotNone(command_problem(line.split()), line)
        for line in ("play --no-mods", "sdk check MOD --installed --json", "sdk import stadium a b --scale 1", "mods --json"):
            self.assertIsNone(command_problem(line.split()), line)

    def test_environment_variables(self):
        self.report([(doc, f"{name} is not in the code") for doc in DOCS
                     for name in sorted(set(re.findall(r"\b(?:PS2|RESTREET)_[A-Z0-9_]*[A-Z0-9]\b", read(doc))) - source_words())])

    def test_compatibility_table(self):
        v = json.loads(read(ROOT / "versions.json"))
        rows = [[c.strip() for c in line.strip("|").split("|")] for line in read(ROOT / "docs/wiki/Compatibility.md").splitlines() if line.startswith("|")]
        head, last = rows[0], dict(zip(rows[0], rows[-1]))
        self.assertEqual({len(r) for r in rows}, {len(head)})
        parts, formats = v["components"], v["formats"]
        self.assertEqual(
            {**last, "ReStreet": last["ReStreet"].split()[0], "Mod format": last["Mod format"].split("-")[-1]},
            {"ReStreet": parts["runtime"], "Engine": parts["engine"], "Game": parts["game"], "SDK": parts["sdk"], "Launcher": parts["launcher"],
             "Mod format": str(formats["mod"]), "Launcher protocol": str(formats["launcher_protocol"]),
             "Online protocol": str(formats["online_protocol"]), "Save state": str(formats["save_state"])},
            "docs/wiki/Compatibility.md: the last row is not versions.json's")


if __name__ == "__main__":
    unittest.main()
