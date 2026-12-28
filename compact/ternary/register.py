"""Coordinates, instructions and checksum effects for the ternary register.

Scratch rows begin at f (feedback), d (departing), j (joining), r (result).
Two more rows beginning at c1 and c2 balance the changes in the original
register. Each pair of 3-byte correction words gives 48 adjustable bits.
"""

from functools import lru_cache
from zlib import crc32

import zip_orbit as z

from .. import register as b
from ..register import check, mul
from .tables import (
    ABC,
    DX,
    FD,
    HEAD,
    LL,
    ROW,
    WF,
    WX,
    P,
    choose,
    mc,
    row,
    tape_tree,
)

# Positions within a boundary. A full section has P bytes and L trits.
BANK = 6880
MARGIN = 410
AS = 58
MS = 88
DS = 92
CAL = 500
ES = 412
N = 96
f = BANK + FD
d = f + DX
j = d + DX
r = j + DX
u1 = r + ROW
c1 = u1 + CAL
u2 = c1 + ROW
c2 = u2 + CAL
e = c2 + ROW
a = e + ES
ss = a + 7
dyn, base, stride = tape_tree(DS, ABC, 25, 2)
tail = z.align(LL[256])
opening = z.block(z.copy(f + 6, P)) + HEAD


def repeat(code):
    assert len(code) == 96
    return code + mc(20, DX) + code


def status(x):
    w = choose(x, WX)
    wf = WF[x >> 31]
    fg = wf * 32
    return fg + mc(20, FD) + fg, WX[0] + w[:93], wf + w[:93]


def between(n, cal=b""):
    return mc(20, n) + mc(109, 232) + (cal + mc(13, P) if cal else mc(48, P))


def kref():
    return mc(258, P) * 2 + mc(4, P)


ff = ss + len(opening)
df = ff + 195 + len(between(FD))
yf = df + 195 + len(between(DX, bytes(4)))
rf = yf + 195 + len(between(DX, bytes(4)))
p1 = rf + N + len(kref())
p2 = p1 + N + len(kref())
act = p2 + N + len(tail)
mcpos = act + AS
step = mcpos + MS
end = step + DS
L = P - end + 3


def tpos(i):
    return step - base - stride * ABC[i]


def at(x, pos):
    return mul(check(x), end - pos - len(x))


def difference(x, y, pos):
    assert len(x) == len(y)
    return mul(crc32(x) ^ crc32(y), end - pos - len(x))


def target(x):
    return mul(z.apply(b.COLUMNS, x), end)


@lru_cache(2048)
def JR(x):
    """Combined effect of the scratch row, live instructions and desired register."""
    u, v, w = status(x)
    a1, b1, c = status(0)
    return (
        difference(row(x), row(0), r)
        ^ difference(u, a1, ff)
        ^ difference(v, b1, rf)
        ^ difference(w, c, p1)
        ^ difference(w, c, p2)
        ^ target(x)
    )


def tri(x):
    return row(x) + row(~x) + row(x)


def tx(x, z0):
    return difference(tri(x), tri(0), z0)


def rshift(x):
    f0 = b.TAPS if x >> 31 else 0
    return JR(b.shift(x)) ^ tx(f0, f) ^ tx(f0, d) ^ tx(f0, j)


def needD(x):
    return JR(x) ^ tx(x, d) ^ tx(x, j)


def needY(x):
    return JR(x) ^ tx(x, j)


def gram():
    """Solve for two three-byte corrections whose combined CRC difference is known."""
    base = {}
    zeros = []
    for i in range(48):
        x = 1 << i
        r = x.to_bytes(6, "little")
        y = mul(check(r[:3]), c2 - c1) ^ check(r[3:])
        while y:
            k = y.bit_length()
            if k not in base:
                base[k] = x, y
                break
            a, b = base[k]
            x ^= a
            y ^= b
        if not y:
            zeros.append(x)
    assert len(zeros) == 16

    def solve(t):
        v = 0
        while t:
            a, b = base[t.bit_length()]
            v ^= a
            t ^= b
        return v

    return solve, zeros


solve, null = gram()


def rcval(i):
    n = 31 if not i else i - 1
    r = rshift(1 << n)
    offset = end - (c2 + 7 + 3 * i + 3)
    return solve(z.solve(lambda value: mul(value, offset) ^ r))
