"""What the build needs that the computer may lack, downloaded once by ./restreet setup into paths.THIRD (engine/third_party, or
DATA/third_party when the launcher runs it), so a player installs nothing by hand.

Windows (x86-64): always
  llvm-mingw   the clang++ that builds the game (and compiles game code while playing), UCRT
  sdl2         SDL2 built for mingw (window, sound, controllers)
  wgpu-native  the GPU renderer, the windows-x86_64-gnu release (the same one engine/scripts/fetch_wgpu.sh pins)
Linux (x86-64, ARM64): when the launcher asks for it (RESTREET_TOOLCHAIN=own), or when the computer has no clang++ that can
  build the game / no SDL2
  zig          Zig's clang++ (clang 22 with LLD, libc++ and the C library headers it needs: no package of the distribution);
               zig-cc/bin holds clang++, clang, llvm-ar and llvm-ranlib that call it
  sdl2         libSDL2-2.0.so.0 from the pysdl2-dll wheel (it loads X11, Wayland, PulseAudio, PipeWire itself when it runs) and
               the headers of the same SDL release, with a CMake package (lib/cmake/SDL2)
  wgpu-native  the linux release (instead of engine/scripts/fetch_wgpu.sh, which needs curl and unzip)

Each archive is checked against the SHA-256 below before it is unpacked. A file saved by hand into paths.DOWNLOADS (<repo>/downloads/,
or DATA/downloads) under its own name is used instead of downloading, as engine/scripts/fetch_lib.sh does. Python only (no sh, curl,
unzip). cmake and ninja are not here: the launcher brings them, and from a terminal `pip install cmake ninja`.
"""
import errno, functools, hashlib, http.client, os, platform, shutil, ssl, stat, subprocess, sys, tarfile, time, urllib.error, urllib.request, zipfile
from pathlib import Path

import paths

THIRD = paths.THIRD
SDL_VERSION = "2.32.10"
SDL_HEADERS = (f"https://github.com/libsdl-org/SDL/releases/download/release-{SDL_VERSION}/SDL2-{SDL_VERSION}.tar.gz",
               "5f5993c530f084535c65a6879e9b26ad441169b3e25d789d83287040a9ca5165")


def machine():
    m = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m, m)


# name: (url, sha256, folder in the archive that becomes the result, a file that says it is there)
WINDOWS = {
    "llvm-mingw": ("https://github.com/mstorsjo/llvm-mingw/releases/download/20261202/llvm-mingw-20261202-ucrt-x86_64.zip",
                   "89853ceeae5863c9e69b13576d0da910b586aff5b250a3a4c2951cd71b497158", "llvm-mingw-20261202-ucrt-x86_64", "bin/clang++.exe"),
    "sdl2": ("https://github.com/libsdl-org/SDL/releases/download/release-2.32.10/SDL2-devel-2.32.10-mingw.zip",
             "f15cff5fca62ec9381a016ef1d42a95c638cd72d2f226ba5781c76fe43dbd1ac", "SDL2-2.32.10/x86_64-w64-mingw32", "lib/cmake/SDL2"),
    "wgpu-native": ("https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-windows-x86_64-gnu-release.zip",
                    "d471e3614733c1d4ddd61bfd19868356477d0d37bf531bf8c6cb64a7f579bd2a", "", "lib/libwgpu_native.a"),
}
LINUX = {
    "x86_64": {
        "zig": ("https://ziglang.org/download/0.17.1/zig-x86_64-linux-0.17.1.tar.xz",
                "3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a", "zig-x86_64-linux-0.17.1", "zig"),
        "sdl2": ("https://files.pythonhosted.org/packages/2b/1c/91fb667c3968b420de5dd76e840259b44b876b6fc84c5889151633fcc06e/pysdl2_dll-2.32.10-py2.py3-none-manylinux_2_28_x86_64.whl",
                 "1e6139e3ce832d95d8376b77f4c9288bef34d6b131f844f2a5fcc8873ce8e6da", "sdl2dll/dll", "lib/cmake/SDL2/SDL2Config.cmake"),
        "wgpu-native": ("https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-linux-x86_64-release.zip",
                        "95a4d90c071005a98d03eab348beaa6b07e16eb00d1dcdb9f8348f75eb97ec5a", "", "lib/libwgpu_native.a"),
    },
    "aarch64": {
        "zig": ("https://ziglang.org/download/0.17.1/zig-aarch64-linux-0.17.1.tar.xz",
                "a1546d5646eb184437918d6635ca6b762a0e889eac09cef720ee7a1ed3fe7795", "zig-aarch64-linux-0.17.1", "zig"),
        "sdl2": ("https://files.pythonhosted.org/packages/65/fc/8e35a36010e9dce25247991762ba3fc058c2626d323848c5e293447dcb35/pysdl2_dll-2.32.10-py2.py3-none-manylinux_2_28_aarch64.whl",
                 "248b1c6c6ba1f43e964f2f9bc723ee4ce39892aca840aee6de25da90c46f685d", "sdl2dll/dll", "lib/cmake/SDL2/SDL2Config.cmake"),
        "wgpu-native": ("https://github.com/gfx-rs/wgpu-native/releases/download/v29.0.1.1/wgpu-linux-aarch64-release.zip",
                        "015fcdf1dbae82e614a783cc38017e5399ae0927a889fe9b69c9b664bc61b47a", "", "lib/libwgpu_native.a"),
    },
}


def pins():
    """What this computer can get: {} where nothing is known (macOS, other processors)."""
    if sys.platform == "win32": return WINDOWS
    if sys.platform.startswith("linux"): return LINUX.get(machine(), {})
    return {}


PINS = pins()


def target(name):
    return paths.WGPU if name == "wgpu-native" else THIRD / name


def present(name):
    if name not in PINS or not (target(name) / PINS[name][3]).exists(): return False
    return name != "zig" or all((THIRD / "zig-cc" / "bin" / tool).is_file() for tool in ZIG_TOOLS)


# What the engine and the game code compiled while playing ask of a compiler: C++20 headers, and the clang builtins of ps2/vu_ops.hpp.
PROBE = """#include <bit>
#include <filesystem>
#include <format>
#include <string>
std::string hex(int value) { return std::format("0x{:08X}u", value); }
typedef int v4 __attribute__((vector_size(16)));
int f(v4 a, v4 b) { return __builtin_reduce_or(__builtin_elementwise_min(a, __builtin_elementwise_abs(b))); }
"""


@functools.lru_cache(maxsize=None)
def compiler_problem():
    """Why the clang++ on PATH cannot build the game, or "": it is there but too old, or (Debian, Ubuntu) without the C++ headers,
    or (macOS) waiting for Xcode's license. Found here, not after ten minutes of setup."""
    if not shutil.which("clang++"): return "not found"
    try:
        r = subprocess.run(["clang++", "-std=c++20", "-fsyntax-only", "-x", "c++", "-"], input=PROBE.encode(), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        return f"does not run ({e})"
    if r.returncode == 0: return ""
    lines = r.stderr.decode("utf-8", "replace").strip().splitlines()
    return next((l for l in lines if "error:" in l), lines[0] if lines else f"stopped with code {r.returncode}")


def wanted():
    """Linux: use what we download instead of the system's compiler and SDL2 (the launcher always does; a terminal when they are missing)."""
    if sys.platform == "win32": return True
    if not PINS: return False
    choice = os.environ.get("RESTREET_TOOLCHAIN", "")
    if choice in ("own", "system"): return choice == "own"
    has = lambda *cmd: shutil.which(cmd[0]) and subprocess.run(cmd, capture_output=True).returncode == 0
    return bool(compiler_problem()) or not (shutil.which("sdl2-config") or has("pkg-config", "--exists", "sdl2"))


def tls():
    """The system's certificates, plus certifi's where the launcher's Python has it: a minimal Linux (and a standalone Python on
    macOS) has no certificate store for OpenSSL. The SHA-256 check below is what makes a file trusted; TLS only has to connect."""
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(cafile=certifi.where())
    except (ImportError, OSError):
        pass
    return context


def copy_archive(source, to, total, progress, h=None, done=0):
    """Hash while copying. Even the compiler archive only needs one block in memory. h, done: of the part that is there already."""
    h = h or hashlib.sha256()
    with open(to, "ab" if done else "wb") as f:
        while block := source.read(1 << 20):
            f.write(block)
            h.update(block)
            done += len(block)
            if progress: progress(done, total)
    return h.hexdigest(), done


def disk_error(e):
    """The computer's own disk failed, not the connection (urllib wraps those in URLError): trying again or another way does not help."""
    return not isinstance(e, urllib.error.URLError) and e.errno in (errno.ENOSPC, errno.EDQUOT, errno.EACCES, errno.EPERM, errno.EROFS)


def download(url, sha256, to, log=print, progress=None):
    """to: may hold the start of the file from an interrupted run; only the rest is downloaded then."""
    to = Path(to)
    by_hand = paths.DOWNLOADS / url.rsplit("/", 1)[1]
    help_by_hand = f"\n  Save that file by hand into {paths.DOWNLOADS} and run this again."
    if by_hand.is_file():
        log(f"Checking {by_hand.name}")
        with by_hand.open("rb") as f:
            if copy_archive(f, to, by_hand.stat().st_size, progress)[0] == sha256: return
        to.unlink()
        log(f"Checksum mismatch for {by_hand.name}. Downloading a fresh copy.")
    for attempt in range(5):
        h, done = hashlib.sha256(), 0
        if to.is_file():
            with to.open("rb") as f:
                while block := f.read(1 << 20): h.update(block); done += len(block)
            if h.hexdigest() == sha256: return
        try:
            log(f"Downloading {by_hand.name}" + (f" (continuing after {done >> 20} MiB)" if done else ""))
            request = urllib.request.Request(url, headers={"Range": f"bytes={done}-"} if done else {})
            with urllib.request.urlopen(request, timeout=60, context=tls()) as r:
                resumed = done > 0 and getattr(r, "status", 200) == 206
                if not resumed: h, done = hashlib.sha256(), 0
                length = int(r.headers.get("Content-Length") or 0)
                total = done + length if length else 0
                got, done = copy_archive(r, to, total, progress, h, done)
            # a connection that closes early ends the stream without an error
            if done < total: raise ConnectionError(f"the connection closed after {done} of {total} bytes")
        except (OSError, http.client.HTTPException) as e:
            if isinstance(e, OSError) and disk_error(e): raise
            if getattr(e, "code", None) == 416: to.unlink(missing_ok=True)  # what is there is no start of this file
            if attempt == 4: sys.exit(f"download failed: {url} ({e}){help_by_hand}")
            log(f"Download interrupted ({e}). Retrying in 5 seconds.")
            time.sleep(5)
            continue
        if got == sha256: return
        to.unlink()
        if not resumed or attempt == 4:  # (a resumed one may have continued another version's file: once more from the start)
            sys.exit(f"{url}: wrong SHA-256 {got} (expected {sha256}).\n  Something between this computer and the site (a proxy, a login page of the "
                     f"network) may have changed the file: try another network.{help_by_hand}")


def move_folder(source, dest, wait=time.sleep):
    """Rename a folder just written. On Windows a virus scanner holds new files open for a moment, and the rename is refused until it is done."""
    for attempt in range(20):
        try: os.replace(source, dest); return
        except PermissionError:
            if sys.platform != "win32" or attempt == 19: raise
            wait(0.5)
        except OSError as e:
            if e.errno != errno.EXDEV: raise
            shutil.move(str(source), str(dest)); return  # RESTREET_WGPU on another disk


def unpack(archive, into):
    if archive.name.endswith((".zip", ".whl")):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():  # zipfile drops the execute bit: keep it for the programs inside
                path = Path(z.extract(info, into))
                mode = info.external_attr >> 16
                if mode & stat.S_IXUSR: path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    else:
        with tarfile.open(archive) as t: t.extractall(into, filter="tar" if hasattr(tarfile, "tar_filter") else None)


# --- Linux: what turns a download into a toolchain ---

WRAPPER = """#!/bin/sh
# {name} for CMake and the game: Zig's {tool} (tools/toolchain.py). Its cache stays next to it.
here=$(dirname "$(readlink -f "$0")")
export ZIG_GLOBAL_CACHE_DIR="${{ZIG_GLOBAL_CACHE_DIR:-$here/../cache}}"
exec "$here/../../zig/zig" {tool} "$@"
"""
ZIG_TOOLS = {"clang++": "c++", "clang": "cc", "llvm-ar": "ar", "llvm-ranlib": "ranlib"}

# SDL's own SDL_config.h falls back to a minimal one on Linux (no C library); the game includes SDL headers with these instead
SDL_CONFIG = """/* SDL_config.h for Linux programs built against the SDL2 of tools/toolchain.py: the C library is there. */
#ifndef SDL_config_h_
#define SDL_config_h_
#include "SDL_platform.h"
#ifdef __LP64__
#define SIZEOF_VOIDP 8
#else
#define SIZEOF_VOIDP 4
#endif
#define HAVE_GCC_ATOMICS 1
#define HAVE_LIBC 1
#define STDC_HEADERS 1
#define HAVE_ALLOCA_H 1
#define HAVE_CTYPE_H 1
#define HAVE_FLOAT_H 1
#define HAVE_ICONV_H 1
#define HAVE_INTTYPES_H 1
#define HAVE_LIMITS_H 1
#define HAVE_MALLOC_H 1
#define HAVE_MATH_H 1
#define HAVE_MEMORY_H 1
#define HAVE_SIGNAL_H 1
#define HAVE_STDARG_H 1
#define HAVE_STDINT_H 1
#define HAVE_STDIO_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRINGS_H 1
#define HAVE_STRING_H 1
#define HAVE_SYS_TYPES_H 1
#define HAVE_WCHAR_H 1
#define HAVE_LINUX_INPUT_H 1
#define HAVE_MALLOC 1
#define HAVE_CALLOC 1
#define HAVE_REALLOC 1
#define HAVE_FREE 1
#define HAVE_ALLOCA 1
#define HAVE_GETENV 1
#define HAVE_SETENV 1
#define HAVE_PUTENV 1
#define HAVE_UNSETENV 1
#define HAVE_QSORT 1
#define HAVE_BSEARCH 1
#define HAVE_ABS 1
#define HAVE_MEMSET 1
#define HAVE_MEMCPY 1
#define HAVE_MEMMOVE 1
#define HAVE_MEMCMP 1
#define HAVE_STRLEN 1
#define HAVE_STRCHR 1
#define HAVE_STRRCHR 1
#define HAVE_STRSTR 1
#define HAVE_STRTOL 1
#define HAVE_STRTOUL 1
#define HAVE_STRTOD 1
#define HAVE_ATOI 1
#define HAVE_ATOF 1
#define HAVE_STRCMP 1
#define HAVE_STRNCMP 1
#define HAVE_STRCASECMP 1
#define HAVE_STRNCASECMP 1
#define HAVE_VSSCANF 1
#define HAVE_VSNPRINTF 1
#define HAVE_M_PI 1
#define HAVE_FLOOR 1
#define HAVE_CEIL 1
#define HAVE_SQRT 1
#define HAVE_SQRTF 1
#define HAVE_FABS 1
#define HAVE_FABSF 1
#define HAVE_POW 1
#define HAVE_SIN 1
#define HAVE_COS 1
#define HAVE_NANOSLEEP 1
#define HAVE_CLOCK_GETTIME 1
/* The library of the wheel has both window systems; without these SDL_syswm.h hides the window handles and the game cannot draw into
   its window with the graphics card (host/window.cpp attach_gpu): it then presents every frame through the processor, several times slower. */
#define SDL_VIDEO_DRIVER_WAYLAND 1
#if defined(__has_include)
#if __has_include(<X11/Xlib.h>)
#define SDL_VIDEO_DRIVER_X11 1
#endif
#endif
#endif
"""

SDL_CMAKE = """# SDL2 from tools/toolchain.py: the library of the pysdl2-dll wheel and the headers of the same release.
get_filename_component(_sdl2_root "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
set(SDL2_FOUND TRUE)
set(SDL2_VERSION "@VERSION@")
set(SDL2_INCLUDE_DIRS "${_sdl2_root}/include" "${_sdl2_root}/include/SDL2")
set(SDL2_LIBRARIES SDL2::SDL2)
if(NOT TARGET SDL2::SDL2)
    add_library(SDL2::SDL2 SHARED IMPORTED)
    set_target_properties(SDL2::SDL2 PROPERTIES
        IMPORTED_LOCATION "${_sdl2_root}/lib/libSDL2-2.0.so.0"
        IMPORTED_SONAME "libSDL2-2.0.so.0"
        INTERFACE_INCLUDE_DIRECTORIES "${_sdl2_root}/include;${_sdl2_root}/include/SDL2")
endif()
"""


def finish_zig():
    """zig/ is the release; zig-cc/bin the names CMake and the game look for."""
    bin_dir = THIRD / "zig-cc" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name, tool in ZIG_TOOLS.items():
        p = bin_dir / name
        p.write_text(WRAPPER.format(name=name, tool=tool)); p.chmod(0o755)


def finish_sdl2(work, result, log, progress):
    """result/ has lib/ from the wheel; the headers come from the SDL release of the same version."""
    lib = result / "lib"; lib.mkdir()
    for p in list(result.iterdir()):
        if p.name.startswith("libSDL2-2.0.so"): shutil.move(str(p), str(lib / "libSDL2-2.0.so.0"))
        elif p != lib: (shutil.rmtree if p.is_dir() else Path.unlink)(p)  # SDL2_image, _mixer and the rest are not used
    (lib / "libSDL2.so").symlink_to("libSDL2-2.0.so.0")
    url, sha = SDL_HEADERS
    archive = work / url.rsplit("/", 1)[1]
    download(url, sha, archive, log, progress)
    log("Unpacking SDL2 headers")
    with tarfile.open(archive) as t:
        top = f"SDL2-{SDL_VERSION}/include/"
        members = [m for m in t.getmembers() if m.name.startswith(top) and m.isfile()]
        for m in members: m.name = m.name[len(top):]
        t.extractall(result / "include" / "SDL2", members=members, filter="tar" if hasattr(tarfile, "tar_filter") else None)
    (result / "include" / "SDL2" / "SDL_config.h").write_text(SDL_CONFIG)
    cmake = result / "lib" / "cmake" / "SDL2"; cmake.mkdir(parents=True)
    (cmake / "SDL2Config.cmake").write_text(SDL_CMAKE.replace("@VERSION@", SDL_VERSION))
    (cmake / "SDL2ConfigVersion.cmake").write_text(
        f'set(PACKAGE_VERSION "{SDL_VERSION}")\nset(PACKAGE_VERSION_COMPATIBLE TRUE)\n'
        f'if(PACKAGE_FIND_VERSION STREQUAL PACKAGE_VERSION)\n  set(PACKAGE_VERSION_EXACT TRUE)\nendif()\n')


def fetch(name, log=print, progress=None):
    if present(name): return
    try: install(name, log, progress)
    except OSError as e:
        free = "Free some disk space (setup needs about 5 GB)" if e.errno in (errno.ENOSPC, errno.EDQUOT) else "Check that this folder can be written"
        sys.exit(f"{name}: could not write into {THIRD} ({e}).\n  {free} and run this again; what is downloaded is kept.")


def install(name, log, progress):
    if name == "zig" and (target(name) / PINS[name][3]).exists(): return finish_zig()  # stopped between the two folders
    url, sha256, inner, _ = PINS[name]
    THIRD.mkdir(parents=True, exist_ok=True)
    work = THIRD / f".{name}.new"; work.mkdir(exist_ok=True)
    for p in work.iterdir():  # an interrupted run: its archives are continued, half-unpacked folders are not
        if p.is_dir(): shutil.rmtree(p)
    archive = work / url.rsplit("/", 1)[1]
    download(url, sha256, archive, log, progress)
    log(f"Unpacking {name}")
    unpack(archive, work / "x")
    result = work / "result"
    move_folder(work / "x" / inner if inner else work / "x", result)
    if sys.platform != "win32" and name == "sdl2": finish_sdl2(work, result, log, progress)
    dest = target(name); shutil.rmtree(dest, ignore_errors=True); dest.parent.mkdir(parents=True, exist_ok=True)
    move_folder(result, dest)
    if name == "zig": finish_zig()
    shutil.rmtree(work, ignore_errors=True)
    log(f"{name} installed")


def fetch_all(log=print, progress=None):
    for name in PINS: fetch(name, log, progress)


def sync_sdl_config():
    """SDL2 fetched by an earlier version keeps an SDL_config.h without the window systems: written again, so the next build presents through the card."""
    config = target("sdl2") / "include" / "SDL2" / "SDL_config.h"
    if sys.platform != "win32" and config.is_file() and config.read_text() != SDL_CONFIG: config.write_text(SDL_CONFIG)


def cmake_args():
    """For cmake_configure: the downloaded compiler and SDL2 (absolute paths, so the game finds the same compiler while playing)."""
    if sys.platform == "win32": return ["-DCMAKE_CXX_COMPILER=clang++", f"-DCMAKE_PREFIX_PATH={THIRD / 'sdl2'}"]
    if not (wanted() and present("zig")): return ["-DCMAKE_CXX_COMPILER=clang++"]
    bin_dir = THIRD / "zig-cc" / "bin"
    sync_sdl_config()
    return [f"-DCMAKE_CXX_COMPILER={bin_dir / 'clang++'}", f"-DCMAKE_AR={bin_dir / 'llvm-ar'}", f"-DCMAKE_RANLIB={bin_dir / 'llvm-ranlib'}",
            f"-DCMAKE_PREFIX_PATH={THIRD / 'sdl2'}"]


if __name__ == "__main__":
    fetch_all()
