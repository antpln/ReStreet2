#!/usr/bin/env python3
"""Build a runtime from a Git commit, audit packaged files and assemble release metadata."""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile

import release
import release_signing
import semver
import versions

ROOT = versions.ROOT
MANIFEST = "restreet-release.json"
TOP = {"restreet", "versions.json", "release-key.pub", "LICENSE", "LEGAL.md", "README.md", "CONTRIBUTING.md", ".gitignore"}
GAME = {"code-edits.json", "discs.json", "entries.txt", "hooks.inc", "hw-pipelines.txt", "mods.json"}
EXTENSIONS = {
    "engine": {".cpp", ".hpp", ".cmake", ".inc", ".wgsl", ".sh", ".ps1", ".py", ".md"},
    "tools": {".as", ".py", ".json", ".sh"},
    "tests": {".py", ".json"},
    "examples": {".md", ".py", ".json", ".yml"},
}
GUIDES = {
    "how-it-works", "installing-mods", "json-protocol", "menu-commands", "menus", "mod-releases", "online",
    "runtime-releases", "sdk", "sdk-tools", "versioning",
}
WIKI = {
    "Compatibility", "Getting-Started", "Home", "Installing-Mods", "Making-Mods",
    "Publishing-a-Mod", "Saves-and-Quick-Saves", "Troubleshooting", "Versions-and-Updates",
    "_Footer", "_Sidebar",
}
ENGINE_FILES = {"engine/CMakeLists.txt", "engine/LICENSE", "engine/.gitignore", "engine/.gitattributes",
                "engine/runtime/src/ipu/NOTICE"}
BLOCKED = {".git", "build", "generated", "disc", "third_party", "node_modules", "__pycache__", ".cache", "mods"}
GENERATED = re.compile(r"(?:(?:m_.*_)?unit_[0-9a-f]+|table|vu1_(?:[0-9]+|table))\.cpp", re.I)


def check_name(name):
    parts = name.split("/")
    if ("\\" in name or ":" in name or not name.isprintable()
            or any(not p or p.endswith((" ", ".")) or p.lower() in BLOCKED for p in parts)):
        raise ValueError(f"Forbidden path: {name}")
    leaf = parts[-1]
    if GENERATED.fullmatch(leaf) or re.match(r"(?i)(?:SL[EU]S|SC[EU]S|SLPM|SLPS)_", leaf):
        raise ValueError(f"Disc or generated code: {name}")
    if name in TOP or name in ENGINE_FILES or name == "examples/harbour/flag.png":
        return
    if parts[0] == "docs" and leaf.endswith(".md"):
        if (len(parts) == 2 and leaf[:-3] in GUIDES
                or len(parts) == 3 and parts[1] == "wiki" and leaf[:-3] in WIKI
                or len(parts) == 3 and parts[1] == "sdk" and semver.valid(leaf[:-3])):
            return
    if len(parts) == 2 and parts[0] == "game" and leaf in GAME:
        return
    if len(parts) < 2 or PurePosixPath(name).suffix not in EXTENSIONS.get(parts[0], set()):
        raise ValueError(f"Unexpected runtime file: {name}")


def check_file(name, data):
    check_name(name)
    if name == "examples/harbour/flag.png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid example flag")
    elif b"\0" in data or data.startswith(b"\x7fELF"):
        raise ValueError(f"Binary data: {name}")
    else:
        data.decode("utf-8")


def read_tree(stream, prefix=""):
    """Read only regular files in the expected archive root. Refuse aliases on Windows."""
    files, seen = {}, set()
    with tarfile.open(fileobj=stream, mode="r:*") as archive:
        for member in archive:
            if not member.name.startswith(prefix):
                raise ValueError(f"Unexpected archive root: {member.name}")
            name = member.name[len(prefix):]
            if member.isdir() and not prefix:
                continue  # git archive supplies parent directories
            if not member.isfile() or name.casefold() in seen:
                raise ValueError(f"Duplicate or non-file: {name}")
            seen.add(name.casefold())
            data = archive.extractfile(member).read()
            check_file(name, data)
            files[name] = (data, bool(member.mode & 0o111))
    for required in ("restreet", "versions.json", "tools/runtimes.py", "tools/release_signing.py", "release-key.pub"):
        if required not in files:
            raise ValueError(f"Missing {required}")
    if not files["restreet"][1]:
        raise ValueError("restreet must be executable")
    return files


def git_tree(ref, root=ROOT):
    def git(*args):
        return subprocess.check_output(["git", "-c", "core.autocrlf=false", *args], cwd=root)
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    raw = git("archive", "--format=tar", commit, "--", ".", ":(exclude)launcher", ":(exclude).github")
    return commit, read_tree(io.BytesIO(raw))


def write_archive(files, tag, output):
    """Fixed order, file modes, owners and timestamps, including the gzip header."""
    with output.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as zipped:
        with tarfile.open(mode="w", fileobj=zipped, format=tarfile.PAX_FORMAT) as archive:
            for name, (body, executable) in sorted(files.items()):
                member = tarfile.TarInfo(f"restreet-{tag}/{name}")
                member.size = len(body)
                member.mode = 0o755 if executable else 0o644
                archive.addfile(member, io.BytesIO(body))
    with output.open("rb") as stream:
        if read_tree(stream, f"restreet-{tag}/") != files:
            raise ValueError("Archive differs from Git tree")


def audit_bundle(path, ref, root=ROOT):
    """Compare the exact runtime payload extracted from an installer with the requested Git tree."""
    commit, files = git_tree(ref, root)
    marker = (path / ".restreet-tag").read_text().strip()
    if marker != ref and not (ref == "HEAD" and re.fullmatch(r"dev-[0-9a-f]+", marker) and commit.startswith(marker[4:])):
        raise ValueError("Unexpected bundled runtime tag")
    expected = {name: data for name, (data, _) in files.items()}
    for name, text in ((".restreet-commit", commit), (".restreet-tag", marker), ("VERSION", marker)):
        expected[name] = (text + "\n").encode()
    for entry in path.rglob("*"):
        rel = entry.relative_to(path).as_posix()
        if entry.is_symlink() or entry.name.lower() in BLOCKED:
            raise ValueError(f"Unexpected resource: {rel}")
        if entry.is_dir():
            continue
        if not entry.is_file() or entry.read_bytes() != expected.pop(rel, None):
            raise ValueError(f"Unexpected or modified resource: {rel}")
    if expected:
        raise ValueError(f"Missing bundled resource: {min(expected)}")
    print(f"Audited {len(files)} bundled source files at {commit}")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def assemble(tag, ref, output, installers=None, signed=False, root=ROOT):
    """Use a fresh folder so stale artifacts cannot become part of a release."""
    if release.check_tag(tag, root) or release.check(root):
        raise ValueError("Release versions disagree")
    if output.exists() and any(output.iterdir()):
        raise ValueError("Release output folder must be empty")
    output.mkdir(parents=True, exist_ok=True)
    commit, files = git_tree(ref, root)
    version = json.loads(files["versions.json"][0])
    if version != versions.load(root):
        raise ValueError("Checkout and release versions disagree")
    if signed and files["release-key.pub"][0].strip() != release_signing.public_key(root).hex().encode():
        raise ValueError("Checkout and release keys disagree")
    meta = {"schema": 1, "commit": commit, "versions": version}
    if tag.startswith("launcher-v"):
        import shutil
        meta["launcher"] = tag
        if installers is None:
            raise ValueError("Launcher releases require three installers")
        # The launcher can carry an older runtime than the source used to build the UI.
        bundled_tag = os.environ.get("RESTREET_TAG", "HEAD")
        bundled_commit = os.environ.get("RESTREET_EXPECT_COMMIT") or commit
        if signed:
            pinned = (root / "launcher/restreet-tag.txt").read_text().strip()
            if (bundled_tag != pinned or not pinned.startswith("v") or not semver.valid(pinned[1:])
                    or not os.environ.get("RESTREET_EXPECT_COMMIT")):
                raise ValueError("Missing or incorrect bundled runtime pin")
        if not re.fullmatch(r"[a-f0-9]{40}", bundled_commit):
            raise ValueError("Invalid bundled runtime commit")
        meta["bundled_runtime"] = {"ref": bundled_tag, "commit": bundled_commit}
        launcher = version["components"]["launcher"]
        expected = {f"ReStreet_{launcher}_amd64.AppImage", f"ReStreet_{launcher}_x64-setup.exe",
                    f"ReStreet-{launcher}-arm64.dmg"}
        if {p.name for p in installers.iterdir()} != expected:
            raise ValueError(f"Expected installers for {tag}: {', '.join(sorted(expected))}")
        for name in sorted(expected):
            src = installers / name
            if src.is_symlink() or not src.is_file() or not src.stat().st_size:
                raise ValueError(f"Invalid installer {name}")
            shutil.copyfile(src, output / name)
    else:
        meta["runtime"] = tag
        write_archive(files, tag, output / f"restreet-runtime-{tag}.tar.gz")
    meta["assets"] = {p.name: digest(p) for p in sorted(output.iterdir())}
    body = (json.dumps(meta, sort_keys=True, indent=2) + "\n").encode()
    (output / MANIFEST).write_bytes(body)
    if signed:
        sig = release_signing.sign(root, body, os.environ.get("RESTREET_SIGNING_SEED", ""))
        (output / (MANIFEST + ".sig")).write_bytes(sig)
    sums = "".join(f"{digest(p)}  {p.name}\n" for p in sorted(output.iterdir()))
    (output / "SHA256SUMS").write_bytes(sums.encode())
    print(sums, end="")
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    bundle = sub.add_parser("audit-bundle")
    bundle.add_argument("folder", type=Path)
    bundle.add_argument("ref")
    build = sub.add_parser("build")
    build.add_argument("tag")
    build.add_argument("output", type=Path)
    build.add_argument("--installers", type=Path)
    build.add_argument("--sign", action="store_true")
    args = parser.parse_args()
    if args.command == "audit-bundle":
        audit_bundle(args.folder, args.ref)
    else:
        assemble(args.tag, "HEAD", args.output, args.installers, args.sign)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, tarfile.TarError) as exc:
        raise SystemExit(str(exc))
