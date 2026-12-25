#!/usr/bin/env python3
"""Runs menu tests in the real game, without a window: opens screens, presses buttons, reads the screens' own variables, takes pictures.

  ./restreet sdk menu test FILE.menu --out DIR [MOD ...]
  ./restreet sdk menu preview SCREEN --out DIR [MOD ...]       one screen, opened without going through the others

A test is a text file with one step a line; docs/menus.md (Testing) lists them. The game gets a card and folders of its own, never the
player's. What answers `expect`, `value` and `go` is a few lines put into the screen manager (CommonComponents) of the test's own layer.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(TOOLS), str(TOOLS / "apt")]
import aptfile as A  # noqa: E402
import disc_layer  # noqa: E402
import paths  # noqa: E402
from actionscript import compile_script  # noqa: E402
from archive import Archive  # noqa: E402

# From boot to the main menu with a new card: the title, no autosave, no save.
TO_MAIN = ["wait 1000", "press start 12", "wait 380", "press cross 12", "wait 380", "press cross 12", "screen f_MAIN_0100"]
ANSWERS = "setSubSection"
PROBE = """
function modProbeFrame() {
  ask = "0";
  command("mod?sub=probe", this);
  if (ask == "get") {
    var probed = this;
    for (var i = 0; i < Number(steps); i++) {
      probed = probed[this["step" + i]];
    }
    command("mod?sub=probe&value=" + probed, this);
  }
  if (ask == "go") {
    setContext = context;
    GoToScreen(section, sub, background, 1);
  }
}
onEnterFrame = modProbeFrame;
"""


def add_probe(archive: Archive) -> None:
    s = archive.read("CommonComponents")
    # behind the action that defines the screen manager's functions
    for items in s.movie.frames[:1]:
        at = next(k for k, i in enumerate(items) if isinstance(i, A.Action) and any(x.name.startswith("function") and x.value == "GoToScreen" for x in i.code))
        items.insert(at + 1, A.Action(compile_script(s.movie, PROBE)))
    archive.put(s)


def layer(base: Path, out: Path, folders, probe=True) -> tuple[list[Path], Path | None]:
    """The layer a test plays: the play layer with the mods and the probe. Returns the patches files to give the game, and who owns what in the save."""
    import data_layout, restreet_mods
    keys = None
    patches = [base / "fe-table.patches"]
    if folders:
        merged = []
        report = restreet_mods.build(base, paths.HOME / "mods", out.with_name("mods"), selected=folders, packs_out=merged)
        keys = out.with_name("save-keys.txt")
        data_layout.save_keys(keys, report.get("ids", {}), {p["key"]: p["version"] for p in merged}, report.get("saved", {}))
        for w in report.get("warnings", []): print(f"warning  {w}", file=sys.stderr)
        play, base = base, out.with_name("mods")
        if report.get("radios"):  # as restreet_play does, in the test's own folder
            import restreet_play
            (out.parent / "layers").mkdir()
            (out.parent / "layers" / "play").symlink_to(play, target_is_directory=True)
            patches[0] = restreet_play.radio_screen(paths.DISC, out.parent, base, report["radios"])
        if (base / "layer.patches").is_file(): patches.append(base / "layer.patches")
    view = disc_layer.Layer(base)
    if probe:
        for which in ("FE", "IG"):
            a = Archive(view, which)
            add_probe(a); a.save()
    view.write(out)
    extra = out / "test.patches"
    extra.write_text("\n".join(view.patches() + view.boot_patches()) + "\n")
    return [*patches, extra], keys


def failure_reason(text, code, steps, captured, log):
    failed = re.search(r"\[menu-test\] FAIL (.*)", text)
    if failed: return failed[1] or "menu test failed"
    if "[menu-test] PASS" not in text:
        return f"the game ended before the test did (exit {code}); read {log}"
    if code: return f"the game exited with code {code}; read {log}"
    requested = Counter(words[1] for words in map(str.split, steps) if len(words) >= 2 and words[0] == "shot")
    missing = requested - Counter(captured)
    if missing: return f"no picture was captured for {', '.join(missing)}; read {log}"
    return ""


def run(steps, out: Path, folders=(), frames=40000, renderer="gpu", env=(), scale="1", timeout=900, card=None) -> dict:
    """Plays the steps and returns {"ok", "why", "values", "shots", "screens", "log"}. card: a memory card file to use and keep, made when it is
    not there; without one the test has a new card that goes with it."""
    import restreet_play, sdk
    from PIL import Image
    base, out = sdk.play_layer(), Path(out).resolve()
    if not paths.EXE.is_file(): raise ValueError("Run ./restreet setup GAME.iso first.")
    if card is not None:
        card = Path(card).resolve()
        if card.is_relative_to(paths.HOME.resolve()): raise ValueError(f"{card} is in ReStreet's own folder, where your saves are: a test plays on the card. Copy it elsewhere")
        card.parent.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    # a screen of a mod that opened must still answer: one whose script stopped the menus leaves the picture before it, and nothing else shows it
    steps = [x for s in steps for x in ([s, f"value {ANSWERS}"] if re.match(r"screen f_X", s.strip()) else [s])]
    with tempfile.TemporaryDirectory(dir=paths.HOME) as tmp:
        tmp = Path(tmp)
        patches, keys = layer(base, tmp / "layer", folders)
        for d in ("game", "frames"): (tmp / d).mkdir()
        (tmp / "steps").write_text("\n".join(steps) + "\n", encoding="utf-8")
        cmd = [str(paths.EXE), str(next(paths.DISC.rglob("SLES_537.97"))), "--disc", str(tmp / "layer"), "--memcard", str(card or tmp / "card.ps2"),
               "--game-dir", str(tmp / "game"), "--no-record", "--frames", str(frames), "--frames-dir", str(tmp / "frames"), "--frame-every", "1000000"]
        for p in patches: cmd += ["--patches", str(p)]
        for d in ("ee-live", "vu-live"): (paths.HOME / "live" / d).mkdir(parents=True, exist_ok=True)
        e = {k: v for k, v in os.environ.items() if not k.startswith(("PS2_", "FS2_"))}
        e.update(restreet_play.RUNTIME_ENV, PS2_SCALE=scale, PS2_SCENE="0", PS2_SKIP_INTRO="1", PS2_MENU_LOG="1", PS2_MENU_SCRIPT=str(tmp / "steps"),
                 PS2_EE_LIVE=str(paths.HOME / "live/ee-live"), PS2_VU_LIVE=str(paths.HOME / "live/vu-live"))
        if keys: e["PS2_SAVE_KEYS"] = str(keys)
        if renderer == "gpu": e.update(restreet_play.GPU_RENDERER_ENV)
        e.update(kv.split("=", 1) for kv in env)
        with (out / "game.log").open("w") as log:
            try: code = subprocess.run(cmd, env=e, cwd=paths.EXE.parent, stdout=log, stderr=log, timeout=timeout).returncode
            except subprocess.TimeoutExpired: code = 124
        text = (out / "game.log").read_text(errors="replace")
        shots = {}
        # A logged shot schedules a capture. Only a frame from this run confirms it.
        captured = []
        for name, frame in re.findall(r"\[menu-test\] shot ([A-Za-z0-9_-]+) frame (\d+)", text):
            p = tmp / "frames" / f"frame_{int(frame):05d}.ppm"
            if not p.is_file(): continue
            with Image.open(p) as picture:
                picture.save(out / f"{name}.png")
            shots[name] = str(out / f"{name}.png")
            captured.append(name)
        if shots:
            pictures = [Image.open(p).resize((480, 360)) for p in shots.values()]
            im = Image.new("RGB", (480 * min(4, len(pictures)), 360 * ((len(pictures) + 3) // 4)))
            for k, p in enumerate(pictures): im.paste(p, (k % 4 * 480, k // 4 * 360))
            im.save(out / "sheet.png")
    why = failure_reason(text, code, steps, captured, out / "game.log")
    result = {"ok": not why, "why": why, "values": {k: v for k, v in re.findall(r"\[menu-test\] value (\S+) = (.*)", text) if k != ANSWERS}, "shots": shots,
              "screens": re.findall(r"\[menu\] frame \d+ screen (\S+)", text), "log": str(out / "game.log")}
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def read_steps(path: Path) -> list[str]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for n, l in enumerate(lines, 1):  # the name becomes a file in the output folder
        if l.split()[:1] == ["shot"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", l.strip()[4:].strip()):
            raise ValueError(f"{path} line {n}: a picture's name is letters, digits, - and _: shot menu")
    return [x for l in lines for x in (TO_MAIN if l.strip() == "main menu" else [l])]
