"""The lobby between launchers (tools/restreet_party.py) over 127.0.0.1, without the router."""
import base64
import json
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import restreet_party as rp  # noqa: E402
import restreet_online as ro  # noqa: E402

FAST = dict(ping_every=0.2, silent_after=1.5)


def wait(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Computer:
    """One launcher: its Party and what its callbacks saw."""
    def __init__(self, game="g", card=None):
        self.starts, self.ends = [], []
        self.party = rp.Party(game, "e", card, on_change=lambda: None, on_start=self.starts.append, on_end=self.ends.append,
                              say=lambda t: None, **FAST)

    def members(self):
        return [m["name"] for m in self.party.state()["members"]]


class LobbyCase(unittest.TestCase):
    port = 47900

    def setUp(self):
        self.computers = []

    def tearDown(self):
        for c in self.computers:
            c.party.leave()

    def make(self, **kw):
        c = Computer(**kw)
        self.computers.append(c)
        return c

    def hosted(self, players=1, card=None):
        h = self.make(card=card)
        h.party.host(0, players, upnp=False, public_ip=None)
        self.port = h.party.port
        return h

    def joined(self, players=1, game="g"):
        m = self.make(game=game)
        m.party.join(f"127.0.0.1:{self.port}", players)
        return m


class Lobby(LobbyCase):
    def test_two_join_and_start(self):
        with tempfile.TemporaryDirectory() as td:
            card = Path(td, "card.ps2"); card.write_bytes(b"CARD" * 100)
            h = self.hosted(card=card)
            m = self.joined()
            self.assertTrue(wait(lambda: h.members() == ["Host", "Computer 2"] and m.members() == ["Host", "Computer 2"]))
            self.assertTrue(wait(lambda: h.party.state()["can_start"]))
            self.assertEqual(h.party.start(), None)
            self.assertTrue(wait(lambda: h.starts and m.starts))
            he, me = h.starts[0]["env"], m.starts[0]["env"]
            for k in ("PS2_NET_TOKEN", "PS2_NET_DELAY", "PS2_NET_OWNERS", "PS2_NET_PORT"):
                self.assertEqual(he[k], me[k])
            self.assertEqual(he["PS2_NET_OWNERS"], "0,1,-,-")
            self.assertEqual((he["PS2_NET_ROLE"], me["PS2_NET_ROLE"], me["PS2_NET_PEER"]), ("host", "join", "1"))
            self.assertEqual(h.starts[0]["rtc"], m.starts[0]["rtc"])
            self.assertEqual(m.starts[0]["card"], b"CARD" * 100)
            self.assertEqual(h.party.state()["role"], "online")
            self.assertTrue(wait(lambda: m.party.state()["role"] == "online"))

    def test_late_member_plays_next_start(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        h.party.start()
        self.assertTrue(wait(lambda: a.starts))
        b = self.joined(players=2)
        self.assertTrue(wait(lambda: b.members() == ["Host", "Computer 2", "Computer 3"]))
        self.assertEqual(b.starts, [])  # waits for the next start
        h.party.game_ended("back to the lobby")
        self.assertTrue(wait(lambda: a.ends))
        self.assertEqual(h.party.start(), None)
        self.assertTrue(wait(lambda: b.starts and len(a.starts) == 2))
        self.assertEqual(b.starts[0]["env"]["PS2_NET_OWNERS"], "0,1,2,2")
        self.assertEqual(b.starts[0]["env"]["PS2_NET_PEER"], "2")

    def test_member_leaves_ends_online_game(self):
        h = self.hosted()
        a, b = self.joined(), None
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        b = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 3))
        h.party.start()
        self.assertTrue(wait(lambda: a.starts and b.starts))
        b.party.leave()
        self.assertTrue(wait(lambda: h.ends and a.ends))
        self.assertIn("Computer 3", h.ends[0])
        self.assertTrue(wait(lambda: h.members() == ["Host", "Computer 2"] and a.members() == ["Host", "Computer 2"]))
        self.assertEqual(h.party.state()["role"], "host")

    def test_member_game_crash_ends_for_all(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        h.party.start()
        self.assertTrue(wait(lambda: a.starts))
        a.party.game_ended("the game stopped")
        self.assertTrue(wait(lambda: h.ends))
        self.assertIn("the game stopped", h.ends[0])
        self.assertEqual(len(h.members()), 2)  # still in the lobby

    def test_host_leaves_closes_lobby(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(a.members()) == 2))
        h.party.leave()
        self.assertTrue(wait(lambda: a.party.state()["role"] == "none"))
        self.assertIn("closed", a.party.state()["status"])

    def test_silent_member_is_removed(self):
        h = self.hosted()
        raw = socket.create_connection(("127.0.0.1", self.port))
        raw.sendall(json.dumps(dict(protocol=ro.PROTOCOL, game="g", engine="e", players=1)).encode() + b"\n")
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertTrue(wait(lambda: len(h.members()) == 1, timeout=4))  # never answers the pings
        raw.close()

    def test_garbage_from_member_removes_it(self):
        h = self.hosted()
        raw = socket.create_connection(("127.0.0.1", self.port))
        raw.sendall(json.dumps(dict(protocol=ro.PROTOCOL, game="g", engine="e", players=1)).encode() + b"\n")
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        raw.sendall(b'{"players": "many"}\n')
        self.assertTrue(wait(lambda: len(h.members()) == 1, timeout=1.0))  # removed at once, not after the silence timeout
        raw.close()

    def test_huge_player_count_is_capped(self):
        h = self.hosted()
        a = self.joined(players=1000)
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertEqual(h.party.state()["members"][1]["players"], 4)

    def test_start_ignores_half_joined(self):
        h = self.hosted()
        a = self.joined()
        half = socket.create_connection(("127.0.0.1", self.port))  # connected, no hello yet
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertEqual(h.party.start(), None)
        self.assertTrue(wait(lambda: a.starts))
        self.assertEqual(h.starts[0]["env"]["PS2_NET_PEERS"], "2")
        half.close()

    def test_refuses_other_game(self):
        h = self.hosted()
        a = self.joined(game="other")
        self.assertTrue(wait(lambda: a.party.state()["role"] == "none"))
        self.assertIn("game files", a.party.state()["status"])
        self.assertEqual(h.members(), ["Host"])

    def test_players_changed_before_welcome(self):
        h = self.hosted(players=2)
        a = self.make()
        pending, resume = threading.Event(), threading.Event()
        receive = a.party._from_host

        def delay_welcome(msg, host):
            if "welcome" in msg:
                pending.set()
                resume.wait(5)
            return receive(msg, host)

        a.party._from_host = delay_welcome
        a.party.join(f"127.0.0.1:{self.port}", 2)
        try:
            self.assertTrue(pending.wait(5))
            self.assertTrue(h.party.state()["can_start"])
            a.party.set_players(1)
            a.party.set_players(3)
        finally:
            resume.set()
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        self.assertTrue(wait(lambda: h.party.state()["members"][-1]["players"] == 3))
        self.assertFalse(h.party.state()["can_start"])
        self.assertIn("4 players", h.party.start())

    def test_too_many_players(self):
        h = self.hosted(players=2)
        a = self.joined(players=2)
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        a.party.set_players(3)
        self.assertTrue(wait(lambda: not h.party.state()["can_start"]))
        self.assertIn("4 players", h.party.start())
        self.assertEqual(a.starts, [])

    def test_nobody_to_play_with(self):
        h = self.hosted()
        self.assertFalse(h.party.state()["can_start"])
        self.assertIsNotNone(h.party.start())


class SlowLink:
    """Between a joining computer and the host: everything arrives `late` seconds after it was sent, in order."""

    def __init__(self, port, late):
        self.late, self.server, self.open = late, socket.create_server(("127.0.0.1", 0)), []
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, args=(port,), daemon=True).start()

    def _accept(self, port):
        try:
            a = self.server.accept()[0]
            b = socket.create_connection(("127.0.0.1", port))
        except OSError:
            return
        self.open += [a, b]
        for x, y in ((a, b), (b, a)):
            q = queue.SimpleQueue()
            threading.Thread(target=self._read, args=(x, q), daemon=True).start()
            threading.Thread(target=self._write, args=(y, q), daemon=True).start()

    def _read(self, x, q):
        data = b"x"
        while data:
            try:
                data = x.recv(65536)
            except OSError:
                data = b""
            q.put((time.monotonic() + self.late, data))

    def _write(self, y, q):
        while True:
            due, data = q.get()
            time.sleep(max(0.0, due - time.monotonic()))
            try:
                if not data:
                    return y.shutdown(socket.SHUT_WR)
                y.sendall(data)
            except OSError:
                return

    def close(self):
        for s in [self.server, *self.open]:
            s.close()


class SamePlayers(LobbyCase):
    """The host starts with the number of players each computer has, not with the last one it heard of."""

    def far(self, players=1, late=0.4):
        link = SlowLink(self.port, late)
        self.addCleanup(link.close)
        m = self.make()
        m.party.join(f"127.0.0.1:{link.port}", players)
        return m

    def owners(self, *computers):
        self.assertTrue(wait(lambda: all(c.starts for c in computers)))
        return [c.starts[0]["env"]["PS2_NET_OWNERS"] for c in computers]

    def test_a_change_on_its_way_counts(self):
        h = self.hosted()
        a = self.far()
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        a.party.set_players(2)
        self.assertEqual(h.party.state()["members"][1]["players"], 1)  # the host has not heard of it
        self.assertIsNone(h.party.start())
        self.assertEqual(self.owners(h, a), ["0,1,1,-"] * 2)

    def test_a_change_before_the_welcome_counts(self):
        h = self.hosted()
        a = self.far()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertEqual(a.party.state()["role"], "joining")  # its welcome is on its way
        a.party.set_players(2)
        self.assertIsNone(h.party.start())
        self.assertEqual(self.owners(h, a), ["0,1,1,-"] * 2)

    def test_one_who_joins_while_the_host_asks_is_asked_too(self):
        h = self.hosted()
        a = self.far(late=0.4)
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        why = []
        t = threading.Thread(target=lambda: why.append(h.party.start()))
        t.start()
        self.assertTrue(wait(lambda: h.party.count == 1))
        b = self.joined(players=2)
        t.join(5)
        self.assertEqual(why, [None])
        self.assertEqual(self.owners(h, a, b), ["0,1,2,2"] * 3)
        self.assertEqual([m.counted for m in h.party.members], [1, 1])

    def test_an_older_version_is_told_so(self):
        h = self.hosted()
        with socket.create_connection(("127.0.0.1", self.port)) as s:
            s.sendall(json.dumps(dict(protocol=4, game="g", engine="e", players=1)).encode() + b"\n")
            self.assertIn("another version of ReStreet 2 (online protocol 4, the host has 5)", ro.Line(s).recv(timeout=5)["error"])
        self.assertEqual(h.members(), ["Host"])

    def test_a_change_on_its_way_makes_too_many(self):
        h = self.hosted(players=2)
        a = self.far()
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        a.party.set_players(3)
        self.assertIn("4 players", h.party.start())
        self.assertEqual((h.starts, a.starts, h.party.state()["role"]), ([], [], "host"))

    def test_a_change_on_its_way_makes_room(self):
        h = self.hosted(players=2)
        a = self.far(players=3)
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        self.assertFalse(h.party.state()["can_start"])
        a.party.set_players(2)
        self.assertIsNone(h.party.start())
        self.assertEqual(self.owners(h, a), ["0,0,1,1"] * 2)

    def test_a_start_does_not_go_on_in_the_next_lobby(self):
        h = self.hosted()
        a = self.far()
        self.assertTrue(wait(lambda: a.party.state()["role"] == "member"))
        why = []
        t = threading.Thread(target=lambda: why.append(h.party.start()))
        t.start()
        self.assertTrue(wait(lambda: h.party.count == 1))
        with h.party.lock:
            h.party.leave()
            h.party.host(0, 1, upnp=False)
        self.port = h.party.port
        b = self.joined()
        t.join(5)
        self.assertEqual((why, h.starts, b.starts), (["The lobby was closed"], [], []))

    def test_a_removal_of_the_last_game_does_not_end_this_one(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertIsNone(h.party.start())
        last = h.party.game_on
        h.party.game_ended("over")
        self.assertIsNone(h.party.start())
        h.party._end_game("Computer 3 left", game=last)
        self.assertEqual(h.party.state()["role"], "online")


class HostilePeers(LobbyCase):
    """The port is open to the internet: whatever one connection sends or leaves out, the host and the others go on."""

    def raw(self, *messages, hello=True, receive_buffer=0):
        s = socket.socket()
        s.settimeout(5)
        if receive_buffer:  # before connecting: the system then does not make it larger by itself
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, receive_buffer)
        s.connect(("127.0.0.1", self.port))
        self.addCleanup(s.close)
        if hello:
            s.sendall(json.dumps(dict(protocol=ro.PROTOCOL, game="g", engine="e", players=1)).encode() + b"\n")
        for m in messages:
            s.sendall(m)
        return s

    def start(self, h, *raws):
        """h.party.start(), with each of these connections answering how many play there."""
        def answer(s):
            line = ro.Line(s)
            while "count" not in (msg := line.recv(timeout=5)):
                pass
            s.sendall(json.dumps({"players": 1, "counted": msg["count"]}).encode() + b"\n")
            left.append((s, bytes(line.buf)))
        left = []
        threads = [threading.Thread(target=answer, args=(s,), daemon=True) for s in raws]
        for t in threads:
            t.start()
        why = h.party.start()
        for t in threads:
            t.join(5)
        self.left = dict(left)  # what was read behind the question
        return why

    def closed(self, s, timeout=5.0):
        """The host closed this connection (whatever it sent before)."""
        s.settimeout(timeout)
        try:
            while s.recv(65536):
                pass
            return True
        except socket.timeout:
            return False
        except OSError:
            return True

    def test_unreadable_messages_remove_only_their_sender(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        for bad in (b"[" * 200000 + b"\n", b'{"players": 1e999}\n', b'{"pong": -1e999}\n{"pong": -1e999}\n{"players": 1e999}\n',
                    b'{"pong": 1' + b"0" * 400 + b"}\n{]\n", b"[1]\n", b"\xff\xfe\n", b'{"ended": 3}\n', b'{"players": null}\n'):
            with self.subTest(bad=bad[:40]):
                s = self.raw(bad)
                self.assertTrue(self.closed(s))
                self.assertTrue(wait(lambda: h.members() == ["Host", "Computer 2"]))
                self.assertIn("unreadable", h.party.state()["status"])
        self.assertTrue(wait(lambda: a.members() == ["Host", "Computer 2"]))
        self.assertIsNone(h.party.start())

    def test_unreadable_hello_is_closed(self):
        h = self.hosted()
        for bad in (b"[" * 200000 + b"\n", b"GET / HTTP/1.1\r\n\r\n", b'{"players": 1e999}\n', b"7\n"):
            with self.subTest(bad=bad[:40]):
                self.assertTrue(self.closed(self.raw(bad, hello=False)))
        self.assertEqual(h.members(), ["Host"])

    def test_forged_round_trip_is_ignored(self):
        h = self.hosted()
        s = self.raw(b'{"pong": -1e999}\n')
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        time.sleep(0.2)
        self.assertEqual(h.party.state()["members"][1]["rtt"], -1)
        self.assertIsNone(self.start(h, s))

    def test_long_message_without_an_end_is_refused_early(self):
        self.hosted()
        s = self.raw(hello=False)
        sent = 0
        try:
            while sent < 8 << 20:
                sent += s.send(b"x" * 65536)
        except OSError:
            pass
        self.assertLess(sent, 8 << 20)

    def test_long_message_with_its_end_is_refused(self):
        a, b = socket.socketpair()
        with a, b:
            b.sendall(b'{"x": "' + b"y" * 200 + b'"}\n')
            with self.assertRaises(ValueError):
                ro.Line(a, limit=100).recv(timeout=2)

    def test_the_host_starts_when_the_card_arrived(self):
        with tempfile.TemporaryDirectory() as td:
            card = Path(td, "card.ps2"); card.write_bytes(os.urandom(300_000))
            h = self.hosted(card=card)
            s = self.raw()
            self.assertTrue(wait(lambda: len(h.members()) == 2))
            self.assertIsNone(self.start(h, s))
            line = ro.Line(s); line.buf += self.left[s]
            time.sleep(0.4)  # the card is still on its way: this computer has not read it
            self.assertEqual(h.starts, [])
            got_card = False
            while not h.starts:  # reads on and answers the pings, as a launcher does
                msg = line.recv(timeout=5)
                got_card = got_card or "start" in msg
                if "ping" in msg:
                    s.sendall(json.dumps({"pong": msg["ping"]}).encode() + b"\n")
                    wait(lambda: h.starts, 0.2)
            self.assertTrue(got_card)

    def test_a_computer_of_a_closed_lobby_does_not_end_the_next_game(self):
        h = self.hosted()
        s = self.raw()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        old = h.party.members[0]
        self.assertIsNone(self.start(h, s))
        h.party.leave()
        h.party.host(0, 1, upnp=False, public_ip=None)
        self.port = h.party.port
        self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        h.party.start()
        h.party._from_member(old, {"ended": {"why": "late"}})
        self.assertEqual((h.ends, h.party.state()["role"]), ([], "online"))

    def test_slow_drip_is_closed(self):
        h = self.hosted()
        h.party.hello_within = 0.6
        s = self.raw(hello=False)
        end, open_ = time.time() + 3, True
        while open_ and time.time() < end:
            try:
                s.sendall(b" ")
                time.sleep(0.1)
            except OSError:
                open_ = False
        self.assertFalse(open_)

    def test_silent_connections_do_not_keep_friends_out(self):
        h = self.hosted()
        silent = [self.raw(hello=False) for _ in range(rp.MAX_WAITING + 10)]
        self.assertTrue(self.closed(silent[0]))  # the oldest makes room
        self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))

    def test_accept_survives_an_error(self):
        real, failed = socket.create_server, []

        class Flaky(socket.socket):
            def accept(self):
                if not failed:
                    failed.append(1)
                    raise OSError(24, "Too many open files")
                return super().accept()

        def server(*a, **kw):
            s = real(*a, **kw)
            return Flaky(s.family, s.type, s.proto, s.detach())
        with mock.patch.object(rp.socket, "create_server", server):
            h = self.hosted()
        self.assertTrue(wait(lambda: failed))
        self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))

    def test_reasons_from_peers_are_short_plain_text(self):
        h = self.hosted()
        s = self.raw()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        self.assertIsNone(self.start(h, s))
        s.sendall(json.dumps({"ended": {"why": "a\0b\n\x1b[2J\ud800" + "x" * 5000}}).encode() + b"\n")
        self.assertTrue(wait(lambda: h.ends))
        self.assertLess(len(h.ends[0]), 300)
        self.assertTrue(h.ends[0].isprintable(), ascii(h.ends[0]))

    def test_flood_removes_the_sender(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        s = self.raw()
        self.assertTrue(wait(lambda: len(h.members()) == 3))
        try:
            s.sendall(b'{"players": 1}\n{"players": 2}\n' * 2000)
        except OSError:
            pass
        self.assertTrue(wait(lambda: h.members() == ["Host", "Computer 2"]))
        self.assertEqual(a.party.state()["role"], "member")

    def test_member_that_stops_reading_does_not_hold_the_others(self):
        with tempfile.TemporaryDirectory() as td:
            card = Path(td, "card.ps2"); card.write_bytes(os.urandom(8 << 20))  # does not compress: more than the socket buffers
            h = self.hosted(card=card)
            h.party.silent_after = 3.0
            s = self.raw(receive_buffer=64 << 10)  # reads no more after it was asked how many play there
            self.assertTrue(wait(lambda: len(h.members()) == 2))
            a = self.joined()
            self.assertTrue(wait(lambda: len(h.members()) == 3))
            store = zlib.compress
            with mock.patch.object(rp.zlib, "compress", lambda data, level: store(data, 0)):  # quick: the waiting is what is measured
                t = time.time()
                self.assertIsNone(self.start(h, s))
                h.party.state()
                self.assertLess(time.time() - t, 2.8)
            self.assertTrue(wait(lambda: a.starts))
            self.assertTrue(wait(lambda: a.ends and len(h.members()) == 2, 12))

    def test_one_that_does_not_say_how_many_play_is_removed(self):
        """It answers the pings, so nothing else would remove it, and nobody could ever play."""
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        s = self.raw()
        self.assertTrue(wait(lambda: len(h.members()) == 3))

        def pongs():
            line = ro.Line(s)
            try:
                while msg := line.recv(timeout=5):
                    if "ping" in msg:
                        s.sendall(json.dumps({"pong": msg["ping"]}).encode() + b'\n{"counted": 999, "players": 1}\n')
            except (ro.MeetingError, OSError):
                pass
        threading.Thread(target=pongs, daemon=True).start()
        began = time.monotonic()
        self.assertIn("Computer 3 did not answer", h.party.start())
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual((h.members(), h.starts, a.starts), (["Host", "Computer 2"], [], []))
        self.assertIsNone(h.party.start())
        self.assertTrue(wait(lambda: a.starts))

    def test_someone_who_came_later_does_not_end_the_game(self):
        h = self.hosted()
        a = self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        h.party.start()
        self.assertTrue(wait(lambda: a.starts))
        s = self.raw(b'{"ended": {"why": "me"}}\n')
        self.assertTrue(wait(lambda: len(h.members()) == 3))
        s.sendall(b'{"bye": 1}\n')
        self.assertTrue(wait(lambda: len(h.members()) == 2))
        time.sleep(0.2)
        self.assertEqual((h.ends, a.ends, h.party.state()["role"]), ([], [], "online"))

    def test_host_again_on_the_same_port(self):
        h = self.hosted()
        for _ in range(3):
            h.party.leave()
            h.party.host(self.port, 1, upnp=False)
            self.assertEqual(h.party.state()["role"], "host", h.party.state()["status"])
        self.joined()
        self.assertTrue(wait(lambda: len(h.members()) == 2))


class HostileHost(unittest.TestCase):
    """What a host (or something else that answers at the address) sends to a computer that joins."""

    def setUp(self):
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.srv.close)
        self.c = Computer()
        self.addCleanup(self.c.party.leave)

    def answer(self, *messages):
        self.c.party.join(f"127.0.0.1:{self.srv.getsockname()[1]}", 1)
        conn, _ = self.srv.accept()
        self.addCleanup(conn.close)
        for m in messages:
            conn.sendall((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n")
        return conn

    WELCOME = {"welcome": {"index": 2}}
    START = dict(token=1, delay=2, rtc=1, owners="0,1,-,-", computers=2, port=5000, peer=1)

    def test_bad_starts_are_refused(self):
        bomb = base64.b64encode(zlib.compress(bytes(200 << 20), 9)).decode()
        for bad in (dict(token="1\0"), dict(rtc="x"), dict(rtc=1e999), dict(owners="0,1\0"), dict(owners=[0, 1]), dict(delay=99), dict(peer=2),
                    dict(computers=9), dict(port=0), dict(owners="0,0,-,-"), dict(card="!"), dict(card=bomb), dict(card=[1])):
            with self.subTest(bad=str(bad)[:60]):
                card = bad.get("card")
                self.answer(self.WELCOME, {"start": dict(self.START, **bad), "card": card})
                self.assertTrue(wait(lambda: self.c.party.state()["role"] == "none"))
                self.assertIn("unreadable", self.c.party.state()["status"])
                self.assertEqual(self.c.starts, [])

    def test_bad_rosters_are_refused(self):
        for bad in (3, [3], [{}], [{"name": "a", "players": "x", "rtt": 1, "ports": [1]}], [{"name": "a", "players": 1, "rtt": 1e999, "ports": 5}]):
            with self.subTest(bad=bad):
                self.answer(self.WELCOME, {"roster": bad})
                self.assertTrue(wait(lambda: self.c.party.state()["role"] == "none"))
                self.assertIn("unreadable", self.c.party.state()["status"])

    def test_deep_nesting_ends_the_join(self):
        self.answer(b"[" * 200000)
        self.assertTrue(wait(lambda: self.c.party.state()["role"] == "none"))

    def test_host_that_never_answers(self):
        self.answer()
        self.assertTrue(wait(lambda: self.c.party.state()["role"] == "none"))
        self.assertIn("did not answer", self.c.party.state()["status"])

    def test_addresses_that_cannot_be(self):
        for bad in ("127.0.0.1:70000", "127.0.0.1:0100000", "127.0.0.1:", "127.0.0.1:x", "[::1", "[::1]7", "a..b:5", "1.2.3.4:-1", "."):
            with self.subTest(bad=bad):
                self.c.party.join(bad, 1)
                self.assertTrue(wait(lambda: self.c.party.state()["role"] == "none"))
                self.assertIn("not an address", self.c.party.state()["status"])

    def test_leaving_while_joining(self):
        real, go = socket.create_connection, threading.Event()

        def slow(*a, **kw):
            go.wait(5)
            return real(*a, **kw)
        with mock.patch.object(rp.socket, "create_connection", slow):
            self.c.party.join(f"127.0.0.1:{self.srv.getsockname()[1]}", 1)
            time.sleep(0.05)
            self.c.party.leave()
            go.set()
            conn, _ = self.srv.accept()
        self.addCleanup(conn.close)
        conn.settimeout(2)
        self.assertEqual(conn.recv(100), b"")  # closed without a word
        self.assertEqual(self.c.party.state()["role"], "none")


class RouterAnswers(unittest.TestCase):
    """Whatever the router or --public-ip says, the host gets a code for the local network."""

    def test_odd_internet_addresses(self):
        for found in ("", "unknown", "0.0.0.0", "2001:4860:4860::8888", "192.168.0.2", None):
            with self.subTest(found=found):
                c = Computer()
                self.addCleanup(c.party.leave)
                with mock.patch.object(rp.restreet_lobby, "open_port", lambda *a, **k: (mock.Mock(), found)):
                    c.party.host(0, 1)
                    self.assertTrue(wait(lambda: c.party.state()["code_local"], 2))
                self.assertEqual(c.party.state()["code_internet"], "")
                self.assertIn("internet", c.party.state()["status"])


if __name__ == "__main__":
    unittest.main()
