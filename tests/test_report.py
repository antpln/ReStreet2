"""./restreet report (tools/report.py): the zip has what a bug report needs, whatever is broken, and nothing that is the player's or the
game's. Secrets are planted in a temporary data folder and looked for in every file of the zip."""
import datetime, errno, json, os, socket, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import report  # noqa: E402
import restreet_lobby  # noqa: E402

NOW = datetime.datetime(2026, 12, 23, 21, 15, tzinfo=datetime.timezone.utc)
CODE = restreet_lobby.encode("203.0.113.77", 7000)


def redactor(**kw):
    return report.Redactor(**{"homes": ["/Users/annsmith"], "users": ["annsmith", "Ann Smith", "Ann"], "hosts": ["Anns-Air.local", "Anns-Air"],
                              "secrets": ["hunter2hunter2"], **kw})


class Redaction(unittest.TestCase):
    def gone(self, text, *secrets, by=None, **kw):
        out = redactor(**kw).text(text)
        for s in secrets: self.assertNotIn(s.casefold(), out.casefold(), text)
        if by: self.assertIn(by, out)
        return out

    def test_home_and_names(self):
        self.assertEqual(redactor().text("read /Users/annsmith/Library/x.ini"), "read ~/Library/x.ini")
        self.gone("/Users/annsmith2/x and /users/ANNSMITH/y", "annsmith")
        self.gone("/Users/bob/x /home" "/carol/y 'D:\\\\Users\\\\Dave Jones\\\\z'", "bob", "carol", "dave", "jones")
        self.gone("/Volumes/Ann Backup/game.iso /media/bob/KEY/x", "backup", "bob")
        self.gone("made by Ann_x on Anns-Air.local (ANNS-AIR), repo annsmith/mods, Ann Smith", "ann")
        self.assertEqual(redactor().text("the planned channel"), "the planned channel")  # a short name only alone

    def test_other_spellings_of_a_home(self):
        home = "C:\\Users\\Zoé Ünal"
        for text in (home + "\\x", json.dumps(home + "\\x"), json.dumps(json.dumps(home + "\\x")), "file:///C:/Users/Zo%C3%A9%20%C3%9Cnal/x",
                     "C:/Users/Zoe\u0301 U\u0308nal/x"):
            out = self.gone(text, "Zo", "nal", homes=[home], users=["Zoé Ünal"])
            self.assertIn("~", out)

    def test_addresses(self):
        for ip in ("203.0.113.77", "192.168.1.5", "2001:db8::1", "fe80::1c2:3ff:fe04:5%en0", "2001:db8:1:2:3:4:5:6"):
            for text in (f"{ip} joined as Computer 2", f"peer:{ip}: timed out", f"[{ip}]:7000", f"at {ip}."):
                self.gone(text, ip, by="[address]")
        self.gone("203.0.113.77:7000, 2001:db8:1:2:3:4:5:6:7000", "203.0", "db8")
        self.gone("pad 0c:1d:2e:3f:4a:5b", "3f:4a", by="[address]")
        for text in ("127.0.0.1:5123", "listening on ::1", "at 19:02:39.506", "std::vector a::b", "layer 1 at 0", "engine 0.1.0", "00:1052 01:33"):
            self.assertEqual(redactor().text(text), text)

    def test_lobby_codes_and_who_was_joined(self):
        plain = CODE.replace("-", "")
        for text in (f"code {CODE}", f"code {CODE.lower()}", f"code {plain}", f"code {CODE.replace('-', ' ')}", f"code {CODE[:-1]}Z"):
            self.gone(text, CODE, plain, CODE[:9], by="[lobby code]")
        for text in ("play --join pal.example.net:7000", '"command": ["--join", "pal.example.net"]', "control: ['join', 'pal.example.net', '1']",
                     "Cannot reach pal.example.net:7000: timed out", "PS2_NET_ADDRESS=pal.example.net"):
            self.gone(text, "pal.example")
        self.assertEqual(redactor().text("make-play-test 2026-12-23"), "make-play-test 2026-12-23")

    def test_whole_lobby_code_before_argument_redaction(self):
        plain = CODE.replace("-", "")
        for code in (CODE, plain, CODE.replace("-", " "), CODE.lower().replace("0", "o").replace("1", "l"),
                     CODE.replace("-", "  ").replace("1", "I"), plain[:2] + " -" + plain[2:7] + " " + plain[7:]):
            with self.subTest(code=code):
                self.assertEqual(restreet_lobby.decode(code), ("203.0.113.77", 7000))
                self.assertEqual(redactor().text(f"code {code} next"), "code [lobby code] next")
                for flag in ("--join ", "--join="):
                    self.assertEqual(redactor().text(f"play {flag}{code} --other"), f"play {flag}[address] --other")

    def test_mail_and_tokens(self):
        self.gone("ann.s+x@mail.example.com wrote", "ann.s", "example", by="[e-mail]")
        for text in ("https://bob:pw12345@git.example/x", "https://pw12345@git.example/x", "RESTREET_LOBBY=5123:pw12345", 'token="pw12345 x"', "token='pw12345",
                     json.dumps(json.dumps({"api_key": "pw12345"})), "?access_token=pw12345&a=1", "Authorization: Bearer pw12345", "--password pw12345",
                     "PS2_NET_TOKEN=pw12345", "ghp_pw12345pw12345pw12345", "it is hunter2hunter2"):
            self.gone(text, "pw12345", "hunter2", by="[secret]")
        self.assertEqual(redactor().text("git@github.com:a/b.git"), "git@github.com:a/b.git")

    def test_bytes_go_and_hashes_stay(self):
        for text in ("event=fifo bytes=4d656d6f", "x " + "ab" * 100, "card: " + "4d 65 " * 20, "QUJD" * 80):
            self.assertNotRegex(redactor().text(text), "4d656d6f|abab|4d 65|QUJD")
        for text in ("ab" * 20, "ab" * 32, "0x1F801404 = 0xBF900000"): self.assertEqual(redactor().text(text), text)

    def test_json_stays_json(self):
        got = redactor().value({"ann": ["/Users/annsmith/x", 3, None, True], "b": {"c": 'say "Ann"'}})
        self.assertEqual(got, {"[user]": ["~/x", 3, None, True], "b": {"c": 'say "[user]"'}})


class Zip(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.tmp = Path(td.name).resolve(); self.logs = self.tmp / "logs"; self.logs.mkdir()

    def ask(self, **kw):
        return {"version": lambda: {"version": "v1", "commit": None, "runtime": None, "components": {"runtime": "0.1.0"}},
                "doctor": lambda: {"ok": True, "items": [], "hints": []}, "status": lambda: {"playable": True, "operations": []},
                "lock": lambda: {"mods": {}}, "mods": lambda: {"mods": [], "errors": [], "warnings": []}, **kw}

    def make(self, name="r.zip", **kw):
        r = report.make(str(self.tmp / name), self.ask(**kw), self.logs, redactor(), NOW)
        with zipfile.ZipFile(r["file"]) as z: return r, {n: z.read(n).decode() for n in z.namelist()}

    def states(self, r): return {p["name"]: p["state"] for p in r["parts"]}

    def test_each_failed_part_is_recorded(self):
        def fail(): raise OSError("/Users/annsmith/x is broken")
        def leave(): sys.exit("gone")
        r, files = self.make(version=fail, doctor=leave, status=fail, lock=fail, mods=lambda: {"unexpected": 1})
        self.assertEqual({n for n, s in self.states(r).items() if s == "failed"}, {"version.json", "doctor.json", "status.json", "restreet.lock.json", "mods.json"})
        self.assertEqual(set(files), {"summary.txt", "failures.txt"})
        self.assertIn("status.json: failed (OSError: ~/x is broken)", files["summary.txt"])
        self.assertIn("Traceback", files["failures.txt"])
        self.assertNotIn("annsmith", "".join(files.values()))

    def test_only_the_named_logs_and_only_their_ends(self):
        for i in range(8): (self.logs / f"launcher-{1000 + i}-build.log").write_text(f"run {i}\n")
        (self.logs / "launcher-999999999999-notes copy.log").write_text("PRIVATE"); (self.logs / "diary.log").write_text("PRIVATE")
        (self.logs / "last-play.log").write_text("FIRST\n" + "line\n" * 200_000 + "\x1b[31mlast\x1b[0m\n")
        _, files = self.make()
        self.assertEqual([n for n in files if "launcher" in n], [f"logs/launcher-{1000 + i}-build.log" for i in (7, 6, 5, 4, 3)])
        lines = files["logs/last-play.log"].splitlines()
        self.assertEqual((len(lines), lines[-1]), (report.TAIL_LINES, "last"))
        self.assertNotIn("PRIVATE", "".join(files.values()))

    def test_a_card_or_link_with_a_logs_name_is_refused(self):
        (self.logs / "last-play.log").write_bytes(b"Sony PS2 Memory Card\0\0PLANTED")
        (self.tmp / "private.txt").write_text("PLANTED")
        try: (self.logs / "launcher-1-play.log").symlink_to(self.tmp / "private.txt")
        except OSError: self.skipTest("no symbolic links here")
        r, files = self.make()
        self.assertEqual({self.states(r)[f"logs/{n}"] for n in ("last-play.log", "launcher-1-play.log")}, {"failed"})
        self.assertNotIn("PLANTED", "".join(files.values()))

    def test_a_secret_cut_by_the_line_limit(self):
        (self.logs / "last-play.log").write_text("x " * 1995 + "/Users/annsmith/secret-place\n")
        self.assertNotIn("anns", self.make()[1]["logs/last-play.log"])

    def test_destination_claimed_during_collection(self):
        at = self.tmp / "r.zip"
        def competing_writer():
            at.write_bytes(b"other writer")
            return {}
        with self.assertRaises(FileExistsError): self.make(status=competing_writer)
        self.assertEqual(at.read_bytes(), b"other writer")
        self.assertEqual(set(self.tmp.iterdir()), {at, self.logs})

    def test_a_disk_without_hard_links(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(report.os, "link", side_effect=PermissionError(errno.EPERM, "not supported")):
            at = Path(tmp) / "r.zip"
            report.write_zip(at, {"summary.txt": "x"}, NOW)
            with zipfile.ZipFile(at) as z: self.assertEqual(len(z.namelist()), 1)
            before = at.read_bytes()
            with self.assertRaises(FileExistsError): report.write_zip(at, {"summary.txt": "y"}, NOW)
            self.assertEqual(at.read_bytes(), before)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["r.zip"])

    def test_never_replaces_a_file_and_is_whole_or_absent(self):
        card = self.tmp / "card.zip"; card.write_bytes(b"card")
        with self.assertRaisesRegex(ValueError, "exists already"): self.make("card.zip")
        self.assertEqual(card.read_bytes(), b"card")
        with self.assertRaisesRegex(ValueError, "no such folder"): self.make("none/r.zip")
        with mock.patch.object(report.os, "link", side_effect=OSError("disk full")), self.assertRaises(OSError): self.make()
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["card.zip", "logs"])
        self.assertEqual(Path(self.make("mine")[0]["file"]).name, "mine.zip")
        r, _ = self.make(".")
        self.assertEqual(Path(r["file"]).name, "restreet-report-20261223-211500.zip")


class Command(unittest.TestCase):
    """The real command on a planted install."""
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.tmp = Path(td.name).resolve(); self.home = self.tmp / "zelda-quux"; self.data = self.home / "data"; self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("RESTREET_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), USER="zelda-quux", LOGNAME="zelda-quux", USERNAME="zelda-quux",
                        RESTREET_DATA=str(self.data), MY_TOKEN="planted-env-token")

    def run_report(self, *args):
        return subprocess.run([sys.executable, "-B", str(ROOT / "restreet"), "report", *map(str, args)], capture_output=True, text=True, env=self.env, cwd=self.tmp, timeout=120)

    def result(self, *args):
        p = self.run_report(*args, "--json"); events = [json.loads(l) for l in p.stdout.splitlines()]
        self.assertEqual((p.returncode, events[-1]), (0, {"event": "done", "ok": True}), p.stdout + p.stderr)
        r = next(e for e in events if e["event"] == "result")
        with zipfile.ZipFile(r["file"]) as z: return r, {n: z.read(n).decode() for n in z.namelist()}

    def test_without_an_install(self):
        r, files = self.result(self.tmp / "r.zip")
        self.assertEqual({p["name"]: p["state"] for p in r["parts"]}, {**dict.fromkeys(("summary.txt", "version.json", "doctor.json", "status.json", "restreet.lock.json", "mods.json"), "written"), "logs/last-play.log": "missing"})
        self.assertIn("Ready to play: no", files["summary.txt"])
        self.assertFalse(self.data.exists(), "a report makes no data folder")

    def snapshot(self):
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) if p.is_file() else None for p in self.data.rglob("*")}

    def test_stale_cache_and_existing_layer(self):
        for rel, text in (("mods/example/mod.json", '{"name":"example"}'), ("cache/pack-hashes.json", '{"removed": {}}'),
                          ("layers/play/disc_manifest.tsv", "PLANTED invalid layer"),
                          ("third_party/zig/zig", ""), ("third_party/sdl2/include/SDL2/SDL_config.h", "old header")):
            path = self.data / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.env["RESTREET_TOOLCHAIN"] = "own"
        before = self.snapshot()
        out = self.data / "report.zip"
        _, files = self.result(out)
        after = self.snapshot()
        del after[out]
        self.assertEqual(after, before)
        self.assertIn("status.json", files)
        self.assertEqual(len(json.loads(files["restreet.lock.json"])["mods"]["example"]["sha256"]), 64)
        self.assertIs(json.loads(files["mods.json"])["checked_with_disc"], False)
        self.assertNotIn("PLANTED", "".join(files.values()))

    @unittest.skipUnless(sys.platform == "darwin", "macOS data migration")
    def test_report_does_not_move_legacy_data(self):
        old = self.home / ".local/share/restreet"
        old.mkdir(parents=True)
        (old / "card.ps2").write_bytes(b"old card")
        new = self.home / "Library/Application Support/ReStreet"
        self.env["RESTREET_DATA"] = str(new)
        self.result("r.zip")
        self.assertFalse(new.exists())
        self.assertEqual((old / "card.ps2").read_bytes(), b"old card")

    def test_status_hashes_executable_without_including_it(self):
        elf = next(iter(json.loads((ROOT / "game/discs.json").read_text()).values()))["elf"]
        translator = "eerecomp.exe" if sys.platform == "win32" else "eerecomp"
        for rel in ("disc/disc_manifest.tsv", f"disc/layer0/{elf}", f"build/tools/{translator}"):
            path = self.data / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"PLANTED game content")
        before = self.snapshot()
        _, files = self.result("r.zip")
        self.assertEqual(self.snapshot(), before)
        self.assertRegex(json.loads(files["status.json"])["fingerprints"]["translation"], r"^[0-9a-f]{64}$")
        self.assertNotIn("PLANTED", "".join(files.values()))
        self.assertIn("Never included: game files", files["summary.txt"])

    def test_planted_secrets(self):
        mods = self.data / "mods"
        for name, meta in (("good", '{"name": "Good", "version": "1.0"}'), ("bad", "{broken"), ("resting.off", '{"name": "R"}')):
            (mods / name).mkdir(parents=True); (mods / name / "mod.json").write_text(meta)
        (mods / "good" / "setup.py").write_text("PLANTED")
        (self.data / "restreet.lock.json").write_text(json.dumps({"mods": {"good": {"source": "https://bob:planted-pw@git.example/good"}}}))
        for rel in ("card.ps2", "card.restreet", "launcher.json", "keys.ini", "disc/layer0/A.BIN", "states/a.state", "reports/r1/shot.png", "reports/r1/x.log",
                    "backups/card-1.ps2", "logs/other.txt", "logs/ps2run_x.png", "build/generated/a.cpp"):
            at = self.data / rel; at.parent.mkdir(parents=True, exist_ok=True); at.write_text("PLANTED")
        said = (f"{self.home}/Desktop {json.dumps(str(self.home))} zelda-quux@example.org {socket.gethostname()} 203.0.113.77 {CODE} planted-env-token\n"
                "RESTREET_LOBBY=5000:planted-secret event=fifo bytes=504c414e544544\n[gpu] Apple M2 on Metal\n")
        (self.data / "logs/last-play.log").write_text(said)
        (self.data / "logs/launcher-1700000000-play.log").write_text(said + "play --join " + CODE.replace("-", " ") + "\n")
        before = self.snapshot()
        r, files = self.result(self.tmp / "r.zip")
        everything = "\n".join([*files, *files.values()]).casefold()
        for secret in ("planted", "zelda", "example.org", "203.0.113", CODE, "504c41", socket.gethostname()):
            self.assertNotIn(secret.casefold(), everything)
        self.assertEqual(files["logs/last-play.log"].count("[gpu] Apple M2 on Metal"), 1)
        got = json.loads(files["mods.json"])
        self.assertEqual(([m["folder"] for m in got["enabled"]], got["off"]), (["bad", "good"], ["resting.off"]))
        self.assertIn("bad", files["summary.txt"].split("Mod errors:")[1].splitlines()[0])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(files["logs/launcher-1700000000-play.log"].splitlines()[-1], "play --join [address]")

    def test_broken_data_folder(self):
        self.data.write_text("a file, not a folder")
        r, files = self.result(self.tmp / "r.zip")
        self.assertIn("summary.txt", files); self.assertIn("version.json", files)

    def test_words_for_people_and_usage(self):
        p = self.run_report("r")
        self.assertEqual(p.returncode, 0, p.stderr)
        for words in ("r.zip", "summary.txt", "logs/last-play.log: missing", "Nothing was sent"): self.assertIn(words, p.stdout)
        self.assertNotEqual(self.run_report("r").returncode, 0)  # it is there now
        self.assertNotEqual(self.run_report("--nonsense").returncode, 0)
        p = self.run_report("r", "--json")
        self.assertEqual([json.loads(l).get("code") for l in p.stdout.splitlines()], ["failed", None])


if __name__ == "__main__":
    unittest.main()
