"""The meeting before an online game (tools/restreet_online.py): two and three computers on 127.0.0.1, refusals."""
import queue
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import restreet_online as ro  # noqa: E402


def free_port():
    with socket.create_server(("", 0)) as s:
        return s.getsockname()[1]


def run_host(port, computers, players, game, card, out, say, **kw):
    try:
        out["host"] = ro.host_meeting(port, computers, players, game, "e1", card, say=say, accept_timeout=20, **kw)
    except Exception as e:  # noqa: BLE001
        out["host"] = e


class Meeting(unittest.TestCase):
    def meet(self, computers, players, joiners, game="g", card=None, delay=None):
        port = free_port()  # not a fixed one: another run of these tests may be going on
        said = queue.Queue()  # the host says when it listens and when it has answered each computer
        out, threads = {}, []
        h = threading.Thread(target=run_host, args=(port, computers, players, "g", card, out, said.put), kwargs={"delay": delay})
        h.start()
        said.get(timeout=20)
        for i, (jp, jg) in enumerate(joiners):
            def j(i=i, jp=jp, jg=jg):
                try:
                    out[i] = ro.join_meeting(f"127.0.0.1:{port}", jp, jg, "e2", say=lambda t: None, timeout=20)
                except Exception as e:  # noqa: BLE001
                    out[i] = e
            t = threading.Thread(target=j); t.start(); threads.append(t); said.get(timeout=20)  # in this order
        for t in threads: t.join(25)
        h.join(25)
        return out

    def test_two_computers_get_the_same_start_and_card(self):
        with tempfile.TemporaryDirectory() as td:
            card = Path(td, "card.ps2"); card.write_bytes(bytes(range(256)) * 4000)
            out = self.meet(2, 1, [(1, "g")], card=card)
        h, c = out["host"], out[0]
        self.assertEqual(h["env"]["PS2_NET_ROLE"], "host"); self.assertEqual(c["env"]["PS2_NET_ROLE"], "join")
        for k in ("PS2_NET_TOKEN", "PS2_NET_DELAY", "PS2_NET_OWNERS", "PS2_NET_PEERS", "PS2_NET_PORT"):
            self.assertEqual(h["env"][k], c["env"][k])
        self.assertEqual(h["env"]["PS2_NET_OWNERS"], "0,1,-,-")
        self.assertEqual(c["env"]["PS2_NET_PEER"], "1"); self.assertEqual(c["env"]["PS2_NET_ADDRESS"], "127.0.0.1")
        self.assertEqual(h["rtc"], c["rtc"]); self.assertEqual(h["card"], c["card"]); self.assertEqual(len(c["card"]), 1024000)
        # loopback: the smallest delay, 2. A busy CI machine (macOS: 3 cores for the whole suite) can answer one ping late enough for 3;
        # choose_delay's exact steps are checked in test_addresses_and_delay
        self.assertIn(int(h["env"]["PS2_NET_DELAY"]), (2, 3))

    def test_three_computers_and_ports(self):
        out = self.meet(3, 2, [(1, "g"), (1, "g")], delay=5)
        self.assertEqual(out["host"]["env"]["PS2_NET_OWNERS"], "0,0,1,2")
        self.assertEqual([out[i]["env"]["PS2_NET_PEER"] for i in (0, 1)], ["1", "2"])
        self.assertEqual(out[1]["env"]["PS2_NET_DELAY"], "5")
        self.assertIsNone(out[0]["card"])

    def test_other_game_files_are_refused_then_a_good_one_joins(self):
        out = self.meet(2, 1, [(1, "other"), (1, "g")])
        self.assertIsInstance(out[0], ro.MeetingError); self.assertIn("same disc", str(out[0]))
        self.assertEqual(out[1]["env"]["PS2_NET_PEER"], "1")

    def test_too_many_players_is_refused(self):
        out = self.meet(2, 2, [(3, "g"), (2, "g")])
        self.assertIn("port", str(out[0])); self.assertEqual(out["host"]["env"]["PS2_NET_OWNERS"], "0,0,1,1")

    def test_addresses_and_delay(self):
        self.assertEqual(ro.split_address("example.org"), ("example.org", ro.DEFAULT_PORT))
        self.assertEqual(ro.split_address("10.0.0.2:5000"), ("10.0.0.2", 5000))
        self.assertEqual(ro.split_address("[::1]:7"), ("::1", 7))
        self.assertEqual(ro.split_address("[fe80::1]"), ("fe80::1", ro.DEFAULT_PORT))
        self.assertEqual([ro.choose_delay(r) for r in (1, 30, 60, 500)], [2, 4, 6, 12])

    def test_simulated_networks_match_the_engine(self):
        import re
        src = (Path(__file__).resolve().parent.parent / "engine/runtime/src/netplay.cpp").read_text()
        engine = {m[0]: (int(m[1]), int(m[2])) for m in re.findall(r'\{"([a-z-]+)", (\d+), (\d+), \d+, \d+, \d+\}', src)}
        self.assertEqual(engine, ro.TEST_PROFILES)
        self.assertEqual(ro.simulated_rtt_ms({"PS2_NET_TEST_PROFILE": "mobile"}), 160)
        self.assertEqual(ro.simulated_rtt_ms({"PS2_NET_TEST_LAG_MS": "20"}), 40)
        self.assertEqual(ro.simulated_rtt_ms({}), 0)

    def test_game_identity_ignores_pictures(self):
        with tempfile.TemporaryDirectory() as td:
            elf, layer = Path(td, "elf"), Path(td, "layer"); elf.write_bytes(b"x"); (layer / "textures").mkdir(parents=True)
            (layer / "FE.VIV").write_bytes(b"a"); a = ro.game_identity(elf, layer)
            (layer / "textures" / "t.png").write_bytes(b"p"); (layer / "stamp").write_text("s")
            self.assertEqual(ro.game_identity(elf, layer), a)
            (layer / "FE.VIV").write_bytes(b"b"); self.assertNotEqual(ro.game_identity(elf, layer), a)


if __name__ == "__main__":
    unittest.main()
