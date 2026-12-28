"""Construct deterministic, checksum-adjusted alternatives for each bit.

Both choices for a slot use the same number of leaves in the enclosing
literal-only Huffman tree. The 16 free bits in the CRC equations let us
choose a pair with that additional property.
"""

from functools import lru_cache
from random import Random

import zip_orbit as z

from ..storage import ALPHA, precode
from .register import null, rcval

WS0 = precode(ALPHA)[2]
W0 = [sum(WS0[(t >> i) & 7] for i in range(0, 12, 3)) for t in range(4096)]


def wt(code):
    return W0[code & 4095] + W0[code >> 12]


@lru_cache(None)
def pool(mass):
    vals = []
    by_score = {}
    for i, value in enumerate(W0):
        by_score.setdefault(value, []).append(i)
    for h, v in enumerate(W0):
        vals.extend(lo | (h << 12) for lo in by_score.get(mass - v, []))
    return vals


def split(x):
    return (x & 16777215, x >> 24)


def pick(x, w, rng):
    opts = pool(w)
    for _ in range(400):
        v = rng.choice(opts)
        if wt(x ^ v) == w:
            return v


def pair(i, rng, weights=(128, 128)):
    val = rcval(i)
    for _ in range(5000):
        diff = val ^ z.apply(null, rng.getrandbits(16))
        a, b = split(diff)
        x = pick(a, weights[0], rng)
        if x is None:
            continue
        y = pick(b, weights[1], rng)
        if y is None:
            continue
        v = x | (y << 24)
        return (v, v ^ diff)
    raise ValueError("bad", i, weights)


@lru_cache(1)
def calrows():
    rng = Random(1776)
    pairs = [None] * 32
    val = rcval(0)

    def getf():
        # WF 1 selects 3 bytes starting 13 bytes into the second WX row
        # containing 2 bytes of slot 4 and the first byte of slot 5.
        for j in range(400):
            pairs[4] = pair(4, rng)
            pairs[5] = pair(5, rng)
            f1 = ((pairs[4][1] >> 8) & 0xFFFF00FFFF) | (
                (pairs[5][1] & 0xFF0000FF) << 16
            )
            w0, w1 = map(wt, split(f1))
            if not (75 <= w0 <= 180 and 75 <= w1 <= 180):
                continue
            for _ in range(30000):
                f0 = f1 ^ val ^ z.apply(null, rng.getrandbits(16))
                if wt(f0 & 0xFFFFFF) == w0 and wt(f0 >> 24) == w1:
                    return (f0, f1), (w0, w1)
        raise ValueError("feedback")

    pairs[0], weights = getf()
    for i in range(1, 32):
        if pairs[i] is None:
            pairs[i] = pair(
                i, rng, (128, 128) if i != 31 else tuple(255 - w for w in weights)
            )
    return pairs
