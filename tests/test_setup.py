"""First-launch tests using synthetic disc sectors, downloads and compiler output."""
import contextlib
import errno
import hashlib
import http.client
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engine/tools")]
import paths, restreet_play, restreet_warm_up, toolchain
from ps2_disc_toolkit.iso9660 import FileEntry, IsoFileSystem
from ps2_disc_toolkit.profiles import collect_non_file_gaps, scan_non_zero_runs


class Setup(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.cli = runpy.run_path(str(ROOT / "restreet"))

    def test_verified_padding_skips_reads_and_preserves_nonzero_sectors(self):
        image = self.tmp / "test.iso"
        block = bytes(1 << 22)
        image.write_bytes(block[:-1] + b"x" + block + b"y" + block[1:])
        signature = hashlib.sha256(image.read_bytes()).hexdigest()
        zeros = []
        check = self.cli["check_disc"]
        with mock.patch.dict(check.__globals__, disc_kind=lambda: ("test", {"name": "test", "iso_sha256": signature})), \
             contextlib.redirect_stdout(io.StringIO()):
            check(image, zero_ranges=zeros)
        self.assertEqual(zeros, [(2048, 4096)])
        dev = mock.Mock()
        data = image.read_bytes()
        dev.read_sectors.side_effect = lambda s, n: data[s * 2048:(s + n) * 2048]
        gaps = collect_non_file_gaps(6144, [FileEntry("file", 0, 2049, 2048)], known_zero=zeros)
        self.assertEqual(scan_non_zero_runs(dev, gaps), [(2047, 1), (4096, 1)])
        self.assertEqual(dev.read_sectors.call_count, 2)

    def test_extract_progress_includes_partial_sector(self):
        fs = object.__new__(IsoFileSystem)
        fs.device = mock.Mock()
        fs.device.read_sectors.return_value = b"x" * 2048
        chunks = []
        dest = self.tmp / "file"
        fs.copy_file_to_disk(FileEntry("file", 0, 0, 4123), dest, chunk_sectors=1, progress=chunks.append)
        self.assertEqual(chunks, [2048, 2048, 27])
        self.assertEqual(dest.stat().st_size, sum(chunks))

    def test_download_progress_and_checksum(self):
        data = b"x" * (2**20 + 7)
        target = self.tmp / "archive"
        stream = io.BytesIO(data)
        stream.headers = {"Content-Length": str(len(data))}
        counts = []
        with mock.patch.object(toolchain, "tls"), mock.patch("urllib.request.urlopen", return_value=stream):
            toolchain.download("https://example.invalid/test.zip", hashlib.sha256(data).hexdigest(),
                               target, mock.Mock(), lambda done, total: counts.append((done, total)))
        self.assertEqual(counts, [(2**20, len(data)), (len(data), len(data))])
        self.assertEqual(target.read_bytes(), data)
        with mock.patch.object(toolchain, "tls"), mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"bad")) as get:
            get.return_value.headers = {}
            with self.assertRaisesRegex(SystemExit, "wrong SHA-256"):
                toolchain.download("https://example.invalid/test.zip", "wrong", target, mock.Mock())
        self.assertFalse(target.exists())

    def test_resume_disc_without_original_iso(self):
        (self.tmp / "disc_manifest.tsv").touch()
        (self.tmp / "lib").mkdir()
        (self.tmp / "lib/libwgpu_native.a").touch()
        setup = self.cli["setup"]
        output = io.StringIO()
        with mock.patch.multiple(paths, DISC=self.tmp, WGPU=self.tmp), mock.patch.object(toolchain, "wanted", return_value=False), \
             mock.patch.dict(setup.__globals__, JSON=True, requirements=lambda: [], build=mock.Mock()), contextlib.redirect_stdout(output):
            self.assertEqual(setup(self.tmp / "missing.iso"), 0)
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual([e["name"] for e in events if e.get("skipped")], ["check_disc", "extract", "fetch_wgpu"])

    def test_known_mod_requires_pinned_release(self):
        catalog = self.tmp / "game/mods.json"
        catalog.parent.mkdir()
        catalog.write_text('{"sample":"https://github.com/owner/sample.git"}')
        with mock.patch.object(paths, "HOME", self.tmp), mock.patch.dict(self.cli["mod_add"].__globals__, ROOT=self.tmp):
            with self.assertRaisesRegex(self.cli["Failure"], "no pinned release"):
                self.cli["mod_add"]("sample")
            catalog.write_text('{"sample":{"repo":"owner/sample","tag":"v1.0.0","sha256":"' + "a"*64 + '"}}')
            install = mock.Mock()
            with mock.patch.dict(self.cli["mod_add"].__globals__, mod_release_command=install):
                self.cli["mod_add"]("sample")
            install.assert_called_once_with(["install", "owner/sample", "v1.0.0", "a"*64])

    def test_pass_completion_and_old_runner_fallback(self):
        compiled = "[vu-live +5.1s] 2 new vector programs compiled"
        self.assertTrue(restreet_warm_up.needs_another_pass(compiled))
        self.assertFalse(restreet_warm_up.needs_another_pass(compiled + "\n[prepare] cache complete\n"))
        self.assertTrue(restreet_warm_up.needs_another_pass("[prepare] cache incomplete\n"))
        self.assertFalse(restreet_warm_up.needs_another_pass("no new code"))

    def test_warm_cache_on_each_platform(self):
        exe = self.tmp / "runner"
        exe.write_bytes(b"version 1")
        (self.tmp / "warm-up.json").write_text(json.dumps({"stamp": restreet_warm_up.stamp(exe)}))
        for d in ("ee-live", "vu-live"):
            (self.tmp / d).mkdir()
        for platform, extension in (("win32", "dll"), ("darwin", "dylib"), ("linux", "so")):
            with mock.patch.object(sys, "platform", platform):
                for d in ("ee-live", "vu-live"):
                    self.assertTrue(restreet_warm_up.needed(exe, self.tmp))
                    (self.tmp / d / ("code." + extension)).touch()
                self.assertFalse(restreet_warm_up.needed(exe, self.tmp))
        exe.write_bytes(b"version 2")
        self.assertTrue(restreet_warm_up.needed(exe, self.tmp))

    def test_preparation_reports_frames_and_second_pass(self):
        events = []
        command = [sys.executable, "-c", 'print("[prepare] 200/400"); print("[pass] 2"); print("complete")']
        with mock.patch.object(restreet_play, "log", side_effect=lambda **kw: events.append(kw)):
            self.assertEqual(restreet_play.prepare("warm-up", command), 0)
        self.assertEqual(events[0], {"step": "prepare-progress", "done": 200, "total": 400})
        self.assertIn("pass 2", events[1]["status"])
        self.assertEqual(events[2]["result"], "complete")


class Server:
    """urlopen that serves data, ranges too; cuts: bytes sent before each connection closes (None: all of it)."""
    def __init__(self, data, cuts=(), ranges=True):
        self.data, self.cuts, self.ranges, self.asked = data, list(cuts), ranges, []

    def __call__(self, request, **_):
        start = int((request.get_header("Range") or "bytes=0-")[6:-1])
        self.asked.append(start)
        if not self.ranges: start = 0
        body = self.data[start:]
        stream = io.BytesIO(body[:self.cuts.pop(0) if self.cuts else None])
        stream.headers, stream.status = {"Content-Length": str(len(body))}, 206 if start else 200
        return stream


class Downloads(unittest.TestCase):
    """tools/toolchain.py on a bad connection, a full disk and Windows, with a server and folders of its own."""
    DATA = bytes(range(256)) * 40

    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.tmp = Path(td.name) / "Données de jeu"; self.tmp.mkdir()
        self.log = mock.Mock()
        self.at = self.tmp / "archive"
        for p in (mock.patch.object(toolchain, "tls"), mock.patch.object(toolchain.time, "sleep"),
                  mock.patch.multiple(toolchain, THIRD=self.tmp / "third"), mock.patch.multiple(paths, DOWNLOADS=self.tmp / "downloads", WGPU=self.tmp / "third/wgpu")):
            p.start(); self.addCleanup(p.stop)

    def get(self, server, sha=None):
        with mock.patch("urllib.request.urlopen", server):
            toolchain.download("https://example.invalid/a.zip", sha or hashlib.sha256(self.DATA).hexdigest(), self.at, self.log)

    def test_connection_that_closes_early_is_continued(self):
        server = Server(self.DATA, cuts=[1000, 500])
        self.get(server)
        self.assertEqual(self.at.read_bytes(), self.DATA)
        self.assertEqual(server.asked, [0, 1000, 1500])

    def test_next_run_continues_what_an_earlier_one_left(self):
        self.at.write_bytes(self.DATA[:4000])
        server = Server(self.DATA)
        self.get(server)
        self.assertEqual((server.asked, self.at.read_bytes()), ([4000], self.DATA))
        self.get(server)  # complete already: nothing is asked
        self.assertEqual(server.asked, [4000])

    def test_server_without_ranges_and_a_part_of_another_file(self):
        for ranges in (False, True):
            self.at.write_bytes(b"another version" * 9)
            self.get(Server(self.DATA, ranges=ranges))
            self.assertEqual(self.at.read_bytes(), self.DATA)

    def test_wrong_file_says_what_to_do(self):
        with self.assertRaisesRegex(SystemExit, "(?s)wrong SHA-256.*proxy.*by hand into .*downloads"):
            self.get(Server(b"<html>Log in to this network</html>"))
        self.assertFalse(self.at.exists())

    def test_broken_answer_is_tried_again(self):
        good = Server(self.DATA)
        answers = [http.client.BadStatusLine("x"), good]

        def flaky(request, **kw):
            answer = answers.pop(0)
            if isinstance(answer, Exception): raise answer
            return answer(request, **kw)
        self.get(flaky)
        self.assertEqual(self.at.read_bytes(), self.DATA)

    def test_full_disk_stops_at_once_and_says_so(self):
        full = mock.Mock(side_effect=OSError(errno.ENOSPC, "No space left on device"))
        pins = {"sdl2": ("https://example.invalid/a.zip", "0" * 64, "", "lib")}
        server = Server(self.DATA)
        with mock.patch.object(toolchain, "PINS", pins), mock.patch.object(toolchain, "copy_archive", full), \
             mock.patch("urllib.request.urlopen", server), self.assertRaisesRegex(SystemExit, "Free some disk space"):
            toolchain.fetch("sdl2", self.log)
        self.assertEqual(server.asked, [0])

    def test_zig_stopped_before_its_wrappers_is_finished(self):
        zig = toolchain.THIRD / "zig/zig"; zig.parent.mkdir(parents=True); zig.touch()
        with mock.patch.object(toolchain, "PINS", toolchain.LINUX["x86_64"]), mock.patch.object(toolchain, "download") as download:
            self.assertFalse(toolchain.present("zig"))
            toolchain.fetch("zig", self.log)
            self.assertTrue(toolchain.present("zig"))
        download.assert_not_called()

    def test_windows_waits_for_the_virus_scanner(self):
        source, dest, real = self.tmp / "new", self.tmp / "done", os.replace
        source.mkdir()
        busy = [PermissionError(13, "in use")] * 3

        def replace(a, b):
            if busy: raise busy.pop()
            real(a, b)
        with mock.patch.object(toolchain.os, "replace", replace), mock.patch.object(toolchain.sys, "platform", "win32"):
            toolchain.move_folder(source, dest, wait=lambda _: None)
        self.assertTrue(dest.is_dir())


class Doctor(unittest.TestCase):
    """What ./restreet doctor says of tools that are there but cannot build the game."""
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.cli = runpy.run_path(str(ROOT / "restreet"))
        toolchain.compiler_problem.cache_clear(); self.addCleanup(toolchain.compiler_problem.cache_clear)

    def tool(self, name, script):
        at = self.tmp / name
        at.write_text("#!/bin/sh\n" + script); at.chmod(0o755)

    @unittest.skipIf(sys.platform == "win32", "the made-up tools are shell scripts")
    def test_old_and_broken_tools_are_not_fine(self):
        item = self.cli["tool_item"]
        with mock.patch.dict(os.environ, PATH=str(self.tmp)):
            self.assertFalse(item("cmake", "cmake", None, (3, 20))[1])
            self.tool("cmake", "echo cmake version 3.16.3")
            _, ok, label, _ = item("cmake", "cmake", None, (3, 20))
            self.assertFalse(ok); self.assertIn("3.20 or newer", label); self.assertIn("3.16.3", label)
            self.tool("cmake", "echo cmake version 4.1.0")
            self.assertTrue(item("cmake", "cmake", None, (3, 20))[1])
            self.tool("ninja", "exit 1")  # pip's ninja after its Python is gone
            self.assertIn("does not run", item("ninja", "ninja", None)[2])

    @unittest.skipIf(sys.platform == "win32", "the made-up tools are shell scripts")
    def test_compiler_that_cannot_build_the_game(self):
        self.tool("clang++", "echo \"<stdin>:1:10: fatal error: 'bit' file not found\" >&2; exit 1")
        with mock.patch.dict(os.environ, PATH=str(self.tmp), RESTREET_TOOLCHAIN=""):
            self.assertIn("'bit' file not found", toolchain.compiler_problem())
            with mock.patch.object(toolchain.sys, "platform", "linux"), mock.patch.object(toolchain, "PINS", toolchain.LINUX["x86_64"]):
                self.assertTrue(toolchain.wanted())  # Linux: setup downloads one that can

    def test_missing_format_selects_zig_even_with_sdl2(self):
        error = b"error: no member named 'format' in namespace 'std'"
        with mock.patch.dict(os.environ, RESTREET_TOOLCHAIN=""), mock.patch.object(toolchain.sys, "platform", "linux"), \
             mock.patch.object(toolchain, "PINS", toolchain.LINUX["x86_64"]), mock.patch("shutil.which", side_effect=lambda name: name), \
             mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, stderr=error)) as compiler:
            self.assertTrue(toolchain.wanted())
            source = compiler.call_args.kwargs["input"]
            self.assertIn(b"#include <format>", source)
            self.assertIn(b"std::format(", source)
            self.assertIn("no member named 'format'", toolchain.compiler_problem())

    def test_a_compiler_that_works_passes(self):
        with mock.patch("shutil.which", return_value="clang++"), \
             mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as compiler:
            self.assertEqual(toolchain.compiler_problem(), "")
            compiler.assert_called_once()

    def test_build_without_cmake_says_so(self):
        with mock.patch.dict(os.environ, PATH=str(self.tmp)), self.assertRaisesRegex(self.cli["Failure"], "cmake is not on this computer"):
            self.cli["cmake_configure"](self.tmp / "b")

    def test_path_the_terminal_cannot_show(self):
        r = subprocess.run([sys.executable, "-B", str(ROOT / "restreet"), "check-disc", str(self.tmp / "źż.iso")], capture_output=True,
                           env={**os.environ, "PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0", "RESTREET_DATA": str(self.tmp)})
        self.assertNotIn(b"Traceback", r.stderr)
        code = f"import runpy; runpy.run_path({str(ROOT / 'restreet')!r})['say']('\\u017a')"
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                           env={**os.environ, "PYTHONIOENCODING": "cp1252:strict", "PYTHONUTF8": "0", "RESTREET_DATA": str(self.tmp)})
        self.assertEqual(r.stdout.strip(), b"\\u017a", r.stderr)

    def test_keys_ini_in_another_encoding(self):
        keys = self.tmp / "keys.ini"
        keys.write_bytes("# touches à moi\n# scale = 1\n".encode("cp1252"))
        self.assertTrue(restreet_play.default_scale_in_keys(keys))
        self.assertEqual(keys.read_bytes().replace(b"\r\n", b"\n"), "# touches à moi\nscale = 2\n".encode("cp1252"))
        self.assertEqual(restreet_play.renderer_from_ini(keys), "gpu")


if __name__ == "__main__":
    unittest.main()
