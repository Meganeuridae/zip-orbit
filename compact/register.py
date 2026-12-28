"""A rolling CRC-32 in the DEFLATE output window.

Represent the CRC difference from a zero string in the basis A^i(1),
where A advances across a zero byte. The 32-bit register update is a left
shift and up to three XORs. F handles feedback, D removes the outgoing
symbol, Y appends one and R reads the shifted register. Each stage selects
between a row and its complement with ordinary distance commands.
"""

from functools import lru_cache
from struct import pack
from zlib import crc32

import zip_orbit as z


def le(x):
    return pack("<I", x)


def val(x):
    return int.from_bytes(x, "little")


def check(x):
    return crc32(x) ^ crc32(bytes(len(x)))


def fix(fn):
    def error(v):
        return fn(le(v))

    return le(z.solve(error))


def free(fn):
    return fix(lambda v: check(fn(v)))


def mul(x, n=1):  # advance one or more zero bytes
    return crc32(bytes(n), x) ^ crc32(bytes(n))


def abasis():
    x = 1
    out = []
    for i in range(32):
        out.append(x)
        x = mul(x)
    return out


COLUMNS = abasis()


@lru_cache(2048)
def coord(x):
    return z.solve(lambda v: x ^ z.apply(COLUMNS, v))


TAPS = coord(mul(COLUMNS[-1]))


def shift(r):
    return ((r << 1) & 0xFFFFFFFF) ^ (TAPS if r >> 31 else 0)


def syn(blob):
    return coord(check(blob))


def word(d):
    x = z.match(12, d) + z.EOB + z.FIXED
    assert len(x) == 32, (d, len(x))
    return z.octets(x)


def begin(bits):
    bits = z.FIXED + bits
    extra = -len(bits) % 8
    return z.octets(bits + z.literal(200) * extra), extra


def end(n=0):
    return z.align(z.EOB)[:-4] + z.stored(n)[1:]


def mask(x, cmd):
    return b"".join(cmd[(x >> i) & 1] for i in range(32))


F0 = 1900
FW = word(F0), word(F0 - 768)
FA = z.octets(z.FIXED + z.match(3, 1025))
FZ = z.align(z.match(258, 768) + z.match(126, 768) + z.EOB)
ROW = 384
BANK = 4 * ROW
ENDSPACE = F0 - 3 - BANK
# Relative scratch positions after the constant K
fout = 3
din = fout + ROW * 3


# The previous pair of rows becomes (V,!V,V).
def pair(extra):
    a, c = begin(z.copy(ROW, 3 * ROW + 4 + extra))
    d = 4 * ROW + 4 + extra + c
    w = word(d), word(d - ROW)
    return a, w, z.align(z.copy(ROW, 2 * ROW) + z.EOB)[:-4] + z.stored(extra + 4)[1:], d


DA, DW, DZ, dd = pair(0)
YA, YW, YZ, yd = pair(4)
assert yd == dd + 4
dout = fout + dd
yin = dout + 3 * ROW + 4
yout = dout + dd + 4
rin = yout + 3 * ROW + 8
RA, rc = begin(z.copy(ROW, 3 * ROW + 8))
rd = 4 * ROW + 8 + rc
RW = word(rd), word(rd - ROW)
RZ = end()
rout = yout + rd
rend = rout + ROW
FB = FA + FW[0] * 64 + FZ
RB = RA + RW[0] * 32 + RZ


# A template holds two CRC adjustments and the 128B controller once.
# low-order glyph in y's appended raw carrier lies at yin scratch end
def prog(y, v):
    a, _, zs, _ = pair(4 * y)
    return z.stored(4) + v[:4] + a + v[4:132] * 2 + zs + v[132:]


DSZ = 136
YSZ = 140
DB = prog(0, bytes(DSZ))
YB = prog(1, bytes(YSZ))
PROGRAM = len(FB + DB + YB + RB)


def status(r):
    return FA + FW[r >> 31] * 64 + FZ, RA + mask(r << 1, RW) + RZ


def actuate(r, d, y):
    f, b = status(r)
    return f + prog(0, d) + prog(1, y) + b


def template(y, number, carrier=b"", target=0):
    assert len(carrier) == 4 * y
    body = mask(number, YW if y else DW)

    def source(p):
        # The initial and final 4 bytes of the scratch output balance.
        q = free(lambda q: p + bytes(dd - 4) + q + carrier)
        return p + body + q + carrier

    a = fix(lambda p: check(prog(y, source(p))) ^ target)
    result = source(a)
    assert check(prog(y, result)) == target
    return result


def rows(patches):
    def row(value):
        a = b""
        for i, pat in enumerate(patches):
            b = (value >> i) & 1
            w = FW if i == 31 else RW
            p = w[b] + (pat if b else bytes(4))
            a += p + free(lambda v, p=p: p + v)
        assert len(a) == ROW
        return a

    return row(0) + row(-1) + row(TAPS) + row(~TAPS)


def regpatch(gap_before_code, trailing):
    # A selector in component i changes the body. Add a four-byte
    # variable part so its influence is exactly the i-th CRC basis word.
    v0 = actuate(0, bytes(DSZ), bytes(YSZ))
    ans = []
    for i in range(32):
        v = actuate(1 << i, bytes(DSZ), bytes(YSZ))
        src = crc32(v) ^ crc32(v0)

        def err(x, i=i, src=src):
            r = mul(check(x), 4 * (31 - i) + gap_before_code + PROGRAM)
            return mul(r ^ src, trailing) ^ COLUMNS[i]

        ans.append(fix(err))
    return ans


def getregister(scratch):
    r = 0
    p = b""
    for i in range(32):
        start = rout + 12 * i
        w = FW if i == 31 else RW
        r |= w.index(scratch[start : start + 4]) << i
        p += scratch[start + 4 : start + 8]
    return r, p


def replicate(w, bank, head, dsrc, ysrc):
    def add(src, length):
        w.take(src, length)

    def same(k, length):
        add(head + k, length)

    # head contains a copy of an unchanging code template
    same(0, len(FA))
    add(bank + rout + 31 * 12, 4)
    add(w.pos - 4, 4 * 63)
    same(len(FB) - len(FZ), len(FZ) + 5)
    for a, zz, src, at, y in (
        (DA, DZ, dsrc, len(FB), 0),
        (YA, YZ, ysrc, len(FB + DB), 1),
    ):
        add(src, 4)
        same(at + 9, len(a))
        add(src + 4, 128)
        add(w.pos - 128, 128)
        same(at + 9 + len(a) + 256, len(zz))
        add(src + 132, 4 + 4 * y)
        if not y:
            same(at + len(DB), 5)
    same(PROGRAM - len(RB), len(RA) + 4)
    for i in range(31):
        add(bank + rout + i * 12, 4)
    same(PROGRAM - len(RZ), len(RZ))


def patchcopy(w, bank):
    for i in range(32):
        w.take(bank + rout + i * 12 + 4, 4)
