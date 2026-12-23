#!/usr/bin/env python3
"""Controller names and player seats (engine/host/controllers.hpp)."""
import shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / "engine" / "host"
TEST = r'''
#include "controllers.hpp"
#include <cstdio>
#include <cstdlib>
using namespace controllers;
#define CHECK(x) do { if (!(x)) { std::printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    CHECK(identify(0x054C, 0x0CE6, 0, "x").name == "PS5 DualSense");
    CHECK(identify(0x054C, 0x09CC, 0, "x").name == "PS4 DualShock 4");
    CHECK(identify(0x057E, 0x2009, 0, "x").name == "Switch Pro");
    CHECK(identify(0x057E, 0x2069, 0, "x").name == "Switch 2 Pro" && identify(0x057E, 0x2069, 0, "x").family == Family::nintendo);
    CHECK(identify(0x045E, 0x0B13, 0, "x").name == "Xbox Series X|S");
    CHECK(identify(0x1234, 1, 7, "Clone").family == Family::playstation);
    CHECK(identify(0x1234, 1, 0, "My Pad").name == "My Pad" && identify(0x1234, 1, 0, "").name == "Controller");
    CHECK(std::string(bottom_button(Family::nintendo)) == "B" && std::string(bottom_button(Family::playstation)) == "Cross");
    CHECK(steam_virtual(0x28de, 0x11ff) && !steam_virtual(0x28de, 0x1205) && !steam_virtual(0x045e, 0x028e));
    for (bool steam : {false, true}) {
        CHECK(accepts(Source::automatic, steam, steam) && !accepts(Source::automatic, steam, !steam));
        CHECK(accepts(input_source("steam"), steam, true) && !accepts(input_source("steam"), steam, false));
        CHECK(accepts(input_source("direct"), steam, false) && !accepts(input_source("direct"), steam, true));
        CHECK(accepts(input_source("mixed"), steam, true) && accepts(input_source("mixed"), steam, false));
    }
    Seats s;
    CHECK(s.add(10, "a") == 0 && s.add(11, "b") == 1 && s.add(12, "c") == 2 && s.add(13, "d") == 3 && s.add(14, "e") == -1);
    CHECK(s.text().empty());                       // nothing is remembered before a player chooses
    CHECK(s.move(10, 1) && s.player(10) == 1 && s.player(11) == 0 && !s.move(11, -1) && !s.move(13, 1));
    CHECK(!s.join(14) && s.leave(12) && s.join(14) && s.player(14) == 2 && s.player(12) == -1 && !s.move(12, 1));
    Seats again;
    again.read(s.text());
    CHECK(again.add(1, "d") == 3 && again.add(2, "new") == 0 && again.add(3, "a") == 1 && again.add(4, "b") == 2);  // b's seat is taken
    again.remove(1);
    CHECK(again.at(3) == -1 && again.add(9, "d") == 3);   // plugged in again: the same seat
    Seats two;                                      // two of the same controller without serial numbers
    two.read("player1 = same\nplayer2 = same\r\nplayer9 = x\nrubbish\n");
    CHECK(two.add(1, "same") == 0 && two.add(2, "same") == 1);
    Seats wireless;
    wireless.read("player2 = 054c:09cc 02-AA-BB-CC-DD-EE\r\n");
    CHECK(wireless.add(20, "054c:09cc 02:aa:bb:cc:dd:ee") == 1);
    CHECK(wireless.add(20, "duplicate") == 1 && wireless.devices().size() == 1);
    CHECK(wireless.add(21, "054c:09cc 02-AA-BB-CC-DD-FF") == 0);
    CHECK(device_key("054c:09cc ZZ-AA-BB-CC-DD-EE") == "054c:09cc ZZ-AA-BB-CC-DD-EE");
    CHECK(device_key("045e:028e Case-A") == "045e:028e Case-A");
    Seats wake;
    CHECK(wake.add(1, "deck") == 0 && wake.add(2, "external") == 1);
    wake.remove(1);
    wake.remove(2);
    CHECK(wake.add(3, "external") == 1 && wake.add(4, "deck") == 0 && wake.text().empty());
    wake.remove(4);
    CHECK(wake.add(5, "guest") == 0 && wake.add(6, "deck") == 2 && wake.player(3) == 1);
    Seats keyboard;
    CHECK(keyboard.read("keyboard = 4\n") == 3);
    keyboard.limit = 2;
    CHECK(keyboard.read("keyboard = 0\r\n") == -1);
    CHECK(keyboard.read("# keyboard = 0\nkeyboard = 2 \t\r\n") == 1);
    for (const char *line : {"keyboard = ", "keyboard = x", "keyboard = -1", "keyboard = 3", "keyboard = 0bad",
                             "keyboard = 00", "keyboard = 999999999999999999999", "player1 = keyboard = 0", "keyboard = \n0"})
        CHECK(keyboard.read(line) == 0);
    keyboard.first = 1;
    CHECK(keyboard.read("keyboard = 0\n") == 0 && keyboard.read("keyboard = 2\n") == 0);
    CHECK(keyboard.add(1, "a") == 1 && keyboard.add(2, "b") == -1 && keyboard.join(2) && keyboard.player(2) == 0);
    return 0;
}
'''

@unittest.skipIf(sys.platform == "win32" or not shutil.which("clang++"), "needs clang++ for this computer (the engine job builds it on Linux)")
class Controllers(unittest.TestCase):
    def test_names_and_seats(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "t.cpp").write_text(TEST)
            subprocess.run(["clang++", "-std=c++20", "-Wall", "-Werror", f"-I{HOST}", f"{td}/t.cpp", "-o", f"{td}/t"], check=True)
            r = subprocess.run([f"{td}/t"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)

if __name__ == "__main__":
    unittest.main()
