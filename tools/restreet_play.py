#!/usr/bin/env python3
"""ReStreet launcher: prepare once, then play.

On every start it makes sure, in DATA_DIR (default: the data folder of tools/paths.py):
  1. layers/  two FE.VIV override layers built from the player's extracted disc
       setup: Options list without Save / Load and save prompts (options_list_autosave.py)
       play:  the same, plus PAL60 applied whenever the main menu loads (main_menu_applies_pal60.py)
     (rebuilt only when the disc manifest or an edit script changes);
  2. card.ps2  the save card, created unattended by tools/restreet_first_run.py on first launch
     (autosave profile, widescreen on), so the game never shows save prompts;
  3. live/    code compiled on the fly, prepared by tools/restreet_warm_up.py on the first launch and after a
     runtime update, so the first match does not stop for it (skip with --no-warm-up);
  4. keys.ini  created by the runtime; on the first launch PS2_SCALE=2 makes 2x the stored default.
     (--dump-textures records the textures of this session in DATA_DIR/texture-dump, without texture packs;
     tools/restreet_remaster.py turns that and the disc into the pack mods/remaster)
  5. mods/NAME/  content packs (tools/restreet_mods.py), merged into layers/modded over the play layer (--no-mods).
Then it starts the game in a window with the play layer, the card and the live-code caches.

  restreet_play.py --exe PS2RUN --elf SLES_537.97 --disc EXTRACTED_DISC --cwd RUNTIME_ROOT [--data-dir DIR]
      [--frames N --press F:BTN:LEN ...]   (bounded test runs)   [--dry-run]

The extracted disc comes from `ps2_disc_toolkit extract` and is only read. Prints JSON progress lines.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import restreet_mods  # noqa: E402
import restreet_online  # noqa: E402
import restreet_games  # noqa: E402
import restreet_warm_up  # noqa: E402
import data_layout  # noqa: E402
import disc_layer  # noqa: E402
import snapshot_identity  # noqa: E402

TOOLS = Path(__file__).resolve().parent
EDITS = TOOLS / "apt" / "edits"
LAYERS = {
    "setup": [("f_MAIN_i_0300.big", EDITS / "options_list_autosave.py")],
    "play": [("f_MAIN_i_0100.big", EDITS / "main_menu_applies_pal60.py"),
             ("f_MAIN_i_0300.big", EDITS / "options_list.py"),
             ("f_GAME_i_0100.big", EDITS / "menu_prompts.py")],
}
RADIO_SCREEN = ("f_OPTIONS_i_1000.big", EDITS / "radio_stations.py")
# Settings the current runtime candidate needs (tools/agent/presets.json "reverse").
RUNTIME_ENV = {"PS2_THREADS": "1", "PS2_IOP_BLOCKS": "1", "PS2_NO_VU_THREAD": "1",
               "PS2_VIF1_SCHEDULED_CONTINUATION": "1", "PS2_TRANSLATED_FBRST_RETURN": "1"}
DEFAULT_SCALE = "2"
# Picture effects of the runtime (docs/experiments/graphics.md): bits of PS2_SCENE; "distance" is PS2_TAPS
SCENE_BITS = {"color": 1, "glow": 2, "shadows": 4}
DEFAULT_GRAPHICS = "color,glow"
WINDOW_TITLE = "ReStreet 2"


FAST_BOOT_FRAMES = 3000  # online games run unpaced until this frame (before the title; the first that waits for a press)


def graphics_env(choice: str) -> dict:
    names = {n for n in choice.split(",") if n and n != "off"}
    unknown = names - set(SCENE_BITS) - {"distance"}
    if unknown:
        raise ValueError(f"unknown graphics effect: {', '.join(sorted(unknown))}")
    env = {"PS2_SCENE": str(sum(SCENE_BITS[n] for n in names if n in SCENE_BITS))}
    if "distance" in names:
        env["PS2_TAPS"] = "4"
    return env


# The graphics card's own rasterizer for the plain shapes (engine/runtime/src/gs/gpu/hwdraw.cpp): every shape it can draw, no minimum batch.
GPU_RENDERER_ENV = {"PS2_GPU_HW": "1", "PS2_GPU_HW_INDEP_MAX": "all", "PS2_GPU_HW_SWITCH_MIN": "0"}


# The player edits these files with any editor: a comment in another encoding than this computer's must not stop the game from starting,
# and is written back as it was.
INI_TEXT = {"encoding": "utf-8", "errors": "surrogateescape"}


def renderer_from_ini(path: Path) -> str:
    """The renderer the in-game Graphics page chose ("renderer = 1" in graphics.ini): "gpu" or "classic". Without a choice: "gpu", the
    graphics card's own rasterizer; the classic renderer draws every pixel in compute shaders and is several times slower on small GPUs."""
    try:
        for line in path.read_text(**INI_TEXT).splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "renderer":
                return "gpu" if value.strip() == "1" else "classic"
    except OSError:
        pass
    return "gpu"


def screen_env(force_wide: bool, force_narrow: bool) -> dict:
    """--widescreen and --no-widescreen fix the screen shape for this run (PS2_SCREEN); without them the in-game Graphics page decides,
    by default following the game's own Widescreen option (window.cpp, follow_game_widescreen)."""
    if force_wide:
        return {"PS2_SCREEN": "16:9"}
    if force_narrow:
        return {"PS2_SCREEN": "4:3"}
    return {}


def pipeline_list(data: Path) -> Path:
    """The GPU renderer's pipelines are built while the game starts from this list (and new ones are added to it), so the match does not
    stutter while they are made. A first start takes the list of game/hw-pipelines.txt."""
    path = data / "live" / "hw-pipelines.txt"
    shipped = TOOLS.parent / "game" / "hw-pipelines.txt"
    if not path.exists() and shipped.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shipped, path)
    return path


def intro_env(intro: bool, scripted: bool, online: bool) -> dict:
    """The boot films (EA BIG logo, intro) are skipped, so a start goes straight to the title (movie_skip in game/hooks.inc), unless
    --intro asks for them. Scripted runs (--press) keep them: their frame numbers count from the films. Online games keep them too:
    every computer must take the same way through the boot, and another computer may have a build without the skip."""
    return {} if intro or scripted or online else {"PS2_SKIP_INTRO": "1"}


def player_env(multitap: bool, keyboard_player: bool) -> dict:
    """Up to four players: controller 1 in port 1, controllers 2 to 4 in a multitap in port 2 (docs/experiments/local-player-slot-audit.md)."""
    env = {}
    if multitap:
        env["PS2_MULTITAP"] = "1"
    if keyboard_player:
        env["PS2_KEYBOARD_PLAYER"] = "1"
    return env


def log(**kw):
    print(json.dumps(kw), flush=True)


def stamp(disc: Path, screens, tools: Path = TOOLS, extra: bytes = b"") -> str:
    """A layer's inputs (tools/install_state.py compares them too): the disc, its screens' edit scripts and the code that runs them."""
    h = hashlib.sha256((disc / "disc_manifest.tsv").read_bytes() + extra)
    edits = tools / "apt" / "edits"
    for name, script in screens:
        h.update(name.encode()); h.update((edits / script.name).read_bytes())
    for code in [*sorted(edits.glob("*.py")), tools / "apt" / "make_fe_override_layer.py", tools / "apt" / "movie.py", tools / "title_art.py"]:  # (edits run one another)
        h.update(code.read_bytes())
    return h.hexdigest()


def ensure_layer(kind: str, disc: Path, data: Path, stations: list | None = None) -> Path:
    """kind "radio": the play layer's screens and the Radio Stations screen with the stations mods add (radio_screen)."""
    screens = LAYERS["play" if kind == "radio" else kind] + ([RADIO_SCREEN] if kind == "radio" else [])
    out = data / "layers" / kind
    listing = json.dumps(stations or [], sort_keys=True).encode()
    want = stamp(disc, screens, extra=listing if kind == "radio" else b"")
    if (out / "stamp").exists() and (out / "stamp").read_text() == want:
        return out
    tmp = data / "layers" / f".{kind}.new"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(TOOLS / "apt" / "make_fe_override_layer.py"), str(disc), str(tmp)]
    for name, script in screens:
        cmd += ["--screen", f"{name}={script}"]
    if kind in ("play", "radio"):
        cmd.append("--title-art")
    env = dict(os.environ)
    if kind == "radio":
        (data / "layers").mkdir(parents=True, exist_ok=True)
        listing_file = data / "layers" / ".radio-stations.json"
        listing_file.write_bytes(listing)
        env["RESTREET_RADIO_STATIONS"] = str(listing_file)
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, env=env)
    (tmp / "stamp").write_text(want)
    # The layer's manifest names its own files by absolute path; rewrite them for the final location.
    m = (tmp / "disc_manifest.tsv").read_text(encoding="utf-8").replace(str(tmp), str(out))
    (tmp / "disc_manifest.tsv").write_text(m, encoding="utf-8")
    shutil.rmtree(out, ignore_errors=True)
    os.replace(tmp, out)
    log(step="layer", kind=kind, built=True)
    return out


FE = "DATA/APTANIMS/FE.VIV"


def radio_and_menus(play: Path, screens: Path, layer: Path) -> Path:
    """The screens in which the radio layer differs from the play layer, added to the mods' layer."""
    sys.path[:0] = [p for p in (str(TOOLS / "apt"),) if p not in sys.path]
    from archive import Archive
    mods = disc_layer.Layer(layer)
    base, radio, theirs = Archive(disc_layer.Layer(play)), Archive(disc_layer.Layer(screens)), Archive(mods)
    for name in base.names:
        if radio.stored(name) == base.stored(name): continue
        if theirs.stored(name) != base.stored(name): raise ValueError(f"a mod changes the menu {name}, which also lists the radio stations another mod adds; turn one of them off")
        theirs.put(radio.read(name))
    theirs.save()
    mods.write(layer)
    with (layer / "layer.patches").open("a") as f: f.write("\n".join(mods.patches() + mods.boot_patches()) + "\n")  # the last word on a size counts
    return play / "fe-table.patches"


def radio_screen(disc: Path, data: Path, layer: Path, stations: list) -> Path:
    """The mods' layer with the Radio Stations screen that lists their stations (FE.VIV and FE.BH of ensure_layer("radio")); returns
    the patches file the game's FE.VIV size then comes from, in place of the play layer's."""
    screens = ensure_layer("radio", disc, data, stations)
    if FE in disc_layer.Layer(layer).attached:  # mods' menus are in it too: the radio screens go on top of them
        return radio_and_menus(data / "layers" / "play", screens, layer)
    lines = (layer / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines()
    theirs = {l.split("\t")[4]: l for l in (screens / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines() if l.startswith("FILE")}
    meta = bytearray((layer / "disc_meta.bin").read_bytes())
    for i, line in enumerate(lines):
        f = line.split("\t")
        if f[0] == "FILE" and f[4] in ("DATA/APTANIMS/FE.VIV", "DATA/APTANIMS/FE.BH"):
            g = theirs[f[4]].split("\t")
            if f[4].endswith(".VIV"):
                disc_layer.set_directory_record(meta, "FE.VIV", int(f[2]), int(f[3]), int(g[2]), int(g[3]))
            lines[i] = "\t".join(f[:2] + g[2:4] + f[4:5] + g[5:])
    (layer / "disc_meta.bin").write_bytes(meta)
    (layer / "disc_manifest.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return screens / "fe-table.patches"


def default_scale_in_keys(keys: Path) -> bool:
    """Make 2x the stored resolution unless the player already chose one (an uncommented `scale =` line).
    The runtime writes keys.ini with `# scale = 1` commented out and does not store PS2_SCALE."""
    if not keys.exists():
        return False
    lines = keys.read_text(**INI_TEXT).splitlines(keepends=True)
    if any(l.lstrip().startswith("scale") and "=" in l for l in lines):
        return False
    for i, l in enumerate(lines):
        if l.strip().startswith("# scale ="):
            lines[i] = f"scale = {DEFAULT_SCALE}\n"
            keys.write_text("".join(lines), **INI_TEXT)
            return True
    keys.write_text("".join(lines) + f"\nscale = {DEFAULT_SCALE}\n", **INI_TEXT)
    return True


def prepare(step, cmd):
    """Stream headless frame counts while retaining the helper's final diagnostic."""
    last = ""
    with subprocess.Popen([*cmd, "--progress"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as child:
        for line in child.stdout:
            if m := re.fullmatch(r"\[prepare\] (\d+)/(\d+)", line.strip()):
                log(step="prepare-progress", done=int(m[1]), total=int(m[2]))
            elif m := re.fullmatch(r"\[pass\] (\d+)", line.strip()):
                log(step=step, status=f"preparing game code (pass {m[1]})")
            elif line.strip():
                last = line.strip()
    log(step=step, result=last)
    return child.returncode


def online_card(session, image):
    """The host's card for one online game. The save extension an earlier online game left beside it goes: it differs from computer to
    computer, and the game would take players' stats from it that the others do not have."""
    card = session / "card.ps2"
    card.with_suffix(".restreet").unlink(missing_ok=True)
    card.with_suffix(".restreet.next").unlink(missing_ok=True)  # and one a killed run left waiting (engine save_extension.cpp)
    if image is not None: card.write_bytes(image)
    else: card.unlink(missing_ok=True)
    return card


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--exe", required=True); ap.add_argument("--elf", required=True)
    ap.add_argument("--disc", required=True, help="extracted disc folder (read only)")
    ap.add_argument("--cwd", required=True, help="runtime root directory")
    import paths  # the data folder (tools/paths.py), read only now: importing it may move the old one
    ap.add_argument("--data-dir", default=str(paths.HOME))
    ap.add_argument("--gpu-lock", default="",
                    help="shared GPU lock, so the game never runs at the same time as a runner job ('' to skip)")
    ap.add_argument("--frames", type=int, help="stop after N frames (tests)")
    ap.add_argument("--press", action="append", default=[], help="scripted input F:BTN:LEN (tests)")
    ap.add_argument("--frames-dir", help="capture frames here (tests; changes window threading)")
    ap.add_argument("--frame-every", type=int, default=0)
    ap.add_argument("--widescreen", action="store_true", help="present the picture at 16:9 (default: follow the game's own Widescreen option)")
    ap.add_argument("--no-widescreen", action="store_true", help="present the picture at 4:3 (for a card whose game Widescreen option is off)")
    ap.add_argument("--graphics", default=None, metavar="LIST",
                    help="picture effects: any of color,glow,shadows,distance, or off, for this run instead of the choices in the game's Options > Graphics ("
                         "shadows darkens creases and shows little at play distance; distance sharpens far ground and costs the most)")
    ap.add_argument("--renderer", choices=("classic", "gpu"), help="classic: the exact PS2 drawing in compute shaders; gpu: the graphics card's rasterizer, "
                    "much faster on small GPUs. Default: the in-game Graphics page's choice, else gpu")
    ap.add_argument("--no-multitap", action="store_true", help="two players only: no multitap in controller port 2")
    ap.add_argument("--keyboard-player", action="store_true", help="the keyboard is player 1 alone; controllers start at player 2")
    ap.add_argument("--intro", action="store_true", help="play the EA BIG logo and the intro film at boot (skipped by default)")
    ap.add_argument("--no-mods", action="store_true", help="ignore DATA_DIR/mods")
    ap.add_argument("--dump-textures", action="store_true", help="record this session's textures for restreet_remaster.py")
    ap.add_argument("--no-warm-up", action="store_true", help="do not prepare on-the-fly code before playing")
    ap.add_argument("--host", nargs="?", type=int, const=restreet_online.DEFAULT_PORT, metavar="PORT",
                    help=f"host an online game (TCP and UDP port, default {restreet_online.DEFAULT_PORT}); docs/online.md")
    ap.add_argument("--join", metavar="CODE|ADDRESS[:PORT]", help="join the online game with the host's code (or address)")
    ap.add_argument("--no-upnp", action="store_true", help="online (host): do not ask the router to open the port")
    ap.add_argument("--public-ip", metavar="IP", help="online (host): your internet address, for the code, when the router does not say it")
    ap.add_argument("--computers", type=int, default=2, help="online: computers in the game, the host's included (2 to 4)")
    ap.add_argument("--players", type=int, default=1, help="online: players on this computer (each with a controller)")
    ap.add_argument("--delay", type=int, help="online (host): input delay in frames (default: from the round trip)")
    ap.add_argument("--lobby-file", help="tests: write the control port (PORT:SECRET) here, for tools/restreet_lobby_ctl.py")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--env", action="append", default=[], metavar="K=V", help=argparse.SUPPRESS)   # tools: extra runtime settings (restreet_bench.py)
    ap.add_argument("--card", help=argparse.SUPPRESS)                                               # tools: another save card (restreet_bench.py)
    a = ap.parse_args(argv)
    try:
        a.exe = str(Path(a.exe).expanduser().resolve(strict=True))
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
        log(step="runtime", error=str(e)); return 2
    try:
        graphics = graphics_env(a.graphics if a.graphics is not None else DEFAULT_GRAPHICS)
    except ValueError as e:
        log(step="graphics", error=str(e)); return 2
    disc = Path(a.disc).expanduser().resolve()
    data = Path(a.data_dir).expanduser().resolve()
    data.mkdir(parents=True, exist_ok=True)
    for d in ("game", "live/ee-live", "live/vu-live"):
        (data / d).mkdir(parents=True, exist_ok=True)

    lock = None
    if a.gpu_lock and not a.dry_run:
        lock = open(Path(a.gpu_lock).expanduser(), "a+")
        if sys.platform != "win32":  # Windows: no lock between runs (only the bench and tests use one)
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)

    log(step="layer", status="preparing game menus")
    play = ensure_layer("play", disc, data)
    card = Path(a.card).expanduser().resolve() if a.card else data / "card.ps2"
    if not a.card and not card.exists():
        setup = ensure_layer("setup", disc, data)
        log(step="first-run", status="creating save card (about a minute)")
        cmd = [sys.executable, str(TOOLS / "restreet_first_run.py"), "--card", str(card), "--exe", a.exe,
               "--elf", a.elf, "--disc", str(setup), "--patches", str(setup / "fe-table.patches"), "--cwd", a.cwd,
               "--live-cache", str(data / "live")]
        for k, v in RUNTIME_ENV.items():
            cmd += ["--env", f"{k}={v}"]
        if not a.dry_run and prepare("first-run", cmd):
            return 2

    if not a.no_warm_up and restreet_warm_up.needed(a.exe, data / "live"):
        log(step="warm-up", status="preparing game code, once after install or update (can take 15 minutes)")
        cmd = [sys.executable, str(TOOLS / "restreet_warm_up.py"), "--exe", a.exe, "--elf", a.elf, "--disc", str(play),
               "--patches", str(play / "fe-table.patches"), "--card", str(card), "--live-cache", str(data / "live"),
               "--cwd", a.cwd]
        for k, v in RUNTIME_ENV.items():
            cmd += ["--env", f"{k}={v}"]
        if not a.dry_run:  # a failed warm-up only means stutter: play anyway
            prepare("warm-up", cmd)

    env = {k: v for k, v in os.environ.items() if not k.startswith(("PS2_", "FS2_"))}
    env.update(RUNTIME_ENV)
    env.update(graphics)
    if a.graphics is None:
        env["PS2_GRAPHICS_FILE"] = str(data / "graphics.ini")
    if a.renderer == "gpu" or (a.renderer is None and renderer_from_ini(data / "graphics.ini") == "gpu"):
        env.update(GPU_RENDERER_ENV)
        env["PS2_HW_PIPELINES"] = str(pipeline_list(data))
    env["PS2_WINDOW_TITLE"] = WINDOW_TITLE
    env.update(player_env(not a.no_multitap, a.keyboard_player))
    env.update(screen_env(a.widescreen, a.no_widescreen))
    env.update(intro_env(a.intro, bool(a.press), False))
    env.update(PS2_EE_LIVE=str(data / "live" / "ee-live"), PS2_VU_LIVE=str(data / "live" / "vu-live"))
    for item in a.env:
        key, _, value = item.partition("=")
        env[key] = value
    if os.environ.get("FS2_RUNNER_PRIVATE_DISPLAY"):
        env["FS2_RUNNER_PRIVATE_DISPLAY"] = os.environ["FS2_RUNNER_PRIVATE_DISPLAY"]
    keys = data / "keys.ini"
    first_session = not keys.exists()
    if first_session and "PS2_SCALE" not in env:
        env["PS2_SCALE"] = DEFAULT_SCALE  # keys.ini does not exist yet; it is set there after this session
    elif not a.dry_run and default_scale_in_keys(keys):
        log(step="keys", scale=DEFAULT_SCALE)
    game_layer, mods = play, data / "mods"
    screens_patches = play / "fe-table.patches"  # the game's FE.VIV size: the play layer's, or the Radio Stations screen's (radio_screen)
    ids = {}  # the ids of the mods' players, teams and stadiums in this build
    merged = []  # the packs in play: a quick save records them (tools/snapshot_identity.py)
    if not a.no_mods and mods.is_dir() and any(mods.iterdir()):
        try:
            log(step="mods", status="applying selected mods")
            off = restreet_mods.switches(mods, data / "mods.list")
            env["PS2_MODS_FILE"] = str(data / "mods.list")
            report = restreet_mods.build(play, mods, data / "layers" / "modded", off, packs_out=merged, record=data_layout.recorded_ids(data), native_settings=True)
            ids, folders = report.pop("ids", {}), report.pop("id_folders", {})
            saved = report.pop("saved", {})
            if not a.dry_run:  # who owns each player id, so the save extension keeps a mod's players in its block
                keys = data / "layers" / "save-keys.txt"
                data_layout.save_keys(keys, ids, {p["key"]: p["version"] for p in merged}, saved)
                env["PS2_SAVE_KEYS"] = str(keys)
            if not a.card and not a.dry_run:  # the card names mods' players, teams and stadiums by id: copied first when one changed
                changes, backup = data_layout.guard_card(data, ids, card, folders)
                if changes:
                    log(step="mods", id_changes=changes, card_backup=backup and str(backup), text=data_layout.describe(changes, backup))
            game_layer = data / "layers" / "modded"
            if report.get("radios"):
                screens_patches = radio_screen(disc, data, game_layer, report["radios"])
            if report["texture_overrides"] and not a.dump_textures:
                env["PS2_TEX_OVERRIDE_DIR"] = str(game_layer / "textures")
            log(step="mods", **report)
        except (OSError, ValueError) as e:  # the player should know rather than play without the mod
            log(step="mods", errors=getattr(e, "errors", [str(e)]),
                hint="fix the pack (docs/installing-mods.md), add .off to its folder name, or use --no-mods")
            return 2
    else:
        game_layer = data / "layers" / "settings"
        restreet_mods.build(play, mods, game_layer, selected=[], native_settings=True)
    env["PS2_NATIVE_SETTINGS"] = "1"
    env["PS2_STATE_IDENTITY"] = snapshot_identity.env_value(snapshot_identity.describe(merged, data / "cache" / "pack-hashes.json"), ids=ids)
    if a.dump_textures:
        (data / "texture-dump").mkdir(exist_ok=True)
        env["PS2_TEX_DUMP"] = str(data / "texture-dump")
    if a.host is not None and a.join:
        log(step="online", error="--host or --join, not both"); return 2
    own_card = card
    runs = [0]

    def make(online, note):
        """The command and environment of one game: local with the player's card, or online with a copy of the host's."""
        e, c = dict(env), own_card
        if online:
            # every computer starts from the same card; the player's own card is not changed and online progress is not kept
            session = data / "online"
            session.mkdir(exist_ok=True)
            c = online_card(session, online["card"])
            e.pop("PS2_SKIP_INTRO", None)  # intro_env: online games keep the films
            e.update(online["env"])
            e["PS2_FAST_BOOT"] = str(FAST_BOOT_FRAMES)  # every computer boots together: as fast as the slowest can
            e.update({k: v for k, v in os.environ.items() if k.startswith("PS2_NET_TEST_")})
        cmd = [a.exe, a.elf, "--disc", str(game_layer), "--patches", str(screens_patches),
               "--memcard", str(c), "--game-dir", str(data / "game"), "--window"]
        if online:
            cmd += ["--rtc", str(online["rtc"])]
        if (game_layer / "layer.patches").is_file():
            cmd += ["--patches", str(game_layer / "layer.patches")]
        if a.frames:
            cmd += ["--frames", str(a.frames)]
        if a.frames_dir:  # each game the launcher starts gets its own folder: run-1 (the first, local), run-2...
            runs[0] += 1
            folder = Path(a.frames_dir) / f"run-{runs[0]}"
            folder.mkdir(parents=True, exist_ok=True)
            cmd += ["--frames-dir", str(folder)]
            if a.frame_every:
                cmd += ["--frame-every", str(a.frame_every)]
        for p in a.press:
            cmd += ["--press", p]
        return cmd, e

    if a.dry_run:
        cmd, _ = make(None, None)
        log(step="play", command=cmd, scale_default=env.get("PS2_SCALE"), skip_intro=env.get("PS2_SKIP_INTRO") == "1")
        return 0
    # The game runs as a child of this launcher, which keeps the online lobby (the game's Online page, or --host / --join) and starts
    # the game again for each online game and after it (tools/restreet_games.py).
    loop = restreet_games.GameLoop(make, a.cwd, restreet_online.game_identity(Path(a.elf), game_layer),
                                   restreet_online.engine_identity(Path(a.exe)), own_card, a.host or restreet_online.DEFAULT_PORT,
                                   upnp=not a.no_upnp, public_ip=a.public_ip, delay=a.delay, log=log)
    if a.lobby_file:
        Path(a.lobby_file).write_text(loop.control.env()["RESTREET_LOBBY"])
        os.chmod(a.lobby_file, 0o600)
    if a.host is not None:
        loop.auto_start = a.computers
        loop.host(a.players)
    elif a.join:
        loop.join(a.join, a.players)
    rc = loop.run()
    if first_session and default_scale_in_keys(keys):
        log(step="keys", scale=DEFAULT_SCALE)
    log(step="exit", game_exit=rc)
    return rc

if __name__ == "__main__":
    sys.exit(main())
