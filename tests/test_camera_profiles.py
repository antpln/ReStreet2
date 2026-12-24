"""Per-venue profile settings, including the C++ loader hook, without any disc content."""

import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mod_camera
import mod_content
import stadium_model


class Profiles(unittest.TestCase):
    def test_profile_precedence(self):
        params = mod_content.tracking_camera({
            "side": {"pitch": 24, "distance": 10.5, "fov": 45},
            "LargeSideCameraGame": {"distance_scale": 1.1},
            "end": {"distance_scale": 1.25},
            "EndCameraGame": {"distance": 14, "pitch": 0},
            "CloseEndCameraGame": {"fov": 40},
        })
        self.assertEqual(params, (3, 10.5 * stadium_model.INCHES, math.radians(24), mod_camera.game_fov(45),
                                  -1.1, math.radians(24), mod_camera.game_fov(45),
                                  14 * stadium_model.INCHES, 0, 0, -1.25, -1, 0,
                                  -1.25, -1, mod_camera.game_fov(40)))

    def test_bad_settings(self):
        for config in [{}, {"large": {"distance": 10}}, {"side": {}}, {"end": None},
                       {"side": {"distance": 10, "distance_scale": 1}}, {"side": {"distance": 0}},
                       {"end": {"fov": 179}}, {"side": {"pitch": True}}, {"end": {"pitch": float("nan")}}]:
            with self.subTest(config=config), self.assertRaises(ValueError):
                mod_content.tracking_camera(config)

    @unittest.skipUnless(sys.platform != "win32" and shutil.which("clang++"), "requires clang++")
    def test_native_loader(self):
        rows = mod_content.camera_patches({
            101: mod_content.tracking_camera({"end": {"distance_scale": 1.5, "pitch": 30, "fov": 40}}),
            102: mod_content.tracking_camera({"EndCameraGame": {"distance": 12.7}}),
        })
        writes = []
        for line in rows:
            _, address, _, word = line.split()
            writes.append(f"st32(0x{address}, 0x{word});")
        source = r"""
#include <bit>
#include <cassert>
#include <cstdint>
#include <initializer_list>
namespace gen {
unsigned words[0x90000/4];
unsigned ld32(unsigned a) { return words[a/4]; }
void st32(unsigned a, unsigned v) { words[a/4] = v; }
void st8(unsigned, unsigned char) {}
unsigned ld16(unsigned) { return 0; }
unsigned ld8(unsigned) { return 0; }
#include "hooks.inc"
}
using namespace gen;
float value(unsigned at) { return std::bit_cast<float>(ld32(at)); }
void setup(unsigned id) {
    st32(0x8f004, id);
    st32(0x1000, PROFILE);
    st32(0x11f0, std::bit_cast<unsigned>(-400.f));
    st32(0x11f4, 0);
    st32(0x10e0, 0);
    st32(0x1214, 1);
    st32(0x1218, 0x2000);
    st32(0x121c, 1);
    st32(0x20a8, 2);
    st32(0x2008, 0x11f0);
    st32(0x200c, std::bit_cast<unsigned>(-200.f));
    st32(0x2010, 0x11f8);
    st32(0x2014, 0);
}
int main() {
    WRITES
    setup(101);
    stadium_tracking(0x1000);
    assert(value(0x11f0) == -600 && value(0x200c) == -300);
    assert(value(0x11f4) > .52 && value(0x11f4) == value(0x2014));
    assert(value(0x10e0) > .90 && value(0x10e0) == value(0x10e4));
    setup(102);
    stadium_tracking(0x1000);
    assert(value(0x11f0) > -500.01 && value(0x11f0) < -499.99);
    assert(value(0x200c) * 2 == value(0x11f0));
    assert(value(0x11f4) == 0 && value(0x10e0) == 0);
    setup(2);
    stadium_tracking(0x1000);
    assert(value(0x11f0) == -400 && value(0x200c) == -200);
    setup(101);
    st32(0x1000, 0);
    stadium_tracking(0x1000);
    assert(value(0x11f0) == -400);
}
"""
        source = source.replace("WRITES", "\n".join(writes)).replace("PROFILE", hex(mod_camera.key("EndCameraGame")))
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "test"
            subprocess.run(["clang++", "-std=c++20", "-I", ROOT / "game", "-x", "c++", "-", "-o", exe],
                           input=source, text=True, check=True)
            subprocess.run([exe], cwd=tmp, check=True)
