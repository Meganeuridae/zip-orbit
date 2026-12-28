"""Build a virtual first boundary and the controller in the local header."""

from functools import lru_cache
from zlib import decompressobj

import zip_orbit as z

from ..commands import activation, emit, force
from ..padding import nop
from ..register import check, fix, free, mul
from . import boundary as g
from . import counter as m
from . import register as reg
from .tables import ABC, FD, P, tape_tree


def alignfix(n, x):
    return z.solve(lambda c: mul(c, n) ^ x)


def glyph(i):
    return bytes([ABC[i]])


W = 19
T = 22
PS = 60
M = 510
J = 20
D = 16
C = 9 * T + 2 * W + 4
A = 4 * W + 4
B = 6 * W + 4
E = 11 * T + 4
drop = g.DO + 93 - g.DEND + 4
dt = 35
rt = reg.MARGIN
k = 29380
over = dt + 3 * W + 5 + W + T + J + W + T + PS + M
origin = k + over + 72 - reg.end
pd = 44
aa = pd + 11 * (PS - 4)
bb = aa + 4 * A
cc = bb + 8 * B
ri0 = cc + 3 * C
ri = [ri0 + (rt + 4) * i for i in range(11)]
di0 = ri0 + (rt + 4) * 11
di = [di0 + (drop + dt) * i for i in range(11)]
wa0 = di0 + (drop + dt) * 11
loader = wa0 + W
main = loader + 10
stage = main + M
gaps = stage + J
dyn, base, stride = tape_tree(72, ABC, 27, 0)
loc = [k + over - base - v * stride for v in ABC]

assert gaps + 4 <= min(loc) and max(loc) + 72 < origin
M2 = 72 - D - len(dyn)
rc = k
ra = rc + C + 4
rb = ra + A + 4
rin = rb + B + 4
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
tail = p + PS
dv = tail + M
nudge = dv + D
tape = nudge + M2 + len(dyn)
g0 = sk + origin
first = g0 + P
assert first - tape + 3 == reg.L
xlive = origin + reg.e + g.DEND
ulive = origin + 1

assert dv == sk + k + over and h + 5 <= 32768 and origin + reg.df <= k - 4 - 2 * T
wc, wa, wb, we, wy = [], [], [], [], []
kc, ka, kb, ke, ky = [], [], [], [], []
for i in range(3):
    cmd, cor = activation(C, rc - cc - i * C, W)
    wc.append(cmd)
    kc.append(cor)
for i in range(4):
    cmd, cor = activation(A, ra - aa - i * A, W)
    wa.append(cmd)
    ka.append(cor)
for i in range(8):
    cmd, cor = activation(B, rb - bb - i * B, W)
    wb.append(cmd)
    kb.append(cor)
for i in range(2):
    cmd, _ = activation(E, E if i else re - rc + 2 * T + 4, W)
    we.append(cmd)
    ke.append(force(lambda v, cmd=cmd: v + bytes(11 * T) + cmd[-4:]))
for i in range(11):
    tag = emit(z.copy(rt + 4, ry - ri[i]), 4, T - 4)
    patch = force(lambda v, tag=tag: tag + v)
    wy.append(tag + patch)
    ky.append(force(lambda c, patch=patch: c + patch))


def fill(bits, budget):
    return emit(bits, 0, budget)


jcmd = fill(
    z.match(4, e1 - gaps) + z.match(T, e1 + 4 - rin - W) + z.match(10 * T, T), J
)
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
w.take(sk + loader + 5, 5)
w.take(rs + 4 + T + 3 * W, W + T)
w.take(sk + stage, J)
w.take(rs + 4 + T + 3 * W, W)
w.take(rs + 4, T)
assert w.pos == p

mcmd = fill(w.bits, M)
m2cmd = fill(z.copy(M, tail - sk - main), M2)


def dprog(d, patch, mask, target):
    """Select the next carry, equality, less-than, delay and pending values."""
    c0 = rc + 9 * T
    if d < 9:
        x, m0 = d % 3, d // 3
        srcs = [
            re + 4 + (d + 2) * T,
            c0 + (x == 2) * W,
            ra + W if x == m0 else wa0,
            rb + x * W,
            rin,
            rc + d * T,
        ]
    elif d == 9:
        srcs = [re + 4, ra, ra + 2 * W, rb + 3 * W, rb + 5 * W, rc - 2 * T]
    else:
        srcs = [re + 4 + T, c0 + W, ra + 3 * W, rb + 4 * W, rin, rc - T]
    w = z.Writer(rs + 4)
    for v, n in zip(srcs, [T, W, W, W, W, T]):
        w.take(v, n)
    assert w.pos == dr
    w.take(di[d], drop + dt)
    assert w.pos == h - 8
    mid = emit(w.bits, 8, PS - 17)

    def program(v):
        j = free(lambda a: v + bytes(rsz) + mask + a + patch)
        return z.stored(4) + v + mid + j + patch

    a = fix(lambda x: check(program(x)) ^ target)
    return program(a)


@lru_cache(None)
def mask(i):
    ar = g.ecode(i)[g.DEND : g.DO + 93]
    area = ar + free(lambda v: ar + v)
    # g.dcon is measured at the end of G1, which is P bytes beyond tape
    x = mul(check(glyph(i)), 2) ^ alignfix(P, g.dcon(i))
    tag = nop(dt, alignfix(tape - state, x))
    assert len(area) == drop and check(area) == 0
    return area + tag


@lru_cache(1)
def controls():
    ds = [mask(i) for i in range(11)]
    progs = []
    steps = []
    for i in range(11):
        a = check(glyph(i))
        act = emit(z.match(PS - 4, p - sk - pd - i * (PS - 4)), 4, D - 4)
        goal = alignfix(tape - nudge, a)
        patch = fix(lambda x, act=act, goal=goal: check(act + x) ^ goal)
        steps.append(act + patch)
        progs.append(dprog(i, patch, ds[i], alignfix(tape - 1 - tail, a)))
    q = bytearray(k)

    def add(at, v):
        assert not any(q[at : at + len(v)]), (at, len(v))
        q[at : at + len(v)] = v

    seed, _ = g.pieces(0, 0, 0, 0, 0, (0, 0))
    for u, v in [
        (1 + rt, reg.f + 7),
        *((x - 41, x + 7) for x in (reg.d, reg.j, reg.r)),
        (reg.u1 - 13, reg.c1 + 7),
        (reg.u2 - 13, reg.c2 + 7),
        (reg.ss, reg.ff),
        (reg.ff + 96, reg.ff + 99),
        (reg.df - len(reg.between(FD)), reg.df),
    ]:
        add(origin + u, seed[u:v])
    for i in range(11):
        add(pd + i * (PS - 4), progs[i][:-4])
        add(di[i], ds[i])
        add(ri[i], g.relay(i) + ky[i])
        add(loc[i], steps[i] + m2cmd + dyn)
    for i in range(3):
        y = [wy[m.raw(i, j)] for j in range(9)]
        add(cc + i * C, b"".join(y) + wc[2 if i == 1 else i] + wc[i] + kc[i])
    for i in range(4):
        add(aa + i * A, wc[1 - i % 2] + wa[int(i != 0)] + wa[2 + i % 2] + wa[i] + ka[i])
    for i in range(8):
        add(
            bb + i * B,
            b"".join(wb[m.lt(i, d)] for d in [0, 1, 2, 9, 10]) + we[i % 2] + kb[i],
        )
    add(wa0, wa[0])
    add(gaps, ke[1])
    add(loader, z.stored(k) + z.stored(W + T))
    add(main, mcmd)
    add(stage, jcmd)
    add(k - 4 - 2 * T, ke[0] + wy[9] + wy[10])
    assert len(q) == k
    return bytes(q), ds, progs, steps


def body(info, s, v, last):
    q, _, progs, steps = info
    buf = bytearray(q)
    buf[ulive : ulive + rt] = g.relay(v[-2])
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
