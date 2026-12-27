#!/usr/bin/env python3
"""The online lobby between launchers (docs/online.md).

The host's launcher listens on TCP PORT; other launchers join with a code or an address and stay connected while their games restart.
The host starts online games (each launcher then restarts its game with the start: restreet_play.py) and ends them for everyone when
one computer leaves, its game stops or the games differ. Before a start it asks every computer how many play there: a change may still
be on its way. The start has the newest count of each when all have answered; a change that comes later is for the next one. Messages are JSON lines (restreet_online.Line):

  member -> host: hello{protocol, game, engine, players}, pong, players, players + counted, ended{why}, bye
  host -> member: welcome{index}, ping, count, roster[...], start{...} + card, ended{why}, closed{why}, error

  Party(game, engine, card, on_change, on_start, on_end).host(port, players, upnp, public_ip) / .join(code, players) / .start() /
  .set_players(n) / .game_ended(why) / .leave() / .state()

on_start(start) gets {"env", "card", "rtc"} for this computer's online game; on_end(why) when the lobby ended the online game (or the
host closed the lobby while one was on). on_change() after anything state() shows changed. Callbacks run on the lobby's threads.

The host's port is open to the internet: every message is checked before it is used, and a computer that sends nonsense, too much, or
nothing, or that does not read what it is sent, is removed without the others waiting for it.
"""
from __future__ import annotations

import base64
import collections
import contextlib
import json
import math
import queue
import secrets
import socket
import threading
import time
import zlib
from pathlib import Path

import restreet_lobby
import restreet_online as ro

MAX_COMPUTERS, MAX_PLAYERS = 4, 4
# a message with fields of the wrong kind (OverflowError: 1e999 is a number in JSON)
UNREADABLE = (ValueError, TypeError, KeyError, AttributeError, OverflowError, zlib.error)
MAX_WAITING = 16           # connections that have not said hello yet
MEMBER_MESSAGE = 64 << 10  # bytes; what a member sends is short
MAX_CARD = 72 << 20        # bytes; the largest PS2 card images are 64 MB and their error correction
SLOWEST = 16 << 10         # bytes a second: a slower connection cannot get the card
COUNT_WITHIN = 3.0         # seconds the others have to say how many play there; the launcher waits for it
SEND_BUFFER = 256 << 10    # bytes the system may hold for a member, so that one that does not read is noticed
FLOOD = (300, 10.0)        # messages in seconds; a member sends one every two seconds and one for each change of players


def player_count(value) -> int:
    return max(1, min(MAX_PLAYERS, int(value)))


def plain(text, longest: int = 200) -> str:
    """Text of another computer, safe to show, to log and to put in the game's environment (which refuses NUL)."""
    return "".join(ch if ch.isprintable() else " " for ch in str(text)[:longest])


def within(value, low: int, high: int) -> int:
    n = int(value)
    if not low <= n <= high:
        raise ValueError(f"{n} is not in {low}..{high}")
    return n


def checked_start(s: dict) -> dict:
    """The host's start with only what the game accepts (engine/runtime/src/netplay.cpp, Config)."""
    computers = within(s["computers"], 2, MAX_COMPUTERS)
    owners = s["owners"].split(",")
    if len(owners) != MAX_PLAYERS or set(owners) - {"-"} != {str(i) for i in range(computers)}:
        raise ValueError("ports")
    return dict(computers=computers, owners=",".join(owners), peer=within(s["peer"], 1, computers - 1), delay=within(s["delay"], 1, 30),
                port=within(s["port"], 1, 65535), token=within(s["token"], 1, 0xffffffff), rtc=within(s["rtc"], 0, 1 << 40))


def unpacked_card(text: str) -> bytes:
    z = zlib.decompressobj()
    data = z.decompress(base64.b64decode(text), MAX_CARD)
    if not z.eof:
        raise ValueError("the card is cut short or too large")
    return data


def checked_roster(rows: list) -> list[dict]:
    if not isinstance(rows, list) or len(rows) > MAX_COMPUTERS:
        raise ValueError("roster")
    return [{"name": plain(r["name"], 40), "players": player_count(r["players"]), "rtt": within(r["rtt"], -1, 1 << 30),
             "ports": [within(p, 1, 4) for p in r["ports"]]} for r in rows]


class Member:
    """One joined computer, on the host. A thread of its own writes to it: a computer that reads slowly or not at all must not hold the
    lobby (its lock, the pings and the other computers)."""

    def __init__(self, line: ro.Line, number: int, players: int, engine: str, patience: float):
        self.line, self.number, self.players, self.engine = line, number, players, engine
        self.rtts: list[float] = []
        self.pings: dict[float, None] = {}  # sent and not answered
        self.asked = self.counted = 0  # the last count this computer was asked for, and the last it answered
        self.asked_at = 0.0
        self.playing = False  # in the online game that is on (not one who came later)
        self.stuck = False
        self.card_sent = self.card_until = 0.0  # while the card is on its way the answers to pings wait behind it
        self.measured_from = 0.0  # ... so the pings sent until it arrived do not say how far the computer is
        self.messages: collections.deque[float] = collections.deque(maxlen=FLOOD[0])
        self.out: queue.SimpleQueue = queue.SimpleQueue()
        self.out_sock = line.sock.dup()  # its own timeout, apart from the reader's
        self.out_sock.settimeout(patience)
        self.out_sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUFFER)
        self.writer = threading.Thread(target=self._write, daemon=True)
        self.writer.start()

    @property
    def name(self) -> str:
        return f"Computer {self.number}"

    def send(self, **msg):
        self.out.put(json.dumps(msg).encode() + b"\n")

    def finish(self):
        """Closes the connection after what is still to send."""
        self.out.put(None)

    def _write(self):
        try:
            while (data := self.out.get()) is not None:
                for i in range(0, len(data), 65536):
                    self.out_sock.sendall(data[i:i + 65536])
        except OSError:
            self.stuck = True
        hang_up(self.out_sock)  # wakes the reader, which removes the member
        self.out_sock.close()

    def ping(self):
        now = time.perf_counter()
        self.pings[now] = None
        for old in list(self.pings)[:-20]:
            self.pings.pop(old, None)
        self.send(ping=now)

    def pong(self, sent) -> bool:
        """The answer to a ping of ours; False for anything else."""
        if sent not in self.pings:
            return False
        del self.pings[sent]
        now = time.perf_counter()
        if self.card_until and sent > self.card_sent:  # it has the card
            self.card_until, self.measured_from = 0.0, now
        elif not self.card_until and sent >= self.measured_from:
            self.rtts = (self.rtts + [(now - sent) * 1000])[-5:]
        return True

    def expects_card(self, size: int):
        self.card_sent = time.perf_counter()
        self.card_until = self.card_sent + size / SLOWEST

    def has_card(self) -> bool:
        return time.perf_counter() >= self.card_until  # 0: it said so; else it had the time it gets

    def floods(self) -> bool:
        now = time.monotonic()
        full = len(self.messages) == FLOOD[0] and now - self.messages[0] < FLOOD[1]
        self.messages.append(now)
        return full

    def rtt(self) -> int:
        return math.ceil(max(self.rtts)) if self.rtts else -1


def hang_up(sock: socket.socket):
    """Ends a connection (or a listening socket) that another thread waits on; closing alone does not wake it on Linux."""
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class Party:
    def __init__(self, game: str, engine: str, card: Path | None, on_change, on_start, on_end, say=print,
                 ping_every: float = 2.0, silent_after: float = 6.0):
        self.game, self.engine, self.card = game, engine, card
        self.on_change, self.on_start, self.on_end, self.say = on_change, on_start, on_end, say
        self.ping_every, self.silent_after = ping_every, silent_after
        self.hello_within = 10.0
        self.fixed_delay: int | None = None  # --delay
        self.lock = threading.RLock()
        self.role = "none"          # none | joining | host | member
        self.status = "Not in a lobby"
        self.players = 1
        self.game_on = 0  # the token of the last online game this computer started
        self.in_game = False
        self.codes = {"internet": "", "local": ""}
        self.port = 0
        # host
        self.srv: socket.socket | None = None
        self.members: list[Member] = []
        self.waiting: list[tuple[socket.socket, str]] = []  # connected, no hello yet, oldest first
        self.router = None
        self.count = 0  # the last one asked for
        # member
        self.line: ro.Line | None = None
        self.send_lock = threading.Lock()
        self.roster: list[dict] = []
        self.me = 0
        self.attempt: object | None = None  # the join() that counts: one the player gave up may still be connecting

    # --- what the page shows ---

    def _ports(self) -> list[list[int]]:
        """Controller ports (1-4) of the host and each member, in order."""
        out, port = [], 1
        for n in [self.players] + [m.players for m in self.members]:
            out.append(list(range(port, port + n)))
            port += n
        return out

    def _roster(self) -> list[dict]:  # host, under lock
        ports = self._ports()
        rows = [{"name": "Host", "players": self.players, "rtt": -1, "ports": [p for p in ports[0] if p <= 4]}]
        for m, pp in zip(self.members, ports[1:]):
            rows.append({"name": m.name, "players": m.players, "rtt": m.rtt(), "ports": [p for p in pp if p <= 4]})
        return rows

    def _why_not_start(self, counted=True) -> str | None:  # host, under lock; counted: the numbers of players are known to be the newest
        if self.role != "host":
            return "Only the host starts the game"
        if self.in_game:
            return "An online game is on"
        if not self.members:
            return "Nobody to play with yet: share a code"
        total = self.players + sum(m.players for m in self.members)
        if counted and total > MAX_PLAYERS:
            return f"{total} players: 4 players at most, let some leave the controllers page"
        return None

    def state(self) -> dict:
        with self.lock:
            if self.role == "host":
                members = [dict(r, me=(i == 0)) for i, r in enumerate(self._roster())]
            else:
                members = [dict(r, me=(r["name"] == ("Host" if self.me == 0 else f"Computer {self.me}"))) for r in self.roster]
            role = "online" if self.in_game and self.role in ("host", "member") else self.role
            return {"role": role, "status": self.status, "code_internet": self.codes["internet"], "code_local": self.codes["local"],
                    "members": members, "can_start": self.role == "host" and self._why_not_start() is None}

    def _changed(self):
        try:
            self.on_change()
        except Exception as e:  # noqa: BLE001
            self.say(f"lobby: {e}")

    # --- host ---

    def host(self, port: int, players: int, upnp: bool = True, public_ip: str | None = None):
        with self.lock:
            if self.role != "none":
                return
            self.players, self.port = player_count(players), port
            try:
                self.srv = socket.create_server(("", port), family=socket.AF_INET6, dualstack_ipv6=True) if socket.has_dualstack_ipv6() \
                    else socket.create_server(("", port))
            except (OSError, OverflowError) as e:
                self.status = f"Cannot host on port {port}: {e}"
                self._changed()
                return
            self.port = self.srv.getsockname()[1]  # (port 0: the system chose one)
            self.role, srv = "host", self.srv
            self.status = "Opening the port on the router..." if upnp else "Waiting for players: share a code"
        self._changed()
        threading.Thread(target=self._host_setup, args=(srv, upnp, public_ip), daemon=True).start()
        threading.Thread(target=self._accept, args=(srv,), daemon=True).start()
        threading.Thread(target=self._pinger, args=(srv,), daemon=True).start()

    # These threads belong to one lobby, known by its listening socket: the host may close it and open another before they notice.

    def _host_setup(self, srv: socket.socket, upnp: bool, public_ip: str | None):
        notes, router = [], None
        internet = restreet_lobby.internet_code(public_ip, self.port) if public_ip else ""
        if public_ip and not internet:
            notes.append(f"No internet code: {plain(public_ip, 60)} is not an IPv4 address of the internet")
        if upnp:
            router, found = restreet_lobby.open_port(self.port, say=self.say)
            if not router:
                notes.append(f"No router opened the port: for the internet, open port {self.port} (TCP and UDP) on it")
            elif not public_ip:
                internet = restreet_lobby.internet_code(found, self.port) if found else ""
                if not found:
                    notes.append("The router does not say your internet address: players on the internet need it from you")
                elif not internet:
                    notes.append("Your provider shares your internet address: players on the internet cannot join")
        local = restreet_lobby.encode(restreet_lobby.local_ip(), self.port)
        with self.lock:
            current = self.srv is srv
            if current:
                self.router, self.codes = router, {"internet": internet, "local": local}
                if not self.members and not self.in_game:  # (someone on the network may be in already)
                    self.status = ". ".join(notes) or "Waiting for players: share a code"
        if current:
            self._changed()
        elif router:
            router.close()

    def _accept(self, srv: socket.socket):
        while True:
            try:
                conn, addr = srv.accept()
            except OSError:  # the lobby is closed, or a passing trouble: a caller that hung up, too many open files
                if self.srv is not srv:
                    return
                time.sleep(0.1)
                continue
            with self.lock:
                self.waiting.append((conn, addr[0]))
                if len(self.waiting) > MAX_WAITING:  # the oldest of the address that has the most makes room
                    counts = collections.Counter(ip for _, ip in self.waiting)
                    most = max(counts.values())
                    oldest = next(w for w in self.waiting if counts[w[1]] == most)
                    self.waiting.remove(oldest)
                    hang_up(oldest[0])
            try:
                threading.Thread(target=self._welcome, args=(srv, conn, addr), daemon=True).start()
            except RuntimeError:  # no more threads
                self._heard(conn)
                conn.close()

    def _heard(self, conn: socket.socket):
        with self.lock:
            self.waiting = [w for w in self.waiting if w[0] is not conn]

    def _welcome(self, srv: socket.socket, conn: socket.socket, addr):
        ln = ro.Line(conn, MEMBER_MESSAGE)
        try:
            try:
                hello = ln.recv(timeout=self.hello_within, whole=True)
            finally:
                self._heard(conn)
            players = player_count(hello.get("players", 1))
            why = None
            if hello.get("protocol") != ro.PROTOCOL:
                why = "another version of ReStreet 2 (online protocol %s, the host has %s)" % (plain(hello.get("protocol"), 20), ro.PROTOCOL)
            elif hello.get("game") != self.game:
                why = "other game files: the same disc and the same game mods (texture packs may differ) are needed"
            with self.lock:
                if self.srv is not srv:
                    why = "the host closed the lobby"
                if not why and len(self.members) >= MAX_COMPUTERS - 1:
                    why = "the lobby is full (4 computers)"
            if why:
                ln.send(error=why)
                self.say(f"{addr[0]} could not join: {why}")
                conn.close()
                return
            with self.lock:
                if self.srv is not srv or len(self.members) >= MAX_COMPUTERS - 1:  # since the look above
                    conn.close()
                    return
                used = {m.number for m in self.members}
                member = Member(ln, next(n for n in range(2, MAX_COMPUTERS + 1) if n not in used), players, hello.get("engine", ""),
                                self.silent_after)
                self.members.append(member)
                member.send(welcome={"index": member.number})
                note = "" if member.engine == self.engine else " (another build of the engine)"
                self.say(f"{addr[0]} joined as {member.name}{note}")
                self._send_roster()
            self._changed()
        except (ro.MeetingError, OSError) as e:
            self.say(f"{addr[0]} could not join: {e}")
            conn.close()
            return
        except UNREADABLE:
            self.say(f"{addr[0]} could not join: it did not speak like ReStreet 2")
            conn.close()
            return
        self._member_reader(member)

    def _send_roster(self):  # under lock
        roster = self._roster()
        for m in self.members:
            m.send(roster=roster, status=self._member_status())

    def _member_status(self) -> str:
        return "Playing online" if self.in_game else "In the lobby: waiting for the host to start"

    def _member_reader(self, m: Member):
        why = f"{m.name} left"
        while True:
            try:
                if not self._from_member(m, m.line.recv(timeout=self.silent_after, whole=True)):
                    break
                if m.floods():
                    why = f"{m.name} sent too many messages"
                    break
            except ro.Silent:
                # (Windows does not wake this thread when the writer ends the connection: it finds out here)
                if time.perf_counter() < m.card_until and not m.stuck and m in self.members:
                    continue
                why = f"{m.name} stopped answering"
                break
            except (ro.MeetingError, OSError):  # it hung up, or we did because it does not read
                if m.stuck:
                    why = f"{m.name} stopped answering"
                break
            except UNREADABLE:
                why = f"{m.name} sent something unreadable"
                break
        self._remove(m, why)
        m.finish()
        hang_up(m.line.sock)
        m.line.sock.close()

    def _from_member(self, m: Member, msg: dict) -> bool:
        """One message of a member; False when it says goodbye."""
        if "pong" in msg:
            if m.pong(msg["pong"]):
                with self.lock:
                    self._send_roster()
                self._changed()
        elif "players" in msg:
            with self.lock:
                m.players = player_count(msg["players"])
                if m.asked and msg.get("counted") == m.asked:
                    m.counted = m.asked
                self._send_roster()
            self._changed()
        elif "ended" in msg:
            why = plain(msg["ended"].get("why", "the game ended"))
            if m.playing:
                self._end_game(f"{m.name}: {why}", by=m)
        elif "bye" in msg:
            return False
        return True

    def _remove(self, m: Member, why: str):
        with self.lock:
            if m not in self.members:
                return
            self.members.remove(m)
            playing, game = self.in_game and m.playing, self.game_on
            self.say(why)
            if not playing:
                self._send_roster()
                if not self.in_game:
                    self.status = why
        if playing:
            self._end_game(why, game=game)
        else:
            self._changed()

    def _end_game(self, why: str, tell_launcher: bool = True, by: Member | None = None, game: int = 0):
        with self.lock:
            if not self.in_game or (game and game != self.game_on) or (by and not (by in self.members and by.playing)):  # (`by` may be of a lobby closed since)
                return
            self.in_game = False
            self.status = f"{why}. Back in the lobby"
            for m in self.members:
                m.playing = False
                m.send(ended={"why": why})
            self._send_roster()
        if tell_launcher:
            self.on_end(why)
        self._changed()

    def _pinger(self, srv: socket.socket):
        while True:
            time.sleep(self.ping_every)
            with self.lock:
                if self.srv is not srv:
                    return
                for m in self.members:
                    m.ping()

    def start(self) -> str | None:
        with self.lock:
            why = self._why_not_start(counted=False)
        if why:
            return why
        try:
            data = Path(self.card).read_bytes() if self.card and Path(self.card).is_file() else None
        except OSError as e:
            return f"Cannot read the save card: {e}"
        packed = base64.b64encode(zlib.compress(data, 6)).decode() if data else None
        with self._everyone_counted() as why:
            if why:
                return why
            why = self._why_not_start()  # again: someone may have left, or play with more
            if why:
                return why
            owners = ["0"] * self.players
            for i, m in enumerate(self.members, 1):
                owners += [str(i)] * m.players
            owners += ["-"] * (4 - len(owners))
            worst = max((m.rtt() for m in self.members), default=-1)
            delay = self.fixed_delay or ro.choose_delay(max(worst, 1) + ro.simulated_rtt_ms())
            token, rtc = secrets.randbelow(1 << 31) + 1, int(time.time())
            common = dict(token=token, delay=delay, rtc=rtc, owners=",".join(owners), computers=len(self.members) + 1, port=self.port)
            for i, m in enumerate(self.members, 1):
                m.playing = True
                m.expects_card(len(packed or ""))
                m.send(start=dict(common, peer=i), card=packed)
                m.ping()  # its answer says that the card arrived
            self.in_game, self.game_on = True, token
            playing = list(self.members)
            self.status = f"Playing online: {len(self.members) + 1} computers, delay {delay} frames"
            self._send_roster()
            start = {"env": ro.net_env("host", 0, common, ""), "card": data, "rtc": rtc}
        self.say(f"Starting: {common['computers']} computers, ports {common['owners']}, delay {delay} frames")
        if all(m.has_card() for m in playing):
            self.on_start(start)
        else:  # the host's game waits for the others only so long: not while a slow connection still brings them the card
            threading.Thread(target=self._start_after_cards, args=(playing, token, start), daemon=True).start()
        self._changed()
        return None

    @contextlib.contextmanager
    def _everyone_counted(self):
        """Holds the lock once every member said how many play there, also one who joins meanwhile. Gives why not otherwise: one that does
        not answer in time is removed, or it could keep the others from ever playing."""
        within = min(COUNT_WITHIN, self.silent_after)
        until = time.monotonic() + within
        with self.lock:
            self.count = number = self.count + 1
            srv = self.srv
        while True:
            with self.lock:
                for m in self.members:
                    if self.srv is srv and m.asked < number:
                        m.asked, m.asked_at = number, time.monotonic()
                        m.send(count=number)
                missing = [m for m in self.members if m.counted < number]
                if self.srv is not srv:  # the lobby was closed; there may be another by now
                    break
                if not missing:
                    yield ""
                    return
                if time.monotonic() > until:
                    break
            time.sleep(0.005)
        if self.srv is not srv:
            yield "The lobby was closed"
            return
        for m in missing:
            if m.asked_at < until - within / 2:  # not one who joined a moment ago
                self._remove(m, f"{m.name} stopped answering")
                hang_up(m.line.sock)  # its reader does the rest
        yield f"{' and '.join(m.name for m in missing)} did not answer: try again"

    def _start_after_cards(self, playing: list[Member], token: int, start: dict):
        while True:
            with self.lock:
                if not self.in_game or self.game_on != token:
                    return
                if all(m.has_card() for m in playing):
                    break
            time.sleep(0.01)
        self.on_start(start)

    # --- member ---

    def join(self, code_or_address: str, players: int):
        with self.lock:
            if self.role != "none":
                return
            self.players, self.role = player_count(players), "joining"
            self.attempt = attempt = object()
            self.status = "Joining..."
        self._changed()
        threading.Thread(target=self._join, args=(code_or_address, attempt), daemon=True).start()

    def _join(self, code_or_address: str, attempt: object):
        found = restreet_lobby.decode(code_or_address)
        address = f"{found[0]}:{found[1]}" if found else code_or_address.strip()
        try:
            host, port = ro.split_address(address)
            conn = socket.create_connection((host, port), timeout=10)
        except (OSError, ValueError) as e:
            if not (found or ":" in address or "." in address):
                why = "That is not a code: check its 12 letters and digits"
            elif isinstance(e, ValueError):
                why = f"{plain(address, 80)} is not an address: give HOST, HOST:PORT or [IPv6]:PORT"
            else:
                why = f"Cannot reach {plain(address, 80)}: {e}"
            return self._left(why, attempt)
        ln = ro.Line(conn)
        with self.lock:
            if self.attempt is not attempt:  # the player left meanwhile
                conn.close()
                return
            self.line, self.port = ln, port
            self.announced_players = self.players
        self._send(protocol=ro.PROTOCOL, game=self.game, engine=self.engine, players=self.announced_players)
        why = "Lost the connection to the host"
        while True:
            try:
                msg = ln.recv(timeout=max(self.silent_after, 3 * self.ping_every))
                if self.attempt is not attempt:
                    break
                done, why_now = self._from_host(msg, host)
            except (ro.MeetingError, OSError):
                if self.role == "joining":
                    why = f"{plain(address, 80)} did not answer like a ReStreet 2 lobby"
                break
            except UNREADABLE:
                done, why_now = True, "The host sent something unreadable"
            if done:
                why = why_now or why
                break
        self._left(why, attempt)
        conn.close()

    def _from_host(self, msg: dict, host: str) -> tuple[bool, str | None]:
        """One message of the host; (True, why) when this computer is out of the lobby."""
        if "error" in msg:
            return True, f"Could not join: {plain(msg['error'], 300)}"
        if "ping" in msg:
            self._send(pong=msg["ping"])
        elif "count" in msg:
            self._send(counted=within(msg["count"], 1, 1 << 30), current_players=True)
        elif "welcome" in msg:
            me = within(msg["welcome"]["index"], 2, MAX_COMPUTERS)
            with self.lock:
                if self.role != "joining":
                    raise ValueError("welcome")
                self.me, self.role, self.status = me, "member", "In the lobby: waiting for the host to start"
                changed = self.players != self.announced_players
            # Changes after the initial hello could not be sent while joining.
            if changed:
                self._send(current_players=True)
            self._changed()
        elif "roster" in msg:
            roster = checked_roster(msg["roster"])
            with self.lock:
                self.roster = roster
                if msg.get("status") and not self.in_game:
                    self.status = plain(msg["status"])
            self._changed()
        elif "start" in msg:
            s = checked_start(msg["start"])
            data = unpacked_card(msg["card"]) if msg.get("card") else None
            with self.lock:
                if self.role != "member":
                    raise ValueError("start")
                self.in_game, self.status = True, f"Playing online: {s['computers']} computers, delay {s['delay']} frames"
            self.on_start({"env": ro.net_env("join", s["peer"], s, host), "card": data, "rtc": s["rtc"]})
            self._changed()
        elif "ended" in msg:
            self._ended_by_host(plain(msg["ended"].get("why", "The online game ended"), 300))
        elif "closed" in msg:
            return True, plain(msg["closed"].get("why", "The host closed the lobby"), 300)
        return False, None

    def _ended_by_host(self, why: str):
        with self.lock:
            if not self.in_game:
                return
            self.in_game, self.status = False, f"{why}. Back in the lobby"
        self.on_end(why)
        self._changed()

    def _left(self, why: str, attempt: object):
        with self.lock:
            if self.attempt is not attempt:
                return
            self.attempt = None
            playing = self.in_game
            self.role, self.in_game, self.roster, self.status = "none", False, [], why
            if self.line:
                try:
                    self.line.sock.close()
                except OSError:
                    pass
                self.line = None
        if playing:
            self.on_end(why)
        self._changed()

    def _send(self, *, current_players=False, **msg):
        with self.send_lock:
            if current_players:  # read after taking the lock so an older count cannot overtake a newer one
                msg["players"] = self.players
            if self.line:
                try:
                    self.line.send(**msg)
                except OSError:
                    pass

    # --- both ---

    def set_players(self, n: int):
        with self.lock:
            self.players = player_count(n)
            if self.role == "host":
                self._send_roster()
        if self.role == "member":
            self._send(current_players=True)
        self._changed()

    def game_ended(self, why: str):
        """This computer's online game ended by itself (its process stopped, or its runtime ended the session)."""
        if self.role == "host":
            self._end_game(f"Host: {why}", tell_launcher=False)  # the launcher knows: it reported it
        elif self.role == "member":
            with self.lock:
                if not self.in_game:
                    return
                self.in_game, self.status = False, f"{why}. Back in the lobby"
            self._send(ended={"why": why})
            self._changed()

    def leave(self):
        with self.lock:
            self.attempt = None
            role, self.role = self.role, "none"
            self.in_game, self.status, self.roster = False, "Not in a lobby", []
            self.codes = {"internet": "", "local": ""}
            members, self.members = list(self.members), []
            srv, self.srv = self.srv, None
            router, self.router = self.router, None
        if role == "host":
            for m in members:
                m.send(closed={"why": "The host closed the lobby"})
                m.finish()
            if srv:
                hang_up(srv)
                srv.close()
            until = time.monotonic() + 1.0  # the launcher may exit right after this: let them hear it
            for m in members:
                m.writer.join(max(0.0, until - time.monotonic()))
            if router:
                router.close()
        elif role in ("member", "joining"):
            self._send(bye=1)
            with self.lock:
                if self.line:
                    try:
                        self.line.sock.close()
                    except OSError:
                        pass
                    self.line = None
        self._changed()
