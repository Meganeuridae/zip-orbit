"""Check the smallest fixed points and both directions of every two-cycle."""

from unittest import TestCase
from zlib import crc32

import sub200
import zip_cycle
import zip_quine


class Examples(TestCase):
    def test_sub200(self):
        for name, size in [("", 196), ("=", 199)]:
            with self.subTest(member=name):
                data = sub200.solve(bool(name))
                self.assertEqual(len(data), size)
                sub200.verify(data, name)
        self.assertEqual(crc32(sub200.solve(False)), 0x06CC1C54)

    def test_named(self):
        for name, size in [("m", 200), ("U.Zip", 216)]:
            with self.subTest(member=name):
                data = zip_quine.solve(name.encode()[1:])
                self.assertEqual(len(data), size)
                zip_quine.verify(data, name)

    def test_pairs(self):
        data = zip_cycle.examples()
        for left, right in [("A", "B"), ("X", "Y"), ("short-X", "short-Y")]:
            with self.subTest(pair=left):
                a, b = data[left + ".zip"], data[right + ".zip"]
                self.assertNotEqual(a, b)
                zip_cycle.verify(a, b, "B.zip" if left == "A" else "")
                zip_cycle.verify(b, a, "A.zip" if left == "A" else "")
