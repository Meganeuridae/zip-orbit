"""Exercise real ZIP decompression separately from the mathematical model."""

from io import BytesIO
from pathlib import Path
from random import Random
from shutil import which
from struct import unpack_from
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zipfile import ZipFile
from zlib import crc32, decompressobj

import compact_orbit as orbit
from compact import boundary, machine, packed, register, segmented, short
from zip_orbit import TARGET, extract


def at_width(width):
    # Exactly width queue positions, on the largest whole power-of-two quotient.
    return width << (width - 1)


class CounterTests(TestCase):
    def test_model(self):
        for n in range(1, 151):
            width = machine.width(n)
            self.assertLessEqual(n // width, 1 << (width - 1))
            if width > 2:
                self.assertGreater(n // (width - 1), 1 << (width - 2))
            s, v = machine.phase(n)
            for t in range(n):
                self.assertEqual((s, v), machine.phase(n, t))
                self.assertEqual(v[0], machine.head(n, t, width))
                s, y = machine.tick(s, v[0])
                v = v[1:] + bytes([y])
            self.assertEqual((s, v), machine.phase(n))

    def test_errors(self):
        for n, t in [(0, 0), (-1, 0), (1, -1), (1, 1), (8, 2.5)]:
            with self.assertRaises(ValueError):
                orbit.archive(n, t)
        with self.assertRaises(ValueError):
            orbit.verify(bytes(10), 7)

    def test_register_instructions(self):
        # Feed the register DEFLATE instructions arbitrary inputs, including
        # the feedback bit, and compare with the plain XOR recurrence.
        b = register
        prefix = bytes(1024) + b.rows(b.regpatch(4200, 160)) + bytes(b.ENDSPACE)
        rng = Random(37)
        for _ in range(40):
            r, d, y = (rng.getrandbits(32) for _ in range(3))
            code = b.actuate(r, b.template(0, d), b.template(1, y, bytes(4)))
            stream = b.z.stored(len(prefix)) + prefix + code
            scratch = decompressobj(-15).decompress(stream)[len(prefix) :]
            self.assertEqual(len(scratch), b.rend)
            self.assertEqual(b.getregister(scratch)[0], b.shift(r) ^ d ^ y)

    def test_boundary_tables(self):
        for left, right in boundary.wires():
            self.assertNotEqual(left, right)
            self.assertEqual(crc32(left), crc32(right))
        for i in range(10):
            raw = boundary.ecode(i) + boundary.relay(i) + boundary.row(1 << i, True)
            stream = decompressobj(-15)
            self.assertEqual(stream.decompress(raw + b"\x03\x00"), b"")
            self.assertTrue(stream.eof)
            self.assertEqual(stream.unused_data, b"")


class ArchiveTests(TestCase):
    def check_step(self, n, t):
        data = orbit.archive(n, t)
        expected = orbit.archive(n, (t + 1) % n)
        self.assertEqual(len(data), orbit.size(n))
        self.assertEqual(len(expected), len(data))
        self.assertEqual(crc32(data), TARGET)
        self.assertEqual(crc32(expected), TARGET)
        start = 30 + sum(unpack_from("<HH", data, 26))
        directory = unpack_from("<I", data, len(data) - 6)[0]
        self.assertEqual(data[directory : directory + 4], b"PK\1\2")
        for position in (14, directory + 16):
            self.assertEqual(unpack_from("<I", data, position)[0], TARGET)
        raw = decompressobj(-15)
        self.assertTrue(raw.decompress(data[start:directory]) == expected)
        self.assertTrue(raw.eof)
        self.assertFalse(raw.unused_data or raw.unconsumed_tail)
        with ZipFile(BytesIO(data)) as reader:
            self.assertEqual(reader.namelist(), ["go.zip"])
            self.assertTrue(reader.read("go.zip") == expected)
        return data, expected

    def test_whole_cycles(self):
        for n in range(1, 65):
            first = orbit.archive(n)
            current = first
            for t in range(n):
                self.assertTrue(current == orbit.archive(n, t))
                self.assertEqual(current == first, t == 0)
                current = extract(current)
            self.assertTrue(current == first)

    def test_layout_switches(self):
        for length, kind in [
            (1093, "short"),
            (1094, "packed"),
            (19202, "packed"),
            (19203, "segmented"),
            (22970, "segmented"),
            (22971, "segmented"),
        ]:
            n = at_width(length)
            self.assertEqual(machine.width(n), length)
            self.assertEqual(orbit.layout(n).name, kind)
            self.check_step(n, n - 1)
            self.check_step(n, n // 3)
        self.assertEqual(segmented.length(100), 886852)
        self.assertEqual(segmented.size(100), 3159385)

    def test_examples_and_rollover(self):
        rng = Random(196)
        for n, size in [
            (7, 5269),
            (1000003, 5577),
            (10**100, 12353),
            (2**10000 - 1, 38150),
            (2**20000 - 3, 152385),
        ]:
            self.assertEqual(orbit.size(n), size)
            for t in [0, 1, n - 1, n - 2, n // 2, rng.randrange(n)]:
                self.check_step(n, t)
        orbit.verify(orbit.archive(37, 32), 37, 32, full=True)

    def test_overlap(self):
        # The same counter fits more than one physical representation here.
        for make in (short.archive, packed.archive):
            for n in (37, 101, 2**128 + 17):
                for t in (0, n // 2, n - 1):
                    self.assertTrue(extract(make(n, t)) == make(n, (t + 1) % n))

    @skipUnless(which("unzip"), "Info-ZIP unavailable")
    def test_external(self):
        with TemporaryDirectory() as work:
            path = Path(work) / "orbit.zip"
            for n in [7, 1000003, 2**10000 - 1, at_width(19202), 2**20000 - 3]:
                a, b = self.check_step(n, n - 1)
                path.write_bytes(a)
                self.assertTrue(check_output(["unzip", "-p", str(path)]) == b)
