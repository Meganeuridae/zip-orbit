"""One raw byte per tape position and a single rolling CRC register.

The closing back-reference must still reach the front register. Longer
queues use the segmented layout instead.
"""

from functools import lru_cache
from zlib import crc32, decompressobj

import zip_orbit as z

from . import machine as m
from . import register as b
from .alphabet import ABC, dynamic
from .commands import activation, close, emit, force, le, records
from .register import check, coord, fix, free, mul, syn


def alignfix(n, x):
    return z.solve(lambda c: mul(c, n) ^ x)


def glyph(i):
    return ABC[i : i + 1]


W = T = 19
P = 56
M = 540
J = 19
G = 17
D = 16
M2 = 24
dyn, base, stride = dynamic(72, 24, 3)
LVAL = len(dyn) + D + M2
assert LVAL == 72
C = 8 * T + 3 * W + 4
A = 2 * W + 4
E = 9 * T + 4
pd = 44
cc = pd + (P - 4) * 10
aa = cc + 3 * C
bb = aa + 2 * A
ww = bb + 2 * A
blank = ww + W * 4 + 5
gaps = blank + T
loader = gaps + 4
main = loader + 5
stage = main + M
guide = stage + J
ddict = guide + b.PROGRAM
ydict = ddict + b.DSZ * 10
ready = ydict + (b.YSZ + 4) * 10
bootlen = 12
prefix = bootlen + b.PROGRAM + 3 * W + 5 + W + T + J + W + T
over = prefix + P + M
k = ready - over + base + stride * max(ABC)


def slot(d):
    return k + over - base - stride * ABC[d]


mat = k - b.ENDSPACE - b.BANK
assert mat > slot(0) + LVAL, (mat, slot(0))
rc = k + b.rend + T + 4
ra = rc + C + 4
rb = ra + A + 4
rin = rb + A + 4
e1 = rin + W + T
re = e1 + E
ry = re + E + 4
rs = ry + b.YSZ + 8
rsz = T * 2 + 4 * W
dr = rs + 4 + rsz
pp = dr + b.DSZ + 8
h = pp + 128
sk = h + 5
code = sk + k
state = code + b.PROGRAM + bootlen
p = code + prefix
tail = p + P
dv = tail + M
nudge = dv + D
tape = nudge + M2 + len(dyn)
wc, wa, wb, we, wy = [], [], [], [], []
kc, ka, kb, ke = [], [], [], []
for i in range(3):
    cmd, cor = activation(C, rc - (cc + i * C), W)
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
    cmd, cor = activation(b.YSZ + 4, ry - ydict - i * (b.YSZ + 4), T)
    wy.append(cmd)


def fill(bits, budget):
    return emit(bits, 0, budget)


jcmd = fill(z.match(4, e1 - gaps) + z.match(T, e1 + 4 - rin - W) + z.match(8 * T, T), J)
boot = fill(z.match(T + 4, b.rend + T + 4), bootlen)
w = z.Writer(pp)
b.patchcopy(w, k)
assert w.pos == h
w.take(loader, 5)
w.take(0, k)
assert w.pos == code
b.replicate(w, k, sk + guide, dr, ry)
w.take(sk + k - 4 - T - bootlen, bootlen)
assert w.pos == state, (w.pos, state)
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
    w.take(ddict + d * b.DSZ, b.DSZ)
    assert w.pos == pp - 8
    mid = emit(w.bits, 8, P - 17)

    def program(v):
        j = free(lambda a: v + bytes(rsz) + mask + a + patch)
        return z.stored(4) + v + mid + j + patch

    a = fix(lambda x: check(program(x)) ^ target)
    return program(a)


def masks(length):
    nd = code + len(b.FB) + len(b.DB)
    dy = [check(glyph(i)) for i in range(10)]
    ds = [
        b.template(0, coord(mul(a, length - 1)), target=alignfix(tape - 3 - nd + 1, a))
        for a in dy
    ]
    ys = [b.template(1, coord(a), glyph(i) + b"\x7f\0\0") for i, a in enumerate(dy)]
    return ds, ys


def controls(length):
    ds, ys = masks(length)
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
        assert not any(q[at : at + len(v)])
        q[at : at + len(v)] = v

    for i in range(10):
        add(pd + i * (P - 4), progs[i][:-4])
        add(ddict + i * b.DSZ, ds[i])
        add(
            ydict + i * (b.YSZ + 4), ys[i] + free(lambda x, i=i: ys[i] + x + wy[i][-4:])
        )
        add(slot(i), steps[i] + m2cmd + dyn)
    for i in range(3):
        y = [wy[(j & 6) + (0, 1 - j % 2, j % 2)[i]] for j in range(8)]
        add(cc + i * C, b"".join(y) + wc[2 if i == 1 else i] + wc[i] * 2 + kc[i])
    for i in range(2):
        add(aa + i * A, wc[1 - i] + wa[i] + ka[i])
        add(bb + i * A, wb[i] + we[i] + kb[i])
    add(ww, wa[0] + wb[0] + wb[1] + wa[1] + z.stored(W + T))
    add(blank, wy[9])
    add(gaps, ke[1])
    add(loader, z.stored(k))
    add(main, mcmd)
    add(stage, jcmd)
    add(guide, b.FB + b.DB + b.YB + b.RB)
    cal = b.regpatch(k + 5, tape - (code + b.PROGRAM) + length - 4)
    add(mat, b.rows(cal))
    add(k - 4 - T - bootlen, boot)
    add(k - 4 - T, ke[0] + wy[8])
    assert len(q) == k
    return bytes(q), ds, ys, progs, steps


def body(info, s, v, last):
    q, ds, ys, progs, steps = info
    bits = (bytes([last]) + v[:-2]).translate(ABC + bytes(246))
    r = syn(bits)
    c, a, u, e, t = s
    p1 = z.stored(k) + q + b.actuate(r, ds[last], ys[v[-2]])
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
    return p1 + boot + p2 + steps[v[1]] + m2cmd + dyn


def pre(info, s, v, last):
    zbody = body(info, s, v, last)
    assert len(zbody) == tape - h
    out = decompressobj(-15).decompress(zbody + glyph(v[2]))
    assert len(out) == tape, (len(out), tape)
    return out


@lru_cache(8)
def frame(length):
    assert length >= 5
    q, *rest = controls(length)
    end = tape + length - 5
    intro = fill(
        z.match(4, end - (k + b.rin - 4)) + z.literal(0) + z.literal(255) * 2, G
    )
    start = b"\x7f" + z.EMPTY
    endsize = len(start) + len(close(intro, bytes(74)))
    total = end + 1 + endsize
    loc, cen = records(h, total)
    foot = start + close(intro, cen)

    def info(patch):
        return (loc + le(patch) + q[44:], *rest)

    def check(patch):
        return (
            crc32(
                pre(info(patch), m.State(2, 0, 0, 0, 0), bytes(length), 0)
                + glyph(0) * (length - 4)
                + foot
            )
            ^ z.TARGET
        )

    patch = z.solve(check)
    return info(patch), foot


def archive(n, t=0):
    length = m.width(n)
    s, v = m.phase(n, (t - 1) % n)
    last = m.head(n, (t - 2) % n, length)
    data, foot = frame(length)
    u = pre(data, s, v, last)
    return u + v[3:-1].translate(ABC + bytes(246)) + foot
