"""Assemble the lookup tables, live switches and special final boundary.

The first three symbols of the following section are buffered here. One
appears as a literal, one selects the next instruction table and the third
selects a new step program. A separate relay carries the next tail symbol.
"""

from functools import lru_cache
from itertools import combinations
from random import Random

import zip_orbit as z

from .. import register as b
from ..padding import corrected, nop
from ..register import check, coord, mul
from ..storage import inert as wrap
from ..storage import precode as stpc
from ..storage import score, static
from .calibration import calrows
from .register import (
    AS,
    BANK,
    CAL,
    DS,
    ES,
    MARGIN,
    MS,
    L,
    a,
    act,
    at,
    between,
    c1,
    c2,
    d,
    df,
    dyn,
    e,
    end,
    f,
    ff,
    j,
    kref,
    mcpos,
    needD,
    needY,
    opening,
    p1,
    r,
    repeat,
    rf,
    status,
    tail,
    tpos,
    tri,
    u1,
    yf,
)
from .tables import ABC, DX, FD, ROW, WX, P, choose, mask, mc, row


def tpl(i):
    return bytes([ABC[i]])


def prog(i):
    return z.stored(2) + tpl(i) + b"\x7f"


def epos(i):
    return 1 + MARGIN + ES * i if i < 8 else BANK - ES * (11 - i) - 12


YCA = 116
DCA = 151
INFO = 186
YO = 7
DO = 303
INFO_A = INFO + 7
PROG = INFO_A + AS
YEND = PROG + 7
DEND = YEND + 3
YCTRL = DEND + 3
DCTRL = YCTRL + 4
assert DCTRL + 4 - INFO_A == AS + 21


def dact(v):
    return mc(35, d + 348 - epos(v) - DCA)


def yact(v):
    return mc(35, j + 348 - epos(v) - YCA)


KM = BANK - 3 * ES - 12 - 110
# Late constants are reproduced via Kcal so the initial boundary is short enough.
LATE = mc(20, DX) + mc(20, DX) + mc(109, 232) + mc(13, P) + WX[0] + kref() + tail


def m1():
    """Replicate the updated controller from the just-emitted register and lookup table."""
    w = z.Writer(a)

    def same(n):
        w.take(w.pos - P, n)

    w.take(e + PROG, 7)
    same(len(opening))
    assert w.pos == ff
    w.take(r + 7 + 93, 3)
    w.take(w.pos - 3, 93)
    same(3)
    w.take(w.pos - 99, 96)
    same(len(between(FD)))
    assert w.pos == df
    for diff, start, last, ca in [(P, DO, DEND, DCTRL), (0, YO, YEND, YCTRL)]:
        w.take(e + start - diff, 93)
        w.take(e + last - diff, 3)
        w.take(u1 + 24, 3)
        w.take(w.pos - 99, 96)
        w.take(u1 + 27, 6)
        w.take(e + ca - diff, 4)
        w.take(u1 + 33, 4)
    assert w.pos == rf
    w.take(u1 + 37, 3)
    w.take(r + 7, 93)
    w.take(u1 + 40, 10)
    w.take(r + 7 + 93, 3)
    w.take(r + 7, 93)
    w.take(u1 + 40, 10)
    w.take(p1, 96)
    w.take(u1 + 50, len(tail))
    assert w.pos == act
    out = w.emit()

    return out + z.idle(MS - len(out))


M = m1()


@lru_cache(None)
def vcode(i):
    ops = z.match(13, c2 - c1) + z.copy(ES, e - epos(i))
    x = check(tpl(i))
    goal = z.solve(lambda a: mul(a, end - mcpos) ^ mul(x, 1))
    return corrected(ops, AS, goal)


@lru_cache(None)
def steptag(i):
    cmd = z.match(AS, act - epos(i) - INFO_A) + z.copy(MS, mcpos - KM)
    x = check(tpl(i))
    goal = z.solve(lambda a: mul(a, len(dyn)) ^ x)
    return corrected(cmd, DS - len(dyn), goal)


def Ddata(v):
    return steptag(v) + dyn


@lru_cache(128)
def dnum(i, l=L):
    return coord(mul(check(tpl(i)), l))


@lru_cache(128)
def ynum(i):
    return coord(check(tpl(i)))


@lru_cache(128)
def Ycal(i):
    return nop(35, z.solve(lambda q: mul(q, end - (j + 348 + 35)) ^ needY(ynum(i))))


@lru_cache(128)
def Dcal(i, l=L):
    return nop(35, z.solve(lambda q: mul(q, end - (d + 348 + 35)) ^ needD(dnum(i, l))))


def dcode(i, l=L):
    return choose(dnum(i, l), WX)


def ycode(i):
    return choose(ynum(i), WX)


def ig(i):
    return vcode(i) + prog(i) + ycode(i)[-3:] + dcode(i)[-3:] + yact(i) + dact(i)


def staticpad(data):
    for k0 in range(96 - len(data) + 1):
        try:
            return k0, static(bytes(k0) + data, 110)
        except ValueError:
            continue
    raise ValueError(len(data), "not fit")


@lru_cache(10)
def inverse(sz, tail):
    def crc(n):
        return mul(check(n.to_bytes(sz, "little")), tail)

    return [z.solve(lambda x, i=i: crc(x) ^ 1 << i) for i in range(32)]


def inv_after(goal, sz, tail):
    return z.apply(inverse(sz, tail), goal)


def tuned(data, goal):
    """Keep data intact and solve the remaining bytes for CRC and tree weight."""
    sz = 96 - len(data)
    options = []
    for ax in combinations(range(4, 12), 6):
        alpha = (0,) + ax + (12,)
        h, _, ws = stpc(alpha)
        t = z.align("111000" + "1" * 12)
        base = h + data + bytes(sz) + t
        # expected remaining score from aligned triplets after fixed prefix
        dist = (4095 - score(data, alpha)) - (sz * 8 / 3) * sum(ws) / 8
        options.append((abs(dist), alpha, base))
    rng = Random(goal)
    for _, alpha, base in sorted(options)[:12]:
        b0 = check(base)
        change = inv_after(goal ^ b0, sz, 7)
        assert change < 1 << 32
        for _ in range(5000):
            high = rng.randbytes(sz - 4)
            target = change ^ inv_after(mul(check(bytes(4) + high), 7), sz, 7)
            variant = (
                base[: 7 + len(data)] + target.to_bytes(4, "little") + high + base[-7:]
            )
            if score(variant[7:103], alpha) == 4095:
                assert check(variant) == goal
                return variant
    raise ValueError("impossible", len(data))


def dcon(i):
    return at(repeat(dcode(i)), df) ^ at(dact(i), df + 201)


def ycon(i):
    return at(repeat(ycode(i)), yf) ^ at(yact(i), yf + 201)


@lru_cache(None)
def ecode(i):
    yy = mask(ynum(i))
    dd = mask(dnum(i))
    before = yy + Ycal(i) + Dcal(i)
    other = at(prog(i), a) ^ ycon(i)
    other ^= mul(check(tpl(i)), 2) ^ z.solve(lambda k: mul(k, P) ^ dcon(i))
    desired = z.solve(lambda k: mul(k, end - a) ^ other)
    goal = z.solve(
        lambda u: (
            mul(check(before), 110 + len(dd)) ^ mul(u, len(dd)) ^ check(dd) ^ desired
        )
    )
    ans = before + tuned(ig(i), goal) + dd
    assert check(ans) == desired and len(ans) == ES
    return ans


def bankprog(reg, outgoing, incoming):
    fg, rc, cal = status(reg)
    return (
        opening
        + fg
        + between(FD)
        + repeat(dcode(outgoing))
        + between(DX, dact(outgoing))
        + repeat(ycode(incoming))
        + between(DX, yact(incoming))
        + rc
        + kref()
        + cal
        + kref()
        + cal
        + tail
    )


def val(q, i):
    return calrows()[i][(q >> (i - 1 if i else 31)) & 1].to_bytes(6, "little")


@lru_cache(1024)
def crow(q, j):
    data = b"".join(val(q, i)[3 * j : 3 * j + 3] for i in range(32))
    return wrap(data) + z.idle(ROW - 110)


@lru_cache(None)
def cbank(j):
    first = val(0, 0)[3 * j : 3 * j + 3]
    pre = static(bytes(8) + first + bytes(6) + LATE, CAL - DX)
    a = crow(0, j)
    b = crow(-1, j)
    cal = pre + a + b + z.idle(CAL - len(pre + a + b))
    assert cal[24 : 24 + len(LATE)] == LATE
    for val1, dist in [(0, FD), (-1, FD - 2 * ROW)]:
        assert cal[CAL + 7 - dist : CAL + 10 - dist] == val(val1, 0)[3 * j : 3 * j + 3]
    return cal


def level(reg, v0, v1):
    """Construct intermediate register rows for a direct jump to a state."""
    f0 = b.TAPS if reg >> 31 else 0
    d0 = f0 ^ dnum(v0)
    y0 = d0 ^ ynum(v1)
    q = ((reg << 1) & 0xFFFFFFFF) ^ y0
    a = tri(f0) + z.idle(DX - 3 * ROW)
    b1 = tri(d0) + Dcal(v0) + z.idle(6)
    c = tri(y0) + Ycal(v1) + z.idle(6) + row(q)
    x = a + b1 + c + cbank(0) + crow(reg, 0) + cbank(1) + crow(reg, 1)
    assert len(x) == e - f
    return x, q


@lru_cache(1)
def templates():
    buf = bytearray(MARGIN + 1)

    def add(at, p):
        buf.extend(z.idle(at - len(buf)))
        assert len(buf) == at
        buf.extend(p)

    for i in range(8):
        add(epos(i), ecode(i))
    for i in range(10, -1, -1):
        pre, body = staticpad(Ddata(i))
        add(tpos(i) - 7 - pre, body)
    add(KM - 7, static(M))
    for i in range(8, 11):
        add(epos(i), ecode(i))
    add(BANK, row(0) + row(~0) + row(b.TAPS) + row(~b.TAPS))
    add(f, b"")
    return bytes(buf[MARGIN + 1 :])


def pieces(reg, outgoing, incoming, early, nxt, old, relay=None):
    raw, q = level(reg, *old)
    if relay is None:
        relay = z.idle(MARGIN)
    gap = (
        b"\x7f"
        + relay
        + templates()
        + raw
        + ecode(incoming)
        + prog(incoming)
        + bankprog(q, outgoing, incoming)
        + vcode(early)
        + M
        + Ddata(nxt)
    )
    assert len(gap) == end
    return gap, q


AE = 108
DE = 169
LAST = act + AE + MS + DE
CH = 57


@lru_cache(None)
def finalE(i):
    full = ecode(i)
    delta = mul(check(tpl(i)), 2) ^ z.solve(lambda x: mul(x, P) ^ dcon(i))
    # Dcal is unused at the terminal. Replace it with the missing H contribution.
    tag = check(full[DCA : DCA + 35]) ^ z.solve(
        lambda x: mul(x, end - e - DCA - 35) ^ delta
    )
    actual = full[:DCA] + nop(35, tag) + full[DCA + 35 :]
    assert at(actual, e) ^ at(full, e) == delta
    return actual


def fixed(before, sz):
    for n in (35, 40, 45, 50):
        try:
            body = before + z.idle(sz - len(before) - n)
        except ValueError:
            continue
        return body + nop(n, mul(check(body), n))
    raise ValueError("len", len(before), sz)


@lru_cache(None)
def lastA(i):
    ar = finalE(i)
    head = (
        z.block(z.match(13, c2 - c1) + z.copy(DCA, e - epos(i)))[:-4] + z.stored(35)[1:]
    )
    body = head + ar[DCA : DCA + 35] + z.block(z.copy(ES - DCA - 35, e - epos(i)))
    return fixed(body, AE)


@lru_cache(None)
def lastD(i):
    head = z.stored(AE) + lastA(i) + z.block(z.copy(MS, act + AE - KM))
    return fixed(head, DE)


@lru_cache(None)
def relay(i):
    data = lastD(i)
    raw = b"".join(static(data[pos : pos + CH], 110) for pos in range(0, DE, CH))
    return fixed(raw, MARGIN)


def lastintro():
    w = z.Writer(act + AE + MS)
    for pos in range(0, DE, CH):
        w.take(8 + (pos // CH) * 110, min(DE - pos, CH))
    return w.emit()


def terminal(reg, outgoing, incoming, early, nxt, old):
    raw, q = level(reg, *old)
    g = (
        b"\x7f"
        + relay(nxt)
        + templates()
        + raw
        + finalE(incoming)
        + prog(incoming)
        + bankprog(q, outgoing, incoming)
        + lastA(early)
        + M
        + lastD(nxt)
    )
    assert len(g) == LAST
    return g, q
