#!/usr/bin/env python3
"""Make mods for ReStreet 2. Guide: docs/sdk.md.

  ./restreet sdk new KIND NAME          a working mod to change: team, player, model, stadium, shirt, texture, rules, memory,
                                        menu-style, menu-entry, menu-list, menu-match, menu-tour, street-run (docs/menus.md)
                                        (written to ~/.local/share/restreet/mods/NAME; --into DIR for elsewhere)
  ./restreet sdk check [MOD] [--json] [--target ID] [--installed]   validate packs and report compiled asset budgets; --installed: with the mods that are on
  ./restreet sdk import player IN OUT   fit a skinned glTF/GLB to the game (--config JSON, --atlas PNG, --bones)
  ./restreet sdk import stadium IN OUT  convert a scene (--center X Y Z, --scale, --rotate-y, --mirror-x)
  ./restreet sdk preview IN --out PNG   offline stadium camera (--camera NAME or --eye X Y Z, --target X Y Z, --fov)
  ./restreet sdk tidy-textures MOD      list obsolete HD outputs (--apply moves them into a backup)
  ./restreet sdk version                SDK and pack compatibility version (docs/sdk-tools.md)
  ./restreet sdk versions [--remote]    list local or published runtime and SDK pairs
  ./restreet sdk compatibility MOD [--target ID] [--json]   check declared requirements without a disc
  ./restreet sdk shot MOD --out DIR     plays a match without a window and writes pictures of it (--team NAME, --stadium NAME, --frames N)
  ./restreet sdk list players|teams|stadiums|cameras|tables|files|textures [WORD]
  ./restreet sdk show TABLE [ID]        rows of a game table as JSON
  ./restreet sdk find TEXT              where a name or number is in the tables
  ./restreet sdk picture MOD KEY        puts a picture of the game (KEY from `list textures`) into the mod, to repaint
  ./restreet sdk get FILE OUT           a file from your disc (do not share it)
  ./restreet sdk pack MOD [--source] [--release]    use distribution.json (--dry-run to inspect, --out ZIP)
  ./restreet sdk menu ...               the game's menus: list, show, find, commands, map, test, preview (docs/menus.md)
  ./restreet sdk schema                 JSON Schema of content.json
  ./restreet sdk rig OUT.glb            the game's skeleton as a GLB armature, to model and weight a character on
"""
from __future__ import annotations

import argparse, json, math, os, random, re, shutil, struct, subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import sdk_errors  # noqa: E402

KINDS = ("team", "player", "model", "stadium", "shirt", "texture", "rules", "memory", "menu-style", "menu-entry", "menu-list", "menu-match", "menu-tour", "street-run")
MODS = paths.HOME / "mods"
PLAY = paths.HOME / "layers" / "play"


def play_layer() -> Path:
    from contextlib import redirect_stdout
    import restreet_play
    if not (paths.DISC / "disc_manifest.tsv").is_file(): sys.exit("Run ./restreet setup GAME.iso first.")
    with redirect_stdout(sys.stderr):
        return restreet_play.ensure_layer("play", paths.DISC, Path(os.environ.get("RESTREET_SDK_LAYER_DATA", paths.HOME)))


def database():
    import disc_layer, game_db
    return game_db.GameDB(disc_layer.Layer(play_layer()))


# --- new ---

def flag_picture(seed):
    from PIL import Image, ImageDraw
    rng = random.Random(seed); colours = [tuple(rng.randrange(30, 240) for _ in range(3)) for _ in range(3)]
    im = Image.new("RGB", (256, 256), colours[0]); d = ImageDraw.Draw(im)
    d.rectangle((0, 86, 256, 170), fill=colours[1]); d.ellipse((88, 88, 168, 168), fill=colours[2])
    return im


def block_player(path):
    """An original block figure: change the boxes, or paint body.png."""
    import glb
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    skin, shirt, short, boot = (222, 170, 130), (30, 110, 200), (245, 245, 245), (40, 40, 44)
    d.rectangle((0, 0, 31, 15), fill=skin); d.rectangle((0, 0, 31, 9), fill=(70, 45, 30)); d.rectangle((8, 10, 15, 15), fill=skin)
    d.rectangle((9, 12, 10, 12), fill=(20, 20, 30)); d.rectangle((13, 12, 14, 12), fill=(20, 20, 30))
    d.rectangle((16, 16, 39, 31), fill=shirt); d.rectangle((24, 22, 26, 28), fill=(255, 255, 255))
    for x, y in ((40, 16), (32, 48)): d.rectangle((x, y, x + 15, y + 15), fill=skin); d.rectangle((x, y, x + 15, y + 8), fill=shirt)
    for x, y in ((0, 16), (16, 48)): d.rectangle((x, y, x + 15, y + 15), fill=skin); d.rectangle((x, y + 4, x + 15, y + 9), fill=short); d.rectangle((x, y + 13, x + 15, y + 15), fill=boot)
    # Boxes put where the game's bones are (in 1/16 m), each following the bones it should: a limb from its top joint to its far end, so
    # it points where the game's arm or leg points and the feet stay on the ground.
    import rig
    bones = rig.load(); at = lambda name: tuple(16 * c for c in rig.by_name(bones)[name].glb)
    hip, shoulder, neck = at("thigh.L")[1], at("upper_arm.L")[1], at("neck")[1]
    c = glb.Character()
    c.box("head", (-4, neck, -4), (8, 8, 8), (0, 0)).box(("chest", "pelvis"), (-4, hip, -2), (8, neck - hip, 4), (16, 16), unfold=(8, 12, 4))
    for side, sign, uv in (("L", 1, (32, 48)), ("R", -1, (40, 16))):
        # an arm modelled hanging (top at the shoulder), rolled out into the T pose
        x = at(f"upper_arm.{side}")[0]
        c.box((f"upper_arm.{side}", f"hand.{side}"), (x - 2, shoulder - 12, -2), (4, 12, 4), uv, roll=sign * math.pi / 2, pivot=(x, shoulder, 0),
              move=(sign * 2, 0, 0))
        c.box((f"thigh.{side}", f"shin.{side}"), (at(f"thigh.{side}")[0] - 2, 0, -2), (4, hip, 4), (16, 48) if side == "L" else (0, 16), unfold=(4, 12, 4))
    c.save(path, im, bones)


def yard(path):
    """Write an editable Python build script alongside the starter stadium."""
    import sdk_yard
    shutil.copyfile(sdk_yard.__file__, path.parent.parent / "make.py")
    sdk_yard.build(path)




def new(kind, name, into):
    if not name.replace("-", "").replace("_", "").isalnum(): sys.exit("The name may have letters, digits, - and _.")
    at = (into or MODS) / name
    if at.exists(): sys.exit(f"{at} exists already.")
    at.mkdir(parents=True)
    try: fill(kind, name, at)
    except BaseException:  # no game yet, no Pillow, Ctrl-C: a half-made mod would only block the next try
        shutil.rmtree(at)
        raise
    print(at)


def fill(kind, name, at):
    title = name.replace("-", " ").replace("_", " ").title()
    content = {}
    player = lambda like, last, number, position: {"like": like, "last_name": last, "number": number, "position": position, "height": 72,
                                                   "stats": {"pace": 75, "shooting": 75, "skill": 75, "defence": 75, "strength": 75}}
    key = name.lower().replace("-", "_")
    if kind in ("team", "model"):
        content["players"] = {f"{key}_{i}": player(like, f"PLAYER {i}", n, pos) for i, (like, n, pos) in enumerate(
            (("BECKHAM", 7, "midfielder"), ("RONALDO", 9, "forward"), ("FERDINAND", 5, "defender"), ("DIDA", 1, "goalkeeper"), ("VIEIRA", 8, "midfielder")), 1)}
        content["teams"] = {key: {"like": "Brazil", "name": title.upper()[:20], "rating": 80, "players": list(content["players"]), "flag": "flag.png"}}
        flag_picture(name).save(at / "flag.png")
        if kind == "model":
            (at / "models").mkdir(); block_player(at / "models/body.glb")
            for p in content["players"].values(): p["model"] = "models/body.glb"; p["height"] = 64
    elif kind == "player":
        content["players"] = {key: player("BECKHAM", title.upper()[:20], 10, "forward")}
        content["teams"] = {f"{key}_team": {"like": "England", "name": title.upper()[:16] + " XI", "rating": 80, "players": [key, "RONALDO", "FERDINAND", "DIDA", "VIEIRA"]}}
    elif kind == "stadium":
        (at / "models").mkdir(); yard(at / "models/stadium.glb")
        content["stadiums"] = {key: {"like": "westway", "name": title.upper()[:24], "country": "RESTREET", "model": "models/stadium.glb", "preview": "preview.png"}}
    elif kind == "shirt":
        import sdk_pack
        subprocess.run([sys.executable, str(Path(__file__).with_name("mod_content.py")), str(at / "shirt.png"), "--layer", str(play_layer())], check=True)
        sdk_pack.mark_original(at, at / "shirt.png")
        content["players"] = {key: {**player("BECKHAM", title.upper()[:20], 10, "forward"), "shirt": "shirt.png"}}
        content["teams"] = {f"{key}_team": {"like": "England", "name": title.upper()[:16] + " XI", "rating": 80, "players": [key, "RONALDO", "FERDINAND", "DIDA", "VIEIRA"]}}
        print("shirt.png is the game's own art to paint over: share it only after it has become your own picture.")
    elif kind == "texture":
        content["tables"] = {}
        print(f"Next: ./restreet sdk list textures WORD, then ./restreet sdk picture {name} KEY (docs/sdk.md, Pictures).")
    elif kind == "rules":
        content["tables"] = {"xdbrulesets": {"1": {}}}
        print("Columns: ./restreet sdk show xdbrulesets")
    elif kind == "memory":
        content["memory"] = []
        print('Entries: {"address": "0x4c1234", "bytes": 4, "value": 1.5, "why": "..."} (docs/sdk.md, Memory)')
    elif kind == "street-run":
        import crew_run
        content = crew_run.build(name, title[:20])
        (at / "test.menu").write_text(crew_run.test_steps(name))
        print(f"Play its test: ./restreet sdk menu test {at / 'test.menu'} {at} --out DIR")
    elif kind.startswith("menu-"):
        import menu_templates
        content["menus"], steps = menu_templates.KINDS[kind](name.lower() if name.lower() == name else name, title[:20])
        (at / "test.menu").write_text(steps)
        if kind == "menu-tour": (at / "pause.menu").write_text(menu_templates.tour_pause_test(name))
        print(f"Play its test: ./restreet sdk menu test {at / 'test.menu'} {at} --out DIR")
    import versions, mod_releases
    components = versions.components()
    meta = {"name": title, "version": "0.1.0", "priority": 50, "sdk": versions.format_version("mod"),
            "requires": {part: mod_releases.compatible_range(components[part]) for part in ("engine", "sdk")},
            "built_with": {"sdk": components["sdk"]}}
    if mod_releases.valid_id(name.lower()):
        meta["id"] = name.lower()
    else:
        print("Choose a portable lowercase id in mod.json before publishing.", file=sys.stderr)
    (at / "mod.json").write_text(json.dumps(meta, indent=2) + "\n")
    if content: (at / "content.json").write_text(json.dumps(content, indent=2) + "\n")
    (at / "README.md").write_text(f"# {title}\n\nA mod for ReStreet 2.\n")
    # Disc-derived starter art is local until explicitly reviewed.
    ready = sorted(p.relative_to(at).as_posix() for p in at.rglob("*") if p.is_file())
    distribution = {"source": ["mod.json", "content.json", "README.md"]}
    if kind == "stadium":
        distribution["source"].append("make.py")
        ready.remove("make.py")
    if kind not in ("shirt", "texture"):
        distribution["ready"] = ready
    (at / "distribution.json").write_text(json.dumps(distribution, indent=2) + "\n")


# --- look ---

def list_(what, word):
    word = (word or "").lower()
    if what == "cameras":
        import disc_layer, mod_camera
        big = disc_layer.Layer(play_layer()).read(mod_camera.ARCHIVE)
        for profile in mod_camera.describe(big):
            line = json.dumps(profile)
            if word in line.lower():
                print(line)
        return
    if what == "textures":
        tsv = paths.HOME / "texture-catalog" / "catalog.tsv"
        if not tsv.is_file():
            subprocess.run([sys.executable, str(Path(__file__).with_name("texture_catalog.py")), str(paths.DISC / "layer0"), str(tsv.parent)], check=True, stdout=sys.stderr)
        for line in tsv.read_text().splitlines():
            if word in line.lower(): print(line)
        return
    if what == "files":
        for line in (play_layer() / "disc_manifest.tsv").read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            if f[0] == "FILE" and word in f[4].lower(): print(f"{int(f[3]):>10}  {f[4]}")
        return
    db = database()
    if what == "players":
        for r in db.table("xdbplayerstat").rows:
            if r[0] < 800 and db.find("xdbplayer", r[0]):
                g = lambda c: db.get("xdbplayerstat", r, c)
                line = f"{r[0]:>4}  {g('first_name')} {g('last_name')}  number {g('jersey_number')}  pace {g('rating_7')} shooting {g('rating_8')} skill {g('rating_9')} defence {g('rating_10')} strength {g('rating_11')}"
                if word in line.lower(): print(line)
    elif what == "teams":
        for r in db.table("xdbteams").rows:
            line = f"{r[0]:>4}  {db.get('xdbteams', r, 'country_key')}"
            if word in line.lower(): print(line)
    elif what == "stadiums":
        for r in db.table("xdbvenues").rows:
            f = db.get("xdbvenues", r, "file")
            if r[15] and r[1] < 100 and word in f: print(f.removeprefix("stadium/").removesuffix(".big"))
    elif what == "tables":
        for n in db.names(): print(n)


def rows_of(db, table):
    cols = db.columns(table)
    for r in db.table(table).rows: yield {c: db.get(table, r, c) for c in cols}


def show(table, key):
    db = database()
    for row in rows_of(db, table):
        first = next(iter(row.values()))
        if key is None or str(first) == key: print(json.dumps(row))


def find(text):
    db = database()
    for table in db.names():
        try:
            for row in rows_of(db, table):
                hits = {c: v for c, v in row.items() if str(v).lower() == text.lower() or (not text.isdigit() and len(text) > 2 and text.lower() in str(v).lower())}
                if hits: print(table, next(iter(row.values())), hits)
        except (ValueError, KeyError, IndexError): continue


def get(name, out):
    import disc_layer
    Path(out).write_bytes(disc_layer.Layer(play_layer()).read(name.upper()))
    print(out)


def picture(mod, key):
    """The catalog's line and picture, twice as large, ready to repaint."""
    from PIL import Image
    index = paths.HOME / "texture-catalog" / "textures_index.tsv"
    if not index.is_file(): list_("textures", "\0")
    line = next((l for l in index.read_text().splitlines() if l.startswith(key.lower())), None)
    if line is None: sys.exit(f"no picture {key}; see ./restreet sdk list textures")
    k, w, h, _, _, rel = line.split("\t")
    to = mod_folder(mod) / "textures"; to.mkdir(exist_ok=True)
    im = Image.open(index.parent / rel); name = f"{k}-2x{'-a' if rel.endswith('-a.png') else ''}.png"
    im.resize((im.width * 2, im.height * 2), Image.LANCZOS).save(to / name)
    import sdk_pack
    sdk_pack.mark_original(to.parent, to / name)
    tsv = to / "textures_index.tsv"
    rows = tsv.read_text().splitlines() if tsv.is_file() else ["# key_hex\twidth\theight\tmtime_ns\tsize_bytes\trel_path"]
    tsv.write_text("\n".join([r for r in rows if not r.startswith(k)] + [f"{k}\t{w}\t{h}\t0\t0\t{name}"]) + "\n")
    print(f"{to / name}  ({w}x{h} in the game). It is the game's art until you have repainted it.")


# --- check, pack ---

def mod_folder(mod):
    p = Path(mod)
    return (p if p.is_dir() else MODS / mod).resolve()


def check(mod, as_json=False, strict=False, installed=False):
    """installed: the pack together with the mods turned on in DATA/mods (an installed copy of the same folder name or mod is left
    out), with the ids they keep: what a player who adds it would get (docs/sdk.md, How mods stay apart)."""
    import data_layout, restreet_mods
    target = mod_folder(mod) if mod else MODS
    metrics = {}
    selected = [target] if mod and (target / "mod.json").is_file() else None
    record = None
    if installed:
        if not selected:
            raise SystemExit("check --installed needs a pack folder")
        mine = restreet_mods.identity(target.name, data_layout.read_json(target / "mod.json") or {})
        others = [MODS / f for f in restreet_mods.enabled(MODS, paths.HOME / "mods.list")
                  if (MODS / f).resolve() != target and f != target.name
                  and restreet_mods.identity(f, data_layout.read_json(MODS / f / "mod.json") or {}) != mine]
        selected, record = others + selected, data_layout.recorded_ids(paths.HOME)
    report = restreet_mods.check(target, play_layer(), selected=selected, metrics=metrics, standalone=bool(selected) and not installed, record=record)
    if mod and not report["packs"] and not report["errors"]:
        report["errors"].append(f"{target}: no mod.json or packs found")
    if as_json:
        print(json.dumps(dict(report, metrics=metrics)))
    else:
        for p in report["packs"]:
            print(f"{p['folder']}  {p['players']} players, {p['teams']} teams, {p['stadiums']} stadiums, {p['textures']} textures, {p['files']} files")
        for key, v in metrics.get("stadiums", {}).items():
            print(f"  {key}  {v['triangles']} triangles, {v['pictures']} pictures ({v['texture_bytes']} B), "
                  f"{v['archive_bytes']}/{v['base_bytes']} B vs {v['base']}, {len(v['movers'])} movers")
        for key, v in metrics.get("players", {}).items():
            print(f"  {key}  {v['triangles']} triangles, {v['bones']}/14 bones, {v['weightings']}/30 weightings")
        for key, v in metrics.get("teams", {}).items():
            print(f"  {key}  {len(v['squad'])} squad members, {v['custom_bodies']} custom bodies")
        for label in ("warnings", "errors"):
            for message in report[label]:
                print(f"{label[:-1]}  {message}")
        print(f"{len(report['packs'])} packs, {len(report['errors'])} errors, {len(report['warnings'])} warnings")
    return int(bool(report["errors"] or strict and report["warnings"]))


def pack(mod, source=False, dry_run=False, output=None, **options):
    import sdk_pack
    folder = mod_folder(mod)
    result = sdk_pack.pack(folder, mode="source" if source else "ready",
                           dry_run=dry_run, output=output, base=None if source else play_layer(), **options)
    print(json.dumps(result))
    return 0


def author(a):
    if a.cmd == "import" and a.asset == "player":
        import sdk_player
        config = sdk_errors.read_json(a.config) if a.config else {}
        try: sdk_player.check_config(config)
        except ValueError as e: raise ValueError(f"{a.config}: {e}") from e
        if a.bones:
            print(json.dumps({"bones": sdk_player.Character(a.input, config).report()}, indent=2))
            return 0
    if not a.out:
        raise ValueError("provide an output GLB path")
    outputs = [a.out] + ([a.atlas] if getattr(a, "atlas", None) else [])
    if len({p.resolve() for p in [a.input, *outputs]}) != 1 + len(outputs):
        raise ValueError("choose different input, output and atlas paths")
    if a.cmd == "import" and a.out.suffix.lower() != ".glb":
        raise ValueError("the output model needs a .glb extension")
    for path in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
    if a.cmd == "import" and a.asset == "player":
        result = sdk_player.fit(a.input, a.out, config, atlas=a.atlas)
    else:
        import sdk_stadium
        if a.cmd == "preview":
            scene = sdk_stadium.load(a.input)
            if a.camera is not None and any(x is not None for x in (a.eye, a.target, a.fov)):
                raise ValueError("use --camera alone or specify --eye, --target and --fov")
            sdk_stadium.preview(scene, a.eye or (10, 6, 8), a.target or (0, 1, 0),
                                fov=60 if a.fov is None else a.fov, camera=a.camera).save(a.out)
        else:
            scene = sdk_stadium.load(a.input, scale=a.scale, rotate_y=a.rotate_y, center=a.center,
                                     mirror_x=a.mirror_x, max_side=a.max_side, drop=a.drop)
            scene.save(a.out)
        result = dict(scene.stats(), output=str(a.out))
    print(json.dumps(result))
    return 0


# --- shot ---

def route(added, team, scenario, *, venue_steps=None):
    """The normal fresh-card route, or a reproducible user-provided absolute button script."""
    if team and team not in added:
        raise ValueError(f"{team} is not a team of these mods ({', '.join(added)})")
    if scenario:
        if team:
            raise ValueError("the scenario supplies team selection, omit --team")
        plan = sdk_errors.read_json(Path(scenario))
        if (not isinstance(plan, dict) or set(plan) - {"skip_intro"} != {"press", "start"}
                or type(plan.get("skip_intro", False)) is not bool):
            raise ValueError("scenario expects press, start and optional boolean skip_intro")
        presses, start = plan["press"], plan["start"]
        if type(start) is not int or start < 1 or not isinstance(presses, list) or any(
                not isinstance(p, str) or not re.fullmatch(r"\d+:[a-zA-Z0-9_.]+:[1-9]\d*", p) for p in presses):
            raise ValueError("scenario needs a positive start frame and press list of FRAME:BUTTON:LENGTH")
        return presses, start, [], plan.get("skip_intro", False)
    presses = ["1000:start:12", "1400:cross:12", "1800:cross:12"]
    if venue_steps is None:
        presses += ["2200:cross:12", "2700:cross:12"]
        f = 3100
    else:
        # Game Modes > Friendly > Pick Sides
        presses += ["2100:down:12", "2200:cross:12", "2600:cross:12", "3000:cross:12"]
        f = 3400
    if team:
        for _ in range(2 + len(added) - added.index(team)):
            presses.append(f"{f}:left:8")
            f += 40
    f += 60
    if venue_steps is not None:
        # Teams, starting fours, venue, rules.
        presses += [f"{f + i * 400}:cross:12" for i in range(4)]
        menu = [f - 80, f + 600, f + 1000]
        f += 1600
        direction = "left" if venue_steps < 0 else "right"
        for _ in range(abs(venue_steps)):
            presses.append(f"{f}:{direction}:12")
            f += 80
        f += 180
        presses += [f"{f}:cross:12", f"{f + 400}:cross:12", f"{f + 800}:cross:12"]
        return presses, f + 1300, [*menu, f - 40, f + 300], True
    presses += [f"{f}:cross:20", f"{f + 500}:cross:20", f"{f + 1000}:cross:20"]
    return presses, f + 1300, [f - 80, f + 400, f + 900], True


def evidence(log, end, stadium=None, sector=None, picker=False):
    """Check the final game mode, completion and the actual stadium archive read."""
    mode = re.findall(r"\[peek\] 00537C90: ([0-9A-F]{8})", log)
    picked = re.findall(r"\[venue\] \w+: (?:pack )?venue (\d+) (?:chosen|stored)", log)
    proof = {"match": bool(mode and mode[-1] == "00000001"),
             "complete": bool(re.search(rf"stopped after {end} frames, .*frame limit reached", log))}
    if stadium:
        proof["archive_read"] = any(int(first) <= sector < int(first) + int(n)
                                     for first, n in re.findall(r"\[discread\] frame \d+ sector (\d+) count (\d+)", log))
        if picker:
            proof["venue_selected"] = bool(picked and int(picked[-1]) == stadium["id"])
    return proof


def venue_steps(db, venue_id, name):
    """Friendly puts unlocked venues first. The SDK seeds venue ID 0 (Amsterdam)."""
    rows = sorted((r for r in db.table("xdbvenues").rows if r[15]), key=lambda r: r[18])
    unlocked = [r[1] for r in rows if not db.get("xdbvenues", r, "price")]
    if venue_id in unlocked:
        start = unlocked.index(0) if 0 in unlocked else 0
        return unlocked.index(venue_id) - start
    raise ValueError(f"{name} is locked on a fresh card. Omit --picker to force its archive.")


def shot(mods, out, team, stadium, frames, every, keep, renderer="classic", extra_env=(), scenario=None, picker=False):
    """Merge the mods, start the game without a window, press through to a match, write PNG pictures (renderer gpu: the card path)."""
    import restreet_mods, restreet_play
    from PIL import Image
    if frames <= 0 or every <= 0:
        raise ValueError("--frames and --every must be positive")
    if picker and not stadium:
        raise ValueError("--picker requires --stadium")
    if any(not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", kv) for kv in extra_env):
        raise ValueError("--env expects NAME=VALUE")
    base, out = play_layer(), Path(out).resolve()
    if not paths.EXE.is_file():
        raise ValueError("Run ./restreet setup GAME.iso first.")
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=paths.HOME) as tmp:
        tmp = Path(tmp)
        selected = [mod_folder(m) for m in mods]
        metrics = {}
        report = restreet_mods.build(base, MODS, tmp / "layer", selected=selected, metrics=metrics,
                                     only_stadium=None if picker else stadium) if mods else {}
        for warning in report.get("warnings", []):
            print(f"warning  {warning}", file=sys.stderr)
        layer = tmp / "layer" if mods else base
        added = list(metrics.get("teams", {}))
        venue = metrics.get("stadiums", {}).get(stadium)
        if stadium and venue is None:
            raise ValueError(f"{stadium} is not a stadium of these mods")
        sector = None
        if venue:
            _, rows = restreet_mods.base_rows(layer)
            sector = int(rows[f"data/stadium/custom{venue['archive']}.big"][1][2])
        steps = None
        if picker and not scenario:
            import disc_layer, game_db
            db = game_db.GameDB(disc_layer.Layer(layer))
            steps = venue_steps(db, venue["id"], stadium)
        presses, start, menu, skip_intro = route(added, team, scenario, venue_steps=steps)
        (tmp / "game").mkdir(); (tmp / "frames").mkdir()
        cmd = [str(paths.EXE), str(next(paths.DISC.rglob("SLES_537.97"))), "--disc", str(layer), "--patches", str(base / "fe-table.patches"), "--memcard", str(tmp / "card.ps2"),
               "--game-dir", str(tmp / "game"), "--no-record", "--frames", str(start + frames), "--frames-dir", str(tmp / "frames"), "--frame-every", "1000000"]
        if (layer / "layer.patches").is_file(): cmd += ["--patches", str(layer / "layer.patches")]
        for p in presses: cmd += ["--press", p]
        shots = sorted({*menu, *range(start, start + frames, every), start + frames - 1})
        for s in shots: cmd += ["--frame-at", str(s)]
        for d in ("ee-live", "vu-live"): (paths.HOME / "live" / d).mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PS2_", "FS2_"))}
        env.update(restreet_play.RUNTIME_ENV, PS2_SCALE="2", PS2_SCENE="3", PS2_EE_LIVE=str(paths.HOME / "live/ee-live"), PS2_VU_LIVE=str(paths.HOME / "live/vu-live"))
        if renderer == "gpu": env.update(restreet_play.GPU_RENDERER_ENV)
        if report.get("texture_overrides"): env["PS2_TEX_OVERRIDE_DIR"] = str(layer / "textures")
        if skip_intro:
            env["PS2_SKIP_INTRO"] = "1"
        env.update(kv.split("=", 1) for kv in extra_env)  # --env NAME=VALUE: measuring switches of the engine
        env["PS2_PEEK"] = "537c90,4"
        if picker:
            env["PS2_SDK_PICKER_START"] = "1"
        if venue:
            env.update(PS2_VENUE_LOG="1", PS2_TRACE_DISCREAD="1")
        plan = {"press": presses, "start": start, "skip_intro": env.get("PS2_SKIP_INTRO") == "1"}
        (out / "scenario.json").write_text(json.dumps(plan, indent=2) + "\n")
        with (out / "game.log").open("w") as log:
            try:
                code = subprocess.run(cmd, env=env, cwd=paths.EXE.parent, stdout=log, stderr=log, timeout=900).returncode
            except subprocess.TimeoutExpired:
                code = 124
        proof = evidence((out / "game.log").read_text(errors="replace"), start + frames, venue, sector, picker)
        made = []
        for p in sorted((tmp / "frames").glob("*.ppm")):
            Image.open(p).save(out / (p.stem + ".png")); made.append(p.stem + ".png")
        proof["last_picture"] = f"frame_{start + frames - 1:05d}.png" in made
        sheet = [Image.open(out / m).resize((480, 360)) for m in (made if len(made) <= 12 else made[:11]+made[-1:])]
        if sheet:
            im = Image.new("RGB", (480 * min(4, len(sheet)), 360 * ((len(sheet) + 3) // 4)))
            for i, s in enumerate(sheet): im.paste(s, (i % 4 * 480, i // 4 * 360))
            im.save(out / "sheet.png")
        if keep:
            dest = out / "layer"
            shutil.copytree(layer, dest, dirs_exist_ok=True)
            manifest = dest / "disc_manifest.tsv"
            manifest.write_text(manifest.read_text(encoding="utf-8").replace(str(layer), str(dest)), encoding="utf-8")
    ok = code == 0 and all(proof.values())
    result = {"exit": code, "ok": ok, "proof": proof, "pictures": made, "sheet": str(out / "sheet.png") if made else None,
              "log": str(out / "game.log"), "teams": added, "stadium": stadium, "picker": picker}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0 if ok else 1


def schema():
    import menu_content, mod_camera, mod_content
    profile = {"type": "object", "minProperties": 1, "additionalProperties": False,
               "not": {"required": ["distance", "distance_scale"]},
               "properties": {key: {"type": "number", "minimum": low, "maximum": high}
                              for key, (low, high) in mod_content.TRACKING_LIMITS.items()}}
    profiles = [*mod_camera.PROFILES, *(name for group in mod_camera.PROFILES.values() for name in group)]
    text = {"type": "string", "minLength": 1, "maxLength": 20}; free = {"type": "object", "additionalProperties": {"type": ["integer", "string", "number"]}}
    who = {"type": ["string", "integer"], "description": "last name, FIRST LAST, or id; a player of a mod by its key"}
    stat = {"type": "integer", "minimum": 0, "maximum": 99}
    position = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
    fov = {"type": "number", "minimum": 1, "maximum": 178}
    camera = {"oneOf": [
        {"type": "string", "minLength": 1, "description": "Perspective camera node in the stadium GLB"},
        *[{"type": "object", "required": list(fields), "additionalProperties": False,
           "properties": {**{field: position for field in fields}, "fov": fov,
                          "roll": {"type": "number", "minimum": -180, "maximum": 180}}}
          for fields in (("eye", "target"), ("offset",))]]}
    print(json.dumps({"$schema": "https://json-schema.org/draft/2020-12/schema", "title": "ReStreet 2 content.json", "type": "object", "additionalProperties": False, "properties": {
        "players": {"type": "object", "additionalProperties": {"type": "object", "required": ["like"], "not": {"required": ["model", "shirt"]}, "additionalProperties": False, "properties": {
            "like": who, "last_name": text, "first_name": text, "number": {"type": "integer", "minimum": 1, "maximum": 99}, "height": {"type": "integer", "minimum": 30, "maximum": 120},
            "position": {"enum": ["goalkeeper", "defender", "midfielder", "forward"]}, "model": {"type": "string"}, "shirt": {"type": "string"},
            "stats": {"type": "object", "additionalProperties": False, "properties": {s: stat for s in ("pace", "shooting", "skill", "defence", "strength")}},
            "stat_columns": free, "look_columns": free}}},
        "teams": {"type": "object", "additionalProperties": {"type": "object", "required": ["like", "players"], "additionalProperties": False, "properties": {
            "like": who, "name": text, "rating": {**stat, "minimum": 1}, "bench": {"type": "array", "items": who}, "players": {"type": "array", "minItems": 5, "maxItems": 5, "items": who, "description": "the fourth keeps goal"},
            "flag": {"type": "string"}, "columns": free}}},
        "venue_cameras": {"type": "object", "additionalProperties": {"oneOf": camera["oneOf"][1:]}},
        "cameras": {"type": "object", "additionalProperties": False, "properties": {
            view: {"type": "object", "minProperties": 1, "additionalProperties": False,
                   "properties": {"distance_scale": {"type": "number", "minimum": 0.5, "maximum": 2},
                                  "pitch": {"type": "number", "minimum": 0, "maximum": 89}, "fov": fov}}
            for view in ("side", "end")}},
        "stadiums": {"type": "object", "additionalProperties": {"type": "object", "required": ["model"], "not": {"required": ["camera", "cameras"]}, "oneOf": [{"required": ["like"]}, {"required": ["replaces"]}], "additionalProperties": False, "properties": {
            "like": {"type": "string"}, "replaces": {"type": "string"}, "name": {"type": "string", "minLength": 1, "maxLength": 24}, "country": {"type": "string", "minLength": 1, "maxLength": 24},
            "model": {"type": "string"}, "files": {"type": "object", "additionalProperties": {"type": "string"}}, "columns": free,
            "camera": camera,
            "cameras": {"type": "object", "minProperties": 1, "additionalProperties": False,
                        "properties": {key: profile for key in profiles}},
            "preview": {"type": "string", "description": "landscape picture for the venue picker (approximately 16:9)"},
            "movers": {"type": "object", "description": "scene parts that travel: GLB nodes named mover:NAME, modelled at the first point; at most the frame's moving zones (Westway 3)",
                       "additionalProperties": {"type": "object", "required": ["path", "speed"], "additionalProperties": False, "properties": {
                "path": {"type": "array", "minItems": 2, "items": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}, "description": "points in metres, the GLB's axes"},
                "speed": {"type": "number", "exclusiveMinimum": 0, "description": "metres per second"},
                "wait": {"type": ["number", "array"], "minimum": 0, "minItems": 2, "items": {"type": "number", "minimum": 0}, "description": "seconds at each point"}}}}}}},
        "tables": {"type": "object", "additionalProperties": {"type": "object", "additionalProperties": free}},
        "radios": {"type": "object", "description": "radio stations after the game's four; each track: a 16-bit WAV file, or any music file ffmpeg reads",
                   "additionalProperties": {"type": "object", "required": ["tracks"], "additionalProperties": False, "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 24}, "description": {"type": "string", "maxLength": 120},
            "tracks": {"type": "array", "minItems": 1, "maxItems": 25, "items": {"oneOf": [{"type": "string"}, {"type": "object", "required": ["file"],
                "additionalProperties": False, "properties": {"file": {"type": "string"}, "title": {"type": "string", "maxLength": 60},
                "artist": {"type": "string", "maxLength": 60}, "album": {"type": "string", "maxLength": 60},
                "bpm": {"type": "number", "minimum": 40, "maximum": 250}}}]}}}}},
        "memory": {"type": "array", "items": {"type": "object", "required": ["address", "value"], "additionalProperties": False, "properties": {
            "address": {"type": ["string", "integer"]}, "bytes": {"enum": [1, 2, 4]}, "value": {"type": "number"}, "why": {"type": "string"}}}},
        "menus": menu_content.schema()}}, indent=1))


# What stops a command because of the modder's files, options or setup: said in one line.
PROBLEMS = (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, struct.error, ArithmeticError, RecursionError,
            subprocess.SubprocessError, ModuleNotFoundError)


def checked(a):
    """The check command. With --json there is a report even when it stops before it has one: the reason is its error."""
    try:
        if a.target:
            import runtimes, sdk_release
            try: return sdk_release.check_target(mod_folder(a.mod), a.target, a.strict, a.json)
            except runtimes.Refused as error: raise ValueError(str(error)) from error
        return check(a.mod, a.json, a.strict, a.installed)
    except (*PROBLEMS, SystemExit) as error:
        if not a.json or isinstance(error, SystemExit) and not isinstance(error.code, str): raise
        if isinstance(error, ModuleNotFoundError) and not sdk_errors.missing_package(error): raise
        print(json.dumps({"packs": [], "errors": [sdk_errors.explain(error)], "warnings": [], "metrics": {}}))
        return 1


def main(argv=None):
    if not (argv or sys.argv[1:]): print(__doc__); return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new"); p.add_argument("kind", choices=KINDS); p.add_argument("name"); p.add_argument("--into", type=Path)
    p = sub.add_parser("check")
    p.add_argument("mod", nargs="?")
    p.add_argument("--json", action="store_true", help="machine-readable diagnostics and metrics")
    p.add_argument("--strict", action="store_true", help="also fail on warnings")
    p.add_argument("--target", help="use this exact release tag or main-<full SHA> without activating it")
    p.add_argument("--installed", action="store_true", help="check the pack together with the installed mods that are on: overlaps, ids")
    sub.add_parser("version").add_argument("--json", action="store_true", help="JSON is the default")
    p = sub.add_parser("versions")
    p.add_argument("--json", action="store_true", help="JSON is the default")
    p.add_argument("--remote", action="store_true", help="include published releases and main from GitHub")
    p = sub.add_parser("compatibility")
    p.add_argument("mod")
    p.add_argument("--target", help="compare against a tag or main-<full SHA>")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("tidy-textures", help="find unindexed, generated HD pictures")
    p.add_argument("mod")
    p.add_argument("--apply", action="store_true", help="move listed files to a new backup beside textures/")
    imports = sub.add_parser("import").add_subparsers(dest="asset", required=True)
    p = imports.add_parser("player", help="fit an upright rigged GLB or glTF")
    p.add_argument("input", type=Path)
    p.add_argument("out", type=Path, nargs="?", help="output GLB, required unless --bones")
    p.add_argument("--config", type=Path, help="JSON with bones, real_height, metres_per_unit, rotate_y, atlas_boost")
    p.add_argument("--bones", action="store_true", help="only print the inferred bone map")
    p.add_argument("--atlas", type=Path, help="also save the 256x256 atlas as a PNG")
    p = imports.add_parser("stadium", help="convert GLB or glTF geometry and materials")
    p.add_argument("input", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--center", nargs=3, type=float, default=(0, 0, 0), help="point to put at the pitch centre before scaling")
    p.add_argument("--scale", type=float, default=1, help="metres per source unit")
    p.add_argument("--rotate-y", type=float, default=0, help="degrees around +y")
    p.add_argument("--max-side", type=int, default=1024, help="texture size cap in pixels")
    p.add_argument("--mirror-x", action="store_true", help="mirror x and reverse winding on export")
    p.add_argument("--drop", action="append", default=[], help="omit this material name (repeatable)")
    p = sub.add_parser("preview")
    p.add_argument("input", type=Path, help="stadium GLB or glTF")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--camera", help="use a named camera node from the scene")
    p.add_argument("--eye", type=float, nargs=3)
    p.add_argument("--target", type=float, nargs=3)
    p.add_argument("--fov", type=float, help="vertical field of view, degrees")
    p = sub.add_parser("shot"); p.add_argument("mods", nargs="*"); p.add_argument("--out", required=True); p.add_argument("--team"); p.add_argument("--stadium")
    p.add_argument("--frames", type=int, default=600); p.add_argument("--every", type=int, default=100); p.add_argument("--keep-layer", action="store_true")
    p.add_argument("--scenario", type=Path, help="replay a shot scenario.json instead of the default menu script")
    p.add_argument("--picker", action="store_true", help="select --stadium through Friendly and verify its id")
    p.add_argument("--renderer", choices=("classic", "gpu"), default="classic")
    p.add_argument("--env", action="append", default=[], metavar="NAME=VALUE", help="an engine switch for this run (repeatable)")
    p = sub.add_parser("list"); p.add_argument("what", choices=("players", "teams", "stadiums", "cameras", "tables", "files", "textures")); p.add_argument("word", nargs="?")
    p = sub.add_parser("show"); p.add_argument("table"); p.add_argument("id", nargs="?")
    p = sub.add_parser("find"); p.add_argument("text")
    p = sub.add_parser("get"); p.add_argument("file"); p.add_argument("out")
    p = sub.add_parser("picture"); p.add_argument("mod"); p.add_argument("key")
    p = sub.add_parser("pack")
    p.add_argument("mod")
    p.add_argument("--source", action="store_true", help="text sources only, no game setup required")
    p.add_argument("--release", action="store_true", help="produce ZIP, checksum and restreet-mod.json")
    p.add_argument("--tag", help="release tag, default v<mod version>")
    p.add_argument("--commit", help="full release commit SHA, default mod repository HEAD")
    p.add_argument("--manual-setup", action="store_true", help="install disabled until local preparation is complete")
    p.add_argument("--dry-run", action="store_true", help="check the exact selection without creating a ZIP")
    p.add_argument("--out", type=Path)
    sub.add_parser("schema")
    p = sub.add_parser("rig"); p.add_argument("out", type=Path)
    import sdk_menu
    sdk_menu.add_arguments(sub)
    a = ap.parse_args(argv)
    if a.cmd == "menu": return sdk_menu.main(a)
    if a.cmd in ("version", "versions", "compatibility") or a.cmd == "check" and a.target:
        import sdk_release, runtimes
        try:
            if a.cmd == "version":
                print(json.dumps(sdk_release.current()))
            elif a.cmd == "versions":
                print(json.dumps(sdk_release.available(a.remote)))
            elif a.cmd == "compatibility":
                result = sdk_release.compatibility(mod_folder(a.mod), a.target)
                print(json.dumps(result) if a.json else f"{result['mod']} — {result['status']}: {result['why']}")
                return int(result["status"] == "incompatible")
            else:
                if not a.mod:
                    ap.error("check --target requires a mod folder")
                return checked(a)
        except runtimes.Refused as exc:
            raise ValueError(str(exc)) from exc
        return 0
    if a.cmd in ("import", "preview"):
        return author(a)
    if a.cmd == "tidy-textures":
        import make_hd_pack
        print(json.dumps(make_hd_pack.tidy(mod_folder(a.mod), apply=a.apply)))
        return 0
    if a.cmd == "rig":
        import rig
        rig.template(a.out, rig.load()); print(a.out); return 0
    if a.cmd == "new": return new(a.kind, a.name, a.into)
    if a.cmd == "check": return checked(a)
    if a.cmd == "shot": return shot(a.mods, a.out, a.team, a.stadium, a.frames, a.every, a.keep_layer, a.renderer, a.env, a.scenario, a.picker)
    if a.cmd == "list": return list_(a.what, a.word)
    if a.cmd == "show": return show(a.table, a.id)
    if a.cmd == "find": return find(a.text)
    if a.cmd == "get": return get(a.file, a.out)
    if a.cmd == "picture": return picture(a.mod, a.key)
    if a.cmd == "pack":
        if not a.release and (a.tag is not None or a.commit is not None or a.manual_setup):
            ap.error("--tag, --commit and --manual-setup require --release")
        return pack(a.mod, a.source, a.dry_run, a.out, release=a.release, tag=a.tag, commit=a.commit, manual_setup=a.manual_setup)
    return schema()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except PROBLEMS as error:
        if isinstance(error, ModuleNotFoundError) and not sdk_errors.missing_package(error): raise
        print(f"sdk: {sdk_errors.explain(error)}", file=sys.stderr)
        sys.exit(1)
