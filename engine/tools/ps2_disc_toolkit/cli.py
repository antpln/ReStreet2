#!/usr/bin/env python3
"""
Unified CLI and API for the independent PS2 Disc Extraction & Packaging Toolkit.
Commands:
  inspect <image>
  extract <image> <out_dir>
  verify  <image> <out_dir>
  bundle  --game <name> --os linux|windows|all --out <file>   (one file per game)
"""

import argparse
from collections import Counter
import glob
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import time

if __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from ps2_disc_toolkit.bundler import bundle_game_targets, read_manifest
    from ps2_disc_toolkit.containers import open_container, SECTOR_SIZE
    from ps2_disc_toolkit.iso9660 import IsoFileSystem, FileEntry, output_file, is_safe_iso_name, parse_system_cnf
    from ps2_disc_toolkit.profiles import (
        load_profile,
        match_profile,
        collect_non_file_gaps,
        scan_non_zero_runs,
    )
else:
    from .bundler import bundle_game_targets, read_manifest
    from .containers import open_container, SECTOR_SIZE
    from .iso9660 import IsoFileSystem, FileEntry, output_file, is_safe_iso_name, parse_system_cnf
    from .profiles import (
        load_profile,
        match_profile,
        collect_non_file_gaps,
        scan_non_zero_runs,
    )


def resolve_profile(profile_arg, syscnf, files):
    if profile_arg and profile_arg != 'auto':
        return load_profile(profile_arg)
    return match_profile(syscnf.disc_id, files)


def inspect_disc(image_path, profile_arg='auto', scan_gaps=False):
    with open_container(image_path) as dev:
        initial_prof = load_profile(profile_arg) if (profile_arg and profile_arg != 'auto') else None
        l1_override = initial_prof.layer1_pvd_sector if initial_prof else None
        fs = IsoFileSystem(dev, layer1_pvd_sector=l1_override)
        syscnf = fs.read_system_cnf()
        files = fs.list_files()
        prof = initial_prof or match_profile(syscnf.disc_id, files)

        gaps = collect_non_file_gaps(dev.total_sectors, files, prof.custom_regions)
        total_gap_sectors = sum(e - s for s, e in gaps)

        print(f"=== PS2 Disc Inspection : {os.path.basename(image_path)} ===")
        print(f"Container Format : {dev.format_name} (raw sector = {dev.raw_sector_size} B, logical = {SECTOR_SIZE} B)")
        print(f"Total Sectors    : {dev.total_sectors} ({dev.logical_size / (1 << 20):.2f} MiB logical)")
        if syscnf.boot_elf:
            print(f"Disc ID          : {syscnf.disc_id}")
            print(f"Boot Executable  : {syscnf.boot_elf} ({syscnf.boot_raw})")
            print(f"Video Mode / Ver : {syscnf.vmode or 'UNKNOWN'} / {syscnf.version or '1.00'}")
        else:
            print("SYSTEM.CNF       : Not found")

        print(f"Matched Profile  : {prof.name} ({prof.description})")
        print(f"Layers Detected  : {len(fs.layers)}")
        for layer in fs.layers:
            l_files = [f for f in files if f.layer == layer.index]
            l_bytes = sum(f.size for f in l_files)
            repair_note = " [PVD root_size=0 auto-repaired from '.' entry]" if layer.pvd_root_size_was_zero else ""
            print(
                f"  - Layer {layer.index}: base={layer.base_sector}, sectors={layer.volume_sectors}, "
                f"volume='{layer.volume_id}', files={len(l_files)} ({l_bytes / (1 << 20):.2f} MiB){repair_note}"
            )

        ext_counts = Counter(os.path.splitext(f.path)[1].upper() or '<NONE>' for f in files)
        top_exts = ', '.join(f"{ext}:{cnt}" for ext, cnt in ext_counts.most_common(6))
        print(f"Total ISO Files  : {len(files)} ({top_exts})")
        print(f"Non-File Sectors : {total_gap_sectors} sectors ({total_gap_sectors * SECTOR_SIZE / (1 << 20):.2f} MiB across {len(gaps)} gap(s))")

        if scan_gaps:
            runs = scan_non_zero_runs(dev, gaps)
            thresh = prof.raw_region_threshold_sectors
            large = [(s, c) for s, c in runs if c >= thresh]
            small = [(s, c) for s, c in runs if c < thresh]
            print(f"  - System/Dir Metadata Runs (< {prof.raw_region_threshold_mb:.1f} MiB): {len(small)} run(s), {sum(c for _, c in small)} sectors")
            print(f"  - Unindexed Hidden-LBA Regions (>= {prof.raw_region_threshold_mb:.1f} MiB): {len(large)} region(s), {sum(c for _, c in large)} sectors")


def extract_disc(image_path, out_dir, profile_arg='auto', raw_threshold_mb=None, skip_existing=False, *, progress=None, log=print, known_zero=()):
    t0 = time.time()
    with open_container(image_path) as dev:
        initial_prof = load_profile(profile_arg) if (profile_arg and profile_arg != 'auto') else None
        l1_override = initial_prof.layer1_pvd_sector if initial_prof else None
        fs = IsoFileSystem(dev, layer1_pvd_sector=l1_override)
        syscnf = fs.read_system_cnf()
        files = fs.list_files()
        prof = initial_prof or match_profile(syscnf.disc_id, files)
        if raw_threshold_mb is not None:
            prof.raw_region_threshold_mb = float(raw_threshold_mb)

        total_sectors = dev.total_sectors
        layer1_start = fs.layers[1].base_sector if len(fs.layers) > 1 else 0

        log(
            f"[ps2-disc-toolkit] {image_path} [{dev.format_name}]: "
            f"{len(files)} ISO files, {len(fs.layers)} layer(s), {total_sectors} sectors "
            f"(profile: {prof.name})"
        )

        os.makedirs(out_dir, exist_ok=True)

        def reusable(entry, dest):
            if not skip_existing or not os.path.isfile(dest) or os.path.getsize(dest) != entry.size:
                return False
            with open(dest, 'rb') as current:
                for pos in range(0, entry.size, 2048 * SECTOR_SIZE):
                    n = min(entry.size - pos, 2048 * SECTOR_SIZE)
                    count = (n + SECTOR_SIZE - 1) // SECTOR_SIZE
                    raw = dev.read_sectors(entry.sector + pos // SECTOR_SIZE, count)
                    if len(raw) != count * SECTOR_SIZE or current.read(n) != raw[:n]:
                        return False
            return True

        gaps = collect_non_file_gaps(total_sectors, files, prof.custom_regions, known_zero=known_zero)
        non_zero_runs = scan_non_zero_runs(dev, gaps)
        thresh_sectors = prof.raw_region_threshold_sectors

        meta_spans = []
        unindexed_entries = []
        meta_offset = 0

        # Extract custom profile-defined hidden LBA regions first
        region_names = set()

        def region_path(name):
            if not is_safe_iso_name(name) or name.casefold() in region_names:
                raise ValueError(f'Unsafe or duplicate region name: {name!r}')
            region_names.add(name.casefold())
            rel = f'unindexed/{name}'
            return rel, output_file(out_dir, rel, dev)

        for reg in prof.custom_regions:
            rel_path, dest_path = region_path(reg.name)
            entry = FileEntry(path=rel_path, layer=0, sector=reg.start_sector, size=reg.size_bytes)
            if not reusable(entry, dest_path):
                fs.copy_file_to_disk(entry, dest_path)
            unindexed_entries.append((0, reg.start_sector, reg.size_bytes, f"__RAW__{reg.name}", rel_path))

        # Partition non-zero non-file runs into small metadata spans vs large unindexed hidden-LBA regions
        with open(output_file(out_dir, 'disc_meta.bin', dev), 'wb') as meta_out:
            for run_start, run_count in non_zero_runs:
                if run_count >= thresh_sectors:
                    size_bytes = run_count * SECTOR_SIZE
                    reg_name = f"region_{run_start}_{run_count}.bin"
                    rel_path, dest_path = region_path(reg_name)
                    entry = FileEntry(path=rel_path, layer=0, sector=run_start, size=size_bytes)
                    if not reusable(entry, dest_path):
                        fs.copy_file_to_disk(entry, dest_path)
                    unindexed_entries.append((0, run_start, size_bytes, f"__UNINDEXED_{run_start}__", rel_path))
                else:
                    s = run_start
                    rem = run_count
                    while rem > 0:
                        c = min(rem, 2048)
                        raw = dev.read_sectors(s, c)
                        if len(raw) != c * SECTOR_SIZE:
                            raise IOError(f'Truncated disc reading metadata at sector {s}')
                        meta_out.write(raw)
                        s += c
                        rem -= c
                    meta_spans.append((run_start, run_count, meta_offset))
                    meta_offset += run_count * SECTOR_SIZE

            # FILE rows stop at EOF. Preserve nonzero bytes in the last sector
            # as metadata so the sector can be reconstructed without enlarging the file.
            tails = {}
            for entry in files:
                blocks, used = divmod(entry.size, SECTOR_SIZE)
                if used:
                    sector = entry.sector + blocks
                    tails[sector] = max(tails.get(sector, 0), used)
            for reg in prof.custom_regions:
                blocks, used = divmod(reg.size_bytes, SECTOR_SIZE)
                if used:
                    sector = reg.start_sector + blocks
                    tails[sector] = max(tails.get(sector, 0), used)
            for sector, used in sorted(tails.items()):
                raw = dev.read_sectors(sector, 1)
                if len(raw) != SECTOR_SIZE:
                    raise IOError(f'Truncated disc reading padding at sector {sector}')
                if any(raw[used:]):
                    meta_out.write(raw)
                    meta_spans.append((sector, 1, meta_offset))
                    meta_offset += SECTOR_SIZE

        log(
            f"[ps2-disc-toolkit] wrote {meta_offset / 1024:.1f} KiB of system/directory metadata "
            f"({len(meta_spans)} spans) and {len(unindexed_entries)} unindexed region(s)"
        )

        extracted_count = 0
        reused_count = 0
        total_file_bytes = 0
        total = sum(entry.size for entry in files)
        copied = 0

        def advance(size):
            nonlocal copied
            copied += size
            if progress:
                progress(copied, total)

        with open(output_file(out_dir, 'disc_manifest.tsv', dev), 'w', encoding='utf-8', newline='\n') as mf:
            mf.write('# ps2-disc-manifest v1\n')
            mf.write(f'# container={dev.format_name} disc_id={syscnf.disc_id} boot_elf={syscnf.boot_elf} profile={prof.name}\n')
            mf.write(f'TOTAL_SECTORS\t{total_sectors}\tLAYER1_START\t{layer1_start}\n')
            for start_sec, count_sec, m_off in meta_spans:
                mf.write(f'META\t{start_sec}\t{count_sec}\t{m_off}\n')
            for layer_idx, start_sec, size_b, tag_name, rel_path in unindexed_entries:
                mf.write(f'FILE\t{layer_idx}\t{start_sec}\t{size_b}\t{tag_name}\t{rel_path}\n')

            for idx, entry in enumerate(files, 1):
                local_rel = f"layer{entry.layer}/{entry.path}"
                dest_path = output_file(out_dir, local_rel, dev)
                if reusable(entry, dest_path):
                    reused_count += 1
                    advance(entry.size)
                else:
                    fs.copy_file_to_disk(entry, dest_path, progress=advance)
                    extracted_count += 1
                total_file_bytes += entry.size
                mf.write(f'FILE\t{entry.layer}\t{entry.sector}\t{entry.size}\t{entry.path}\t{local_rel}\n')
                if idx % 100 == 0 or idx == len(files):
                    elapsed = max(time.time() - t0, 0.001)
                    log(f"[ps2-disc-toolkit] {idx}/{len(files)} files ({total_file_bytes / (1 << 30):.2f} GiB) in {elapsed:.1f}s")

        disc_info = {
            'container_format': dev.format_name,
            'raw_sector_size': dev.raw_sector_size,
            'total_sectors': total_sectors,
            'layer1_start': layer1_start,
            'disc_id': syscnf.disc_id,
            'boot_elf': syscnf.boot_elf,
            'boot_raw': syscnf.boot_raw,
            'vmode': syscnf.vmode,
            'version': syscnf.version,
            'profile': prof.name,
            'iso_files': len(files),
            'unindexed_regions': len(unindexed_entries),
        }
        with open(output_file(out_dir, 'disc_info.json', dev), 'w', encoding='utf-8', newline='\n') as jf:
            json.dump(disc_info, jf, indent=2)
            jf.write('\n')

        log(f"[ps2-disc-toolkit] complete: {extracted_count} extracted, {reused_count} reused -> {out_dir}")


def verify_disc(image_path, out_dir):
    with open_container(image_path) as dev:
        total, _, meta, files = read_manifest(out_dir)
        if total != dev.total_sectors:
            sys.exit(f"[verify] total_sectors mismatch: manifest={total} vs container={dev.total_sectors}")
        meta_path = os.path.join(out_dir, 'disc_meta.bin')
        spans = [(sec, count * SECTOR_SIZE, meta_path, off) for sec, count, off in meta]
        for _, sec, size, _, local in files:
            path = os.path.join(out_dir, local)
            if not os.path.isfile(path) or os.path.getsize(path) != size:
                raise ValueError(f"[verify] missing or wrong size: {path}")
            if size:
                spans.append((sec, size, path, 0))

        # Check each span and all implicit zero gaps in bounded chunks.
        def compare(sec, length, fp=None):
            while length:
                n = min(length, 2048 * SECTOR_SIZE)
                count = (n + SECTOR_SIZE - 1) // SECTOR_SIZE
                raw = dev.read_sectors(sec, count)
                expected = fp.read(n) if fp else bytes(n)
                if len(raw) != count * SECTOR_SIZE or len(expected) != n or raw[:n] != expected:
                    sys.exit(f"[verify] MISMATCH in {count} sector(s) starting at {sec}")
                length -= n
                sec += count

        cursor = 0
        for sec, size, path, offset in sorted(spans):
            if cursor < sec * SECTOR_SIZE:
                if cursor % SECTOR_SIZE:
                    block, tail = divmod(cursor, SECTOR_SIZE)
                    if any(dev.read_sectors(block, 1)[tail:]):
                        sys.exit(f"[verify] MISMATCH in padding at sector {block}")
                    cursor += SECTOR_SIZE - tail
                compare(cursor // SECTOR_SIZE, sec * SECTOR_SIZE - cursor)
            with open(path, 'rb') as fp:
                fp.seek(offset)
                compare(sec, size, fp)
            cursor = max(cursor, sec * SECTOR_SIZE + size)
        if cursor < total * SECTOR_SIZE:
            block, tail = divmod(cursor, SECTOR_SIZE)
            if tail and any(dev.read_sectors(block, 1)[tail:]):
                sys.exit(f"[verify] MISMATCH in padding at sector {block}")
            compare(block + bool(tail), (total - block - bool(tail)) * SECTOR_SIZE)

        print(f"[verify] SUCCESS: all {total} sectors match {dev.format_name} container 100% bit-for-bit.")


def detect_extracted_boot_elf(data_dir):
    """Find the guest boot ELF path inside an extracted virtual disc directory via disc_info.json or SYSTEM.CNF."""
    info_path = os.path.join(data_dir, 'disc_info.json')
    boot_elf_name = None
    if os.path.isfile(info_path):
        with open(info_path, 'r', encoding='utf-8') as jf:
            info = json.load(jf)
            boot_elf_name = info.get('boot_elf')

    if not boot_elf_name:
        syscnf_candidates = [
            os.path.join(data_dir, 'layer0', 'SYSTEM.CNF'),
            os.path.join(data_dir, 'SYSTEM.CNF'),
        ]
        for cand in syscnf_candidates:
            if os.path.isfile(cand):
                with open(cand, 'r', encoding='utf-8', errors='replace') as sf:
                    boot_elf_name = parse_system_cnf(sf.read()).boot_elf
                break

    if not boot_elf_name:
        return None

    for root_cand in (os.path.join(data_dir, 'layer0'), data_dir):
        if not os.path.isdir(root_cand):
            continue
        for entry in os.listdir(root_cand):
            if entry.upper() == boot_elf_name.upper():
                return os.path.join(root_cand, entry)
    return None


def _main(argv=None):
    parser = argparse.ArgumentParser(
        prog='ps2-disc-toolkit',
        description='Independent, multi-format PS2 Disc Extraction & Virtual Disc Packaging Toolkit.',
    )
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_ins = sub.add_parser('inspect', help='Inspect a PS2 disc image (.iso, .bin/.cue, .cso, .chd)')
    p_ins.add_argument('image', help='Path to input disc image (.iso, .bin, .cue, .cso, .chd)')
    p_ins.add_argument('--profile', default='auto', help='Profile name or JSON path (default: auto)')
    p_ins.add_argument('--scan-gaps', action='store_true', help='Scan non-file sectors for hidden LBA regions')

    p_ext = sub.add_parser('extract', help='Extract a PS2 disc image into a standalone Virtual Disc folder')
    p_ext.add_argument('iso', help='Path to input disc image (.iso, .bin, .cue, .cso, .chd)')
    p_ext.add_argument('out_dir', help='Destination virtual disc folder')
    p_ext.add_argument('--profile', default='auto', help='Profile name or JSON path (default: auto)')
    p_ext.add_argument('--raw-threshold-mb', type=float, default=None, help='Override threshold (MiB) for unindexed LBA region extraction')
    p_ext.add_argument('--skip-existing', action='store_true', help='Skip files already extracted with matching content')

    p_ver = sub.add_parser('verify', help='Verify extracted Virtual Disc folder against original disc image')
    p_ver.add_argument('iso', help='Path to original disc image (.iso, .bin, .cue, .cso, .chd)')
    p_ver.add_argument('out_dir', help='Path to extracted virtual disc folder')

    p_bnd = sub.add_parser('bundle', help='Build a self-contained Single-File Executable (PS2PACK1) for Linux, Windows, or both')
    p_bnd.add_argument('--game', default=None, help='Short game name (e.g. mhdos, norrath) to auto-resolve disc_files, translations, and per-OS binaries/caches')
    p_bnd.add_argument('--os', default='auto', choices=['auto', 'linux', 'windows', 'all'], help='Target OS when using --game (linux, windows, or all)')
    p_bnd.add_argument('--binary', default=None, help='Explicit path to compiled ps2run or ps2run.exe binary')
    p_bnd.add_argument('--disc', default=None, help='Path to extracted virtual disc folder (default: games/<game>/disc_files)')
    p_bnd.add_argument('--out', default=None, help='Output single-file executable path or prefix (e.g. dist/MonsterHunter2)')
    p_bnd.add_argument('--elf', default=None, help='Optional guest boot ELF path (auto-detected from disc_info.json if omitted)')
    p_bnd.add_argument('--translations', default=None, help='Optional translations folder containing *.json dictionaries')
    p_bnd.add_argument('--ee-live', default=None, help='Optional ee-live folder containing pre-compiled overlay libraries')
    p_bnd.add_argument('--vu1-live', default=None, help='Optional vu1-live folder containing pre-compiled VU1 libraries')
    p_bnd.add_argument('--game-id', default=None, help='Optional short game identifier (default: --game or disc_id from disc_info.json)')

    args = parser.parse_args(argv)
    if args.cmd == 'inspect':
        inspect_disc(args.image, profile_arg=args.profile, scan_gaps=args.scan_gaps)
    elif args.cmd == 'extract':
        extract_disc(
            args.iso,
            args.out_dir,
            profile_arg=args.profile,
            raw_threshold_mb=args.raw_threshold_mb,
            skip_existing=args.skip_existing,
        )
    elif args.cmd == 'verify':
        verify_disc(args.iso, args.out_dir)
    elif args.cmd == 'bundle':
        repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        bundle_game_targets(
            repo_root=repo_root,
            game_name=args.game,
            target_os=args.os,
            binary_path=args.binary,
            disc_dir=args.disc,
            output_path=args.out,
            elf_path=args.elf,
            translations_dir=args.translations,
            ee_live_dir=args.ee_live,
            vu1_live_dir=args.vu1_live,
            game_id=args.game_id,
        )


def main(argv=None):
    try:
        _main(argv)
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f'[ps2-disc-toolkit] {exc}')


if __name__ == '__main__':
    main()

