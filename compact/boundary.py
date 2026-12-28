"""Move a symbol between adjacent segments and update the preceding CRC.

All positions here are relative to the start of a boundary. A boundary can
refer to its predecessor exactly P bytes behind. It contains a constant
dictionary, a rolling register, and three buffered tape symbols. The last
boundary also receives the new tail symbol relayed from the front.
"""

from functools import lru_cache
from random import Random
from zlib import crc32

import zip_orbit as z

from . import register as b
from .alphabet import ABC, dynamic
from .register import check, coord, mul
from .storage import inert, score, static


def wd(n, d):
    return z.octets(z.match(n, d) + z.EOB + z.FIXED)


def wmask(x, d):
    return b"".join(
        b"".join(wd(12, d - 440 * ((x >> (8 * j + k)) & 1)) for k in range(8))
        + wd(14, d)
        for j in range(4)
    )


def shuf(x, order):
    return b"".join(x[3 * i : 3 * i + 3] for i in order)


def fdelta(a, order):
    return b.check(a) + (b.check(shuf(a, order)) << 32)


def table(order):
    base = {}
    for i in range(64):
        mask = 1 << i
        d = fdelta(bytes(4) + mask.to_bytes(8, "little"), order)
        while d:
            k = d.bit_length() - 1
            if k not in base:
                base[k] = d, mask
                break
            v, m = base[k]
            d ^= v
            mask ^= m
    return base


# Segment width and gap coordinates
P = 31000
BANK = 12000
FD = 1960
DX = 1520
KROW = 4 * 110
WX = wd(12, DX), wd(12, DX - KROW)
WF = wd(12, FD), wd(12, FD - 2 * KROW)
WS = wd(14, FD)
WZ = wd(14, DX)
N = 144
GAP = DX - 3 * KROW
ED = 480  # length of E(v), holds both D and Y
AS = 52  # activation of E table
MS = 840
DS = 92  # dyn+step
MARGIN = 600
y = 1  # U relay starts here
ky = y + MARGIN
f = BANK + FD
d = f + DX
j = d + DX
r = j + DX
e = r + KROW
c = e + ED
a = c + KROW
ss = a + 7
dyn, base, stride = dynamic(DS, 27, 4)


def tpl(v):
    return ABC[v : v + 1]


def align(bits, mod=0):
    # close (fixed) and reopen to force alignment.
    if len(bits) % 2:
        return None
    return bits + (z.EOB + z.FIXED) * (((mod - len(bits)) % 8) // 2)


def cutmatch(n, dist, extra=0):
    # Last match split length chosen for parity.
    while n > 258 + 10:
        k = 258
        extra += len(z.match(k, dist))
        n -= k
    candidates = [z.copy(n, dist)]
    for split in range(max(3, n - 258), min(n - 2, 259)):
        candidates.append(z.match(split, dist) + z.match(n - split, dist))
    return min((c for c in candidates if (len(c) + extra) % 2 == 0), key=len)


def regen(n, prebits=""):
    # Copy n bytes of prior gap and allow following command words.
    before = prebits
    while n > 258 + 10:
        before += z.match(258, P)
        n -= 258
    return z.octets(align(before + cutmatch(n, P, len(before))))


def join(before, after):
    gap = after - (before + KROW * 3)
    assert gap == GAP
    # two rows already made, and header of third. Repeat first row
    # then reproduce constant filler through header of next row
    part = z.copy(KROW - 7, 2 * KROW)
    return regen(gap + 7, part)


opening = regen(f + 6, z.FIXED)
mid = join(f, d)
stop = z.align(z.EOB)
# Program positions
ff = ss + len(opening)
df = ff + N * 2 + len(mid)
yf = df + N * 2 + len(mid)
rf = yf + N * 2 + len(mid)
act = rf + N - 4 + len(stop)
mc = act + AS
step = mc + MS
end = step + DS
L = P - end + 3


def unroll(word, fence, n=4):
    return (word * 8 + fence) * n


@lru_cache(512)
def status(v):
    return unroll(WF[v >> 31], WS) * 2, wmask(v << 1, DX)[:-4]


ORDER = (2, 0, 3, 1)


def wire(i):
    return (i // 8) * 110 + 7 + 12 * (i % 8)


def pairdelta(i):
    # Calibrate the permuted slot and status fields.
    wo = WF if i == 31 else WX
    m = (int.from_bytes(wo[0], "little") ^ int.from_bytes(wo[1], "little")).to_bytes(
        4, "little"
    )
    f1, r1 = status(1 << i)
    f0, r0 = status(0)
    e1 = mul(crc32(f1) ^ crc32(f0), end - ff - len(f0))
    e2 = mul(crc32(r1) ^ crc32(r0), end - rf - len(r0))
    target = e1 ^ e2 ^ mul(b.COLUMNS[i], end)
    ntail = end - (c + wire(i) + 12)
    inner = z.solve(lambda v: mul(v, ntail) ^ target)
    base = table(ORDER)
    err = fdelta(m + bytes(8), ORDER) ^ (inner << 32)
    p = 0
    while err:
        u, n = base[err.bit_length() - 1]
        err ^= u
        p ^= n
    res = m + p.to_bytes(8, "little")
    assert check(res) == 0 and check(shuf(res, ORDER)) == inner
    return res


def fit(i, delta):
    w = WF if i == 31 else WX
    rnd = Random(int.from_bytes(delta, "big"))
    for _ in range(5000000):
        x = w[0] + rnd.randbytes(8)
        if score(x) != 512 - (i % 8 == 7):
            continue
        o = bytes(a ^ v for a, v in zip(x, delta))
        if score(o) == 512 - (i % 8 == 7):
            return x, o
    raise ValueError("weight", i)


# Deterministic first halves of the pairs. Regenerate with fit(i,pairdelta(i)).
# The second half and both CRC constraints are recomputed at startup.
SEEDS = bytes.fromhex(
    "4181f1cb6b2b33b6040a44a1d398af86fa890f2d8575125bb872d572eb0af96b"
    "ca52a1d3c0d97b90f9eaa5958b8f2b2b21fd184065a1486138cbdf6f937054c2"
    "4d5822882b49c6fa78553452e715c7c213e830c141844fa946f392a5e85eb24a"
    "b4bc9cd033af794abc73254422ca8b720c529648ac58260ce0ebc8ad52244a40"
    "8e0d0aa395cc49c0ceca61f82d304ef327f89bc51462699f03f354a1a98a72b1"
    "3e358da847e3525113fb8059564ccf9fc8079de410b9ad1242e626aa964b1d41"
    "2347ac7d2a369ddd93801f433af357aa27772206b40369b2451e14e92d0bb6a7"
    "eb4ab848a7d1c5785a4dd27f3e1c53c239a9a5c01d8be8c3f070e84d9aacbcf9"
)


@lru_cache(1)
def wires():
    result = []
    for i in range(32):
        cmds = WF if i == 31 else WX
        left = cmds[0] + SEEDS[8 * i : 8 * i + 8]
        right = bytes(a ^ b for a, b in zip(left, pairdelta(i)))
        assert right[:4] == cmds[1]
        assert score(left) == score(right) == 512 - (i % 8 == 7)
        result.append((left, right))
    return tuple(result)


@lru_cache(512)
def row(v, permute=False):
    ar = [opts[(v >> i) & 1] for i, opts in enumerate(wires())]
    if permute:
        ar = [shuf(q, ORDER) for q in ar]
    return b"".join(inert(b"".join(ar[i : i + 8])) for i in range(0, 32, 8))


def level(r0, left, right):
    v = b.TAPS if r0 >> 31 else 0
    dd = v ^ left
    yy = dd ^ right
    nxt = yy ^ ((r0 << 1) & 0xFFFFFFFF)

    def stage(x):
        return row(x) + row(~x) + row(x) + z.idle(GAP)

    return stage(v) + stage(dd) + stage(yy) + row(nxt), nxt


@lru_cache(1)
def kv():
    return row(0) + row(~0) + row(b.TAPS) + row(~b.TAPS) + z.idle(FD - 4 * KROW)


def bankprog(reg, dv, yv):
    f0, r0 = status(reg)
    return opening + f0 + mid + dv * 2 + mid + yv * 2 + mid + r0 + stop


def solution(c, cols):
    base = {}
    for i, delta in enumerate(cols):
        v = 1 << i
        while delta:
            b = delta.bit_length()
            if b not in base:
                base[b] = delta, v
                break
            el, x = base[b]
            v ^= x
            delta ^= el
    v = 0
    while c:
        el, x = base[c.bit_length()]
        v ^= x
        c ^= el
    return v


def adjust(s, positions, tgt):
    c = check(s)
    v = int.from_bytes(s, "little")

    def change(i):
        return check((1 << i).to_bytes(len(s), "little"))

    basis = [change(i) for i in positions]
    assert len(positions) >= 32
    x = solution(c ^ tgt, basis)
    for i, jj in enumerate(positions):
        if x >> i & 1:
            v ^= 1 << jj
    out = v.to_bytes(len(s), "little")
    assert check(out) == tgt
    return out


def nop(k, target):
    assert k % 5 == 0
    return adjust(
        z.idle(k), [i + j for i in range(0, 8 * k, 40) for j in range(3, 8)], target
    )


def corrected(bits, budget, target):
    for blanks in range(8):
        head = z.FIXED + bits + z.EOB + blanks * z.BLANK + "000"
        part = z.align(head[:-3])
        extra = budget - len(part)
        if extra >= 0 and extra % 5 == 0:
            free = list(range(len(head), len(part) * 8 - 32)) + [
                8 * len(part) + i + j
                for i in range(0, 8 * extra, 40)
                for j in range(3, 8)
            ]
            if len(free) < 32:
                continue
            try:
                return adjust(part + z.idle(extra), free, target)
            except KeyError:
                pass
    raise ValueError(len(z.block(bits)), budget)


def prog(y):
    return z.stored(2) + tpl(y) + b"\x7f"


@lru_cache(64)
def dmask(i, width=L):
    return wmask(coord(mul(check(tpl(i)), width)), DX)


@lru_cache(64)
def ymask(i):
    return wmask(coord(check(tpl(i))), DX)


EX = 110


@lru_cache(64)
def ecode(g, width=L, last=False):
    yy = ymask(g)
    dd = dmask(g, width)
    s = b"".join(static(w, EX) for w in [yy[:72] + prog(g), yy[72:], dd[:72], dd[72:]])
    # Include all mutable parts in this gap that depend on H and
    # both active copies of that symbol's departure mask in the following gap.
    choose = check(tpl(g)) if not last else 0
    rest = mul(check(yy * 2), end - yf - N * 2) ^ mul(check(prog(g)), end - ss)
    if not last:
        other = z.solve(lambda x: mul(x, P) ^ mul(check(dd * 2), end - df - N * 2))
        rest ^= other
    target = z.solve(lambda x: mul(x, end - c) ^ mul(choose, 2) ^ rest)
    rem = ED - len(s) - 5
    assert rem == 35
    s += z.idle(ED - len(s) - 35)
    tail = nop(35, mul(check(s), 35) ^ target)
    ans = s + tail
    assert len(ans) == ED and check(ans) == target
    return ans


def epos(i):
    return ky + i * ED


def apos(i):
    return 10000 + 140 * i + 7


def tpos(i):
    return step - base - stride * ABC[i]


@lru_cache(64)
def vcode(i, last=False):
    # R last W omitted one trailer. Emit the trailer, then the E data.
    ops = z.match(7, 330) + z.copy(ED, e - epos(i))
    x = 0 if last else check(tpl(i))
    target = z.solve(lambda a: mul(a, end - mc) ^ mul(x, 1))
    return corrected(ops, AS, target)


@lru_cache(64)
def steptag(i, last=False):
    cmd = z.match(AS, act - apos(i)) + z.copy(MS, P)
    x = 0 if last else check(tpl(i))
    target = z.solve(lambda a: mul(a, len(dyn)) ^ x)
    return corrected(cmd, DS - len(dyn), target)


def reproducer():
    w = z.Writer(c)
    for i in range(32):
        v = wire(i)
        if w.pos < c + v:
            w.take(w.pos - c + r, c + v - w.pos)
        for part in ORDER:
            w.take(r + v + part * 3, 3)
    w.take(w.pos - c + r, a - w.pos)
    assert w.pos == a
    w.take(e + 7 + 72, 7)
    w.take(ss - P, len(opening))
    assert w.pos == ff
    w.take(r + wire(31), 4)
    w.take(w.pos - 4, 28)
    w.take(w.pos - P, 4)
    w.take(w.pos - 36, N * 2 - 36)
    for src in (e + EX * 2 - P, e):
        w.take(w.pos - P, len(mid))
        w.take(src + 7, 72)
        w.take(src + 7 + EX, 72)
        w.take(w.pos - N, N)
    w.take(w.pos - P, len(mid) + 4)
    assert w.pos == rf + 4
    for i in range(31):
        w.take(r + wire(i), 4)
        if i % 8 == 6 and i < 30:
            w.take(w.pos - P, 4)
    w.take(w.pos - P, len(stop))
    assert w.pos == act
    x = z.block(w.bits)
    if len(x) > MS:
        raise ValueError("long", len(x))
    return x + z.idle(MS - len(x))


MC = reproducer()


@lru_cache(None)
def templates():
    v = bytearray()

    def add(pos, chunk):
        if pos > len(v):
            v.extend(z.idle(pos - len(v)))
        assert len(v) == pos, (pos, len(v))
        v.extend(chunk)

    v.extend(bytes(ky))
    for i in range(10):
        add(epos(i), ecode(i))
    for i in reversed(range(10)):
        add(tpos(i) - 7, static(steptag(i) + dyn, 130))
    for i in range(10):
        add(apos(i) - 7, static(vcode(i), 130))
    add(BANK, kv())
    assert len(v) == f
    return bytes(v[ky:])


def pieces(reg, outgoing, incoming, early, nxt, old, relay=None, width=L):
    # reg = earlier register prior to this construction
    from0, to0 = old
    raw, new = level(reg, coord(mul(check(tpl(from0)), width)), coord(check(tpl(to0))))
    if relay is None:
        relay = z.idle(MARGIN)
    gap = (
        b"\x7f"
        + relay
        + templates()
        + raw
        + ecode(incoming)
        + row(new, True)
        + prog(incoming)
        + bankprog(new, dmask(outgoing, width), ymask(incoming))
        + vcode(early)
        + MC
        + steptag(nxt)
        + dyn
    )
    assert len(gap) == end
    return gap, new


AE = 102
DE = AE + 65


def stored_fix(x, n):
    assert not n % 5
    return nop(n, mul(check(x), n))


@lru_cache(64)
def lastA(i):
    full = ecode(i, last=True)
    first = ecode(i)
    part = first[:-35]
    # E's first two 110-byte blocks stay the same. Copy both later
    # blocks as well since they are not used in the terminal group.
    assert full[:-35] == part
    ops = z.match(7, 330) + z.copy(ED - 35, e - epos(i))
    start = z.block(ops)[:-4] + z.stored(35)[1:] + full[-35:]
    start += z.idle(AE - len(start) - 40)
    return start + stored_fix(start, 40)


@lru_cache(64)
def lastD(i):
    data = lastA(i)
    prefix = z.stored(AE) + data + z.block(z.copy(MS, P + AE - AS))
    prefix += z.idle(DE - len(prefix) - 35)
    return prefix + stored_fix(prefix, 35)


@lru_cache(64)
def relay(i):
    data = lastD(i)
    result = b""
    for pos in range(0, len(data), 57):
        part = data[pos : pos + 57]
        x = static(part, 140)
        assert x[7 : 7 + len(part)] == part
        result += x
    result += z.idle(MARGIN - len(result) - 40)
    return result + stored_fix(result, 40)


@lru_cache(64)
def lastintro():
    w = z.Writer(act + AE + MS)
    for pos in range(0, DE, 57):
        w.take(y + 7 + (pos // 57) * 140, min(DE - pos, 57))
    return w.emit()


LAST = act + AE + MS + DE


def terminal(reg, outgoing, incoming, early, nxt, old, width=L):
    from0, to0 = old
    raw, new = level(reg, coord(mul(check(tpl(from0)), width)), coord(check(tpl(to0))))
    rel = relay(nxt)
    g = (
        b"\x7f"
        + rel
        + templates()
        + raw
        + ecode(incoming, last=True)
        + row(new, True)
        + prog(incoming)
        + bankprog(new, dmask(outgoing, width), ymask(incoming))
        + lastA(early)
        + MC
        + lastD(nxt)
    )
    assert len(g) == LAST
    return g, new
