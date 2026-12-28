"""Serial controller and the first DEFLATE window for segmented queues."""

from functools import lru_cache
from zlib import decompressobj

import zip_orbit as z

from . import boundary as g
from .alphabet import ABC
from .commands import activation, emit, force
from .layout import pack
from .register import check, fix, free, mul


def alignfix(n, x):
    return z.solve(lambda c: mul(c, n) ^ x)


def glyph(i):
    return ABC[i : i + 1]


W = 19
T = 24
P = 60
M = 540
J = 20
G = 17
D = 16
C = 8 * T + 3 * W + 4
A = 2 * W + 4
E = 9 * T + 4
drop = 186
dt = 35
rt = 600
k = 29840
over = dt + 3 * W + 5 + W + T + J + W + T + P + M
labels = {
    **{"r" + str(i): rt + 4 for i in range(10)},
    "v": 10 * (P - 4),
    **{"d" + str(i): drop + dt for i in range(10)},
    **{"c" + str(i): C for i in range(3)},
    "a": 4 * A,
    "w": 4 * W + 5,
    "blank": T,
    "gap": 4,
    "load": 5,
    "M": M,
    "J": J,
}


def setup():
    for t in range(24900, 26700):
        try:
            c = pack(k - 4 - T - t, k - 4 - T, over + 4 + T, labels)
        except IndexError:
            continue
        if c:
            return k - 4 - T - t, c


origin, (offsets, loc, dyn, unused) = setup()
pd = offsets["v"]
aa = offsets["a"]
bb = aa + 2 * A
ww = offsets["w"]
blank = offsets["blank"]
gaps = offsets["gap"]
loader = offsets["load"]
main = offsets["M"]
stage = offsets["J"]
ri = [offsets["r" + str(i)] for i in range(10)]
ci = [offsets["c" + str(i)] for i in range(3)]
di = [offsets["d" + str(i)] for i in range(10)]
M2 = 72 - D - len(dyn)
rc = k
ra = rc + C + 4
rb = ra + A + 4
rin = rb + A + 4
e1 = rin + W + T
re = e1 + E
ry = re + E + 4
rs = ry + rt + 8
rsz = T * 2 + 4 * W
dr = rs + 4 + rsz
h = dr + drop + dt + 8
sk = h + 5
state = sk + k + dt
p = state + 3 * W + 5 + W + T + J + W + T
tail = p + P
dv = tail + M
nudge = dv + D
tape = nudge + M2 + len(dyn)
g0 = sk + origin
first = g0 + g.P
B = first - tape + 3
xlive = origin + g.e + 2 * g.EX + 7
ulive = origin + 1
assert dv == sk + k + over and h + 5 <= 32768
wc, wa, wb, we, wy = [], [], [], [], []
kc, ka, kb, ke, ky = [], [], [], [], []
for i in range(3):
    cmd, cor = activation(C, rc - ci[i], W)
    wc.append(cmd)
    kc.append(cor)
for i in range(2):
    for t, u, size, dist in [
        (wa, ka, A, ra - aa - i * A),
        (wb, kb, A, rb - bb - i * A),
        (we, ke, E, E if i else re - rc + T + 4),
    ]:
        cmd, cor = activation(size, dist, W)
        t.append(cmd)
        u.append(cor)
    ke[i] = force(lambda v, i=i: v + bytes(9 * T) + we[i][-4:])
for i in range(10):
    tag = emit(z.copy(rt + 4, ry - ri[i]), 4, T - 4)
    patch = force(lambda v, tag=tag: tag + v)
    wy.append(tag + patch)
    ky.append(force(lambda c, patch=patch: c + patch))


def fill(bits, budget):
    return emit(bits, 0, budget)


jcmd = fill(z.match(4, e1 - gaps) + z.match(T, e1 + 4 - rin - W) + z.match(8 * T, T), J)
w = z.Writer(h)
w.take(loader, 5)
w.take(0, ulive)
w.take(ry, rt)
w.take(ulive + rt, xlive - ulive - rt)
w.take(dr, drop)
w.take(xlive + drop, k - xlive - drop)
w.take(dr + drop, dt)
assert w.pos == state
w.take(rs + 4 + T, 3 * W)
w.take(sk + ww + 4 * W, 5)
w.take(rs + 4 + T + 3 * W, W + T)
w.take(sk + stage, J)
w.take(rs + 4 + T + 3 * W, W)
w.take(rs + 4, T)
assert w.pos == p
mcmd = fill(w.bits, M)
m2cmd = fill(z.copy(M, tail - sk - main), M2)


def dprog(d, patch, mask, target):
    c0 = rc + 8 * T
    if d <= 7:
        x, m0, r = d & 1, (d >> 1) & 1, d >> 2
        srcs = [
            re + 4 + (d + 1) * T,
            c0 + x * W,
            ra + W if x == m0 else ww,
            rb if x == r else ww + (1 + r) * W,
            rin,
            rc + d * T,
        ]
    elif d == 8:
        srcs = [re + 4, ra, ww + 3 * W, ww + W, rb + W, blank]
    else:
        srcs = [rc - T, c0 + 2 * W, ww + 3 * W, ww + W, rin, blank]
    w = z.Writer(rs + 4)
    for v, n in zip(srcs, [T, W, W, W, W, T]):
        w.take(v, n)
    assert w.pos == dr
    w.take(di[d], drop + dt)
    assert w.pos == h - 8
    mid = emit(w.bits, 8, P - 17)

    def program(v):
        j = free(lambda a: v + bytes(rsz) + mask + a + patch)
        return z.stored(4) + v + mid + j + patch

    a = fix(lambda x: check(program(x)) ^ target)
    return program(a)


@lru_cache(20)
def mask(i):
    msk = g.dmask(i, B)
    area = msk[:72] + bytes(g.EX - 72) + msk[72:]
    area += free(lambda v: area + v)
    x = mul(check(glyph(i)), 2) ^ alignfix(
        first + g.df + g.N * 2 - tape, check(msk * 2)
    )
    tag = g.nop(dt, alignfix(tape - state, x))
    assert len(area) == drop and check(area) == 0
    return area + tag


@lru_cache(None)
def ucode(i):
    return g.relay(i)


@lru_cache(1)
def controls():
    ds = [mask(i) for i in range(10)]
    progs = []
    steps = []
    for i in range(10):
        a = check(glyph(i))
        act = emit(z.match(P - 4, p - sk - pd - i * (P - 4)), 4, D - 4)
        target = alignfix(tape - nudge, a)
        patch = fix(lambda x, act=act, target=target: check(act + x) ^ target)
        steps.append(act + patch)
        progs.append(dprog(i, patch, ds[i], alignfix(tape - 1 - tail, a)))
    q = bytearray(k)

    def add(at, v):
        assert not any(q[at : at + len(v)]), (at, len(v))
        q[at : at + len(v)] = v

    # Seed just the parts of the preceding virtual gap that are read.
    seed, _ = g.pieces(0, 0, 0, 0, 0, (0, 0))
    for u, v in [
        (g.ky, g.f + 7),
        *((x - g.GAP, x + 7) for x in (g.d, g.j, g.r)),
        (g.ss, g.ff),
        (g.ff + 32, g.ff + 36),
        (g.df - len(g.mid), g.df),
        (g.yf - len(g.mid), g.yf),
        (g.rf - len(g.mid), g.rf + 4),
        *((g.rf + 36 * i - 4, g.rf + 36 * i) for i in range(1, 4)),
        (g.act - len(g.stop), g.act),
        (g.mc, g.step),
    ]:
        add(origin + u, seed[u:v])
    for i in range(10):
        add(pd + i * (P - 4), progs[i][:-4])
        add(di[i], ds[i])
        add(ri[i], ucode(i) + ky[i])
        add(loc[i], steps[i] + m2cmd + dyn)
    for i in range(3):
        y = [wy[(j & 6) + (0, 1 - j % 2, j % 2)[i]] for j in range(8)]
        add(ci[i], b"".join(y) + wc[2 if i == 1 else i] + wc[i] * 2 + kc[i])
    for i in range(2):
        add(aa + i * A, wc[1 - i] + wa[i] + ka[i])
        add(bb + i * A, wb[i] + we[i] + kb[i])
    add(ww, wa[0] + wb[0] + wb[1] + wa[1] + z.stored(W + T))
    add(blank, wy[9])
    add(gaps, ke[1])
    add(loader, z.stored(k))
    add(main, mcmd)
    add(stage, jcmd)
    add(k - 4 - T, ke[0] + wy[8])
    assert len(q) == k
    return bytes(q), ds, progs, steps


def body(info, s, v, last):
    q, _, progs, steps = info
    buf = bytearray(q)
    buf[ulive : ulive + rt] = ucode(v[-2])
    buf[xlive : xlive + drop] = mask(last)[:drop]
    c, a, u, e, t = s
    p1 = z.stored(k) + buf + mask(last)[drop:]
    p2 = (
        wc[c]
        + wa[a]
        + wb[u]
        + z.stored(W + T)
        + we[e]
        + wy[t]
        + jcmd
        + we[e]
        + wy[v[-1]]
        + progs[v[0]]
        + mcmd
    )
    return p1 + p2 + steps[v[1]] + m2cmd + dyn


def pre(info, s, v, last):
    zbody = body(info, s, v, last)
    assert len(zbody) == tape - h
    out = decompressobj(-15).decompress(zbody + glyph(v[2]))
    assert len(out) == tape, (len(out), tape)
    return out
