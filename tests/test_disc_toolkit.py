"""Tiny disc images assembled entirely in memory."""
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from engine.tools.ps2_disc_toolkit import bundler, cli, containers, iso9660, profiles

S = 2048


def record(name, sector, size, flags=0):
    data = bytearray((34 + len(name)) & ~1)
    data[0] = len(data)
    for pos, value in ((2, sector), (10, size)):
        struct.pack_into('<I', data, pos, value)
        struct.pack_into('>I', data, pos + 4, value)
    data[25] = flags
    data[32] = len(name)
    data[33:33 + len(name)] = name
    return bytes(data)


def volume(records, root_size=S):
    data = bytearray(24 * S)
    pvd = memoryview(data)[16*S:17*S]
    pvd[:7] = b'\x01CD001\x01'
    struct.pack_into('<I', pvd, 80, 24)
    pvd[156:190] = record(b'\0', 18, root_size, 2)
    data[18*S:18*S + len(records)] = records
    data[20*S:20*S + 3] = b'abc'
    return data


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = str(self.root / 'image.iso')
        self.out = self.root / 'out'
        self.out.mkdir()
        self.good = volume(record(b'A;1', 20, 3))
        Path(self.image).write_bytes(self.good)

    def filesystem(self, data):
        Path(self.image).write_bytes(data)
        dev = containers.open_container(self.image)
        self.addCleanup(dev.close)
        return iso9660.IsoFileSystem(dev)

    def extract(self, **kw):
        cli.extract_disc(self.image, self.out, log=lambda _: None, **kw)


class TestISO(Fixture):
    def test_bad_directory(self):
        for rec in (b'\x01', b'\x22' + bytes(31) + b'\x02x',
                    record(b'', 20, 3), record(b'..;1', 20, 3),
                    record(b'X\\Y', 20, 3), record(b'D', 18, S, 2),
                    record(b'A', 20, S, 128), record(b'A', 23, S+1),
                    record(b'A;1', 20, 3) + record(b'A;2', 21, 3)):
            with self.subTest(rec=rec), self.assertRaises(ValueError):
                self.filesystem(volume(rec)).list_files()

    def test_directory_size(self):
        for size in (0, 34, iso9660.MAX_DIRECTORY_BYTES+1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                self.filesystem(volume(record(b'LONG', 20, 3), size)).list_files()

    def test_recover_zero_root(self):
        fs = self.filesystem(volume(record(b'\0', 18, S, 2) + record(b'A;1', 20, 3), 0))
        self.assertEqual(fs.read_file_bytes(fs.find_file('a')), b'abc')

    def test_short_reads(self):
        fs = self.filesystem(self.good)
        entry = iso9660.FileEntry('A', 0, 20, 2*S)
        fs.device.read_sectors = lambda s, n: bytes(S)
        with self.assertRaises(OSError):
            fs.read_file_bytes(entry)
        with self.assertRaises(OSError):
            fs.copy_file_to_disk(entry, self.out / 'a')
        with self.assertRaises(OSError):
            profiles.scan_non_zero_runs(fs.device, [(20, 22)])

    def test_bad_ranges(self):
        for region in (profiles.CustomRegion(-1, S, 'a'), profiles.CustomRegion(3, -1, 'a'),
                       profiles.CustomRegion(23, S+1, 'a')):
            with self.subTest(region=region), self.assertRaises(ValueError):
                profiles.collect_non_file_gaps(24, [], [region])
        with self.assertRaises(ValueError):
            profiles.collect_non_file_gaps(24, [], known_zero=[(0, 10**12)])

    def test_extraction_links(self):
        outside = self.root / 'outside'
        outside.mkdir()
        for name in ('disc_meta.bin', 'disc_info.json', 'disc_manifest.tsv',
                     'unindexed', 'layer0', 'layer0/A'):
            link = self.out / name
            link.parent.mkdir(exist_ok=True)
            if link.exists():
                if link.is_dir():
                    for child in link.iterdir():
                        child.unlink()
                    link.rmdir()
                else:
                    link.unlink()
            target = outside if name in ('unindexed', 'layer0') else outside / 'victim'
            link.symlink_to(target)
            try:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.extract(raw_threshold_mb=0)
                with self.subTest(name=name):
                    self.assertEqual(list(outside.iterdir()), [])
            finally:
                link.unlink()
                for child in outside.iterdir():
                    child.unlink()

    def test_hardlink(self):
        victim = self.root / 'victim'
        victim.write_bytes(b'intact')
        os.link(victim, self.out / 'disc_meta.bin')
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(victim.read_bytes(), b'intact')

    def test_profile_names(self):
        profile = self.root / 'profile.json'
        for name in ('../disc_meta.bin', 'a\tb', 'a\nb', 'a\\b', 'region_16_1.bin'):
            profile.write_text(json.dumps({'custom_regions': [
                dict(name=name, start_sector=20, size_bytes=3)]}))
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.extract(profile_arg=str(profile), raw_threshold_mb=0)


def cso(payload, plain=False, total=S, block=S, version=1, start=32, end=None, shift=0):
    header = struct.pack('<4sIQIBB2x', b'CISO', 24, total, block, version, shift)
    return header + struct.pack('<II', start | (plain << 31),
                                32 + len(payload) if end is None else end) + payload


def chd(table, codec=b'', count=1, unit=S, offset=124, hunk=S):
    header = bytearray(124)
    struct.pack_into('>8sII4s', header, 0, b'MComprHD', 124, 5, codec)
    struct.pack_into('>QQQII', header, 32, count*hunk, offset, 0, hunk, unit)
    return header + table


def direct(records, payload=b''):
    return struct.pack('>I11xB', 12*len(records), 255) + b''.join(
        struct.pack('>BBHHIH', kind, 0, size, 0, offset, 0)
        for kind, size, offset in records) + payload


class TestContainers(Fixture):
    def read(self, data, sector=0, count=1):
        Path(self.image).write_bytes(data)
        with containers.open_container(self.image) as device:
            return device.read_sectors(sector, count)

    def test_bad_cso(self):
        for data in (cso(b'abc', True), cso(bytes(S), True, start=0),
                     cso(b'abc', True, end=12), cso(b'abc', True, end=32+S),
                     cso(b'x', shift=100), cso(bytes(S), True, version=9),
                     cso(bytes(S), True, total=S-1), cso(b'bad'),
                     cso(zlib.compress(b'abc')), cso(zlib.compress(bytes(S+1))),
                     cso(b'', total=3*S)):
            with self.subTest(header=data[:32]), self.assertRaises(ValueError):
                self.read(data)

    def test_cso_cross_block(self):
        block = bytes(range(256))*16
        stream = zlib.compress(block)
        data = (struct.pack('<4sIQIBB2x', b'CISO', 24, 3*S, 2*S, 1, 0)
                + struct.pack('<III', 36, 0x80000000 | (36+len(stream)), 36+len(stream)+S)
                + stream + b'b'*S)
        self.assertEqual(self.read(data, 1, 4), block[S:] + b'b'*S)

    def test_chd_map(self):
        for data in (chd(b''), chd(b'', offset=2**64-1), chd(b'\0\0\0\1abc'),
                     chd(b'', b'zlib'), chd(direct([(4, S, 152)])[:-1], b'zlib'),
                     chd(bytes(16), b'zlib'), chd(struct.pack('>I12x', 8)+b'\xff'*8, b'zlib'),
                     chd(struct.pack('>I12x', 8)+b'\x22'*8, b'zlib'),
                     chd(direct([(4, S, 0)]), b'zlib'),
                     chd(direct([(5, 0, 0)]), b'zlib')):
            with self.subTest(table=data[124:]), self.assertRaises(ValueError):
                self.read(data)

    def test_chd_stream(self):
        for payload in (b'bad', zlib.compress(b'x'), zlib.compress(bytes(S+1))):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.read(chd(direct([(0, len(payload), 152)], payload), b'zlib'))

    def test_chd_chain(self):
        rows = [(4, S, 140+12*1200)] + [(5, 0, i) for i in range(1199)]
        data = chd(direct(rows, b'c'*S), b'zlib', count=len(rows))
        self.assertEqual(self.read(data, 1199), b'c'*S)

    def test_chd_zero_and_raw(self):
        data = chd(struct.pack('>II', 0, 1), count=2).ljust(S, b'\0') + b'a'*S
        self.assertEqual(self.read(data, 0, 2), bytes(S) + b'a'*S)

    def test_chd_mode_one_ecc(self):
        frame = (bytes(15) + b'\1' + b'x'*S).ljust(2352, b'\0')
        base = zlib.compress(frame)
        stream = struct.pack('>BH', 1, len(base)) + base + zlib.compress(bytes(96))
        data = chd(direct([(0, len(stream), 152)], stream), b'cdzl', unit=2448, hunk=2448)
        self.assertEqual(self.read(data), b'x'*S)

    def test_short_physical_sector(self):
        for driver, size in ((containers.Iso2048Device, S), (containers.Bin2352Device, 2352)):
            Path(self.image).write_bytes(bytes(size * 20))
            with driver(self.image) as dev:
                Path(self.image).write_bytes(b'')
                with self.subTest(driver=driver), self.assertRaises(OSError):
                    dev.read_sectors(19, 1)

    def test_negative_sector(self):
        for data in (self.good, cso(bytes(S), True), chd(bytes(4))):
            with self.subTest(header=data[:8]), self.assertRaises(ValueError):
                self.read(data, -1)

    def test_cue(self):
        cue = self.root / 'image.cue'
        (self.root / 'audio.bin').write_bytes(bytes(2352))
        sector = (containers.CD_SYNC_PATTERN + bytes(3) + b'\1' + b'X'*S).ljust(2352, b'\0')
        (self.root / 'track.bin').write_bytes(bytes(2352) + sector)
        cue.write_text('FILE "audio.bin" BINARY\n TRACK 01 AUDIO\n INDEX 01 00:00:00\n'
                       'FILE "track.bin" BINARY\n TRACK 02 MODE1/2352\n INDEX 01 00:00:01\n')
        with containers.open_container(str(cue)) as dev:
            self.assertEqual(dev.read_sectors(0, 1), b'X'*S)
        for mode in ('AUDIO', 'MODE2/2336'):
            cue.write_text(f'FILE "audio.bin" BINARY\n TRACK 01 {mode}\n')
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                with containers.open_container(str(cue)):
                    pass

    def test_bad_geometry(self):
        for data in (self.good[:-1], cso(b'', total=(1 << 64)-S),
                     chd(b'', count=(1 << 53)-1), chd(bytes(4), hunk=2**31)):
            with self.subTest(header=data[:64]), self.assertRaises(ValueError):
                if data[48:52] == b'\0'*4 and data.startswith(b'MComprHD'):
                    Path(self.image).write_bytes(data)
                    with containers.ChdDevice(self.image):
                        pass
                else:
                    self.read(data)

    def test_cso_v2(self):
        self.assertEqual(self.read(cso(b'x'*S, version=2)), b'x'*S)
        with self.assertRaises(ValueError):
            self.read(cso(zlib.compress(bytes(S)), True, version=2))

    def test_cooked_cue_offset(self):
        cue = self.root / 'image.cue'
        cue.write_text('FILE "image.iso" BINARY\n TRACK 01 MODE1/2048\n INDEX 01 00:00:16\n')
        with containers.open_container(str(cue)) as dev:
            self.assertEqual(dev.read_sectors(0, 1), self.good[16*S:17*S])
            self.assertEqual(dev.total_sectors, 8)


class TestRoundTrip(Fixture):
    def setUp(self):
        super().setUp()
        self.exe = self.root / 'runner'
        self.exe.write_bytes(b'\x7fELF')
        self.bundle = self.root / 'bundle'
        self.manifest = self.out / 'disc_manifest.tsv'
        self.meta = self.out / 'disc_meta.bin'
        self.file = self.out / 'layer0/A'

    def pack(self, dest=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return bundler.build_single_file_bundle(str(self.exe), self.out, dest or self.bundle,
                                                    elf_path=self.exe)

    def verify(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cli.verify_disc(self.image, self.out)

    def unpack(self):
        data = self.bundle.read_bytes()
        magic, start, pos, size, sectors, layer, count, _ = bundler.FOOTER_STRUCT.unpack(data[-64:])
        self.assertEqual(magic, b'PS2PACK1')
        self.assertEqual(start, 4096)
        self.assertEqual(pos + size, len(data)-64)
        rebuilt = bytearray(S*sectors)
        for _ in range(count):
            kind, _, _, length, disk, offset, n = bundler.TOC_ENTRY_STRUCT.unpack_from(data, pos)
            pos += 32 + length
            if kind == 1:
                rebuilt[disk:disk+n] = data[offset:offset+n]
        self.assertEqual(pos, len(data)-64)
        return rebuilt

    def test_round_trip(self):
        self.good[22*S] = 17
        Path(self.image).write_bytes(self.good)
        self.extract()
        self.verify()
        self.pack()
        self.assertEqual(self.unpack(), self.good)
        self.assertEqual(self.file.read_bytes(), b'abc')
        self.assertEqual(self.meta.read_bytes(), self.good[16*S:17*S] + self.good[18*S:19*S]
                         + self.good[22*S:23*S])

    def test_verify_middle(self):
        Path(self.image).write_bytes(volume(record(b'A', 20, S*3)))
        self.extract()
        with self.file.open('r+b') as f:
            f.seek(S)
            f.write(b'bad')
        with self.assertRaises((ValueError, SystemExit)):
            self.verify()

    def test_verify_truncated_metadata(self):
        self.extract()
        self.meta.write_bytes(self.meta.read_bytes()[:S])
        with self.assertRaises((ValueError, SystemExit)):
            self.verify()

    def test_manifest(self):
        self.extract()
        original = self.manifest.read_text()
        for row in ('FILE\t0', 'META\t-1\t1\t0', 'META\t1\t1\t99999',
                    'FILE\t0\t24\t3\tX\tlayer0/A', 'TOTAL_SECTORS\t24', 'TYPO\t1'):
            self.manifest.write_text(original + row + '\n')
            for operation in (self.verify, self.pack):
                with self.subTest(row=row, op=operation.__name__), self.assertRaises(ValueError):
                    operation()

    def test_output_alias(self):
        self.extract()
        # A zero-byte file is skipped by the copy loop, keeping the regression bounded.
        self.file.write_bytes(b'')
        with self.assertRaises(ValueError):
            self.pack(self.file)
        self.assertEqual(self.file.read_bytes(), b'')

    def test_output_link(self):
        self.extract()
        victim = self.root / 'victim'
        victim.write_bytes(b'keep')
        self.bundle.symlink_to(victim)
        with self.assertRaises(ValueError):
            self.pack()
        self.assertEqual(victim.read_bytes(), b'keep')

    def test_unpatchable_mod(self):
        self.extract()
        self.meta.write_bytes(bytes(2*S))
        self.file.write_bytes(b'longer')
        with self.assertRaises(ValueError):
            self.pack()

    def test_dual_layer_mod(self):
        Path(self.image).write_bytes(self.good + self.good)
        self.extract()
        payload = b'Z'*(S+3)
        (self.out / 'layer1/A').write_bytes(payload)
        self.pack()
        fs = self.filesystem(self.unpack())
        entries = fs.list_files()
        self.assertEqual([fs.read_file_bytes(e) for e in entries], [b'abc', payload])

    def test_padding(self):
        self.good[20*S+30] = 37
        Path(self.image).write_bytes(self.good)
        self.extract()
        self.verify()
        self.pack()
        self.assertEqual(self.file.read_bytes(), b'abc')
        self.assertEqual(self.unpack(), self.good)

    def test_bad_profile(self):
        for profile in ([], {'name': 'x\nFILE'}, {'custom_regions': [{}]},
                        {'custom_regions': [dict(name='x', start_sector=1.5, size_bytes=1)]}):
            path = self.root / 'profile.json'
            path.write_text(json.dumps(profile))
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                self.extract(profile_arg=str(path))

    def test_output_root_link(self):
        outside = self.root / 'outside'
        outside.mkdir()
        self.out.rmdir()
        self.out.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.extract()
        self.assertFalse(list(outside.iterdir()))

    def test_bad_game_name(self):
        self.extract()
        with self.assertRaises(ValueError), contextlib.redirect_stdout(io.StringIO()):
            bundler.bundle_game_targets(self.root, '../escape', 'linux', str(self.exe),
                                        self.out, str(self.bundle), str(self.exe))

    def test_boot_escape(self):
        self.extract()
        (self.out / 'disc_info.json').write_text(json.dumps({'boot_elf': '../../runner'}))
        with self.assertRaises(ValueError), contextlib.redirect_stdout(io.StringIO()):
            bundler.build_single_file_bundle(str(self.exe), self.out, self.bundle)


class TestCompressedMap(Fixture):
    def test_chd_crc(self):
        import binascii
        payload = b'k'*S
        crc = binascii.crc_hqx(payload, 0xffff)
        # 16 four-bit codes, type 4 (stored), followed by hunk CRC.
        bits = b'\x44'*8 + ((4 << 20) | (crc << 4)).to_bytes(3, 'big')
        offset = 140 + len(bits)
        entry = struct.pack('>BBHHIH', 4, 0, S, 0, offset, crc)
        header = struct.pack('>IHIH4x', len(bits), 0, offset, binascii.crc_hqx(entry, 0xffff))
        data = chd(header + bits + payload, b'zlib')
        Path(self.image).write_bytes(data)
        with containers.open_container(self.image) as device:
            self.assertEqual(device.read_sectors(0, 1), payload)
        for pos in (134, -1):
            bad = bytearray(data)
            bad[pos] ^= 1
            Path(self.image).write_bytes(bad)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                with containers.open_container(self.image) as device:
                    device.read_sectors(0, 1)


class TestIntegrity(Fixture):
    def test_bad_lzma(self):
        data = chd(direct([(0, 3, 152)], b'bad'), b'lzma')
        Path(self.image).write_bytes(data)
        with containers.open_container(self.image) as device, self.assertRaises(ValueError):
            device.read_sectors(0, 1)

    def test_hunk_points_into_map(self):
        data = chd(direct([(4, S, 124)], bytes(S)), b'zlib')
        Path(self.image).write_bytes(data)
        with self.assertRaises(ValueError):
            with containers.open_container(self.image) as device:
                device.read_sectors(0, 1)

    def test_input_alias(self):
        self.image = str(self.out / 'disc_meta.bin')
        Path(self.image).write_bytes(self.good)
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(Path(self.image).read_bytes(), self.good)

    def test_late_link(self):
        victim = self.root / 'victim'
        victim.write_bytes(b'keep')

        def progress(done, total):
            (self.out / 'disc_info.json').symlink_to(victim)

        with self.assertRaises(ValueError):
            self.extract(progress=progress)
        self.assertEqual(victim.read_bytes(), b'keep')

    def test_skip_existing(self):
        self.extract()
        path = self.out / 'layer0/A'
        path.write_bytes(b'bad')
        self.extract(skip_existing=True)
        self.assertEqual(path.read_bytes(), b'abc')

    def test_malformed_pvd(self):
        for pos, value in ((80, 0), (80, 25), (156, 1), (158, 30)):
            data = self.good.copy()
            struct.pack_into('<I', data, 16*S + pos, value)
            with self.subTest(pos=pos), self.assertRaises(ValueError):
                self.filesystem(data).list_files()

    def test_truncated_sector_data(self):
        with self.assertRaises(ValueError):
            containers.Bin2352Device.extract_user_data(bytes(100))
        with self.assertRaises(ValueError):
            containers.Bin2352Device.extract_user_data(containers.CD_SYNC_PATTERN + bytes(2340))

    def test_invalid_override(self):
        with containers.open_container(self.image) as dev:
            with self.assertRaises(ValueError):
                iso9660.IsoFileSystem(dev, layer1_pvd_sector=16)

    def test_self_reference_crc_after_eviction(self):
        import binascii
        payload = b'k'*S
        crc = binascii.crc_hqx(payload, 0xffff)
        bits = b'\x44'*8 + b'\x45' + struct.pack('>H', crc)
        rows = struct.pack('>BBHHIH', 4, 0, S, 0, 140+len(bits), crc) + b'\x05' + bytes(11)
        header = struct.pack('>IHIH4x', len(bits), 0, 140+len(bits), binascii.crc_hqx(rows, 0xffff))
        Path(self.image).write_bytes(chd(header + bits + payload, b'zlib', count=2))
        with containers.open_container(self.image) as device:
            self.assertEqual(device.read_sectors(0, 2), payload*2)
            device._cache.clear()
            self.assertEqual(device.read_sectors(1, 1), payload)

    def test_cli_error(self):
        Path(self.image).write_bytes(b'CISO')
        with self.assertRaisesRegex(SystemExit, 'CISO'):
            cli.main(['inspect', self.image])
