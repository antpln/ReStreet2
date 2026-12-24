#!/usr/bin/env python3
"""The launcher's game loop: runs the game, keeps the online lobby, restarts the game for online games (docs/online.md).

  GameLoop(make, cwd, party_args, host_port, ...).run() -> exit code of the last game

`make(online, note)` returns (argv, env) of a game: local when online is None, else the online game of a start (restreet_party:
{"env", "card", "rtc"}); `note` is shown on the Online page when the game starts (why the last online game ended). The game gets the
control port in RESTREET_LOBBY. A game that exits by itself with code 0 ends the loop (the player quit); one that stops otherwise
during an online game ends that game for everyone and comes back in local mode, still in the lobby.
"""
from __future__ import annotations

import queue
import subprocess
import threading
import time

import restreet_control
import restreet_party

QUIT_WAIT_S = 10.0


class GameLoop:
    def __init__(self, make, cwd, game: str, engine: str, card, host_port: int, upnp: bool = True, public_ip: str | None = None,
                 delay: int | None = None, log=print, party_timing: dict | None = None):
        self.make, self.cwd, self.log = make, cwd, log
        self.host_port, self.upnp, self.public_ip = host_port, upnp, public_ip
        self.events: queue.Queue = queue.Queue()
        self.control = restreet_control.ControlPort(lambda fields: self.events.put(("command", fields)))
        self.party = restreet_party.Party(game, engine, card, on_change=self._changed, on_start=lambda s: self.events.put(("start", s)),
                                          on_end=lambda why: self.events.put(("end", why)), say=lambda t: log(step="online", status=t),
                                          **(party_timing or {}))
        self.party.fixed_delay = delay
        self.proc: subprocess.Popen | None = None
        self.online = None
        self.auto_start = 0  # --host --computers N: start when N computers are in

    def _changed(self):
        self.control.send_state(self.party.state())
        if self.auto_start and self.online is None and len(self.party.state()["members"]) >= self.auto_start:
            self.auto_start = 0
            self.events.put(("command", ["start"]))

    # --- what the player (the page, or the command line) asks ---

    def host(self, players: int):
        self.party.host(self.host_port, players, upnp=self.upnp, public_ip=self.public_ip)

    def join(self, code: str, players: int):
        self.party.join(code, players)

    def _command(self, fields: list[str]):
        what, args = fields[0], fields[1:]
        try:
            if what == "host":
                self.host(int(args[0]) if args else 1)
            elif what == "join" and args:
                self.join(args[0], int(args[1]) if len(args) > 1 else 1)
            elif what == "start":
                why = self.party.start()
                if why:
                    with self.party.lock:
                        self.party.status = why
                    self._changed()
            elif what == "leave":
                was_online = self.online is not None
                self.party.leave()
                if was_online:
                    self._restart(None, "You left the lobby")
            elif what == "players" and args:
                self.party.set_players(int(args[0]))
            elif what == "ended":
                self._online_game_stopped(" ".join(args) or "the online game ended")
        except (ValueError, IndexError) as e:
            self.log(step="online", error=f"control: {fields}: {e}")

    # --- the game process ---

    def _spawn(self, online, note: str | None):
        argv, env = self.make(online, note)
        env = dict(env, **self.control.env())
        if note:
            env["RESTREET_LOBBY_NOTE"] = note
        self.online = online
        self.log(step="play", mode="online" if online else "local", command=argv)
        self.control.new_game()  # the last one is gone: its quit is not for this one
        self.proc = subprocess.Popen(argv, cwd=self.cwd, env=env)

    def _stop_game(self):
        if not self.proc or self.proc.poll() is not None:
            return
        self.control.send_quit("restart")
        try:
            self.proc.wait(QUIT_WAIT_S)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()

    def _restart(self, online, note: str | None = None):
        self._stop_game()
        self._spawn(online, note)

    def _online_game_stopped(self, why: str):
        if self.online is None:
            return
        self.party.game_ended(why)
        self._restart(None, f"{why}. Back in the lobby")

    def run(self) -> int:
        self._spawn(None, None)
        self._changed()
        rc = 0
        try:
            while True:
                try:
                    kind, value = self.events.get(timeout=0.1)
                except queue.Empty:
                    kind = None
                if kind == "command":
                    self._command(value)
                elif kind == "start":
                    if self.party.in_game:  # not when the player left, or it ended, before this got its turn
                        self._restart(value)
                elif kind == "end":
                    if self.online is not None:
                        self._restart(None, f"{value}. Back in the lobby")
                rc = self.proc.poll()
                if rc is None:
                    continue
                if self.online is not None and rc != 0:
                    self.log(step="online", status=f"the game stopped (exit {rc})")
                    self._online_game_stopped("the game stopped")
                    continue
                return rc
        finally:
            self.party.leave()
            self.control.close()
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
