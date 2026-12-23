"""Settings of this computer that hold the game back, read from /sys (Linux). ./restreet doctor and ./restreet bench print them.

Nothing here changes a setting: each hint says what was found, why it matters and the command that changes it.

The one that matters most on Intel laptops with the xe driver: the GPU's power profile. With "power_saving" the driver keeps the graphics clock
near 1,150 MHz under the game's load instead of 1,800 (measured on a Core Ultra 7 155H, 2026-12-05: 71 % of the low-clock samples had no
throttle reason). Under it the GPU renderer measured about 56 frames a second at 3x with the GPU about 95 % busy; the gain from "base" was not
measured (changing it needs root).
"""
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Hint:
    what: str
    why: str
    fix: str


def _read(p):
    try:
        return p.read_text().strip()
    except OSError:
        return None


def _chosen(text):
    """The [selected] word of a sysfs choice list."""
    m = re.search(r"\[([^\]]+)\]", text or "")
    return m.group(1) if m else (text or "").strip()


def hints(root=Path("/")):
    root = Path(root)
    out = []
    for prof in sorted(root.glob("sys/class/drm/card*/device/tile*/gt*/freq0/power_profile")):
        text = _read(prof)
        if text and _chosen(text) == "power_saving":
            path = "/" + prof.relative_to(root).as_posix()
            out.append(Hint("the GPU's power profile is power_saving",
                            "the xe driver then keeps the graphics clock low under load (about 1,150 MHz instead of 1,800 on a Core Ultra 7 155H), "
                            "where the GPU renderer at 3x ran at about 56 frames a second",
                            f"echo base | sudo tee {path}"))
            break  # one line is enough: the render tile (gt0) is the one that counts
    epp = _read(root / "sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference")
    if epp in ("power", "balance_power"):
        out.append(Hint(f"the processor's energy preference is {epp}",
                        "the cores run at lower clocks; the game needs about one core at full speed",
                        "powerprofilesctl set balanced (or performance)"))
    plat = _read(root / "sys/firmware/acpi/platform_profile")
    if plat in ("low-power", "quiet", "cool"):
        out.append(Hint(f"the platform profile is {plat}",
                        "the firmware limits the power of the processor and the GPU",
                        "powerprofilesctl set balanced (or performance)"))
    mains = [p for p in root.glob("sys/class/power_supply/*") if _read(p / "type") == "Mains"]
    if mains and all(_read(p / "online") == "0" for p in mains):
        out.append(Hint("the computer is on battery", "laptops lower their clocks on battery", "plug it in for the best frame rate"))
    return out


def report(root=Path("/")):
    """Lines for ./restreet doctor, or "" when nothing was found."""
    h = hints(root)
    if not h:
        return ""
    return "\n".join(["Speed: settings that hold the game back here (nothing was changed)"] +
                     [f"  - {x.what}: {x.why}.\n      {x.fix}" for x in h])


if __name__ == "__main__":
    print(report() or "Speed: nothing found that holds the game back.")
