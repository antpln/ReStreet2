"""
Standalone ISO 9660 (ECMA-119) single/dual-layer filesystem parser and PS2 SYSTEM.CNF analyzer.
Zero dependency on scripts/disc.py.
"""

from dataclasses import dataclass
import os
import re
import struct
import stat

from .containers import SECTOR_SIZE

MAX_DIRECTORY_BYTES = 16 << 20


@dataclass
class LayerInfo:
    index: int
    base_sector: int
    pvd_sector: int
    volume_id: str
    volume_sectors: int
    root_lba: int
    root_size: int
    pvd_root_size_was_zero: bool = False


@dataclass
class FileEntry:
    path: str
    layer: int
    sector: int
    size: int


@dataclass
class SystemCnf:
    boot_raw: str = ''
    boot_elf: str = ''
    disc_id: str = ''
    version: str = ''
    vmode: str = ''
    raw_text: str = ''


def is_safe_iso_name(name):
    if os.name == 'nt' and (name.endswith((' ', '.')) or re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])', name.split('.')[0])):
        return False
    return name not in ('', '.', '..') and not any(c in '/\\:' or ord(c) < 32 for c in name)


def is_inside_directory(destination, rel_path):
    base = os.path.realpath(destination)
    target = os.path.realpath(os.path.join(base, rel_path))
    return os.path.commonpath([base, target]) == base


def output_file(destination, rel_path, device=None):
    if os.path.islink(os.path.abspath(destination)):
        raise ValueError(f'Refusing output directory symlink: {destination}')
    path = destination
    for part in rel_path.split('/'):
        if not is_safe_iso_name(part):
            raise ValueError(f'Unsafe output path: {rel_path!r}')
        path = os.path.join(path, part)
        if os.path.islink(path):
            raise ValueError(f'Refusing output symlink: {path}')
    if not is_inside_directory(destination, rel_path):
        raise ValueError(f'Output outside {destination}: {rel_path!r}')
    if os.path.exists(path):
        st = os.stat(path)
        if device is not None:
            for src in (getattr(device, 'path', None), getattr(device, 'bin_path', None)):
                if src and os.path.samefile(src, path):
                    raise ValueError(f'Output would overwrite source image: {path}')
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError(f'Unsafe output file: {path}')
    return path


def parse_system_cnf(text):
    info = SystemCnf(raw_text=text.strip())
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if '=' not in line:
            continue
        k, v = [p.strip() for p in line.split('=', 1)]
        ku = k.upper()
        if ku == 'BOOT2':
            info.boot_raw = v
            cleaned = v.split(';')[0].replace('/', '\\')
            prog = cleaned.split('\\')[-1].strip()
            info.boot_elf = prog
            m = re.match(r'^([A-Z]{4})_(\d{3})\.(\d{2})$', prog.upper())
            if m:
                info.disc_id = f"{m.group(1)}-{m.group(2)}{m.group(3)}"
            else:
                info.disc_id = prog.upper()
        elif ku == 'VER':
            info.version = v
        elif ku == 'VMODE':
            info.vmode = v.upper()
    return info


class IsoFileSystem:
    """Reads Layer 0 and optional Layer 1 (DVD-9) ISO 9660 directory structures from a SectorDevice."""

    def __init__(self, device, layer1_pvd_sector=None):
        self.device = device
        self.layers = []
        self._init_layers(layer1_pvd_sector)

    def _parse_layer(self, index, base_sector, pvd_sector):
        pvd = self.device.read_sectors(pvd_sector, 1)
        if len(pvd) < SECTOR_SIZE or pvd[:6] != b'\x01CD001':
            raise ValueError(f'No valid ISO 9660 Primary Volume Descriptor at sector {pvd_sector}')
        if pvd[156] != 34:
            raise ValueError(f'Invalid root directory record at sector {pvd_sector}')
        volume_id = pvd[40:72].decode('ascii', 'replace').strip()
        vol_sectors = struct.unpack_from('<I', pvd, 80)[0]
        root_lba = struct.unpack_from('<I', pvd, 158)[0]
        root_size = struct.unpack_from('<I', pvd, 166)[0]
        if vol_sectors <= 16 or base_sector + vol_sectors > self.device.total_sectors:
            raise ValueError(f'Invalid ISO volume size {vol_sectors} at sector {pvd_sector}')
        was_zero = False
        if root_size < 34:
            root_sec = self.device.read_sectors(base_sector + root_lba, 1)
            if len(root_sec) >= 34 and root_sec[0] >= 34 and struct.unpack_from('<I', root_sec, 2)[0] == root_lba:
                root_size = struct.unpack_from('<I', root_sec, 10)[0]
                was_zero = True
        return LayerInfo(
            index=index,
            base_sector=base_sector,
            pvd_sector=pvd_sector,
            volume_id=volume_id,
            volume_sectors=vol_sectors,
            root_lba=root_lba,
            root_size=root_size,
            pvd_root_size_was_zero=was_zero,
        )

    def _init_layers(self, layer1_pvd_override=None):
        l0 = self._parse_layer(0, 0, 16)
        self.layers.append(l0)

        if layer1_pvd_override is not None:
            if not isinstance(layer1_pvd_override, int) or not 16 < layer1_pvd_override < self.device.total_sectors:
                raise ValueError(f'Invalid layer 1 PVD sector {layer1_pvd_override}')
            self.layers.append(self._parse_layer(1, layer1_pvd_override - 16, layer1_pvd_override))
            return

        # Standard DVD-9 Layer 1 discovery around the end of Layer 0
        start = l0.volume_sectors
        limit = min(start + 64, self.device.total_sectors)
        for sec in range(start, limit):
            probe = self.device.read_sectors(sec, 1)
            if probe[:6] == b'\x01CD001':
                self.layers.append(self._parse_layer(1, sec - 16, sec))
                break

    def list_files(self):
        entries = []
        for layer in self.layers:
            seen = set()
            self._walk_dir(layer, layer.root_lba, layer.root_size, '', 0, seen, entries)
        return entries

    def _walk_dir(self, layer, lba, size, prefix, depth, seen, out_entries):
        abs_sector = layer.base_sector + lba
        if depth > 16 or abs_sector in seen:
            raise ValueError(f'Circular, repeated or too deep ISO directory {prefix!r} at sector {abs_sector}')
        seen.add(abs_sector)
        if not 34 <= size <= MAX_DIRECTORY_BYTES or lba * SECTOR_SIZE + size > layer.volume_sectors * SECTOR_SIZE:
            raise ValueError(f'Invalid ISO directory {prefix!r} at sector {abs_sector}, size {size}')

        num_sectors = (size + SECTOR_SIZE - 1) // SECTOR_SIZE
        data = self.device.read_sectors(abs_sector, num_sectors)
        if len(data) < size:
            raise ValueError(f"Truncated disc image reading directory {prefix!r} at sector {abs_sector}")

        names = set()
        offset = 0
        while offset < size:
            length = data[offset]
            if length == 0:
                offset = (offset // SECTOR_SIZE + 1) * SECTOR_SIZE
                continue
            if (length < 34 or offset + length > size or offset % SECTOR_SIZE + length > SECTOR_SIZE
                    or not 1 <= data[offset + 32] <= length - 33):
                raise ValueError(f'Malformed directory record in {prefix!r} at sector {abs_sector}, offset {offset}')

            rec = data[offset:offset + length]
            offset += length
            extent_lba = struct.unpack_from('<I', rec, 2)[0]
            extent_size = struct.unpack_from('<I', rec, 10)[0]
            raw_name = rec[33:33 + rec[32]]
            if raw_name in (b'\x00', b'\x01'):
                continue

            name = raw_name.decode('ascii', 'replace').split(';')[0]
            if not is_safe_iso_name(name) or not name.isascii() or name.upper() in names:
                raise ValueError(f'Unsafe or duplicate ISO name {raw_name!r} in {prefix!r}')
            names.add(name.upper())
            if rec[25] & 128 or rec[26] or rec[27] or rec[1]:
                raise ValueError(f'Unsupported multi-extent, interleaved or extended ISO record {prefix}{name}')
            if extent_size and (layer.base_sector + extent_lba) * SECTOR_SIZE + extent_size > self.device.total_sectors * SECTOR_SIZE:
                raise ValueError(f'ISO extent outside volume for {prefix}{name} at sector {extent_lba}')

            full_path = prefix + name
            is_dir = (rec[25] & 2) != 0
            if is_dir:
                self._walk_dir(layer, extent_lba, extent_size, full_path + '/', depth + 1, seen, out_entries)
            else:
                out_entries.append(FileEntry(
                    path=full_path,
                    layer=layer.index,
                    sector=layer.base_sector + extent_lba,
                    size=extent_size,
                ))

    def find_file(self, target_path):
        wanted = target_path.replace('\\', '/').strip('/').upper()
        for entry in self.list_files():
            if entry.path.upper() == wanted:
                return entry
        return None

    def read_file_bytes(self, entry):
        if entry.size == 0:
            return b''
        sectors = (entry.size + SECTOR_SIZE - 1) // SECTOR_SIZE
        raw = self.device.read_sectors(entry.sector, sectors)
        if len(raw) != sectors * SECTOR_SIZE:
            raise IOError(f'Truncated disc image reading {entry.path} at sector {entry.sector}')
        return raw[:entry.size]

    def copy_file_to_disk(self, entry, dest_path, chunk_sectors=2048, *, progress=None):
        if chunk_sectors <= 0 or entry.size < 0 or entry.sector < 0:
            raise ValueError(f'Invalid extraction range or chunk size for {entry.path}')
        parent = os.path.dirname(dest_path) or '.'
        output_file(parent, os.path.basename(dest_path), self.device)
        os.makedirs(parent, exist_ok=True)
        remaining = entry.size
        cur_sector = entry.sector
        with open(dest_path, 'wb') as out:
            while remaining > 0:
                want_sectors = min(chunk_sectors, (remaining + SECTOR_SIZE - 1) // SECTOR_SIZE)
                raw = self.device.read_sectors(cur_sector, want_sectors)
                if len(raw) != want_sectors * SECTOR_SIZE:
                    raise IOError(f"Unexpected end of disc image while extracting {entry.path} at sector {cur_sector}")
                write_bytes = min(remaining, len(raw))
                out.write(raw[:write_bytes])
                remaining -= write_bytes
                if progress:
                    progress(write_bytes)
                cur_sector += want_sectors

    def read_system_cnf(self):
        entry = self.find_file('SYSTEM.CNF')
        if not entry:
            return SystemCnf()
        text = self.read_file_bytes(entry).decode('ascii', 'replace')
        return parse_system_cnf(text)
