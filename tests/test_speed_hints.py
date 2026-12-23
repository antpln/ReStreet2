"""./restreet doctor: the settings of this computer that hold the game back (tools/speed_hints.py), read from a made-up /sys."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plain_tests  # noqa: E402
import speed_hints  # noqa: E402


def put(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_nothing_known_says_nothing(tmp_path):
    assert speed_hints.hints(tmp_path) == []


def test_xe_power_saving_profile(tmp_path):
    prof = "sys/class/drm/card0/device/tile0/gt0/freq0/power_profile"
    put(tmp_path, prof, "base    [power_saving]\n")
    put(tmp_path, "sys/class/drm/card0/device/tile0/gt1/freq0/power_profile", "[base]    power_saving\n")
    h = speed_hints.hints(tmp_path)
    assert len(h) == 1
    assert "power_saving" in h[0].what and "/sys/class/drm/card0/device/tile0/gt0/freq0/power_profile" in h[0].fix
    assert h[0].fix.startswith("echo base | sudo tee ")


def test_xe_base_profile_is_fine(tmp_path):
    put(tmp_path, "sys/class/drm/card0/device/tile0/gt0/freq0/power_profile", "[base]    power_saving\n")
    assert speed_hints.hints(tmp_path) == []


def test_energy_preference_and_platform_profile(tmp_path):
    put(tmp_path, "sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "power\n")
    put(tmp_path, "sys/firmware/acpi/platform_profile", "low-power\n")
    whats = " ".join(h.what for h in speed_hints.hints(tmp_path))
    assert "energy" in whats and "low-power" in whats


def test_balanced_settings_are_fine(tmp_path):
    put(tmp_path, "sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "balance_performance\n")
    put(tmp_path, "sys/firmware/acpi/platform_profile", "balanced\n")
    assert speed_hints.hints(tmp_path) == []


def test_on_battery(tmp_path):
    put(tmp_path, "sys/class/power_supply/ADP1/type", "Mains\n")
    put(tmp_path, "sys/class/power_supply/ADP1/online", "0\n")
    put(tmp_path, "sys/class/power_supply/BAT1/type", "Battery\n")
    assert any("battery" in h.what for h in speed_hints.hints(tmp_path))
    put(tmp_path, "sys/class/power_supply/ADP1/online", "1\n")
    assert speed_hints.hints(tmp_path) == []


def test_report_lines(tmp_path):
    put(tmp_path, "sys/firmware/acpi/platform_profile", "quiet\n")
    text = speed_hints.report(tmp_path)
    assert text.startswith("Speed:") and "quiet" in text
    assert speed_hints.report(tmp_path / "none") == ""


Functions = plain_tests.case(globals())
