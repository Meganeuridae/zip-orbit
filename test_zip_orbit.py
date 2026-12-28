"""Run with python3 -m unittest -v test_zip_orbit.py next to zip_orbit.py."""

from io import BytesIO
from itertools import product
from pathlib import Path
from random import Random
from shutil import which
from struct import unpack_from
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from zipfile import ZipFile
from zlib import crc32, decompress, decompressobj

import zip_orbit as orbit


class SwitchTests(TestCase):
    def test_crc_and_copy_distances(self):
        zero, one = orbit.BIT
        self.assertNotEqual(zero, one)
        # Check replacement at a position with both a prefix and a suffix.
        self.assertEqual(crc32(b'prefix'+zero+b'suffix'), crc32(b'prefix'+one+b'suffix'))
        for header, length, d0, d1 in [(orbit.SELECT, 17, 418, 456),
                                       (orbit.DISCARD[3], 3, 835, 911),
                                       (orbit.DISCARD[4], 4, 835, 911)]:
            data = Random(12).randbytes(1024)
            for token, distance in zip(orbit.BIT, (d0, d1)):
                raw = (orbit.stored(len(data)) + data + header + token +
                       b'\x01\x00\x00\xff\xff')
                self.assertEqual(decompress(raw, -15),
                                 data + data[-distance:-distance+length])

    def test_switch_truth_table(self):
        # Include all 256 possible inputs, even unreachable combinations.
        for args in product(range(2), repeat=8):
            first, x, m, flag, run, carry, inactive, diff = args
            board, y, go, up, down, neq = orbit.evaluate(*args)
            start = flag if first else run
            cin = flag if first else carry
            self.assertEqual(len(board), 1102)
            self.assertEqual((y, go, up, down, neq),
                             (inactive if x else cin, start, cin & x,
                              inactive if x else start, int(diff or x != m)))

    def test_raw_cell_on_every_local_input(self):
        # Start zlib immediately before a shift switch. Supply the preceding
        # output as its history, then check everything up to the next switch.
        # This tests the physical instructions as well as the high-level model.
        for args in product(range(2), repeat=8):
            first, x, m, flag, run, carry, inactive, diff = args
            history = bytearray(orbit.NEUTRAL + orbit.NEUTRAL[:orbit.FLAG])
            for slot, value in ((29, run), (4, carry), (7, inactive), (10, diff),
                                (3, x), (6, m), (11, first)):
                p = orbit.CELL + orbit.wire(slot)
                history[p:p+17] = orbit.BIT[value]
            raw = (orbit.SELECT + orbit.BIT[flag] + orbit.live_program(first, x, m)
                   + orbit.NEUTRAL[:orbit.FLAG-2] + b'\x01\x00\x00\xff\xff')
            inflater = decompressobj(-15, zdict=history)
            got = inflater.decompress(raw)
            board = orbit.evaluate(*args)[0]
            wanted = (orbit.BIT[flag] + orbit.live_program(x, m, first)
                      + orbit.NEUTRAL[:orbit.WORK] + board
                      + orbit.PADDING + orbit.SELECT)
            self.assertTrue(inflater.eof)
            self.assertEqual(got, wanted)

    def test_crc_skip(self):
        for count in (0, 1, 3, 17, 64, 129):
            update = orbit.repeated_cells(count)
            for c in (0, 0xf03c0001, 0xffffffff):
                self.assertEqual(update(c), crc32(orbit.NEUTRAL * count, c))


class OrbitTests(TestCase):
    def transition(self, n, x):
        data = orbit.archive(n, x)
        k = max(1, (n - 1).bit_length())
        self.assertEqual(len(data), 5120 + 3072 * k)
        expected = orbit.archive(n, (x + 1) % n)
        for offset in (14, len(data) - 74 + 16):
            self.assertEqual(unpack_from('<I', data, offset)[0], crc32(expected))
        self.assertEqual(orbit.inspect(data), (n, x))
        self.assertEqual(crc32(data), 0x12345678)
        with ZipFile(BytesIO(data)) as z:
            self.assertEqual(z.namelist(), ['go.zip'])
            self.assertIsNone(z.testzip())
            self.assertEqual(z.read('go.zip'), expected)
        dec = decompressobj(-15)
        self.assertEqual(dec.decompress(data[4096:-74]), expected)
        self.assertTrue(dec.eof)
        self.assertFalse(dec.unused_data or dec.unconsumed_tail)
        self.assertEqual(data == expected, n == 1)

    def test_whole_cycles(self):
        for n in [*range(1, 65), 97, 127, 128, 129, 251, 257]:
            with self.subTest(period=n):
                self.assertEqual(orbit.verify_cycle(orbit.archive(n, n // 2)), n)

    def test_marker_and_rollover(self):
        for n in (1, 2, 3, 7, 10, 37, 65, 127, 256, 257, 1000003):
            k = orbit.width(n)
            for x in set((0, 1 % n, n//2, n-k-1 if n > 1 else 0, *range(n-k, n))):
                with self.subTest(n=n, state=x):
                    self.transition(n, x)

    def test_large_and_irregular_periods(self):
        rnd = Random(2026)
        for n in (2**20-1, 2**20, 2**20+1, 10**100, 2**1024+729):
            for x in (0, rnd.randrange(n), n-1):
                self.transition(n, x)

    def test_streaming_and_external_extractor(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.zip'
            for n in (1, 2, 7, 1000003):
                with path.open('wb') as f:
                    f.writelines(orbit.chunks(n, n-1))
                self.assertEqual(orbit.examine(path, True), (n, n-1))
                if which('unzip'):
                    self.assertEqual(check_output(['unzip', '-p', str(path)]),
                                     orbit.archive(n, 0))

    def test_errors_and_largest_width(self):
        for n, x in [(0, 0), (-7, 0), (7, -1), (7, 7), (7, 9)]:
            with self.assertRaises(ValueError):
                orbit.archive(n, x)
        damaged = bytearray(orbit.archive(7))
        damaged[60] ^= 1
        with self.assertRaises(ValueError):
            orbit.inspect(bytes(damaged))
        # Probe the structure at the ZIP32 boundary without writing 4 GB.
        large = 1 << orbit.MAX_BITS
        self.assertLess(orbit.size(large), 0xffffffff)
        self.assertEqual(len(next(orbit.chunks(large))), 4096)
        with self.assertRaises(ValueError):
            orbit.size(large+1)


if __name__ == '__main__':
    main()
