#!/usr/bin/env python3
"""Runtimes: the ReStreet releases and `main` commits the launcher can run, side by side (docs/runtime-releases.md).

  runtimes.py state                    runtime.json and the installed runtimes (no network)
  runtimes.py list                     releases vX.Y.Z (pre-releases too) and the latest main commit; what each channel offers
  runtimes.py plan ID [PLAN]           what switching to ID changes: versions, mods, the build, the disc, a save backup (a commit: CI, log)
  runtimes.py install ID               download, verify, unpack into DATA/runtimes/ID (stopped half-way: run it again)
  runtimes.py use ID CONFIRM [PLAN]    prepare and switch using the confirmation from plan
  runtimes.py rollback                 back to `previous`
  runtimes.py confirm-start ID         ID's game started once: runtimes no longer needed go (gc)
  runtimes.py gc                       removes runtimes, and their builds, that are not active, previous or pinned
  runtimes.py channel NAME [ID]        latest-stable, latest-beta, latest-commit, or pinned ID

--json: JSON lines as docs/json-protocol.md. The launcher runs this file from its own restreet copy, never from a downloaded runtime,
so an old runtime cannot break switching. A runtime is a restreet source tree (what launcher/scripts/stage_restreet.sh makes); ID is
its tag (v0.1.0) or main-<full commit SHA>; "bundled" is the launcher's own copy. Nothing here switches by itself: `list` offers, `use`
switches.
"""
from __future__ import annotations

import contextlib
import datetime
import functools
import hashlib
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_layout, install_state, semver, release_signing  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPO = "antpln/ReStreet2"
BUNDLED = "bundled"
CHANNELS = ("latest-beta", "latest-stable", "latest-commit", "pinned")
SCHEMA = 1
DEFAULT = {"schema": SCHEMA, "channel": "latest-beta", "pinned": None, "active": BUNDLED, "previous": None, "confirmed_start": {}, "archives": {}}
SOURCE_RECEIPT = ".restreet-source.json"
REQUIRED_CHECKS = {"test", "engine", "launcher-linux", "launcher-windows"}
MANIFEST = "restreet-release.json"  # release metadata asset (docs/runtime-releases.md)
LOG_COMMITS = 20
COMMIT_ID = re.compile(r"main-([0-9a-f]{40})")
EXE = "ps2run.exe" if sys.platform == "win32" else "ps2run"


class Refused(Exception):
    """A step that cannot go on; code is one of docs/json-protocol.md's error codes."""
    def __init__(self, code, text):
        super().__init__(text); self.code = code


def checkpoint(step):
    """Fault injection for the tests: RESTREET_RUNTIMES_FAULT=STEP ends the process here at once, as a kill would."""
    if os.environ.get("RESTREET_RUNTIMES_FAULT") == step: os._exit(70)


# --- ids ---

def is_tag(text):
    return isinstance(text, str) and text.startswith("v") and semver.valid(text[1:])


def valid_id(text):
    return text == BUNDLED or is_tag(text) or bool(isinstance(text, str) and COMMIT_ID.fullmatch(text))


def commit_of(ident):
    m = COMMIT_ID.fullmatch(ident or "")
    return m[1] if m else None


def label(ident):
    """How people see an id: v0.1.0, main@abc1234def56."""
    sha = commit_of(ident)
    return f"main@{sha[:12]}" if sha else ident


# --- GitHub, read only ---

class GitHub:
    """GitHub's REST API, its tarballs and raw files. RESTREET_GITHUB_BASE puts all three on one address (the tests' local server).
    GITHUB_TOKEN, when set, goes to the API only (rate limits)."""

    def __init__(self, base=None, token=None, timeout=30):
        base = (base or os.environ.get("RESTREET_GITHUB_BASE") or "").rstrip("/")
        self.api = base or "https://api.github.com"
        self.codeload = base or "https://codeload.github.com"
        self.raw = base or "https://raw.githubusercontent.com"
        self.token = os.environ.get("GITHUB_TOKEN") if token is None else token
        self.timeout = timeout
        self.trusted = (self.api, self.codeload, self.raw, "https://github.com", "https://objects.githubusercontent.com")

    def _open(self, url, headers=None):
        if not any(url == t or url.startswith(t + "/") for t in self.trusted):
            raise Refused("download_failed", f"{url} is not a GitHub address")
        h = {"User-Agent": "ReStreet-runtimes", **(headers or {})}
        if url.startswith(self.api + "/"):
            h.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        request = urllib.request.Request(url, headers=h)
        if self.token and url.startswith(self.api + "/"):
            request.add_unredirected_header("Authorization", f"Bearer {self.token}")
        ctx = None
        if url.startswith("https:"):
            import toolchain
            ctx = toolchain.tls()
        return urllib.request.urlopen(request, timeout=self.timeout, context=ctx)

    def get(self, url, missing_ok=False):
        try:
            with self._open(url) as r: return r.read()
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 404 and missing_ok: return None
            limited = e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0"
            raise Refused("download_failed", f"GitHub answered {e.code} for {url}" + (": too many requests, try again later (or set GITHUB_TOKEN)" if limited else ""))
        except (OSError, http.client.HTTPException) as e:  # HTTPException: the connection closed before the whole answer
            raise Refused("download_failed", f"Could not reach GitHub ({url}): {getattr(e, 'reason', e)}")

    def json(self, path, missing_ok=False, **params):
        url = f"{self.api}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        body = self.get(url, missing_ok)
        if body is None: return None
        try: return json.loads(body)
        except ValueError: raise Refused("download_failed", f"{url} did not answer JSON")

    def raw_file(self, ref, rel):
        return self.get(f"{self.raw}/{REPO}/{ref}/{rel}", missing_ok=True)

    def tarball(self, sha):
        return f"{self.codeload}/{REPO}/tar.gz/{sha}"

    def download(self, url, to: Path, progress=None):
        """To `to`, continuing a part already there (HTTP Range) when the server allows it, else from the start."""
        have = to.stat().st_size if to.is_file() else 0
        try:
            r = self._open(url, {"Range": f"bytes={have}-"} if have else None)
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 416 and have:
                to.unlink()
                return self.download(url, to, progress)
            raise Refused("download_failed", f"GitHub answered {e.code} for {url}")
        except (OSError, http.client.HTTPException) as e:
            raise Refused("download_failed", f"Could not download {url}: {getattr(e, 'reason', e)}")
        with r:
            resumed = have and r.status == 206
            total = int(r.headers.get("Content-Length") or 0) + (have if resumed else 0)
            done = have if resumed else 0
            with open(to, "ab" if resumed else "wb") as f:
                while True:
                    try: block = r.read(1 << 20)
                    except (OSError, http.client.HTTPException) as e:
                        raise Refused("download_failed", f"The download of {url} stopped: {e}. Run it again to continue.")
                    if not block: break
                    f.write(block); done += len(block)
                    checkpoint("download")
                    if progress: progress(done, total)
        if done < total:  # a sized read ends quietly when the server hangs up: the part stays, the next run continues it
            raise Refused("download_failed", f"The download of {url} stopped at {done} of {total} bytes. Run it again to continue.")


# --- what GitHub has ---

def release_entry(r):
    tag = r.get("tag_name") if isinstance(r, dict) else None
    if not is_tag(tag) or r.get("draft"): return None  # launcher-vX.Y.Z and anything else are not runtimes
    assets = {a["name"]: a["browser_download_url"] for a in r.get("assets") or []
              if isinstance(a, dict) and isinstance(a.get("name"), str) and isinstance(a.get("browser_download_url"), str)}
    return {"id": tag, "kind": "release", "version": tag[1:], "prerelease": bool(r.get("prerelease")) or bool(semver.parse(tag[1:]).pre),
            "published_at": r.get("published_at"), "url": r.get("html_url"), "manifest": MANIFEST in assets, "assets": assets}


def releases(gh: GitHub, pages=20):
    """Every runtime release (pre-releases too), newest version first: /releases, page by page (not /releases/latest)."""
    out = []
    for page in range(1, pages + 1):
        batch = gh.json(f"/repos/{REPO}/releases", per_page=100, page=page)
        if not isinstance(batch, list): raise Refused("download_failed", "GitHub's list of releases is not a list")
        out += [e for e in map(release_entry, batch) if e]
        if len(batch) < 100: break
    return sorted(out, key=functools.cmp_to_key(lambda a, b: semver.compare(b["version"], a["version"])))


def main_head(gh: GitHub):
    c = gh.json(f"/repos/{REPO}/commits/main")
    sha = c.get("sha") if isinstance(c, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha): raise Refused("download_failed", "GitHub gave no commit for main")
    return {"id": f"main-{sha}", "kind": "commit", "commit": sha, **commit_words(c)}


def commit_words(c):
    info = c.get("commit") or {}
    return {"message": (info.get("message") or "").splitlines()[0] if info.get("message") else "", "date": (info.get("committer") or {}).get("date")}


def checks(gh: GitHub, sha):
    """Require the push workflow's build and test jobs for the exact commit."""
    runs = []
    for page in range(1, 21):
        batch = (gh.json(f"/repos/{REPO}/commits/{sha}/check-runs", per_page=100, page=page) or {}).get("check_runs") or []
        runs.extend(r for r in batch if isinstance(r, dict))
        if len(batch) < 100:
            break
    latest = {}
    for run in sorted(runs, key=lambda row: row.get("id") or 0):
        name = run.get("name")
        if name in REQUIRED_CHECKS and (run.get("app") or {}).get("slug") == "github-actions":
            latest[name] = run
    display = [
        {"name": name, "status": latest.get(name, {}).get("status", "missing"),
         "conclusion": latest.get(name, {}).get("conclusion")}
        for name in sorted(REQUIRED_CHECKS)
    ]
    failed = [f"{r['name']} ({r['conclusion'] or r['status']})" for r in display
              if r["status"] != "completed" or r["conclusion"] != "success"]
    return {"green": not failed, "runs": display, "why": ", ".join(failed) if failed else "required checks passed"}


def offers(rels, head, state):
    """What each channel offers now."""
    stable = [r for r in rels if not r["prerelease"]]
    return {"latest-stable": stable[0]["id"] if stable else None, "latest-beta": rels[0]["id"] if rels else None,
            "latest-commit": head["id"] if head else None, "pinned": state.get("pinned")}


# --- the data folder: runtime.json, runtimes/, build/<id> ---

class Runtimes:
    def __init__(self, data: Path, root: Path = ROOT):
        self.data, self.root = Path(data), Path(root)
        self.dir = self.data / "runtimes"
        self.staging = self.dir / ".staging"
        self.file = self.data / "runtime.json"

    # runtime.json
    def state(self):
        raw = data_layout.read_json(self.file)
        s = json.loads(json.dumps(DEFAULT))
        if isinstance(raw, dict) and raw.get("schema") == SCHEMA:
            if raw.get("channel") in CHANNELS: s["channel"] = raw["channel"]
            for k in ("pinned", "previous"):
                if raw.get(k) is None or valid_id(raw.get(k)): s[k] = raw.get(k)
            if valid_id(raw.get("active")): s["active"] = raw["active"]
            if isinstance(raw.get("rollback_mods"), list):
                s["rollback_mods"] = raw["rollback_mods"]
            for k in ("confirmed_start", "archives"):
                if isinstance(raw.get(k), dict): s[k] = {i: v for i, v in raw[k].items() if valid_id(i)}
        elif self.damaged(raw):
            # The launcher runs the bundled copy now. What the installed runtimes still say is kept, so that gc does not remove the
            # one the player used, rollback goes back to it, and an archive's first-download hash is still held to.
            built = {}
            for i in self.installed():
                archive = (self.receipt(i) or {}).get("archive")
                if isinstance(archive, dict) and isinstance(archive.get("sha256"), str): s["archives"][i] = archive["sha256"]
                if (self.build(i) / "game" / EXE).is_file(): built[i] = self.prepared(i)
            if built: s["previous"] = max(built, key=built.get)
        return s

    def damaged(self, raw=None):
        """runtime.json is there and is not one this version can read."""
        raw = raw or data_layout.read_json(self.file)
        return self.file.exists() and not (isinstance(raw, dict) and raw.get("schema") == SCHEMA)

    def save(self, s):
        """Whole or not at all, after a power cut too: the bytes are on the disk before the rename that makes them runtime.json."""
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(self.file.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(s, indent=2, sort_keys=True) + "\n")
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.file)

    # runtimes/<id>
    def path(self, ident):
        return self.root if ident == BUNDLED else self.dir / ident

    def valid(self, ident):
        """Whole and usable: the restreet command and versions.json are there (a renamed-in runtime always is; anything else is not one)."""
        if not valid_id(ident): return False
        at = self.path(ident)
        return (at / "restreet").is_file() and (at / "versions.json").is_file()

    def build(self, ident):
        """Each runtime has its own build folder, so switching back needs no rebuild and never spoils another's."""
        return self.data / "build" if ident == BUNDLED else self.data / "build" / ident

    def effective(self, s=None):
        """What the launcher runs: the active runtime when it is whole, else the bundled one (as launcher/src-tauri/src/runtime.rs)."""
        a = (s or self.state())["active"]
        return a if a == BUNDLED or self.valid(a) else BUNDLED

    def installed(self):
        if not self.dir.is_dir(): return []
        return sorted(p.name for p in self.dir.iterdir() if not p.name.startswith(".") and self.valid(p.name))

    def receipt(self, ident):
        r = data_layout.read_json(self.path(ident) / SOURCE_RECEIPT)
        return r if isinstance(r, dict) else None

    def prepared(self, ident):
        """When ident's build was made, to compare with others: its install record says it (a reused program keeps the time of the build
        it was copied from). Without a record that can be read, the program's own time."""
        build = self.build(ident)
        written = (build / "game" / EXE).stat().st_mtime
        try:
            at = datetime.datetime.strptime(data_layout.read_json(build / "install.json")["prepared_at"], "%Y-%m-%dT%H:%M:%SZ")
            # two in the same second: the record written last
            return at.replace(tzinfo=datetime.timezone.utc).timestamp(), (build / "install.json").stat().st_mtime
        except (OSError, KeyError, TypeError, ValueError): return written, written

    def versions_of(self, ident):
        v = data_layout.read_json(self.path(ident) / "versions.json")
        return v if isinstance(v, dict) else None

    def commit_of_runtime(self, ident):
        return install_state.commit(self.path(ident))

    def describe(self, ident):
        v = self.versions_of(ident) or {}
        return {"id": ident, "label": label(ident), "path": str(self.path(ident)), "components": v.get("components"), "formats": v.get("formats"),
                "commit": self.commit_of_runtime(ident), "built": (self.build(ident) / "game" / EXE).is_file()}

    def clean_staging(self, keep=None):
        """Leftovers of a stopped install: other ids' staging, and that of an id now installed."""
        if not self.staging.is_dir(): return []
        gone = []
        for p in self.staging.iterdir():
            if p.name != keep or self.valid(p.name):
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True); gone.append(p.name)
        return gone

    # --- commands ---

    def report(self):
        s = self.state()
        return {**s, "damaged": self.damaged(), "running": self.effective(s), "installed": [self.describe(i) for i in self.installed()], "bundled": self.describe(BUNDLED)}

    def env(self, ident):
        env = os.environ.copy()
        for key in ("RESTREET_EXE", "PYTHONHOME", "PYTHONPATH"):
            env.pop(key, None)
        env.update(RESTREET_DATA=str(self.data), RESTREET_BUILD=str(self.build(ident)),
                   RESTREET_RUNTIME_ID=ident, PYTHONDONTWRITEBYTECODE="1")
        return env

    def command(self, ident, args, event=lambda _e: None, env=None):
        """Forward progress over the existing protocol, checking both exit status and the final reply."""
        root = self.path(ident)
        result, error, done = None, None, False
        with subprocess.Popen([sys.executable, str(root / "restreet"), *args, "--json"], cwd=root,
                              env=env or self.env(ident), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace", **data_layout.keep_lock(self.data)) as proc:
            try:
                for line in proc.stdout:
                    try:
                        message = json.loads(line)
                    except ValueError:
                        message = None
                    if not isinstance(message, dict):
                        event({"event": "log", "level": "info", "text": line.rstrip()})
                        continue
                    kind = message.get("event")
                    if kind == "result": result = message
                    elif kind == "error": error = message.get("text")
                    elif kind == "done": done = message.get("ok") is True
                    elif kind in ("stage", "progress", "log"): event(message)
                code = proc.wait()
            except BaseException:
                proc.terminate()
                proc.communicate()  # until it has stopped its build; its last words are read, or it could not end
                raise
        if code or not done or result is None:
            raise Refused("failed", error or f"{label(ident)}: {args[0]} failed (exit {code})")
        return result

    def ready(self, ident, status):
        return ((self.build(ident) / "game" / EXE).is_file()
                and status.get("playable") is True
                and all(o.get("when") == "play" for o in status.get("operations", [])))

    def prepare(self, ident, current, event):
        if not (self.data / "disc" / "disc_manifest.tsv").is_file():
            raise Refused("not_set_up", "Set up ReStreet from your disc image before switching versions.")
        status = self.command(ident, ["status"])
        if not self.ready(ident, status):
            env = self.env(ident)
            env.update(RESTREET_PREPARE_RUNTIME="1", RESTREET_PRIOR_SOURCE=str(self.path(current)),
                       RESTREET_PRIOR_BUILD=str(self.build(current)))
            self.command(ident, ["prepare-runtime"], event, env=env)
            checkpoint("built")
            status = self.command(ident, ["status"])
        if not self.ready(ident, status):
            raise Refused("failed", f"{label(ident)} did not produce a ready build")

    def use(self, gh, ident, confirmation, event=lambda _e: None, choices=None):
        """Prepare and validate the reviewed candidate before making it active."""
        plan = self.plan(gh, ident, choices=choices)
        if not plan["installable"]:
            raise Refused("failed", ". ".join(plan["refused"]))
        if plan["confirmation"] != confirmation:
            raise Refused("stale_plan", "The runtime or mod selection changed. Review the switch again.")
        if any(m["enabled"] and m["status"] == "incompatible" for m in plan["mods"]):
            raise Refused("mod_error", "Choose a compatible version or disable each incompatible mod before switching.")
        if ident != BUNDLED:
            self.install(gh, ident, lambda t: event({"event": "log", "level": "info", "text": t}),
                         lambda done, total: event({"event": "progress", "done": done, "total": total}),
                         target=plan["target"])
        self.prepare(ident, plan["from"], event)
        current = self.plan(gh, ident, choices=choices, target=plan["target"])
        if current["confirmation"] != confirmation:
            raise Refused("stale_plan", "The runtime or mod selection changed during preparation. Review the switch again.")
        import mod_releases
        source = self.path(ident)
        with mod_releases.apply_plan(self.data, plan["choices"], gh, source, self.env(ident), event,
                                     backup=plan["save_backup"]["required"]) as transaction:
            install_state.write_lock(source, self.data)
            checkpoint("validated")
            activated = self.activate(ident, transaction)
            checkpoint("activated")
        return activated

    def activate(self, ident, transaction=None):
        if not valid_id(ident): raise Refused("usage", f"{ident} is not a runtime (v1.2.3, main-<full commit SHA> or bundled)")
        if not self.valid(ident): raise Refused("not_installed", f"{label(ident)} is not installed: install it first")
        s = self.state()
        old = self.effective(s)
        if old != ident:
            # previous is the runtime to go back to: the old one when it ever started, else the one it would have gone back to
            s["previous"] = old if old == BUNDLED or s["confirmed_start"].get(old) else s["previous"]
            if s["previous"] == ident: s["previous"] = old
            if s["previous"] == old:
                s["rollback_mods"] = []
        if transaction:
            s["mod_transaction"] = transaction
            journal = data_layout.read_json(self.data / "mod-versions" / transaction / "journal.json")
            if journal and journal.get("after"):
                s.setdefault("rollback_mods", []).append(transaction)
        s["active"] = ident
        if s["channel"] == "pinned" and ident != BUNDLED: s["pinned"] = ident  # choosing one while pinned moves the pin, never otherwise
        self.save(s)
        return {"active": ident, "previous": s["previous"], "build": str(self.build(ident)), "built": (self.build(ident) / "game" / EXE).is_file()}

    def rollback(self, event=lambda _e: None):
        import mod_releases
        s = self.state()
        prev = s["previous"]
        if not prev or not self.valid(prev): raise Refused("not_installed", "there is no earlier runtime to go back to")
        current = self.effective(s)
        self.prepare(prev, current, event)
        with mod_releases.apply_plan(self.data, {}, None, self.path(prev), self.env(prev), event,
                                     restore=s.get("rollback_mods", []), backup=True) as transaction:
            install_state.write_lock(self.path(prev), self.data)
            s["previous"], s["active"] = current, prev
            if s["channel"] == "pinned" and prev != BUNDLED:
                s["pinned"] = prev
            journal = data_layout.read_json(self.data / "mod-versions" / transaction / "journal.json")
            s["rollback_mods"] = [transaction] if journal and journal.get("after") else []
            s["mod_transaction"] = transaction
            self.save(s)
        return {"active": prev, "previous": s["previous"]}

    def confirm_start(self, ident):
        if not valid_id(ident): raise Refused("usage", f"{ident} is not a runtime")
        s = self.state()
        if self.effective(s) != ident:
            raise Refused("stale_plan", "The active runtime changed while the game was running.")
        s["confirmed_start"][ident] = True
        self.save(s)
        removed = self.gc() if self.effective(s) == ident else []
        return {"confirmed": ident, "removed": removed}

    def gc(self):
        """Removes runtimes (and their build folders) that are not active, previous or pinned, once the active one has started; while it
        has not, nothing goes (the one before it may still be needed)."""
        s = self.state()
        self.clean_staging()
        active = self.effective(s)
        if active != BUNDLED and not s["confirmed_start"].get(active): return []
        keep = {active, s["previous"], s["pinned"], s["active"]}
        unwanted = lambda p: valid_id(p.name) and p.name != BUNDLED and p.name not in keep and (p.is_dir() or is_link(p))
        # a runtimes or build folder that is itself a link may be a checkout's: nothing is removed through it
        inside = lambda folder: folder.is_dir() and not is_link(folder)
        trees = [p for p in self.dir.iterdir() if unwanted(p)] if inside(self.dir) else []  # half-removed ones too
        builds = self.data / "build"
        old = [p for p in builds.iterdir() if unwanted(p)
               and not any((p / d).exists() for d in ("game/states", "game/reports", "states", "reports"))] if inside(builds) else []
        if trees or old:  # first: an id installed again later has not started yet, even when this stops half-way
            s["confirmed_start"] = {i: v for i, v in s["confirmed_start"].items() if i in keep or i == BUNDLED}
            self.save(s)
        # What makes a tree or a build count as whole goes first: a removal stopped half-way never leaves one that looks usable.
        # Of a link only the link goes, never a file through it.
        for p in trees:
            if is_link(p): p.unlink(); continue
            (p / "restreet").unlink(missing_ok=True)
            shutil.rmtree(p)
        for p in old:
            if is_link(p): p.unlink(); continue
            if is_link(p / "game"): (p / "game").unlink()
            (p / "game" / EXE).unlink(missing_ok=True)
            shutil.rmtree(p)
        return [p.name for p in trees] + [f"build/{p.name}" for p in old]

    def channel(self, name, ident=None):
        if name not in CHANNELS: raise Refused("usage", f"channels: {', '.join(CHANNELS)}")
        if (name == "pinned") != (ident is not None): raise Refused("usage", "pinned needs a runtime: channel pinned v1.2.3; the others take none")
        if ident is not None and (not valid_id(ident) or ident == BUNDLED): raise Refused("usage", f"{ident} is not a release tag or main-<SHA>")
        s = self.state()
        s["channel"], s["pinned"] = name, ident if name == "pinned" else s["pinned"]
        self.save(s)
        return {"channel": name, "pinned": s["pinned"]}

    # --- network ---

    def list(self, gh: GitHub, warn=lambda t: None):
        s = self.state()
        rels = releases(gh)
        head = None
        try:
            head = main_head(gh)
            head["checks"] = checks(gh, head["commit"])
            head["installed"] = self.valid(head["id"])
        except Refused as e:
            warn(f"The latest main commit could not be read: {e}")
        have = set(self.installed())
        for r in rels: r["installed"] = r["id"] in have; del r["assets"]
        ch = offers(rels, head, s)
        offered = ch[s["channel"]]
        running = self.effective(s)
        return {"channel": s["channel"], "pinned": s["pinned"], "active": running, "channels": ch, "offered": offered,
                "update": offered is not None and offered != running, "releases": rels, "main": head, "installed": sorted(have)}

    def resolve(self, gh: GitHub, ident):
        """What ID is and where its archive comes from: {id, kind, commit, versions, archive: {url, sha256, verified_by}, ...}."""
        if not valid_id(ident):
            raise Refused("usage", f"{ident} is not a runtime")
        if ident == BUNDLED:
            return {"id": ident, "kind": "bundled", "commit": self.commit_of_runtime(ident),
                    "versions": self.versions_of(ident), "archive": {"verified_by": "installed launcher"}}
        receipt = self.receipt(ident)
        if self.valid(ident) and receipt and receipt.get("id") == ident:
            if (receipt.get("versions") != self.versions_of(ident) or receipt.get("commit") != self.commit_of_runtime(ident)
                    or commit_of(ident) and receipt["commit"] != commit_of(ident)):
                raise Refused("checksum_mismatch", f"{ident}: the installed source metadata has changed")
            return receipt
        recorded = self.state()["archives"].get(ident)
        if is_tag(ident):
            rel = gh.json(f"/repos/{REPO}/releases/tags/{urllib.parse.quote(ident)}", missing_ok=True)
            entry = release_entry(rel)
            if not entry or entry["id"] != ident:
                raise Refused("not_found", f"{ident}: no published runtime release")
            name = f"restreet-runtime-{ident}.tar.gz"
            if MANIFEST not in entry["assets"] or name not in entry["assets"]:
                raise Refused("checksum_mismatch", f"{ident}: missing the runtime archive or release manifest")
            if MANIFEST + ".sig" not in entry["assets"]:
                raise Refused("checksum_mismatch", f"{ident}: missing release signature")
            body = gh.get(entry["assets"][MANIFEST])
            try:
                release_signing.verify(self.root, body, gh.get(entry["assets"][MANIFEST + ".sig"]))
            except ValueError as exc:
                raise Refused("checksum_mismatch", f"{ident}: {exc}") from exc
            manifest = read_manifest(body, ident)
            if name not in manifest["assets"]:
                raise Refused("checksum_mismatch", f"{ident}: missing the runtime archive SHA-256")
            expected = manifest["assets"][name]
            if recorded and expected != recorded:
                raise Refused("checksum_mismatch", f"{ident}: the archive published for this tag changed")
            return {"id": ident, "kind": "release", "tag": ident, "commit": manifest["commit"],
                    "prerelease": entry["prerelease"], "url": entry["url"], "versions": manifest["versions"],
                    "archive": {"url": entry["assets"][name], "sha256": expected, "verified_by": "signed release manifest"}}
        sha = commit_of(ident)
        c = gh.json(f"/repos/{REPO}/commits/{sha}", missing_ok=True)
        if not isinstance(c, dict) or c.get("sha") != sha: raise Refused("not_found", f"{label(ident)}: no such commit")
        cmp = gh.json(f"/repos/{REPO}/compare/{sha}...main") or {}
        on_main = cmp.get("status") in ("identical", "ahead")  # main is ahead of the commit or is it
        return {"id": ident, "kind": "commit", "commit": sha, **commit_words(c), "on_main": on_main, "checks": checks(gh, sha),
                "versions": parse_versions(gh.raw_file(sha, "versions.json")),
                "archive": {"url": gh.tarball(sha), "sha256": recorded, "verified_by": "recorded at first download" if recorded else "first download (trust on first use)"}}

    def plan(self, gh: GitHub, ident, *, choices=None, target=None):
        """The update preview: every consequence of switching from the running runtime to ID, nothing changed."""
        import mod_releases
        t = target or self.resolve(gh, ident)
        choices = mod_releases.resolve_choices(self.data, gh, t["versions"], choices or {})
        s = self.state()
        cur = self.effective(s)
        now, then = self.versions_of(cur) or {}, t["versions"] or {}
        comps = compare_parts(now.get("components"), then.get("components"))
        forms = compare_parts(now.get("formats"), then.get("formats"))
        mods = mod_impact(self.data, {**then, "commit": t.get("commit")}, choices)
        enabled_changed = [m for m in mods if m["enabled"] and m["status"] == "incompatible"]
        backup = []
        if (now.get("components") or {}).get("game") != (then.get("components") or {}).get("game"): backup.append("the game integration changes: quick saves made now do not load there")
        if (now.get("formats") or {}).get("save_state") != (then.get("formats") or {}).get("save_state"): backup.append("the quick-save format changes")
        if choices: backup.append("the selected mod versions or enabled mods change")
        if enabled_changed: backup.append("mods you use would have to be turned off: the save card may name their players and teams")
        if not t["versions"]: backup.append("its versions are not known")
        log = None
        if t["kind"] == "commit":
            base = self.commit_of_runtime(cur)
            if base and not self.valid(ident):
                cmp = gh.json(f"/repos/{REPO}/compare/{base}...{t['commit']}", missing_ok=True) or {}
                commits = [{"sha": c.get("sha"), "message": commit_words(c)["message"]} for c in (cmp.get("commits") or []) if isinstance(c, dict)]
                log = {"from": base, "status": cmp.get("status"), "ahead_by": cmp.get("ahead_by"), "behind_by": cmp.get("behind_by"),
                       "total": cmp.get("total_commits", len(commits)), "commits": commits[-LOG_COMMITS:]}
        refusals = []
        if not t["versions"] or then.get("formats", {}).get("launcher_protocol") != 1:
            refusals.append("this runtime does not support launcher protocol 1")
        if t["kind"] == "commit":
            if not t["checks"]["green"]: refusals.append(f"its CI checks have not all passed ({t['checks']['why']})")
            if not t["on_main"]: refusals.append("it is not on the main branch")
        confirmation = hashlib.sha256(json.dumps([
            cur, self.commit_of_runtime(cur), ident, t.get("commit"), t["versions"], t["archive"].get("sha256") if t["kind"] == "release" else None,
            install_state.mod_states(self.data), choices
        ], sort_keys=True).encode()).hexdigest()
        return {"id": ident, "label": label(ident), "from": cur, "target": t, "confirmation": confirmation, "choices": choices,
                "components": comps, "formats": forms, "mods": mods, "build": build_kind(self, cur, ident),
                "disc": "reused" if (self.data / "disc" / "disc_manifest.tsv").is_file() else "needs your disc image (setup)",
                "save_backup": {"required": bool(backup), "why": backup}, "log": log, "installed": self.valid(ident),
                "installable": not refusals, "refused": refusals, "verify": t["archive"]["verified_by"]}

    def install(self, gh: GitHub, ident, say=lambda t: None, progress=None, *, target=None):
        """Download, verify, unpack, then one rename into runtimes/ID. Stopped anywhere, running it again goes on (or starts the step
        again); runtime.json is not touched, so the active runtime never points at a half-made one."""
        if not valid_id(ident) or ident == BUNDLED: raise Refused("usage", f"{ident} is not a release tag (v1.2.3) or main-<full commit SHA>")
        self.clean_staging(keep=ident)
        t = target or self.resolve(gh, ident)
        receipt = self.receipt(ident)
        if self.valid(ident) and receipt:  # without one it is what 0.1.2 left of a removal stopped half-way: installed again
            if receipt.get("commit") == t["commit"] and receipt.get("archive") == t["archive"]:
                return {"id": ident, "path": str(self.path(ident)), "already": True}
            raise Refused("checksum_mismatch", f"{ident}: the installed source does not match the reviewed release")
        if not t["versions"] or t["versions"].get("formats", {}).get("launcher_protocol") != 1:
            raise Refused("failed", f"{ident} does not support launcher protocol 1")
        if t["kind"] == "commit":
            if not t["on_main"]: raise Refused("not_found", f"{label(ident)} is not on the main branch")
            if not t["checks"]["green"]: raise Refused("ci_not_green", f"{label(ident)} cannot be installed: {t['checks']['why']}")
        stage = self.staging / ident
        stage.mkdir(parents=True, exist_ok=True)
        archive, part = stage / "archive.tar.gz", stage / "archive.tar.gz.part"
        expected = t["archive"]["sha256"]
        if not archive.is_file():
            say(f"Downloading {label(ident)}")
            gh.download(t["archive"]["url"], part, progress)
            os.replace(part, archive)
        checkpoint("downloaded")
        got = sha256_file(archive)
        if expected and got != expected:
            archive.unlink()
            raise Refused("checksum_mismatch", f"{label(ident)}: the download's SHA-256 is {got}, {t['archive']['verified_by']} says {expected}. "
                                               "It was deleted and nothing was changed.")
        checkpoint("verified")
        # Always unpacked from the archive just verified: a tree left by a stopped run may have lost files to a cleanup stopped half-way.
        tree, part_tree = stage / "tree", stage / "tree.part"
        for left in (tree, part_tree): shutil.rmtree(left, ignore_errors=True)
        say(f"Unpacking {label(ident)}")
        try:
            extract(archive, part_tree)
        except (Refused, EOFError, OSError):
            archive.unlink(missing_ok=True)
            raise
        checkpoint("extracting")
        for drop in ("launcher", ".github"): shutil.rmtree(part_tree / drop, ignore_errors=True)  # as stage_restreet.sh
        (part_tree / ".restreet-tag").write_text(ident + "\n", newline="\n")
        (part_tree / "VERSION").write_text((ident if is_tag(ident) else label(ident)) + "\n", newline="\n")
        (part_tree / ".restreet-commit").write_text(t["commit"] + "\n", newline="\n")
        os.replace(part_tree, tree)
        checkpoint("extracted")
        if not (tree / "restreet").is_file() or not (tree / "versions.json").is_file():
            shutil.rmtree(stage, ignore_errors=True)
            raise Refused("failed", f"{label(ident)} has no restreet command or versions.json: it is not a runtime this launcher can run")
        if t["versions"] and data_layout.read_json(tree / "versions.json") != t["versions"]:
            shutil.rmtree(stage, ignore_errors=True)
            raise Refused("checksum_mismatch", f"{label(ident)}: its versions.json is not the one its release metadata names")
        os.chmod(tree / "restreet", 0o755)
        verified_by = t["archive"]["verified_by"]
        if t["kind"] == "commit":
            t = {**t, "archive": {**t["archive"], "sha256": got, "verified_by": "recorded at first download"}}
        data_layout.write_json(tree / SOURCE_RECEIPT, t)
        if not recorded_archive(self.state(), ident, got):  # trust on first use: a later download of the same id must be this archive
            s = self.state(); s["archives"][ident] = got; self.save(s)
        checkpoint("recorded")
        target = self.dir / ident
        if target.exists():  # not whole, or without its receipt (checked above); aside first, so nothing half-removed stays there
            old = stage / "old"
            shutil.rmtree(old, ignore_errors=True)
            os.replace(target, old)
        os.replace(tree, target)
        checkpoint("moved")
        shutil.rmtree(stage, ignore_errors=True)
        return {"id": ident, "path": str(target), "already": False, "sha256": got, "verified_by": verified_by}


# --- helpers ---

def is_link(path: Path):
    """A symbolic link, or a Windows junction (Python 3.12 and later can tell)."""
    return path.is_symlink() or bool(getattr(path, "is_junction", bool)())


def recorded_archive(state, ident, digest):
    return state["archives"].get(ident) == digest


def sha256_file(path: Path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20): h.update(block)
    return h.hexdigest()


def parse_versions(body):
    try: v = json.loads(body) if body else None
    except ValueError: return None
    import versions
    if not isinstance(v, dict) or type(v.get("schema")) is not int or v["schema"] != 1:
        return None
    components, formats = v.get("components"), v.get("formats")
    if not isinstance(components, dict) or not isinstance(formats, dict):
        return None
    if not all(semver.valid(components.get(k)) for k in versions.COMPONENTS):
        return None
    if not all(type(formats.get(k)) is int and formats[k] > 0 for k in versions.FORMATS):
        return None
    return v


def read_manifest(body, tag):
    """restreet-release.json (docs/runtime-releases.md): {schema, runtime, commit, versions, assets: {name: sha256}}; refused when it
    names another tag or is malformed (it is what the archive is checked against)."""
    try: m = json.loads(body)
    except (TypeError, ValueError): m = None
    ok = isinstance(m, dict) and m.get("runtime") == tag and isinstance(m.get("commit"), str) and re.fullmatch(r"[0-9a-f]{40}", m["commit"]) \
        and isinstance(m.get("assets"), dict) and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in m["assets"].values())
    ok = ok and type(m.get("schema")) is int and m["schema"] == 1 and parse_versions(json.dumps(m.get("versions"))) is not None
    ok = ok and m["versions"]["components"]["runtime"] == tag[1:]
    if not ok: raise Refused("checksum_mismatch", f"{tag}: its {MANIFEST} is not valid release metadata for {tag}")
    return {**m, "versions": parse_versions(json.dumps(m.get("versions")))}


def compare_parts(old, new):
    """[{name, from, to, change}]: same, upgrade, downgrade, added, removed or changed (not versions)."""
    old, new = old or {}, new or {}
    out = []
    for k in sorted(set(old) | set(new), key=lambda k: (list(new).index(k) if k in new else 99, k)):
        a, b = old.get(k), new.get(k)
        if a == b: change = "same"
        elif a is None: change = "added"
        elif b is None: change = "removed"
        elif isinstance(a, int) and isinstance(b, int): change = "upgrade" if b > a else "downgrade"
        elif semver.valid(str(a)) and semver.valid(str(b)): change = "upgrade" if semver.compare(b, a) > 0 else "downgrade"
        else: change = "changed"
        out.append({"name": k, "from": a, "to": b, "change": change})
    return out


def mod_impact(data: Path, target, choices=None):
    """Each installed mod against the target's versions: keep (its requires hold), incompatible, or requires validation (no requires:
    an older mod; the game's own check decides when it starts)."""
    import mod_releases
    out = []
    for key, m in install_state.mod_states(data).items():
        meta = data_layout.read_json(data / "mods" / m["folder"] / "mod.json") or {}
        choice = (choices or {}).get(key)
        if choice and choice != "disable":
            meta = choice["manifest"]
        release = choice if isinstance(choice, dict) else m["release"]
        if not choice and release and release["content_sha256"] != m["sha256"]:
            release = None
        status, why = mod_releases.compatibility(meta, target, release=release)
        if not isinstance(meta, dict):
            meta = {}
        out.append({"mod": key, "version": meta.get("version"), "enabled": m["enabled"] and choice != "disable",
                    "status": {"compatible": "keep", "legacy": "requires validation"}.get(status, status), "why": why,
                    "repo": (m.get("release") or {}).get("repo"), "id": meta.get("id")})
    return out


def build_kind(rt: Runtimes, cur, ident):
    """What the game build needs after the switch. A runtime's tree never changes once installed, so a finished build of it stays
    good; where both trees are here, the engine and game-integration fingerprints (install_state) say what differs from the running one."""
    b = rt.build(ident)
    if (b / "game" / EXE).is_file(): kind, why = "reused", "it was built before: the build will be checked before activation"
    elif b.is_dir(): kind, why = "incremental", "its build was started before: what is missing is compiled"
    else: kind, why = "full", "new build folder, matching outputs can be reused after verification (up to about 10 minutes)"
    changes = None
    if rt.valid(ident) and rt.valid(cur):
        fp = lambda i, rels: install_state.tree_hash(rt.path(i), rels)
        changes = {"engine": fp(cur, install_state.ENGINE_INPUTS) != fp(ident, install_state.ENGINE_INPUTS),
                   "translation": fp(cur, install_state.TRANSLATION_INPUTS) != fp(ident, install_state.TRANSLATION_INPUTS)}
    return {"kind": kind, "why": why, "folder": str(b), "changes": changes}


def extract(archive: Path, to: Path):
    """The archive's files below `to`, its one top folder left out (codeload's ReStreet2-<sha>/, restreet-<tag>/). Absolute names,
    `..`, links and devices are refused or skipped: nothing is written outside `to`."""
    to.mkdir(parents=True)
    try:
        with tarfile.open(archive, "r:gz") as t:
            members = [m for m in t.getmembers() if m.name not in (".", "./")]
            tops = {PurePosixPath(m.name).parts[0] for m in members if PurePosixPath(m.name).parts}
            strip = len(tops) == 1 and all(m.isdir() for m in members if PurePosixPath(m.name).parts == (next(iter(tops)),))
            for m in members:
                if ("\\" in m.name or ":" in m.name or any(p == ".." or p.endswith((" ", "."))
                        or data_layout.reserved_name(p) for p in PurePosixPath(m.name).parts)):
                    raise Refused("failed", f"{archive.name}: unsafe name {m.name}")
                parts = PurePosixPath(m.name).parts[1 if strip else 0:]
                if not parts: continue
                if PurePosixPath(m.name).is_absolute() or ".." in parts: raise Refused("failed", f"{archive.name}: unsafe name {m.name}")
                at = to.joinpath(*parts)
                if m.isdir(): at.mkdir(parents=True, exist_ok=True)
                elif m.isfile():
                    at.parent.mkdir(parents=True, exist_ok=True)
                    with t.extractfile(m) as src, open(at, "wb") as dst: shutil.copyfileobj(src, dst)
                    os.chmod(at, 0o755 if m.mode & 0o111 else 0o644)
    except (tarfile.TarError, EOFError, OSError, zlib.error) as e:
        raise Refused("failed", f"{archive.name} could not be unpacked: {e}")


# --- command line ---

DOING = {"install": "downloading ReStreet {}", "use": "switching to ReStreet {}", "rollback": "going back to ReStreet {}",
         "confirm-start": "removing old runtimes", "gc": "removing old runtimes", "channel": "changing the update channel"}


def main(argv, out=None):
    """The commands above; JSON lines with --json (docs/json-protocol.md). Returns the exit code."""
    import paths
    json_mode = "--json" in argv
    args = [a for a in argv if a != "--json"]
    out = out or sys.stdout

    def emit(event, **kw):
        if json_mode: print(json.dumps({"event": event, **kw}), file=out, flush=True)

    def say(text, level="info"):
        if json_mode: emit("log", level=level, text=text)
        else: print(text, file=out, flush=True)

    def progress(done, total):
        if json_mode: emit("progress", done=done, total=total)

    rt = Runtimes(paths.HOME)
    rc = 0
    try:
        with contextlib.ExitStack() as locks:
            cmd, rest = (args[0], args[1:]) if args else ("help", [])
            if cmd in ("install", "use", "rollback", "confirm-start", "gc", "channel") or (rt.data / "mod-versions/pending.json").is_file():
                import mod_releases
                ident = rt.state()["previous"] if cmd == "rollback" else rest[0] if rest else None
                doing = DOING.get(cmd, "finishing a change that was stopped").format(label(ident))
                try: locks.enter_context(data_layout.install_operation(rt.data, doing))
                except ValueError:
                    if cmd != "state": raise  # another process is in the middle of a switch: what is active can still be said
                else: mod_releases.recover(rt.data)
            def one():
                if len(rest) != 1: raise Refused("usage", f"runtimes.py {cmd} ID")
                return rest[0]
            if cmd == "state" and not rest: r = rt.report()
            elif cmd == "list" and not rest: r = rt.list(GitHub(), lambda t: say(t, "warning"))
            elif cmd == "plan" and 1 <= len(rest) <= 2: r = rt.plan(GitHub(), rest[0], choices=json.loads(rest[1]) if len(rest) == 2 else None)
            elif cmd == "mod-list" and len(rest) in (2, 3) and (len(rest) == 2 or rest[2] == "prereleases"):
                import mod_releases
                gh = GitHub()
                target = rt.resolve(gh, rest[1])
                r = mod_releases.discover(gh, rest[0], {**target["versions"], "commit": target["commit"]}, len(rest) == 3)
            elif cmd == "install": r = rt.install(GitHub(), one(), say, progress)
            elif cmd == "use" and 2 <= len(rest) <= 3:
                r = rt.use(GitHub(), rest[0], rest[1], lambda e: emit(e.pop("event"), **e), json.loads(rest[2]) if len(rest) == 3 else None)
            elif cmd == "rollback" and not rest: r = rt.rollback(lambda e: emit(e.pop("event"), **e))
            elif cmd == "confirm-start": r = rt.confirm_start(one())
            elif cmd == "gc" and not rest: r = {"removed": rt.gc()}
            elif cmd == "channel" and 1 <= len(rest) <= 2: r = rt.channel(*rest)
            elif cmd in ("help", "-h", "--help") and not json_mode: print(__doc__, file=out); return 0
            else: raise Refused("usage", "runtimes.py state|list|plan ID [PLAN]|install ID|use ID CONFIRM [PLAN]|rollback|confirm-start ID|gc|channel NAME [ID]")
            emit("result", **r)
            if not json_mode: print(human(cmd, r), file=out)
    except Refused as e:
        rc = 1
        if json_mode: emit("error", code=e.code, text=str(e))
        else: print(str(e), file=sys.stderr)
    except (OSError, ValueError, TypeError, zipfile.BadZipFile) as e:
        rc = 1
        if json_mode: emit("error", code="failed", text=str(e))
        else: print(str(e), file=sys.stderr)
    except KeyboardInterrupt:
        rc = 1; emit("error", code="cancelled", text="stopped")
    emit("done", ok=rc == 0)
    return rc


def human(cmd, r):
    if cmd == "plan":
        lines = [f"Switch to ReStreet {r['id']} (from {label(r['from'])})", f"Commit {r['target'].get('commit') or 'unknown'}", ""]
        lines += [f"{c['name']:<18} {c['from']} -> {c['to']}" for c in r["components"] if c["change"] != "same"] or ["Versions           unchanged"]
        lines += [f"{m['mod']:<18} {m['status'].capitalize()} ({m['why']})" for m in r["mods"]]
        lines += [f"Game compilation   {r['build']['kind']}: {r['build']['why']}", f"Disc extraction    {r['disc']}",
                  f"Save backup        {'Required: ' + '; '.join(r['save_backup']['why']) if r['save_backup']['required'] else 'Not needed'}",
                  f"Checked by         {r['verify']}"]
        if r["log"]: lines += ["", f"Changes ({r['log']['total']} commits):"] + [f"  {(c['sha'] or '')[:12]} {c['message']}" for c in r["log"]["commits"]]
        if r["refused"]: lines += ["", "Cannot be installed: " + "; ".join(r["refused"])]
        elif not any(m["enabled"] and m["status"] == "incompatible" for m in r["mods"]):
            lines.append(f"Confirmation      {r['confirmation']}")
        return "\n".join(lines)
    if cmd == "list":
        lines = [f"Channel {r['channel']}: offers {r['offered'] or 'nothing'}" + (" (an update)" if r["update"] else ""), f"Running {r['active']}"]
        lines += [f"  {x['id']:<16} {'pre-release' if x['prerelease'] else 'release':<12} {'installed' if x['installed'] else ''}" for x in r["releases"]]
        if r["main"]: lines.append(f"  {label(r['main']['id']):<16} main         {r['main']['checks']['why']}")
        return "\n".join(lines)
    return json.dumps(r, indent=2)


if __name__ == "__main__":
    # mod_releases imports Refused from this module. Keep one exception type
    # when the launcher executes the file as a script.
    sys.modules["runtimes"] = sys.modules[__name__]

    def stop(*_):  # as Ctrl-C, so that the build this process started is stopped too; once, or a second one would interrupt that
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    sys.exit(main(sys.argv[1:]))
