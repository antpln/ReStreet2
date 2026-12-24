"""Discover GitHub mod releases, validate their packs, and switch selected versions."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

import data_layout
import semver

MANIFEST = "restreet-mod.json"
RECEIPT = ".restreet-release.json"
STORE = "mod-versions"
ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,62}")
REPO = re.compile(r"([a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+)")
SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")


def repo_name(value):
    name = value.strip().removeprefix("https://github.com/").rstrip("/").removesuffix(".git")
    if not REPO.fullmatch(name) or name.split("/")[-1] in (".", ".."):
        raise ValueError("enter a public GitHub repository as OWNER/REPO or https://github.com/OWNER/REPO")
    return name.lower()


def valid_id(value):
    return (isinstance(value, str) and ID.fullmatch(value) and not value.endswith((".", ".off"))
            and not data_layout.reserved_name(value))


def validate_links(meta):
    for field in ("dependencies", "conflicts"):
        links = meta.get(field, {})
        if not isinstance(links, dict):
            raise ValueError(f"{field} must map mod IDs to version ranges")
        for name, constraint in links.items():
            if not valid_id(name) or name == meta.get("id"):
                raise ValueError(f"invalid {field} ID {name!r}")
            semver.parse_range(constraint)
    if "built_with" in meta:
        built = meta["built_with"]
        if not isinstance(built, dict) or not semver.valid(built.get("sdk")):
            raise ValueError("built_with.sdk must be a semantic version")


def check_links(manifests, *, standalone=False):
    versions = {m["id"]: m.get("version") for m in manifests.values() if valid_id(m.get("id"))}
    for folder, meta in manifests.items():
        try:
            validate_links(meta)
        except ValueError as e:
            yield f"{folder}: mod.json: {e}"
            continue
        for field in ("dependencies", "conflicts"):
            for name, constraint in meta.get(field, {}).items():
                if standalone and name not in versions:
                    continue  # External requirements are checked when assembling the enabled set.
                found = semver.legacy(versions.get(name))
                matches = found is not None and semver.satisfies(found, constraint)
                if field == "dependencies" and not matches:
                    yield f"{folder}: requires enabled mod {name} {constraint}"
                if field == "conflicts" and matches:
                    yield f"{folder}: conflicts with {name} {constraint}"


def target_info(root):
    import install_state, versions
    return {**versions.load(root), "commit": install_state.commit(root)}


def verified(release, target):
    """Only this distribution's catalog can attest to an exact archive on an exact commit."""
    if not release or not target or not target.get("commit"):
        return False
    catalog = data_layout.read_json(Path(__file__).resolve().parents[1] / "game/mods.json") or {}
    return any(isinstance(entry, dict) and entry.get("repo", "").lower() == release["repo"]
               and entry.get("tag") == release["manifest"]["tag"] and entry.get("sha256") == release["manifest"]["sha256"]
               and target["commit"] in entry.get("verified_commits", []) for entry in catalog.values())


def compatible_range(version: str) -> str:
    """The versions a mod made with this one accepts: it and its later patches (docs/versioning.md). While the major number is 0 a
    minor release may change what mods rely on, so the range stops at the next minor; from 1.0.0 on, at the next major."""
    v = semver.parse(version)
    upper = f"0.{v.minor + 1}.0" if v.major == 0 else f"{v.major + 1}.0.0"
    return f">={version} <{upper}"


def as_range(text):
    """A mod's requirement as a range. A bare version is what `sdk new` of SDK 0.1.0 wrote for "made with this one", so it also
    accepts the later patches; "=1.2.3" is exact."""
    return compatible_range(text) if isinstance(text, str) and semver.valid(text) and not semver.parse(text).pre else text


def compatibility(meta, target, *, release=None, validated=False, errors=()):
    """The same compatibility decision for the runtime, SDK, and mod picker."""
    if errors:
        return "incompatible", str(errors[0])
    if not isinstance(meta, dict):
        return "incompatible", "invalid mod metadata"
    components = (target or {}).get("components", {})
    fmt = (target or {}).get("formats", {}).get("mod", 0)
    version = meta.get("sdk", 1)
    if type(version) is not int or not 1 <= version <= fmt:
        return "incompatible", f"mod format {version!r} is outside 1..{fmt}"
    req = meta.get("requires")
    if req is None and "requires" not in meta:
        if validated:
            return "locally_validated", "passed conversion with the installed disc"
        return "legacy", "no engine or SDK requirements declared"
    if not isinstance(req, dict) or not req or set(req) - {"engine", "sdk"}:
        return "incompatible", "requires must list engine and/or sdk ranges"
    for component, requirement in sorted(req.items()):
        if not isinstance(requirement, str):
            return "incompatible", f"{component} requirement must be a version range"
        try:
            semver.parse_range(requirement)
            have = components.get(component)
            matches = have and semver.satisfies(have, as_range(requirement))
        except (TypeError, ValueError):
            return "incompatible", f"invalid {component} range {requirement!r}"
        if not matches:
            return "incompatible", f"requires {component} {requirement}, selected version is {have or 'unknown'}"
    if verified(release, target):
        return "verified", "this archive was tested on the selected runtime commit"
    return "compatible", "declared requirements match"


def receipt(path):
    value = data_layout.read_json(path / RECEIPT)
    if (isinstance(value, dict) and isinstance(value.get("repo"), str)
            and isinstance(value.get("manifest"), dict) and isinstance(value.get("content_sha256"), str)
            and {"id", "tag", "sha256"} <= value["manifest"].keys()):
        return value
    return None


def validate_manifest(meta):
    """Shared writer and reader contract for restreet-mod.json."""
    if not isinstance(meta, dict):
        raise ValueError("expected a JSON object")
    if type(meta.get("schema")) is not int or meta["schema"] != 1:
        raise ValueError("expected release schema 1")
    if not valid_id(meta.get("id")) or not semver.valid(meta.get("version")):
        raise ValueError("invalid mod ID or version")
    tag, asset = meta.get("tag"), meta.get("asset")
    if not isinstance(tag, str) or not tag or any(c.isspace() for c in tag) or tag == "--json":
        raise ValueError("invalid release tag")
    if not isinstance(asset, str) or not asset.lower().endswith(".zip") or any(c in asset for c in "/\\:\r\n"):
        raise ValueError("expected a ZIP asset filename")
    for key, pattern in (("commit", COMMIT), ("sha256", SHA)):
        if not isinstance(meta.get(key), str) or not pattern.fullmatch(meta[key]):
            raise ValueError(f"invalid {key}")
    if type(meta.get("sdk")) is not int or meta["sdk"] < 1:
        raise ValueError("expected an integer sdk format")
    req = meta.get("requires")
    if not isinstance(req, dict) or set(req) != {"engine", "sdk"}:
        raise ValueError("managed releases need both requires.engine and requires.sdk")
    for constraint in req.values():
        semver.parse_range(constraint)
    if type(meta.get("manual_setup", False)) is not bool:
        raise ValueError("manual_setup must be a boolean")
    validate_links(meta)


def read_release(gh, repo, release):
    if not isinstance(release, dict) or release.get("draft"):
        return None
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag or any(c.isspace() for c in tag):
        return None
    assets = {}
    for asset in release.get("assets") or []:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str):
            name, url = asset["name"], asset.get("browser_download_url")
            prefix = f"https://github.com/{repo}/releases/download/"
            mock_url = gh.api.startswith("http://") and isinstance(url, str) and url.startswith(gh.api + "/")
            if mock_url or isinstance(url, str) and url.lower().startswith(prefix):
                assets[name] = url
    if MANIFEST not in assets:
        return None
    try:
        meta = json.loads(gh.get(assets[MANIFEST]))
        validate_manifest(meta)
        if meta["tag"] != tag or meta["asset"] not in assets:
            raise ValueError("release tag or ZIP asset does not match GitHub")
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ValueError(f"{repo} {tag}: invalid {MANIFEST} ({e})") from e
    return {"repo": repo, "manifest": meta, "url": assets[meta["asset"]],
            "prerelease": bool(release.get("prerelease")) or bool(semver.parse(meta["version"]).pre)}


def discover(gh, repo, target, prereleases=False):
    from runtimes import Refused
    repo = repo_name(repo)
    options, warnings = [], []
    for page in range(1, 21):
        releases = gh.json(f"/repos/{repo}/releases", per_page=100, page=page)
        if not isinstance(releases, list):
            raise ValueError(f"{repo}: expected a list of GitHub releases")
        for release in releases:
            try:
                option = read_release(gh, repo, release)
            except (ValueError, Refused) as e:
                warnings.append(str(e))
                continue
            if option is None or option["prerelease"] and not prereleases:
                continue
            meta = option["manifest"]
            status, why = compatibility(meta, target, release=option)
            options.append({**option, "status": status, "why": why})
        if len(releases) < 100:
            break
    order = functools.cmp_to_key(lambda a, b: semver.compare(b["manifest"]["version"], a["manifest"]["version"]))
    return {"repo": repo, "versions": sorted(options, key=order), "warnings": warnings}


def get_release(gh, repo, tag, checksum, target):
    from urllib.parse import quote
    from runtimes import Refused
    repo = repo_name(repo)
    if not isinstance(tag, str) or not tag or not isinstance(checksum, str) or not SHA.fullmatch(checksum):
        raise ValueError("select an exact release tag and archive SHA-256")
    release = read_release(gh, repo, gh.json(f"/repos/{repo}/releases/tags/{quote(tag, safe='')}", missing_ok=True))
    if release is None or release["manifest"]["tag"] != tag or release["manifest"]["sha256"] != checksum:
        raise Refused("stale_plan", f"{repo} {tag} changed or has no release manifest. Check available versions again.")
    status, why = compatibility(release["manifest"], target)
    if status != "compatible":
        raise Refused("mod_error", f"{repo} {tag}: {why}")
    return release


def resolve_choices(data, gh, target, choices):
    """Translate a reviewed choice into pinned metadata before touching installed packs."""
    import install_state
    if not isinstance(choices, dict):
        raise ValueError("choose a release or 'disable' for each mod by folder name")
    if not choices:
        return {}
    mods = install_state.mod_states(data)
    resolved = {}
    for folder, choice in choices.items():
        current = mods.get(folder)
        if not current:
            raise ValueError(f"{folder}: no installed mod")
        if choice == "disable":
            resolved[folder] = "disable"
            continue
        managed = current.get("release")
        if not managed:
            raise ValueError(f"{folder}: add a GitHub release as a separate mod and disable this local copy")
        if not isinstance(choice, dict) or set(choice) != {"tag", "sha256"}:
            raise ValueError(f"{folder}: select a tag and SHA-256")
        release = get_release(gh, managed["repo"], choice["tag"], choice["sha256"], target)
        if release["manifest"]["id"] != managed["manifest"]["id"]:
            raise ValueError(f"{folder}: the release has a different mod ID")
        resolved[folder] = release
    return resolved


def unpack(archive, directory, *, local=False):
    """The pack's folder in directory (made here). local: a ZIP of the player's own; it may hold the pack's repository, which is left
    out, and a release's receipt."""
    try:
        return unpack_checked(archive, directory, local)
    except (zipfile.BadZipFile, RuntimeError, zlib.error, EOFError) as e:  # RuntimeError: encrypted, or a method Python lacks
        raise ValueError(f"the mod ZIP cannot be unpacked ({e}); choose another version, or ask the mod's author for an ordinary ZIP") from e


def unpack_checked(archive, directory, local):
    from restreet_mods import safe_rel
    directory.mkdir()
    with zipfile.ZipFile(archive) as z:
        if sum(m.file_size for m in z.infolist()) > 4 * (1 << 30):
            raise ValueError("mod ZIP exceeds 4 GiB unpacked")
        names = set()
        for member in z.infolist():
            name = member.filename.rstrip("/")
            if name.split("/")[0] == "__MACOSX":
                continue  # the Finder's copy of file attributes, in every ZIP it makes
            if local and ".git" in name.split("/"):
                continue
            if (not safe_rel(name) or ":" in name or name.casefold() in names
                    or any(p.casefold() in ((".git",) if local else (RECEIPT, ".git")) or p.endswith((" ", "."))
                           or data_layout.reserved_name(p) for p in name.split("/"))
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError(f"unsafe or duplicate mod archive entry {name!r}")
            names.add(name.casefold())
            at = directory / name
            if member.is_dir():
                at.mkdir(parents=True, exist_ok=True)
            else:
                at.parent.mkdir(parents=True, exist_ok=True)
                with z.open(member) as src, open(at, "xb") as dst:
                    shutil.copyfileobj(src, dst)
    if (directory / "mod.json").is_file():
        return directory
    roots = [p for p in directory.iterdir() if p.name != ".DS_Store" and not p.name.startswith("._")]  # the Finder's
    if len(roots) == 1 and (roots[0] / "mod.json").is_file():
        return roots[0]
    raise ValueError("mod ZIP needs mod.json at its root or in its single top-level folder")


def stage_release(gh, release, work, folder, event):
    from install_state import pack_hash
    from runtimes import Refused, sha256_file

    meta = release["manifest"]
    archive = work / (folder + ".zip")
    event({"event": "log", "level": "info", "text": f"Downloading {meta['id']} {meta['version']}"})
    gh.download(release["url"], archive)
    if sha256_file(archive) != meta["sha256"]:
        raise Refused("checksum_mismatch", f"{meta['id']} {meta['version']}: archive checksum differs from the release")
    pack = unpack(archive, work / (folder + ".unpack"))
    inside = data_layout.read_json(pack / "mod.json")
    if (not isinstance(inside, dict) or any(inside.get(k) != meta[k] for k in ("id", "version", "sdk", "requires"))
            or any(inside.get(k, {}) != meta.get(k, {}) for k in ("dependencies", "conflicts"))):
        raise ValueError(f"{folder}: mod.json disagrees with the release manifest")
    if (pack / "setup.py").is_file() and not meta.get("manual_setup"):
        raise ValueError(f"{folder}: setup.py requires manual_setup in the release manifest")
    dest = work / "incoming" / folder
    dest.parent.mkdir(exist_ok=True)
    pack.rename(dest)
    data_layout.write_json(dest / RECEIPT, {**release, "content_sha256": pack_hash(dest)})
    return dest


def selected_mods(data, replacements, disabled, *, enable=()):
    import install_state
    mods = install_state.mod_states(data)
    folders = {m["folder"]: data / "mods" / m["folder"] for m in mods.values() if m["enabled"]}
    from restreet_mods import OS_FILES
    directory = data / "mods"
    if directory.is_dir():
        for d in directory.iterdir():
            if (d.is_dir() and not d.name.startswith(".") and not d.name.casefold().endswith(".off")
                    and d.name.casefold() not in OS_FILES and not (d / "mod.json").is_file()):
                folders[d.name] = d
    folders.update({folder: path for folder, path in replacements.items()
                    if folder in folders or folder in enable})
    for name in enable:
        folders.setdefault(name, directory / name)
    return [p for name, p in sorted(folders.items()) if name not in disabled]


def validate(source, data, selection, work, env, event):
    """Run the selected release's own converters against precisely the proposed packs."""
    request = work / "selection.json"
    data_layout.write_json(request, {"packs": [str(p) for p in selection], "layer": str(work / "candidate-layer")})
    proc = subprocess.run(
        [sys.executable, str(source / "restreet"), "mod-validate", str(request), "--json"],
        cwd=source, env={**env, "RESTREET_PREPARE_RUNTIME": "1"}, capture_output=True,
        text=True, encoding="utf-8", errors="replace", **data_layout.keep_lock(data),
    )
    result, errors, done = None, [], False
    for line in proc.stdout.splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("event") if isinstance(msg, dict) else None
        if kind == "result":
            result = msg
        elif kind == "done":
            done = msg.get("ok") is True
        elif kind == "error":
            errors.append(msg.get("text", "validation failed"))
    if proc.returncode or not done or result is None:
        raise ValueError("\n".join(errors) or proc.stderr.strip() or "the selected runtime could not validate the proposed mods")
    for warning in result.get("warnings", []):
        event({"event": "log", "level": "warning", "text": warning})
    return result


def transaction_root(data):
    return data / STORE


def finish_change(work, journal):
    # The backups of replaced files stay available, conversion output is disposable.
    if not journal.get("after"):
        shutil.rmtree(work, ignore_errors=True)
        return
    (work / "before.lock").unlink(missing_ok=True)
    (work / "before.list").unlink(missing_ok=True)
    for name in ("incoming", "candidate-layer", "layers", "cache"):
        shutil.rmtree(work / name, ignore_errors=True)
    for path in work.glob("*.zip"):
        path.unlink(missing_ok=True)
    for path in work.glob("*.unpack"):
        shutil.rmtree(path, ignore_errors=True)
    (work / "selection.json").unlink(missing_ok=True)


def recover(data):
    """Restore a pending filesystem change if the process ended before committing it. The caller holds data_layout.install_operation."""
    root = transaction_root(data)
    recover_pending(data, root, root / "pending.json")
    # A process killed while downloading or unpacking leaves its folder, with nothing pending. Only committed changes are kept.
    for work in root.glob("change-*"):
        if not (work / "committed").is_file():
            shutil.rmtree(work, ignore_errors=True)


def recover_pending(data, root, pointer):
    if not pointer.is_file():
        return
    current = data_layout.read_json(pointer)
    if not isinstance(current, dict) or not re.fullmatch(r"change-[a-zA-Z0-9_]+", str(current.get("id", ""))):
        raise ValueError(f"Could not read the interrupted mod change in {pointer}")
    folder = root / current["id"]
    runtime = data_layout.read_json(data / "runtime.json") or {}
    if (folder / "committed").is_file() or runtime.get("mod_transaction") == current["id"]:
        (folder / "committed").touch()
        pointer.unlink()
        finish_change(folder, data_layout.read_json(folder / "journal.json") or current)
        return
    rollback_mod_files(data, folder, current)
    pointer.unlink()
    shutil.rmtree(folder, ignore_errors=True)


def rollback_mod_files(data, work, journal):
    for name in journal["replace"]:
        live, old, incoming = data / "mods" / name, work / "before" / name, work / "incoming" / name
        if old.exists():
            if live.exists():
                live.rename(incoming)
            old.rename(live)
        elif not incoming.exists() and live.exists():
            live.rename(incoming)
    lock = data / "restreet.lock.json"
    if (work / "before.lock").is_file():
        shutil.copyfile(work / "before.lock", work / "restore.lock")
        os.replace(work / "restore.lock", lock)
    elif journal.get("lock_absent"):
        lock.unlink(missing_ok=True)
    listing = data / "mods.list"
    before = work / "before.list"
    if before.is_file():
        shutil.copyfile(before, work / "restore.list")
        os.replace(work / "restore.list", listing)
    else:
        listing.unlink(missing_ok=True)


@contextlib.contextmanager
def apply_plan(data, choices, gh, source, env, event, *, new=None, restore=(), backup=False, enable_mod=None):
    """Validate a staged selection and keep the previous versions for recovery."""
    from install_state import mod_states, pack_hash
    recover(data)
    root = transaction_root(data)
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="change-", dir=root))
    try:
        replacements, disabled, enable = {}, set(), set()
        mods = mod_states(data)
        if enable_mod:
            enable.add(enable_mod)
        # Walk unconfirmed switches backwards. The oldest backup wins for each folder.
        expected = {}
        for change in reversed(restore):
            if not re.fullmatch(r"change-[a-zA-Z0-9_]+", change):
                raise ValueError("Invalid mod rollback record")
            prior = root / change
            journal = data_layout.read_json(prior / "journal.json")
            if not journal or not (prior / "committed").exists():
                raise ValueError("Missing previous mod versions. Review the runtime switch manually.")
            for key, after in journal["after"].items():
                if expected.get(key, mods.get(key)) != after:
                    raise ValueError(f"{key}: changed since the switch. Review versions before switching back.")
                old = journal["before"][key]
                expected[key] = old
                name = old["folder"]
                (enable if old["enabled"] else disabled).add(name)
                (disabled if old["enabled"] else enable).discard(name)
                if name in journal["replace"]:
                    dest = work / "incoming" / name
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(prior / "before" / name, dest)
                    if pack_hash(dest) != old["sha256"]:
                        raise ValueError(f"{key}: previous version has changed")
                    replacements[name] = dest
        if new:
            name, release = new
            for taken in (data / "mods").iterdir() if (data / "mods").is_dir() else ():
                if taken.name.casefold() not in (name, name + ".off"):  # macOS and Windows open City as city
                    continue
                if (taken / "mod.json").is_file():
                    raise ValueError(f"{name}: already exists as the mod in the folder {taken.name} of {data / 'mods'}. Nothing was changed. "
                                     "To have both, rename that folder, then install again.")
                raise ValueError(f"{name}: already exists, without a mod.json. Look in {data / 'mods'}, move or delete that folder, then install again.")
            replacements[name] = stage_release(gh, release, work, name, event)
            if release["manifest"].get("manual_setup"):
                disabled.add(name)
            else:
                enable.add(name)  # mods.list may still say off, from a copy that was removed
        for key, choice in choices.items():
            name = mods[key]["folder"]
            if choice == "disable":
                disabled.add(name)
                continue
            installed = mods[key]["release"]
            if pack_hash(data / "mods" / name) != installed["content_sha256"]:
                raise ValueError(f"{name}: contains local changes. Keep this copy or disable it before selecting a replacement.")
            if mods[key]["enabled"] and choice["manifest"].get("manual_setup"):
                raise ValueError(f"{name}: this version needs manual setup. Disable the existing mod before installing it.")
            replacements[name] = stage_release(gh, choice, work, name, event)
        current = selected_mods(data, replacements, disabled, enable=enable)
        report = validate(source, data, current, work, env, event)
        if mods != mod_states(data):
            raise ValueError("The installed mods changed during preparation. Review them again.")
        already = data_layout.read_json(data / "mod-ids.json") or {}
        ids = report.get("ids", {})
        if backup or disabled or data_layout.id_changes(already.get("mods", {}), ids):
            data_layout.backup_card(data, data / "card.ps2")
        journal = {"id": work.name, "replace": list(replacements), "disabled": sorted(disabled)}
        affected = set(replacements) | disabled | enable
        lock = data / "restreet.lock.json"
        if lock.is_file():
            shutil.copyfile(lock, work / "before.lock")
        else:
            journal["lock_absent"] = True
        journal["before"] = {k: m for k, m in mods.items() if m["folder"] in affected}
        before = work / "before"
        before.mkdir()
        (data / "mods").mkdir(exist_ok=True)
        listing = data / "mods.list"
        if listing.is_file():
            shutil.copyfile(listing, work / "before.list")
        data_layout.write_json(work / "journal.json", journal)
        data_layout.write_json(root / "pending.json", journal)
        try:
            for name, path in replacements.items():
                live = data / "mods" / name
                if live.exists():
                    live.rename(before / name)
                path.rename(live)
            if disabled or enable:
                from restreet_mods import switches
                alternate = work / "mods.list"
                if listing.is_file():
                    shutil.copyfile(listing, alternate)
                switches(data / "mods", alternate)
                rows = (line.split("\t", 2) for line in alternate.read_text(encoding="utf-8").splitlines())
                alternate.write_text("".join(f"{'0' if name in disabled else '1' if name in enable else on}\t{name}\t{title}\n" for on, name, title in rows), encoding="utf-8")
                os.replace(alternate, listing)
            journal["after"] = {k: m for k, m in mod_states(data).items() if m["folder"] in affected}
            data_layout.write_json(work / "journal.json", journal)
            yield work.name
        except BaseException:
            recover(data)
            raise
        (work / "committed").touch()
        (root / "pending.json").unlink()
    finally:
        if (work / "committed").exists():
            finish_change(work, journal)
        elif not (work / "journal.json").exists():
            shutil.rmtree(work, ignore_errors=True)
