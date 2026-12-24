"""What this install was prepared from, what changed since, and what has to be done about it.

Each part of the game has a fingerprint, a SHA-256 of its own inputs' content (file names and bytes, never times):

  engine         engine sources that are compiled into the program and the translator (ENGINE_INPUTS)      changed: compile
  toolchain      the compiler's version line, every CMake option and flag restreet build gives, pinned downloads   changed: compile
  translation    the translator, the game's program from the disc and TRANSLATION_INPUTS: build/generated/stamp, as restreet build
                 writes it                                                                                 changed: translate, compile
  mod_converter  the converters of mod content (mod_cache.MODULES, Pillow and numpy versions); compared with the one the last
                 conversion used (DATA/cache/mods/converter, written at play), since a build converts nothing    changed: reconvert_mods
  menu_layers    the menu layers' edit scripts and the disc (restreet_play.stamp)                          changed: regenerate_layers
  disc           the extracted disc's manifest                                                             missing: extract_disc (the ISO)

Nothing else is an input: launcher/, docs/, the SDK's authoring tools (tools/sdk*.py, docs/sdk*.md) and the rest of tools/ never make
the game build again. DATA/install.json records the fingerprints of the last successful build (written last, whole or not at all);
`restreet status` compares them with the source as it is now. DATA/restreet.lock.json records the exact runtime and mods.
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import data_layout, versions  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = 1
# The inputs of each fingerprint, the one place they are listed. Relative to the source folder.
ENGINE_INPUTS = ("engine/CMakeLists.txt", "engine/cmake", "engine/host", "engine/recomp", "engine/runtime")  # not engine/tests, tools, scripts, third_party
TRANSLATION_INPUTS = ("game/entries.txt", "game/code-edits.json", "game/hooks.inc", "tools/game_edits.py")  # with eerecomp and the game's program
# what each operation is done by: setup (needs the ISO), build, or play (before the game starts, on its own)
WHEN = {"extract_disc": "setup", "repair": "build", "compile": "build", "translate": "build",
        "reconvert_mods": "play", "regenerate_layers": "play", "rebuild_mod": "play"}
BLOCKING = {"extract_disc", "repair"}  # the game cannot start until these are done
# what CMake and Ninja make in a build folder: repair removes these and the program, nothing else there
CMAKE_OUTPUTS = ("CMakeCache.txt", "CMakeFiles", "build.ninja", ".ninja_deps", ".ninja_log", "cmake_install.cmake", "compile_commands.json",
                 "CTestTestfile.cmake")


def tree_hash(root: Path, rels) -> str:
    """SHA-256 of the sorted relative paths and bytes of every file below rels (names starting with a dot and __pycache__ left out)."""
    files = []
    for rel in rels:
        at = root / rel
        if at.is_file(): files.append(rel)
        for parent, dirs, names in os.walk(at):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
            files += [Path(parent, n).relative_to(root).as_posix() for n in names if not n.startswith(".")]
    h = hashlib.sha256()
    for rel in sorted(files):
        data = (root / rel).read_bytes()
        h.update(f"{rel}\0{len(data)}\0".encode()); h.update(data)
    return h.hexdigest()


def text_hash(*parts) -> str:
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()


# --- the inputs restreet build uses (it calls these, so both always agree) ---

def flag_path(path) -> str:
    """A path inside the compiler flags, which CMake passes on as one line of text: with a space in it (macOS's Application Support) it needs quotes."""
    return f'"{path}"' if " " in str(path) else str(path)


def game_flags(build: Path) -> str:
    """The compiler flags of the game: the processor's (tools/host_cpu.py) and the profile of restreet tune, by its hash."""
    import host_cpu
    flags, profile = host_cpu.flags(), build / "game.profdata"
    if profile.is_file():  # the profile's hash in the flags: a new profile (./restreet tune again) compiles everything again with it
        stamp = hashlib.sha256(profile.read_bytes()).hexdigest()[:12]
        flags += f" -fprofile-use={flag_path(profile)} -Wno-profile-instr-unprofiled -Wno-profile-instr-out-of-date -DPS2_PGO_STAMP=0x{stamp}"
    return flags


def game_pch() -> str:
    import toolchain
    # Zig wraps clang with its own cache and does not implement all PCH flags.
    return "OFF" if sys.platform.startswith("linux") and toolchain.wanted() else "ON"


def configure_args() -> list[str]:
    """Every CMake option restreet's cmake_configure gives (both build folders): generator, build type, wgpu-native, the compiler and SDL2."""
    import paths, toolchain  # the compiler and SDL2 it downloaded, else clang++ from PATH
    return ["-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release", f"-DPS2_WGPU_DIR={paths.WGPU}", *toolchain.cmake_args()]


def game_args(flags: str, generated: Path) -> list[str]:
    """The game's own CMake options (restreet compile_game), after configure_args."""
    return [f"-DPS2_GENERATED={generated}", f"-DCMAKE_CXX_FLAGS={flags}", f"-DPS2_GAME_PCH={game_pch()}"]


def pinned_versions(root: Path = ROOT) -> list[str]:
    """The third-party releases setup downloads (tools/toolchain.py, engine/scripts/fetch_wgpu.sh): another one compiles again."""
    import toolchain
    pins = [f"{name} {pin[0]} {pin[1]}" for name, pin in sorted(toolchain.PINS.items())]
    try: wgpu = re.search(r"^pinned=(\S+)", (root / "engine/scripts/fetch_wgpu.sh").read_text(), re.M)
    except OSError: wgpu = None
    return [*pins, f"sdl {toolchain.SDL_VERSION} {toolchain.SDL_HEADERS[1]}", f"wgpu {wgpu[1] if wgpu else '?'}"]


def toolchain_identity(build: Path, root: Path = ROOT) -> str:
    """What makes the same sources compile differently: the compiler's version line, every CMake option and flag of the game, and the
    pinned third-party versions."""
    args = configure_args()
    cxx = next((a.split("=", 1)[1] for a in args if a.startswith("-DCMAKE_CXX_COMPILER=")), "clang++")
    try:
        found = shutil.which(cxx) or cxx
        out = subprocess.run([found, "--version"], capture_output=True, text=True, timeout=30).stdout
        version = out.splitlines()[0].strip() if out.strip() else f"{cxx}: no version"
    except (OSError, subprocess.SubprocessError):
        version = f"{cxx}: not found"
    return "\n".join([version, *args, *game_args(game_flags(build), build / "generated"), *pinned_versions(root)])


def translation_fingerprint(eerecomp: Path, elf: Path, root: Path = ROOT) -> str:
    """build/generated/stamp: the translator, the game's program and TRANSLATION_INPUTS."""
    h = hashlib.sha256(eerecomp.read_bytes() + elf.read_bytes())
    for rel in TRANSLATION_INPUTS: h.update((root / rel).read_bytes())
    return h.hexdigest()


def layer_stamps(disc: Path, root: Path = ROOT) -> dict:
    """The stamp each menu layer (DATA/layers/KIND/stamp) is made with."""
    import restreet_play
    return {kind: restreet_play.stamp(disc, screens, root / "tools") for kind, screens in restreet_play.LAYERS.items()}


def mod_cache_stamp() -> str:
    import mod_cache
    return mod_cache.STAMP


def converter_fingerprint(root: Path = ROOT) -> str | None:
    import mod_cache
    try: return mod_cache.fingerprint(root / "tools").hex()
    except ImportError: return None  # no Pillow or numpy: mods cannot be converted anyway (restreet doctor says so)


class Install:
    """Where one install's parts are: the source, the data folder, build/, the extracted disc, the program."""

    def __init__(self, root: Path, data: Path, build: Path, disc: Path, exe: Path):
        self.root, self.data, self.build, self.disc, self.exe = map(Path, (root, data, build, disc, exe))
        self.eerecomp = self.build / "tools" / ("eerecomp.exe" if sys.platform == "win32" else "eerecomp")
        self.stamp = self.build / "generated" / "stamp"

    @classmethod
    def here(cls, root: Path = ROOT):
        import paths
        return cls(root, paths.HOME, paths.BUILD, paths.DISC, paths.EXE)

    def elf(self) -> Path | None:
        """The game's program in the extracted disc (game/discs.json names it)."""
        if not (self.disc / "disc_manifest.tsv").is_file(): return None
        name = next(iter(json.loads((self.root / "game" / "discs.json").read_text()).values()))["elf"]
        return next(iter(self.disc.rglob(name)), None)

    def fingerprints(self, toolchain: str | None = None) -> dict:
        """Each part's fingerprint as the source and data are now; None where it cannot be known (no disc, no translator yet)."""
        manifest = self.disc / "disc_manifest.tsv"
        disc_ok = manifest.is_file()
        elf = self.elf()
        return {
            "engine": tree_hash(self.root, ENGINE_INPUTS),
            "toolchain": text_hash(toolchain if toolchain is not None else toolchain_identity(self.build, self.root)),
            "translation": translation_fingerprint(self.eerecomp, elf, self.root) if elf and self.eerecomp.is_file() else None,
            "mod_converter": converter_fingerprint(self.root),
            "menu_layers": text_hash(*sorted(layer_stamps(self.disc, self.root).items())) if disc_ok else None,
            "disc": hashlib.sha256(manifest.read_bytes()).hexdigest() if disc_ok else None,
        }

    # --- what was prepared ---

    def record_path(self) -> Path:
        if self.build.resolve() == (self.data / "build").resolve() or not self.build.resolve().is_relative_to((self.data / "build").resolve()):
            return self.data / "install.json"
        return self.build / "install.json"

    def reuse(self, source: "Install") -> bool:
        """Copy verified build outputs between releases with identical compilation inputs."""
        if self.build.resolve() == source.build.resolve() or self.exe.exists():
            return False
        previous = source.manifest()
        if not previous or not source.exe.is_file() or not source.stamp.is_file():
            return False
        old, wanted = source.fingerprints(), self.fingerprints()
        recorded = previous["fingerprints"]
        if any(old[k] != recorded.get(k) for k in ("engine", "toolchain", "translation", "disc")):
            return False
        if not old["disc"] or old["disc"] != wanted["disc"] or old["engine"] != wanted["engine"]:
            return False
        if not old["translation"] or not self.elf() or source.stamp.read_text().strip() != old["translation"]:
            return False
        if old["translation"] != translation_fingerprint(source.eerecomp, self.elf(), self.root):
            return False
        if old["toolchain"] != text_hash(toolchain_identity(source.build, self.root)):
            return False
        for rel in ("tools/toolchain.py", "engine/scripts/fetch_wgpu.sh"):
            if tree_hash(source.root, (rel,)) != tree_hash(self.root, (rel,)):
                return False
        if (source.build / "game.profdata").exists() or (self.build / "game.profdata").exists():
            return False
        self.build.mkdir(parents=True, exist_ok=True)
        for directory in (self.stamp.parent, self.eerecomp.parent, self.exe.parent):
            directory.mkdir(parents=True, exist_ok=True)
        # The stamp says the translated code is whole, so it goes first and comes back last: a copy stopped half-way is never compiled
        # as if it were all there, and files of an older translation do not stay between the new ones.
        self.stamp.unlink(missing_ok=True)
        shutil.rmtree(self.stamp.parent)
        shutil.copytree(source.stamp.parent, self.stamp.parent, copy_function=shutil.copy2, ignore=lambda folder, _names:
                        [source.stamp.name] if Path(folder) == source.stamp.parent else [])
        shutil.copy2(source.eerecomp, self.eerecomp)
        for dll in (*source.exe.parent.glob("*.dll"), *source.eerecomp.parent.glob("*.dll")):
            shutil.copy2(dll, self.exe.parent if dll.parent == source.exe.parent else self.eerecomp.parent)
        part = self.stamp.with_name("stamp.part")
        shutil.copy2(source.stamp, part)
        os.replace(part, self.stamp)
        # The record, then the executable last: without it a stopped copy is always eligible to retry.
        self.record(self.fingerprints())
        part = self.exe.with_name(self.exe.name + ".part")
        shutil.copy2(source.exe, part)
        os.replace(part, self.exe)
        return True

    def manifest(self) -> dict | None:
        m = data_layout.read_json(self.record_path())
        return m if isinstance(m, dict) and m.get("schema") == SCHEMA and isinstance(m.get("fingerprints"), dict) else None

    def legacy(self) -> bool:
        """Prepared before install records: launcher.json says setup was done, or a build is there, and no install.json."""
        if self.manifest(): return False
        settings = data_layout.read_json(self.data / "launcher.json")
        return bool(isinstance(settings, dict) and settings.get("setup_done")) or self.exe.is_file() or self.stamp.is_file()

    def record(self, fingerprints: dict, now=None) -> dict:
        """After a successful build: DATA/install.json, written last and whole."""
        m = {"schema": SCHEMA, "components": versions.components(self.root), "commit": commit(self.root), "fingerprints": fingerprints,
             "prepared_at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        data_layout.write_json(self.record_path(), m)
        return m

    # --- what to do ---

    def operations(self, fp: dict, mods_now: dict | None = None) -> list[dict]:
        """[{op, component, reason, when}], from the fingerprints now (fp), the last install record and what is in build/ and DATA."""
        ops, m = [], self.manifest()
        was = (m or {}).get("fingerprints", {})
        add = lambda op, component, reason: ops.append({"op": op, "component": component, "reason": reason, "when": WHEN[op]})
        if fp["disc"] is None:
            add("extract_disc", "disc", "the game's files are not extracted yet: setup needs your disc image")
        if not self.exe.is_file():
            add("repair", "engine", "the game program is not built" if not self.build.is_dir() else "the game program is missing from build/")
        elif m is None:
            add("compile", "engine", "this install has no record of the engine it was built from (made before install records); "
                                     "compiling again only compiles what changed")
        else:
            if was.get("engine") != fp["engine"]: add("compile", "engine", "the engine's sources changed")
            if was.get("toolchain") != fp["toolchain"]: add("compile", "toolchain", "the compiler or its options changed")
        if fp["disc"] is not None:
            if not self.stamp.is_file():
                add("repair", "translation", "the translated game code is missing or was stopped half-way")
            elif fp["translation"] is None:
                add("translate", "translation", "the translator is not built: the game code is checked once it is")
            elif self.stamp.read_text().strip() != fp["translation"]:
                add("translate", "translation", "the game integration changed (game/, tools/game_edits.py or the translator)")
            elif m is not None and self.exe.is_file() and was.get("translation") != fp["translation"]:
                add("compile", "translation", "the game code was translated again, but the build stopped before it was compiled")
            if any(o["component"] == "translation" and o["op"] != "compile" for o in ops) and not any(o["op"] in ("compile", "repair") and o["component"] == "engine" for o in ops):
                add("compile", "translation", "the new game code is compiled")
            for kind, want in layer_stamps(self.disc, self.root).items():
                at = self.data / "layers" / kind
                if at.is_dir() and (not (at / "stamp").is_file() or (at / "stamp").read_text() != want):
                    add("regenerate_layers", f"menu_layers/{kind}", f"the {kind} menu layer's edits changed or it is incomplete")
        # what the last conversion used (mod_cache.record, at play): a build converts nothing, so install.json cannot say
        try: converted = (self.data / "cache" / "mods" / mod_cache_stamp()).read_text().strip()
        except OSError: converted = None
        if fp["mod_converter"] and converted not in (None, fp["mod_converter"]) and mods_now:
            add("reconvert_mods", "mod_converter", "the mod converters changed: mods' teams, players and stadiums are converted again")
        locked = (read_lock(self.data) or {}).get("mods", {})
        for key, mod in sorted((mods_now or {}).items()):
            old = locked.get(key)
            if not mod["enabled"] or old is None or not old.get("enabled"): continue
            if old.get("version") != mod["version"]:
                add("rebuild_mod", f"mods/{key}", f"{key} {old.get('version')} -> {mod['version']}")
            elif old.get("sha256") != mod["sha256"]:
                add("rebuild_mod", f"mods/{key}", f"{key} {mod['version']}: its files changed")
        return ops

    def status(self, toolchain: str | None = None, *, persist_hashes=True) -> dict:
        fp = self.fingerprints(toolchain)
        mods = mod_states(self.data, persist_hashes=persist_hashes)
        ops = self.operations(fp, mods)
        m = self.manifest()
        return {"installed": {"components": m.get("components"), "commit": m.get("commit"), "prepared_at": m.get("prepared_at")} if m else None,
                "bundled": {"components": versions.components(self.root), "commit": commit(self.root)},
                "operations": ops, "playable": self.exe.is_file() and fp["disc"] is not None and not any(o["op"] in BLOCKING for o in ops),
                "legacy": self.legacy(), "fingerprints": fp}

    def repair(self, ops: list[dict], rebuild) -> list[str]:
        """Removes the regenerable parts status says are broken, then rebuild() makes them again (restreet build); returns what was removed.
        Persistent data (data_layout.PERSISTENT) is never touched. Of the program's folder only the program and CMake's own files go: the
        engine keeps quick saves (states/) and reports beside the program when it runs without a card (quick_keys.inc base_dir). A folder
        that is not plainly a CMake build folder below build/ is refused (ValueError) before anything is removed."""
        removed = []
        broken = {o["component"] for o in ops if o["op"] == "repair"} | {o["component"] for o in ops if o["op"] == "regenerate_layers"}
        out = self.exe.parent
        program = "engine" in broken and out.exists()
        # Nothing to remove without a program and a finished CMake tree: a reused build whose program disappeared, or a repair or a first
        # build stopped before CMake was done. The folder stays as it is and build() configures it.
        if (program and not self.exe.exists() and not (out / "CMakeCache.txt").exists() and not (out / "build.ninja").exists()
                and out.resolve() == self.build.resolve() / "game"):
            program = False
        if program:
            inside = out.resolve().is_relative_to(self.build.resolve()) and out.resolve() != self.build.resolve()
            if not inside or not (out / "CMakeCache.txt").is_file():
                raise ValueError(f"{out} is not a build folder of restreet build ({'no CMakeCache.txt in it' if inside else 'not inside ' + str(self.build)}): "
                                 "nothing was removed. Run ./restreet build, or move what you keep there and delete the folder yourself.")
        def remove(path: Path):
            if not path.exists() and not path.is_symlink(): return
            try: rel = path.resolve().relative_to(self.data.resolve())
            except ValueError: rel = None
            if rel is not None: data_layout.remove_regenerable(self.data, rel.as_posix())
            else: shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()  # a build folder outside the data folder (a checkout's build/)
            removed.append(str(path))
        if "translation" in broken: remove(self.build / "generated")
        if program:
            for lib in [*out.glob("*.a"), *out.glob("*.lib")]: remove(lib)
            # CMakeCache.txt last: it is what says this is a build folder, so a repair stopped half-way can be run again
            for name in (self.exe.name, *reversed(CMAKE_OUTPUTS)): remove(out / name)
        for c in sorted(broken):
            if c.startswith("menu_layers/"): remove(self.data / "layers" / c.split("/", 1)[1])
        if broken & {"engine", "translation"} or any(o["when"] == "build" for o in ops): rebuild()
        return removed


def commit(root: Path = ROOT) -> str | None:
    """The source's commit: Git's in a checkout, else the .restreet-commit a launcher bundle carries (launcher/scripts/stage_restreet.sh)."""
    if (root / ".git").exists() and shutil.which("git"):
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if out: return out
    try: return (root / ".restreet-commit").read_text().strip() or None
    except OSError: return None


# --- mods and the lockfile ---

def pack_hash(folder: Path) -> str:
    """SHA-256 of a mod folder's content: sorted relative paths and bytes (names starting with a dot, such as .git, left out)."""
    return tree_hash(folder, [p.name for p in folder.iterdir() if not p.name.startswith(".")])


class PackHashes:
    """Hashes of mod folders, kept in a cache file (DATA/cache/pack-hashes.json) while no file of the folder changed size or time:
    {folder name: {"sig": ..., KIND: hash}}. Kinds: "sha256" (pack_hash, the lockfile) and "snapshot" (snapshot_identity.pack_hash)."""

    def __init__(self, path: Path | None):
        self.path = path
        self.old = (data_layout.read_json(path) if path else None) or {}
        self.new = {}

    @staticmethod
    def signature(folder: Path) -> str:
        sig = hashlib.sha256()
        for parent, dirs, names in os.walk(folder):
            dirs[:] = sorted(x for x in dirs if not x.startswith("."))
            for n in sorted(names):
                st = Path(parent, n).stat(); sig.update(f"{Path(parent, n).relative_to(folder)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
        return sig.hexdigest()

    def get(self, folder: Path, kind: str, compute) -> str:
        folder = Path(folder)
        entry = self.new.get(folder.name)
        if entry is None:
            sig, known = self.signature(folder), self.old.get(folder.name)
            entry = dict(known) if isinstance(known, dict) and known.get("sig") == sig else {"sig": sig}
            self.new[folder.name] = entry
        if not isinstance(entry.get(kind), str): entry[kind] = compute(folder)
        return entry[kind]

    def save(self, keep_others=True) -> None:
        """keep_others: folders not asked about this time keep their entries (False: only those asked about, the rest are gone)."""
        out = {**(self.old if keep_others else {}), **self.new}
        if self.path and out != self.old:
            try: data_layout.write_json(self.path, out)
            except OSError: pass


def mod_states(data: Path, *, persist_hashes=True) -> dict:
    """Every mod of DATA/mods: {key: {folder, version, sha256, enabled}}; key is the folder's name without .off. Hashes are kept in
    DATA/cache/pack-hashes.json while no file's size or time changed (PackHashes)."""
    mods = data / "mods"
    if not mods.is_dir(): return {}
    off = set()
    if (data / "mods.list").is_file():
        for line in (data / "mods.list").read_text(encoding="utf-8", errors="replace").splitlines():
            p = line.split("\t")
            if len(p) == 3 and p[0] == "0": off.add(p[1])
    hashes, out = PackHashes(data / "cache" / "pack-hashes.json"), {}
    for d in sorted(mods.iterdir()):
        if not d.is_dir() or d.name.startswith(".") or not (d / "mod.json").is_file(): continue
        try: meta = json.loads((d / "mod.json").read_text(encoding="utf-8-sig")); meta = meta if isinstance(meta, dict) else {}
        except (OSError, ValueError, RecursionError): meta = {}
        sha = hashes.get(d, "sha256", pack_hash)
        off_folder = d.name.casefold().endswith(".off")
        key = d.name[:-4] if off_folder else d.name
        from mod_releases import receipt
        out[key] = {"release": receipt(d), "folder": d.name, "version": meta.get("version"), "sha256": sha, "enabled": not off_folder and d.name not in off}
    if persist_hashes: hashes.save(keep_others=False)  # every folder was asked about: the entries of removed mods go
    return out


def read_lock(data: Path) -> dict | None:
    lock = data_layout.read_json(data / "restreet.lock.json")
    if not isinstance(lock, dict) or not isinstance(lock.get("mods", {}), dict): return None
    return {**lock, "mods": {k: m for k, m in lock.get("mods", {}).items() if isinstance(m, dict)}}


def make_lock(root: Path, data: Path, sources: dict | None = None, *, persist_hashes=True) -> dict:
    """The lockfile: this runtime and every mod with its version, source, content hash and state. sources: {key: where it came
    from} for mods just added; the others keep the source the last lockfile recorded, else "local"."""
    comps, old = versions.components(root), (read_lock(data) or {}).get("mods", {})
    mods = {}
    for key, m in mod_states(data, persist_hashes=persist_hashes).items():
        source = (sources or {}).get(key) or (old.get(key) or {}).get("source") or "local"
        mods[key] = {"version": m["version"], "source": source, "sha256": m["sha256"], "enabled": m["enabled"]}
        if release := m["release"]:
            mods[key].update(source=release["repo"], tag=release["manifest"]["tag"], archive_sha256=release["manifest"]["sha256"])
    return {"runtime": {"version": comps["runtime"], "commit": commit(root), "engine": comps["engine"], "sdk": comps["sdk"]}, "mods": mods}


def write_lock(root: Path, data: Path, sources: dict | None = None) -> dict:
    lock = make_lock(root, data, sources)
    data_layout.write_json(data / "restreet.lock.json", lock)
    return lock


@contextlib.contextmanager
def switching(data: Path, turned_on):
    """All of the switches made inside, or none: DATA/mods.list and the lockfile are kept in the journal mod_releases.recover reads, which
    every command that changes the install runs first (0.1.2's too). turned_on: the folders about to be turned on; one named NAME.off
    is renamed by that, so the list to go back to says NAME is off."""
    import mod_releases
    root, listing, lock = mod_releases.transaction_root(data), data / "mods.list", data / "restreet.lock.json"
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="change-", dir=root))
    try:
        before = listing.read_text(encoding="utf-8", errors="replace") if listing.is_file() else ""
        if before and not before.endswith("\n"): before += "\n"
        before += "".join(f"0\t{f[:-4]}\t{f[:-4]}\n" for f in turned_on if f.casefold().endswith(".off"))
        if before: (work / "before.list").write_text(before, encoding="utf-8")
        journal = {"id": work.name, "replace": [], "disabled": []}
        if lock.is_file(): shutil.copyfile(lock, work / "before.lock")
        else: journal["lock_absent"] = True
        data_layout.write_json(root / "pending.json", journal)
        yield
        (work / "committed").touch()
        (root / "pending.json").unlink()
    except BaseException:
        mod_releases.recover(data)
        raise
    finally:
        if not (root / "pending.json").exists(): shutil.rmtree(work, ignore_errors=True)


def import_lock(root: Path, data: Path, lock: dict, switch, check=None) -> dict:
    """Makes the mods' on/off state that of lock: switch(folder, on) turns one mod on or off. Mods the lock does not name are turned
    off. Nothing is downloaded: missing mods and other versions are reported (installing them comes with mod releases).
    check(folders on afterwards, without .off) is asked first and refuses by raising: nothing is switched then."""
    if not isinstance(lock, dict) or not isinstance(lock.get("mods"), dict):
        raise ValueError("not a ReStreet lockfile: it has no mods")
    have = mod_states(data)
    applied, missing, mismatched, turns = [], [], [], {}
    for key, want in sorted(lock["mods"].items()):
        m = have.get(key)
        if not isinstance(want, dict): continue
        if m is None:
            missing.append({"mod": key, "version": want.get("version"), "source": want.get("source")}); continue
        if want.get("version") != m["version"]:
            mismatched.append({"mod": key, "want": want.get("version"), "have": m["version"], "why": "another version"})
        elif want.get("sha256") and want["sha256"] != m["sha256"]:
            mismatched.append({"mod": key, "want": want.get("version"), "have": m["version"], "why": "same version, other files"})
        on = bool(want.get("enabled", True))
        if on != m["enabled"]: turns[key] = on
        applied.append({"mod": key, "enabled": on})
    for key, m in sorted(have.items()):
        if key not in lock["mods"] and m["enabled"]:
            turns[key] = False; applied.append({"mod": key, "enabled": False})
    if check is not None:
        check(sorted(key for key, m in have.items() if turns.get(key, m["enabled"])))
    if turns:
        with switching(data, [m["folder"] for key, m in have.items() if turns.get(key)]):
            for key, on in sorted(turns.items(), key=lambda t: t[1]):  # off first: what is on is never two at once that the lock keeps apart
                switch(have[key]["folder"], on)
            write_lock(root, data)
    runtime = lock.get("runtime") if isinstance(lock.get("runtime"), dict) else {}
    here = versions.components(root)
    return {"applied": applied, "missing": missing, "mismatched": mismatched,
            "runtime": {"want": runtime.get("version"), "have": here["runtime"], "same": runtime.get("version") == here["runtime"]}}
