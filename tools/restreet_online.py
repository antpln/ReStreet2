#!/usr/bin/env python3
"""Online play: the meeting before the game starts (docs/online.md).

The host listens on TCP PORT; each joining computer says what it plays (game files, engine, players) and answers a few pings.
When everyone is there, the host sends each one the start: its number, the ports of every computer, the input delay, the console
clock and the host's save card. Then every computer starts its game, and the games talk over UDP on the same PORT
(engine/runtime/src/netplay.cpp). Messages are lines of JSON.

  host_meeting(...) / join_meeting(...) return the start of this computer: {"env": {...PS2_NET_*}, "card": bytes or None, "rtc": int}
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import secrets
import socket
import time
import zlib
from pathlib import Path

PROTOCOL = 5  # 2: pads coded against the previous one; 3: the host changes the delay while playing (engine/runtime/src/netplay.cpp);
# 4: the same packets, but very loud sound writes other values to the emulated sound memory, so older builds could drift apart
# 5: the host asks for the number of players before a start; the engine's live goal counters (menu_link.cpp) are part of the game's memory,
#    and builds before this one have none or count differently
DEFAULT_PORT = 47652
FRAME_MS = 1000 / 60


class MeetingError(Exception):
    pass


class Silent(MeetingError):
    pass


def game_identity(elf: Path, layer: Path) -> str:
    """What must be the same on every computer: the game program and the files of the layer the game reads, except pictures
    (texture packs only change how things look) and files that name local paths."""
    h = hashlib.sha256()
    h.update(hashlib.sha256(Path(elf).read_bytes()).digest())
    for f in sorted(p for p in Path(layer).rglob("*") if p.is_file()):
        rel = f.relative_to(layer).as_posix()
        if rel.startswith("textures/") or rel in ("disc_manifest.tsv", "stamp"):
            continue
        h.update(rel.encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def engine_identity(exe: Path) -> str:
    return hashlib.sha256(Path(exe).read_bytes()).hexdigest()


# The simulated networks of engine/runtime/src/netplay.cpp (kProfiles): name -> one-way lag, jitter (ms). tests/test_online_meeting.py
# checks that both tables agree.
TEST_PROFILES = {"lan": (1, 1), "wifi": (12, 8), "bad-wifi": (30, 40), "far": (75, 10), "mobile": (45, 35), "slow": (25, 5), "awful": (110, 80)}


def simulated_rtt_ms(env=None) -> float:
    """The worst round trip a simulated network (PS2_NET_TEST_*) adds: the lobby's pings go over TCP and do not meet it."""
    env = os.environ if env is None else env
    lag, jitter = TEST_PROFILES.get(env.get("PS2_NET_TEST_PROFILE", ""), (0, 0))
    lag = int(env.get("PS2_NET_TEST_LAG_MS", lag) or 0)
    jitter = int(env.get("PS2_NET_TEST_JITTER_MS", jitter) or 0)
    return 2.0 * (lag + jitter)


def choose_delay(rtt_ms: float) -> int:
    """Frames between a press and the game seeing it: the slowest round trip through the host and 10 ms of sending, plus one frame
    (engine/tests/netplay_loop.cpp --profiles measures how often each network waits with it)."""
    return max(2, min(12, math.ceil((rtt_ms + 10) / FRAME_MS) + 1))


class Line:
    """Messages over one connection. What arrives comes from a stranger: recv() raises ValueError for anything but a JSON object of at
    most `limit` bytes."""

    def __init__(self, sock: socket.socket, limit: int = 64 << 20):
        self.sock, self.buf, self.limit = sock, bytearray(), limit

    def send(self, **msg):
        self.sock.sendall(json.dumps(msg).encode() + b"\n")

    def recv(self, timeout: float = 30.0, whole: bool = False) -> dict:
        """The next message. `timeout` is for each piece of it (a save card takes long on a slow connection), or with `whole` for all
        of it, so that a byte now and then does not keep the connection."""
        self.sock.settimeout(timeout)
        until, seen = time.monotonic() + timeout, 0
        while (end := self.buf.find(b"\n", seen)) < 0:
            seen = len(self.buf)
            if seen > self.limit:
                raise ValueError("message too long")
            try:
                if whole:
                    self.sock.settimeout(max(0.001, until - time.monotonic()))
                chunk = self.sock.recv(65536)
            except socket.timeout:
                raise Silent("the other computer stopped answering") from None
            if not chunk:
                raise MeetingError("the other computer closed the connection")
            self.buf += chunk
        if end > self.limit:
            raise ValueError("message too long")
        line = bytes(self.buf[:end])
        del self.buf[:end + 1]
        try:
            msg = json.loads(line)
        except RecursionError:
            raise ValueError("nested too deep") from None
        if not isinstance(msg, dict):
            raise ValueError("not a message")
        return msg


def host_meeting(port: int, computers: int, local_players: int, game: str, engine: str, card: Path | None,
                 delay: int | None = None, say=print, accept_timeout: float = 600.0) -> dict:
    if not 2 <= computers <= 4:
        raise MeetingError("2 to 4 computers")
    srv = socket.create_server(("", port), family=socket.AF_INET6, dualstack_ipv6=True) if socket.has_dualstack_ipv6() \
        else socket.create_server(("", port))
    srv.settimeout(accept_timeout)
    clients = []  # (Line, hello, rtt)
    used = local_players
    say(f"Waiting for {computers - 1} other computer(s) on port {port} (TCP and UDP)...")
    try:
        while len(clients) < computers - 1:
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                raise MeetingError("nobody joined") from None
            ln = Line(conn)
            try:
                hello = ln.recv()
                why = None
                if hello.get("protocol") != PROTOCOL:
                    why = "another version of ReStreet 2 (online protocol %s, the host has %s)" % (hello.get("protocol"), PROTOCOL)
                elif hello.get("game") != game:
                    why = "other game files: the same disc and the same game mods (texture packs may differ) are needed"
                elif used + int(hello.get("players", 1)) > 4:
                    why = "no free controller port (4 players at most)"
                if why:
                    ln.send(error=why)
                    say(f"{addr[0]} could not join: {why}")
                    conn.close()
                    continue
                rtts = []
                for _ in range(5):
                    t = time.perf_counter()
                    ln.send(ping=t)
                    ln.recv()
                    rtts.append((time.perf_counter() - t) * 1000)
                rtt = max(rtts)
                used += int(hello.get("players", 1))
                clients.append((ln, hello, rtt))
                note = "" if hello.get("engine") == engine else " (another build of the engine: if the games differ, both stop and say so)"
                say(f"{addr[0]} joined, round trip {rtt:.0f} ms{note}")
            except (MeetingError, OSError, ValueError) as e:
                say(f"{addr[0]} could not join: {e}")
                conn.close()
    finally:
        srv.close()
    owners = ["0"] * local_players
    for i, (_, hello, _) in enumerate(clients, 1):
        owners += [str(i)] * int(hello.get("players", 1))
    owners += ["-"] * (4 - len(owners))
    worst = max(rtt for _, _, rtt in clients)
    chosen = delay or choose_delay(worst)
    token, rtc = secrets.randbelow(1 << 31) + 1, int(time.time())
    data = Path(card).read_bytes() if card and Path(card).is_file() else None
    packed = base64.b64encode(zlib.compress(data, 6)).decode() if data else None
    common = dict(token=token, delay=chosen, rtc=rtc, owners=",".join(owners), computers=computers, port=port)
    for i, (ln, _, _) in enumerate(clients, 1):
        ln.send(start=dict(common, peer=i), card=packed)
        ln.sock.close()
    say(f"Starting: {computers} computers, ports {','.join(owners)}, delay {chosen} frames ({chosen * FRAME_MS:.0f} ms)")
    return {"env": net_env("host", 0, common, ""), "card": data, "rtc": rtc}


def join_meeting(address: str, local_players: int, game: str, engine: str, say=print, timeout: float = 600.0) -> dict:
    host, port = split_address(address)
    try:
        conn = socket.create_connection((host, port), timeout=15)
    except OSError as e:
        raise MeetingError(f"cannot reach {host}:{port}: {e}") from None
    ln = Line(conn)
    ln.send(protocol=PROTOCOL, game=game, engine=engine, players=local_players)
    say(f"Connected to {host}:{port}, waiting for the host to start...")
    while True:
        msg = ln.recv(timeout)
        if "error" in msg:
            raise MeetingError(msg["error"])
        if "ping" in msg:
            ln.send(pong=msg["ping"])
            continue
        if "start" in msg:
            break
    conn.close()
    s = msg["start"]
    data = zlib.decompress(base64.b64decode(msg["card"])) if msg.get("card") else None
    say(f"Starting: player computer {s['peer'] + 1} of {s['computers']}, delay {s['delay']} frames")
    return {"env": net_env("join", s["peer"], s, host), "card": data, "rtc": s["rtc"]}


def split_address(address: str) -> tuple[str, int]:
    """HOST, HOST:PORT, IPv6 or [IPv6]:PORT; ValueError for anything else."""
    host, port = address, None
    if address.startswith("["):  # [IPv6]:port
        host, bracket, rest = address[1:].partition("]")
        if not bracket or (rest and not rest.startswith(":")):
            raise ValueError(f"not an address: {address}")
        port = rest[1:] if rest else None
    elif address.count(":") == 1:
        host, port = address.split(":")
    if not host or (port is not None and not (port.isascii() and port.isdigit() and len(port) <= 5 and 1 <= int(port) <= 65535)):
        raise ValueError(f"not an address: {address}")
    return host, DEFAULT_PORT if port is None else int(port)


def net_env(role: str, peer: int, s: dict, host: str) -> dict:
    env = {"PS2_NET_ROLE": role, "PS2_NET_PEER": str(peer), "PS2_NET_PEERS": str(s["computers"]), "PS2_NET_PORT": str(s["port"]),
           "PS2_NET_DELAY": str(s["delay"]), "PS2_NET_TOKEN": str(s["token"]), "PS2_NET_OWNERS": s["owners"], "PS2_MULTITAP": "1"}
    if host:
        env["PS2_NET_ADDRESS"] = host
    return env
