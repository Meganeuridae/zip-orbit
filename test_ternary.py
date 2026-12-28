"""Tests for the serial ternary controller and its compressed implementation."""

from pathlib import Path
from random import Random
from shutil import which
from subprocess import check_output
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from zlib import crc32, decompressobj

import compact_orbit as orbit
import zip_orbit as z
from compact.ternary import boundary as gap
from compact.ternary import counter as m
from compact.ternary import head, length, size
from compact.ternary import register as reg
from compact.ternary.tables import ABC, P


class TernaryTests(TestCase):
    def test_base_conversion(self):
        rng = Random(9)
        for count in (1, 6, 7, 120, 240, 241, 417, 2010):
            for x in [0, 1, 3**count - 2, 3**count - 1, rng.randrange(3**count)]:
                self.assertEqual(
                    m.base3(x, count), bytes(m.trits(x)).ljust(count, b"\0")
                )

    def test_whole_model_cycles(self):
        for n in range(2, 125):
            w = 2
            while not m.valid(n, w):
                w += 1
            s, v, previous = m.phase(n, 0, w)
            for t in range(n):
                self.assertEqual((s, v, previous), m.phase(n, t, w))
                s, y = m.tick(s, v[0])
                v, previous = v[1:] + bytes([y]), v[0]
            self.assertEqual((s, v, previous), m.phase(n, 0, w))

    def test_every_controller_input(self):
        data = head.controls()
        rng = Random(11)
        for d in range(11):
            for carry in range(3):
                for a in range(4):
                    for b in range(8):
                        for delay in range(2):
                            queue = bytes([d]) + rng.randbytes(7).translate(
                                bytes(x % 11 for x in range(256))
                            )
                            s = m.State(carry, a, b, delay, rng.randrange(11))
                            next_state, append = m.tick(s, d)
                            actual = head.pre(data, s, queue, 4)
                            expected = head.body(
                                data, next_state, queue[1:] + bytes([append]), d
                            )
                            self.assertTrue(actual[head.h :] == expected)

    def test_interior_boundary(self):
        rng = Random(32)
        for glyph in range(11):
            r = rng.getrandbits(32)
            v0, v1, x, y, a, b, d = [rng.randrange(11) for _ in range(7)]
            before, _ = gap.pieces(0, 0, d, 0, 0, (0, 0))
            current, q = gap.pieces(r, x, y, a, b, (v0, v1))
            expected, _ = gap.pieces(q, d, a, b, glyph, (x, y))
            stem = before + bytes(P - reg.end - 1)
            stream = (
                z.stored(len(stem))
                + stem
                + current[1:]
                + bytes([ABC[glyph]] + ABC)
                + b"\x7f\x03\x00"
            )
            reader = decompressobj(-15)
            self.assertTrue(
                reader.decompress(stream)
                == stem + bytes([ABC[y]]) + expected + bytes(ABC)
            )
            self.assertTrue(reader.eof and not reader.unused_data)

    def test_capacity_and_size(self):
        for count in (1, 2, 3, 8):
            w = length(count)
            n = w * 3 ** (w - 1)
            self.assertEqual(orbit.layout(n).sections, count)
            self.assertEqual(orbit.size(n), size(count))
            self.assertEqual(orbit.layout(n + 1).sections, count + 1)
            self.assertFalse(m.valid(n + 1, w))
        self.assertEqual(orbit.size(2**886851 - 3), 956692)
        self.assertEqual(size(300), 9647092)
        self.assertEqual(length(300), 6096603)

    def test_rollover_and_marks(self):
        rng = Random(37)
        for count in (1, 2, 4):
            w = length(count)
            q = 3 ** (w - 60) - rng.randrange(100000)
            for r in (0, w - 1, rng.randrange(w)):
                n = q * w + r
                self.assertEqual(orbit.layout(n).sections, count)
                for t in (
                    0,
                    n - 1,
                    w - 1,
                    w,
                    2 * w,
                    r * (w + 1) + w - 1,
                    rng.randrange(n),
                ):
                    a = orbit.archive(n, t)
                    self.assertEqual(crc32(a), z.TARGET)
                    self.assertTrue(orbit.extract(a) == orbit.archive(n, (t + 1) % n))

    @skipUnless(which("unzip"), "Info-ZIP unavailable")
    def test_multiple_sections_in_infozip(self):
        n = 2**75013 - 37
        with TemporaryDirectory() as folder:
            p = Path(folder) / "last.zip"
            p.write_bytes(orbit.archive(n, n - 1))
            self.assertTrue(check_output(["unzip", "-p", str(p)]) == orbit.archive(n))
