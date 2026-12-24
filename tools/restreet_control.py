#!/usr/bin/env python3
"""The launcher's control port: the game (engine/host/lobby_link.cpp) and tests talk to the online lobby through it.

TCP on 127.0.0.1, a free port; the game finds it and its secret in RESTREET_LOBBY=PORT:SECRET. Lines of UTF-8, fields separated by a
tab (a space also separates when a line has no tab). A client's first line is `secret S`; a wrong one closes the connection.

  client -> launcher: host N | join CODE N | start | leave | players N | ended WHY
  launcher -> client: a state block (state, role R, status TEXT, code_internet C, code_local C,
                      member NAME<tab>PLAYERS<tab>RTT<tab>PORTS<tab>ME ..., can_start 0|1, end) and `quit REASON`

docs/online.md.
"""
from __future__ import annotations

import secrets
import socket
import threading
import time
from typing import Callable

MAX_LINE = 4096
SECRET_WITHIN = 10.0  # seconds a new connection has to say it
READ_WITHIN = 2.0  # seconds a game may leave the launcher waiting before it is dropped (a frozen game must still be restarted)


def _clean(text) -> str:
    return str(text).replace("\n", " ").replace("\r", " ").replace("\t", " ")


def state_lines(state: dict) -> list[str]:
    lines = ["state", f"role {state.get('role', 'none')}", f"status {_clean(state.get('status', ''))}",
             f"code_internet {state.get('code_internet') or ''}", f"code_local {state.get('code_local') or ''}"]
    for m in state.get("members", []):
        ports = ",".join(str(p) for p in m.get("ports", []))
        lines.append(f"member {_clean(m['name'])}\t{int(m.get('players', 1))}\t{int(m.get('rtt', -1))}\t{ports}\t{1 if m.get('me') else 0}")
    lines += [f"can_start {1 if state.get('can_start') else 0}", "end"]
    return lines


def split(line: str) -> list[str]:
    return line.split("\t") if "\t" in line else line.split()


class ControlPort:
    def __init__(self, on_command: Callable[[list[str]], None]):
        self.on_command = on_command
        self.secret = secrets.token_hex(16)
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        self.lock = threading.Lock()
        self.clients: dict[socket.socket, socket.socket] = {}  # connection -> the same one for writing, with its own timeout
        self.state: list[str] = state_lines({})
        self.quit: list[str] = []  # what a game that connects after send_quit still has to hear
        self.closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def env(self) -> dict:
        return {"RESTREET_LOBBY": f"{self.port}:{self.secret}"}

    def _accept(self):
        while not self.closed:
            try:
                conn, _ = self.srv.accept()
            except OSError:  # closed, or a passing trouble (too many open files)
                time.sleep(0.1)
                continue
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket):
        buf, trusted = b"", False
        conn.settimeout(SECRET_WITHIN)
        try:
            while True:
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    if conn not in self.clients:  # no secret yet, or dropped by _send (Windows does not wake this thread then)
                        break
                    continue  # a game says something only when the player does
                if not chunk:
                    break
                buf += chunk
                if len(buf) > MAX_LINE and b"\n" not in buf:
                    break
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    fields = split(raw.decode("utf-8", "replace").strip())
                    if not trusted:
                        if fields[:1] != ["secret"] or len(fields) != 2 or not secrets.compare_digest(fields[1].encode(), self.secret.encode()):
                            return
                        trusted = True
                        # (it keeps a timeout: the copy below shares its blocking mode, so without one recv() would fail at once)
                        with self.lock:
                            self.clients[conn] = conn.dup()
                            self.clients[conn].settimeout(READ_WITHIN)
                            self._send(conn, self.state + self.quit)
                        continue
                    if fields:
                        self.on_command(fields)
        except OSError:
            pass
        finally:
            with self.lock:
                out = self.clients.pop(conn, None)
            if out:
                out.close()
            conn.close()

    def _send(self, conn: socket.socket, lines: list[str]):  # under lock
        try:
            self.clients[conn].sendall(("\n".join(lines) + "\n").encode("utf-8", "replace"))
        except OSError:  # gone, or it does not read; _serve closes it
            self.clients.pop(conn).close()
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _broadcast(self, lines: list[str]):
        with self.lock:
            for c in list(self.clients):
                self._send(c, lines)

    def send_state(self, state: dict):
        lines = state_lines(state)
        with self.lock:
            self.state = lines
        self._broadcast(lines)

    def send_quit(self, reason: str):
        """Asks the game to stop: the one that is connected, or one still starting as soon as it connects (until new_game())."""
        with self.lock:
            self.quit = [f"quit {_clean(reason)}"]
            for c in list(self.clients):
                self._send(c, self.quit)

    def new_game(self):
        with self.lock:
            self.quit = []

    def close(self):
        self.closed = True
        try:
            self.srv.close()
        except OSError:
            pass
        with self.lock:
            for c in self.clients:
                try:
                    c.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
