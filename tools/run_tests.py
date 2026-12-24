#!/usr/bin/env python3
"""./restreet test: the tests that need no game, each file of tests/ in a Python process of its own, several at a time.

  ./restreet test [-j N] [-v] [-q] [-b] [--locals] [-k NAME] [-p PATTERN]   N files at a time (default: one per processor)
  ./restreet test --serial [ARGS]   one after the other in one process, as python3 -m unittest discover does

Prints the whole output of each file that fails (with -v, of every file), then a summary. A file that cannot be imported, that stops
its process or in which unittest finds no test is a failure. Any other argument of unittest discover (-f, --durations...) runs serially.
"""
from __future__ import annotations

import concurrent.futures
import faulthandler
import json
import locale
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HANG_S = 600  # a file still running after this prints where it is and fails
# The longest files start first, so that none is left running alone at the end. Only a hint: a wrong or old name costs a little time.
SLOW = ("test_runtimes.py", "test_manager_kill.py", "test_mod_releases.py", "test_sdk_release.py", "test_json_protocol.py", "test_play_loop.py",
        "test_party.py", "test_lockfile.py", "test_lobby.py", "test_controllers.py")


def split_args(args: list[str]):
    """(files at a time, file pattern, has -k, verbose, arguments for each file), or None when only a serial run can honour them."""
    jobs = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    pattern, filtered, verbose, each = "test*.py", False, False, []
    rest = iter(args)
    try:
        for a in rest:
            if a == "-j":
                jobs = int(next(rest))
            elif a in ("-p", "--pattern"):
                pattern = next(rest)
            elif a.startswith("--pattern="):
                pattern = a.partition("=")[2]
            elif a == "-k":
                filtered = True; each += [a, next(rest)]
            elif a in ("-v", "--verbose", "-q", "--quiet", "-b", "--buffer", "--locals"):
                verbose |= a in ("-v", "--verbose"); each.append(a)
            else:
                return None
    except (StopIteration, ValueError):
        return None  # unittest says what is wrong
    return max(jobs, 1), pattern, filtered, verbose, each


def find(tests: Path, pattern: str) -> list[str]:
    """The file names unittest discover would load: in tests/ and the packages below it."""
    names = {p.name for p in tests.rglob(pattern)
             if p.stem.isidentifier() and p.suffix == ".py" and all((d / "__init__.py").is_file() for d in p.parents if tests in d.parents)}
    return sorted(names, key=lambda n: (SLOW.index(n) if n in SLOW else len(SLOW), n))


def run_one(tests: str, name: str, report: str, args: list[str]) -> int:
    """In the child process: the tests of one file, through unittest's own discovery; the counts go to the file `report`."""
    faulthandler.dump_traceback_later(HANG_S, exit=True)
    sys.stdout.reconfigure(line_buffering=True)  # prints and unittest's lines stay in order
    sys.path[0] = os.getcwd()  # as python3 -m unittest has it, not tools/
    r = unittest.main(module=None, argv=["restreet test", "discover", "-s", tests, "-p", name, *args], exit=False).result
    Path(report).write_text(json.dumps({"ran": r.testsRun, "skipped": len(r.skipped), "ok": r.wasSuccessful()}))
    return 0 if r.wasSuccessful() else 1


def run_file(tests: Path, name: str, args: list[str], tmp: Path) -> dict:
    report, log = tmp / f"{name}.json", tmp / f"{name}.log"
    # tests start tools of their own: no __pycache__ in the source from them, another file's test looks for new files there
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
    with log.open("wb") as out:  # a file: a pipe would wait for every process a test left behind
        rc = subprocess.run([sys.executable, "-B", __file__, "--one", str(tests), name, str(report), *args],
                            cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT).returncode
    r = json.loads(report.read_text()) if report.is_file() else {"ran": 0, "skipped": 0, "ok": False}
    r.update(name=name, seconds=time.monotonic() - start, rc=rc,
             output=log.read_bytes().decode(locale.getpreferredencoding(False), "replace").replace("\r\n", "\n"))
    r["why"] = ("" if r["ok"] and rc in (0, 5) else f"its process stopped with exit code {rc}" if r["ok"] or not report.is_file() else "failed")
    return r


def run_parallel(tests: Path, jobs: int, pattern: str, filtered: bool, verbose: bool, args: list[str]) -> int:
    names = find(tests, pattern)
    start, done = time.monotonic(), []
    with tempfile.TemporaryDirectory(prefix="restreet-tests-") as tmp, concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        waiting = [pool.submit(run_file, tests, n, args, Path(tmp)) for n in names]
        try:
            for f in concurrent.futures.as_completed(waiting):
                r = f.result(); done.append(r)
                if not r["why"] and not r["ran"] and not r["skipped"] and not filtered:
                    r["why"] = "no tests in it"
                if r["why"] or (verbose and r["ran"]):
                    print(f"===== {r['name']}" + (f": {r['why']}" if r["why"] else ""), r["output"], sep="\n", flush=True)
        except BaseException:
            for f in waiting: f.cancel()  # Ctrl-C reaches the running ones too
            raise
    failed = sorted(r["name"] for r in done if r["why"])
    ran, skipped = sum(r["ran"] for r in done), sum(r["skipped"] for r in done)
    print(f"Ran {ran} tests from {len(done)} files in {time.monotonic() - start:.1f} s, {jobs} at a time"
          + (f" (skipped={skipped})" if skipped else ""))
    if failed:
        print(f"FAILED: {', '.join(failed)}\nOne of them alone: ./restreet test -p {failed[0]}")
        return 1
    if not ran and not skipped:
        print("NO TESTS RAN")
        return 5  # as unittest since Python 3.12
    print("OK")
    return 0


def main(args: list[str], tests: Path = ROOT / "tests") -> int:
    serial = "--serial" in args
    args = [a for a in args if a != "--serial"]
    plan = None if serial else split_args(args)
    if plan is None:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(tests), *args], cwd=ROOT).returncode
    sys.stdout.reconfigure(errors="replace")  # a test may print what this terminal cannot
    return run_parallel(tests, *plan)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--one"]:
        sys.exit(run_one(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]))
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
