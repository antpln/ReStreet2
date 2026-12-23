"""./restreet report: one zip a player can attach to a GitHub issue.

What goes in is a list of names in this file, never a folder: a few facts restreet computes (version, doctor, status, lock export,
mods) and the ends of two kinds of log. Status may hash the extracted executable. Game files, the card, saves, F9's problem
reports and pictures are never included. Every text passes through Redactor before it is written. Nothing is sent anywhere.

A report is wanted most when something is broken, so each part is made alone: one that fails is written down as failed, with why,
and the others still go in.
"""
from __future__ import annotations

import contextlib, errno
import datetime
import getpass
import io
import ipaddress
import json
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import tempfile
import traceback
import unicodedata
import urllib.parse
import zipfile
from pathlib import Path

import restreet_lobby

LAST_PLAY = "last-play.log"
LAUNCHER_LOG = re.compile(r"launcher-(\d+)-[A-Za-z0-9_-]+\.log")  # launcher/src-tauri/src/protocol.rs, open_log
LAUNCHER_LOGS = 5
TAIL_BYTES, TAIL_LINES = 512 << 10, 2000
LINE_READ, LINE_KEPT = 8000, 4000
# what a mod's row says (restreet mods --json has more: its path, its whole release receipt)
MOD_FIELDS = ("folder", "name", "version", "ok", "errors", "warnings", "compatibility", "compatibility_reason")
NOT_INSIDE = "game files, the save card, quick saves, F9 problem reports, pictures, settings files"


def use_unmigrated_data():
    """Before importing paths on macOS, point at the old install if paths.data_home would move it."""
    home = Path.home()
    old, new = home / ".local/share/restreet", home / "Library/Application Support/ReStreet"
    key = "RESTREET_DATA" if os.environ.get("RESTREET_DATA") else "RESTREET_HOME"
    chosen = os.environ.get(key)
    if chosen and Path(chosen).expanduser() != new: return
    if old.is_dir() and not old.is_symlink() and (not new.exists() or {p.name for p in new.iterdir()} <= {"logs", "launcher.json", "launcher.json.new"}):
        os.environ[key] = str(old)


# --- what must not leave this computer ---

IMPERSONAL = {"localhost", "root", "user", "restreet", "linux", "ubuntu", "debian", "fedora", "windows", "darwin", "macos", "mac"}
HEX = "0-9A-Fa-f"
SECRET_KEY = r"(?:token|secret|passwo?r?d|passwd|api[_-]?key|access[_-]?key|private[_-]?key|RESTREET_LOBBY|PS2_NET_ADDRESS)"
VALUE = r"""(?:\[lobby code\]|\\*"[^"]*"|\\*'[^']*'|\\*["']?[^\s"',;&}]+)"""
CODE = "0-9A-TV-Za-tv-z"  # a lobby code's letters as decode reads them (no U)

# decode ignores spaces and dashes anywhere. Look ahead so a preceding word cannot consume the start of a code.
LOBBY_CODE = re.compile(rf"(?<!\w)(?=([{CODE}](?:[ -]*[{CODE}]){{11}})(?!\w))")


def _spelled(text: str) -> str:
    """A pattern for text as logs spell it: with either slash, doubled backslashes, JSON's \\uXXXX, a URL's %XX, and accents in one
    character or two (macOS file names)."""
    out = []
    for c in unicodedata.normalize("NFC", text):
        if c in "\\/": out.append(r"(?:[\\/]+|%2F|%5C)"); continue
        ways = [re.escape(c)]
        if not c.isascii():
            ways += [re.escape(unicodedata.normalize("NFD", c)), json.dumps(c)[1:-1].replace("\\", r"\\+")]
        if urllib.parse.quote(c) != c: ways.append(re.escape(urllib.parse.quote(c)))
        out.append(f"(?:{'|'.join(ways)})" if len(ways) > 1 else ways[0])
    return "".join(out)


def _user_names() -> set[str]:
    names = {os.environ.get(v, "") for v in ("USER", "LOGNAME", "USERNAME")}
    with contextlib.suppress(Exception): names.add(getpass.getuser())
    with contextlib.suppress(Exception): names.add(Path.home().name)
    with contextlib.suppress(Exception):  # the full name, and its words
        import pwd
        account = pwd.getpwuid(os.getuid())
        full = account.pw_gecos.split(",")[0]
        names |= {account.pw_name, full, *full.split()}
    return names


def _host_names() -> set[str]:
    names = {os.environ.get("COMPUTERNAME", ""), os.environ.get("HOSTNAME", "")}
    for ask in (socket.gethostname, platform.node):
        with contextlib.suppress(Exception): names.add(ask())
    if sys.platform == "darwin":  # the name people gave it ("Ann's MacBook Air"), and the one on the network
        for key in ("ComputerName", "LocalHostName"):
            with contextlib.suppress(Exception):
                names.add(subprocess.run(["scutil", "--get", key], capture_output=True, text=True, timeout=5).stdout.strip())
    return names | {n.split(".")[0] for n in names}


def _homes() -> set[str]:
    homes = {os.environ.get("HOME", ""), os.environ.get("USERPROFILE", "")}
    with contextlib.suppress(Exception): homes.add(str(Path.home()))
    return homes | {os.path.realpath(h) for h in homes if h}


class Redactor:
    """Replaces what says who and where the player is. What to look for is asked from the computer; tests give it.
    folders: {path: what to write instead}, for folders outside the home folder."""

    def __init__(self, homes=None, users=None, hosts=None, folders=None, secrets=None):
        homes = _homes() if homes is None else set(homes)
        users = _user_names() if users is None else set(users)
        hosts = _host_names() if hosts is None else set(hosts)
        if secrets is None:  # a token in the environment is known by value, wherever it is printed
            secrets = {v for k, v in os.environ.items() if re.search(r"token|secret|passw|api_?key", k, re.I) and len(v) >= 8}
        rules = [(re.compile(_spelled(s)), "[secret]") for s in sorted(secrets, key=len, reverse=True)]
        # a URL with a name or token in it, before the e-mail rule sees its @
        rules += [(re.compile(r"(://)[^/\s@\"']{1,300}@"), r"\1[secret]@"),
                  (re.compile(rf"(authorization\\*[\"']?\s*[:=]\s*\\*[\"']?)[^\"'\r\n]+", re.I), r"\1[secret]"),
                  (re.compile(r"\b(bearer\s+)[\w.~+/=-]{6,}", re.I), r"\1[secret]"),
                  (re.compile(rf"({SECRET_KEY}\\*[\"']?\s*[:=]\s*){VALUE}", re.I), r"\1[secret]"),
                  (re.compile(rf"(--?{SECRET_KEY}\s+){VALUE}", re.I), r"\1[secret]"),
                  (re.compile(r"\b(?:gh[a-z]_|github_pat_|glpat-|hf_|sk-|xox[a-z]-|AKIA)[\w-]{10,}"), "[secret]"),
                  (re.compile(r"\beyJ[\w-]{8,}\.[\w-]+(?:\.[\w-]*)?"), "[secret]"),
                  (re.compile(r"(/webhooks/)[\w/-]+"), r"\1[secret]"),
                  # the other player's address or code: play --join X, its argument list in JSON, the game's "join" line, and errors
                  (re.compile(rf"(--(?:join|public-ip)(?:=|\s+|\\*[\"'],\s*)){VALUE}"), r"\1[address]"),
                  (re.compile(rf"([\"']join\\*[\"'],\s*){VALUE}"), r"\1[address]"),
                  (re.compile(r"\b(Cannot reach |Connected to )[^\s,]+"), r"\1[address]"),
                  (re.compile(r"(?<![\w.+-])(?!git@)[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+"), "[e-mail]")]
        # paths before names, the longest first: the data folder may be inside the home folder, or a home inside another
        places = {**{h: "~" for h in homes}, **(folders or {})}
        for at, word in sorted(places.items(), key=lambda p: -len(p[0])):
            at = at.rstrip("\\/")
            if len(at) > 3: rules.append((re.compile(_spelled(at) + r"(?![\w-]|\.\w)", re.I), lambda m, word=word: word))
        rules += [(re.compile(r"((?:/Users|/home|\b[A-Za-z]:[\\/]+Users)[\\/]+)(?:[^\\/\r\n\"':]+(?=[\\/])|[^\\/\s\"':,;)]+)", re.I), r"\1[user]"),
                  (re.compile(r"((?:/run)?/media/|/Volumes/)[^/\r\n\"']+"), r"\1[disk]"),
                  (re.compile(r"(/var/folders/)[^/\s]+/[^/\s]+"), r"\1[user]")]
        for names, word in ((hosts, "[computer]"), (users, "[user]")):
            for name in sorted(names, key=len, reverse=True):
                if len(name) < 2 or name.casefold() in IMPERSONAL: continue
                # a long name is replaced inside words too ("annsmith2"); a short one only alone, or the log could not be read
                pattern = _spelled(name) if len(name) >= 5 else rf"(?<![^\W_]){_spelled(name)}(?![^\W_])"
                rules.append((re.compile(pattern, re.I), word))
        self.rules = rules + [
            (re.compile(rf"(?<![\w-])[{CODE}]{{4}}-[{CODE}]{{4}}-[{CODE}]{{4}}(?![\w-])"), self._dashed_code),
            (re.compile(rf"(?<![{HEX}:-])(?:[{HEX}]{{2}}[:-]){{5}}[{HEX}]{{2}}(?![{HEX}:-])"), "[address]"),
            (re.compile(rf"[{HEX}]{{0,4}}:[{HEX}:]*:[{HEX}:]*(?:%\w+)?"), self._ipv6),
            (re.compile(r"(?<!\d)(?<!\d\.)\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)"), self._ipv4),
            # bytes the engine's traces print may be the card's (engine/runtime/src/iop/sio2.cpp) or the game's; 40 and 64 digits are hashes
            (re.compile(rf"\b(bytes|source|destination)=[{HEX}]{{2,}}"), r"\1=[bytes]"),
            (re.compile(rf"(?<![{HEX}])[{HEX}]{{24,}}"), lambda m: m[0] if len(m[0]) in (40, 64) else "[bytes]"),
            (re.compile(rf"(?<!\w)(?:[{HEX}]{{2}}[ ,]+){{15,}}[{HEX}]{{2}}(?!\w)"), "[bytes]"),
            (re.compile(r"[A-Za-z0-9+/=]{200,}"), "[bytes]"),
        ]

    @staticmethod
    def _dashed_code(m):  # a mistyped code still says most of an address, so its check byte is not asked; "make-play-test" is no code
        return "[lobby code]" if m[0].isupper() or re.search(r"\d", m[0]) else m[0]

    @staticmethod
    def _ipv4(m):
        try: at = ipaddress.IPv4Address(m[0])
        except ValueError: return m[0]
        return m[0] if at.is_loopback or at.is_unspecified else "[address]"

    @staticmethod
    def _ipv6(m):
        """The candidate may have a neighbour's colon, or a port as a ninth group; C++ names (a::b) have no digit."""
        text = m[0]
        if not re.search(r"\d", text): return text
        for part in (text, text.rstrip(":"), text.lstrip(":"), text.strip(":"), text.strip(":").rsplit(":", 1)[0]):
            try: at = ipaddress.IPv6Address(part)
            except ValueError: continue
            return text if at.is_loopback or at.is_unspecified else text.replace(part, "[address]")
        return text

    def text(self, text: str) -> str:
        # Launcher logs join arguments with spaces. Check whole codes before --join or a name can consume one group.
        pieces, end = [], 0
        for m in LOBBY_CODE.finditer(text):
            if restreet_lobby.decode(m[1]):
                if m.start() >= end: pieces.extend((text[end:m.start()], "[lobby code]"))
                end = m.end(1)
        if pieces: text = "".join(pieces) + text[end:]
        for pattern, by in self.rules: text = pattern.sub(by, text)
        return text

    def value(self, value):
        """JSON data with every string in it redacted, before it is written: the result is still JSON."""
        if isinstance(value, str): return self.text(value)
        if isinstance(value, dict): return {self.text(str(k)): self.value(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)): return [self.value(v) for v in value]
        return value


# --- the logs ---

def tail(path: Path) -> list[str]:
    """The last lines of a log, not redacted yet. Only a plain text file: a link or a binary file with a log's name is refused."""
    if not stat.S_ISREG(path.lstat().st_mode): raise ValueError("not a plain file")
    with path.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read(TAIL_BYTES)
    if b"\0" in data: raise ValueError("not a text file")
    if size > TAIL_BYTES: data = data.partition(b"\n")[2]  # half a line could hide half a path from the redaction
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", data.decode("utf-8", "replace"))
    return [re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", line)[:LINE_READ] for line in text.splitlines()[-TAIL_LINES:]]


def launcher_logs(logs: Path) -> list[Path]:
    """The newest logs of the launcher's runs, the newest first (their names hold the time)."""
    found = [(int(m[1]), p) for p in logs.iterdir() if (m := LAUNCHER_LOG.fullmatch(p.name))] if logs.is_dir() else []
    return [p for _, p in sorted(found, reverse=True)[:LAUNCHER_LOGS]]


# --- the parts ---

def mods_part(mods: dict) -> dict:
    """The mods that are on and what is wrong with them, and only the names of the others (the lock export has their versions)."""
    return {"enabled": [{k: m.get(k) for k in MOD_FIELDS} for m in mods["mods"] if m["enabled"]],
            "off": [m["folder"] for m in mods["mods"] if not m["enabled"]],
            **{k: mods.get(k) for k in ("errors", "warnings", "overlaps", "checked_with_disc")}}


class Report:
    def __init__(self, redact: Redactor):
        self.redact, self.files, self.parts, self.traces = redact, {}, [], []

    def add(self, name: str, make):
        """One part: make() gives its lines or JSON data, or None when there is nothing. Returns the data, or None."""
        value, state, why = None, "written", None
        try:
            with contextlib.redirect_stdout(sys.stderr):  # what the asked functions print is not restreet's answer
                value = make()
            if value is None: state, why = "missing", "there is none"
            elif isinstance(value, list): self.files[name] = "\n".join(self.redact.text(line)[:LINE_KEPT] for line in value) + "\n"
            else: self.files[name] = json.dumps(self.redact.value(value), indent=2, ensure_ascii=False) + "\n"
        except (Exception, SystemExit) as e:
            if isinstance(e, SystemExit) and e.code == 143: raise  # the launcher stops us
            value, state, why = None, "failed", self.redact.text(f"{type(e).__name__}: {e}")[:LINE_KEPT]
            self.traces += [f"--- {name}", *traceback.format_exc().splitlines(), ""]
        self.parts.append({"name": name, "state": state, "why": why})
        return value

    def summary(self, got: dict, now: datetime.datetime) -> list[str]:
        """What a person reads first. Each line is made alone too: a part may have an unexpected shape in a broken install."""
        def line(label, make):
            try: lines.append(f"{label}: {make()}")
            except Exception: lines.append(f"{label}: not known")
        v, doctor, status, mods = (got.get(k) for k in ("version", "doctor", "status", "mods"))
        lines = ["ReStreet 2 problem report", f"Made: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC", ""]
        line("Version", lambda: f"{v['version']} (commit {v['commit'] or 'not known'}, runtime {v['runtime'] or 'not from the launcher'})")
        line("Components", lambda: ", ".join(f"{k} {c}" for k, c in v["components"].items()))
        line("System", lambda: f"{platform.platform()}, {platform.machine()}, Python {platform.python_version()}")
        line("Doctor", lambda: "; ".join(f"missing: {i['label']}" for i in doctor["items"] if not i["ok"]) or "everything needed is here")
        line("Ready to play", lambda: "yes" if status["playable"] else "no")
        line("To do", lambda: "; ".join(f"{o['op']} {o['component']}: {o['reason']}" for o in status["operations"]) or "nothing")
        line("Mods on", lambda: ", ".join(f"{m['folder']} {m['version'] or '(no version)'}" for m in mods["enabled"]) or "none")
        line("Mod errors", lambda: "; ".join([e for m in mods["enabled"] for e in m["errors"]] + mods["errors"]) or "none")
        lines += ["", "In this report:"]
        lines += [f"  {p['name']}: {p['state']}" + (f" ({p['why']})" if p["why"] else "") for p in self.parts]
        if self.traces: lines.append("  failures.txt: written (where the failed parts stopped)")
        return lines + ["", "Status may hash the extracted executable.", f"Never included: {NOT_INSIDE}.",
                        "Your home folder, user and computer names, addresses, lobby codes, e-mail addresses and tokens were replaced.",
                        "Look through the files before you share them, and say in the issue what you did, what you saw and on which hardware."]


def destination(name: str | None, now: datetime.datetime) -> Path:
    """Where the zip goes. A file that is there is never replaced: a wrong name must not cost a save card."""
    default = f"restreet-report-{now.strftime('%Y%m%d-%H%M%S')}.zip"
    at = Path(name).expanduser() if name else Path(default)
    if at.is_dir(): at = at / default
    if at.suffix.lower() != ".zip": at = at.with_name(at.name + ".zip")  # GitHub takes attachments by their extension
    at = at.absolute()
    if not at.parent.is_dir(): raise ValueError(f"{at.parent}: no such folder")
    if os.path.lexists(at): raise ValueError(f"{at} exists already: choose another name")
    return at


def write_zip(at: Path, files: dict[str, str], now: datetime.datetime):
    """Whole or not at all."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            info = zipfile.ZipInfo(name, now.timetuple()[:6]); info.compress_type = zipfile.ZIP_DEFLATED; info.external_attr = 0o644 << 16
            z.writestr(info, text.encode("utf-8", "replace"))
    fd, tmp = tempfile.mkstemp(prefix=".restreet-report-", dir=at.parent)
    try:
        with os.fdopen(fd, "wb") as f: f.write(data.getvalue())
        try: os.link(tmp, at)  # atomically fails if another writer claimed the name during collection
        except OSError as e:  # a disk without hard links (exFAT, some network folders): "x" refuses an existing file too
            if e.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL): raise
            with open(at, "xb") as f:
                try: f.write(data.getvalue())
                except BaseException:
                    f.close(); at.unlink(missing_ok=True)
                    raise
    finally:
        os.unlink(tmp)


def make(name: str | None, ask: dict, logs: Path, redact: Redactor, now=None) -> dict:
    """Writes the zip; {"file", "parts": [{"name", "state", "why"}]}. ask: functions giving "version", "doctor", "status", "lock"
    and "mods" as the --json commands of these names do."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    at = destination(name, now)
    report, got = Report(redact), {}
    for part in ("version", "doctor", "status", "lock"):
        got[part] = report.add("restreet.lock.json" if part == "lock" else f"{part}.json", ask[part])
    got["mods"] = report.add("mods.json", lambda: mods_part(ask["mods"]()))
    report.add(f"logs/{LAST_PLAY}", lambda: tail(logs / LAST_PLAY) if os.path.lexists(logs / LAST_PLAY) else None)
    try: runs = launcher_logs(logs)
    except OSError as e:
        def unreadable(e=e): raise e
        runs = []; report.add("logs/launcher logs", unreadable)
    for p in runs: report.add(f"logs/{p.name}", lambda p=p: tail(p))
    files = {"summary.txt": "\n".join(map(redact.text, report.summary(got, now))) + "\n", **report.files}
    if report.traces: files["failures.txt"] = "\n".join(map(redact.text, report.traces)) + "\n"
    write_zip(at, files, now)
    return {"file": str(at), "parts": [{"name": "summary.txt", "state": "written", "why": None}, *report.parts,
                                       *([{"name": "failures.txt", "state": "written", "why": None}] if report.traces else [])]}
