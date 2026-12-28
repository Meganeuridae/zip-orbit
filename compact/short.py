"""A 22-byte word per queue position. Each word has identical CRC-32.

The small fixed overhead wins for short queues. K holds the static dictionary,
H is the local header with a scratch area, P selects the current transition,
and M reproduces the constant parts. A word shifts forward one place until
it becomes an instruction that selects the next P.
"""

from functools import lru_cache
from zlib import crc32, decompressobj

import zip_orbit as z

from . import machine as m
from .commands import activation, close, emit, force, le, records

# Lengths, in bytes
W = 19  # each state wire
T = 22  # each physical tape symbol
P = 56  # program for d
M = 88  # fixed emitter
J = 18  # preparation of e chooser
G = 16  # tail lead
C = 8 * T + W * 3 + 4  # bundle for c
A = W * 2 + 4  # bundle for a or b
E = 9 * T + 4
assert max(C, E) <= 258
# K (constant initial bytes)
# local .. patch (44 bytes)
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
k = stage + J + 4 + T
# H live extra file area
rc = k
ra = rc + C + 4
rb = ra + A + 4
rin = rb + A + 4
e1 = rin + W + T
re = e1 + E
rs = re + E + 4  # transient state after d program
rsz = T * 2 + 4 * W
h = rs + 4 + rsz + 8
# Body
sk = h + 5
state = sk + k
p = state + 3 * W + 5 + W + T + J + W
tail = p + P
tape = tail + M
# state programs
wc, wa, wb, we = [], [], [], []
kc, ka, kb, ke = [], [], [], []
for i in range(3):
    cmd, fix = activation(C, rc - (cc + C * i), W)
    wc.append(cmd)
    kc.append(fix)
for i in range(2):
    for cmds, fixes, j, v in (
        (wa, ka, ra, aa),
        (wb, kb, rb, bb),
        (we, ke, re, rc - 4 - T),
    ):
        length = E if j == re else A
        dist = j - (v + i * A) if j != re else (j - v if not i else j - e1)
        cmd, fix = activation(length, dist, W)
        cmds.append(cmd)
        fixes.append(fix)
for i in range(2):
    ke[i] = force(lambda v, i=i: v + bytes(9 * T) + we[i][-4:])


def fill(ins, budget):
    return emit(ins, 0, budget)


# Prepare e1
jcmd = fill(z.match(4, e1 - gaps) + z.match(T, e1 + 4 - rin - W) + z.match(8 * T, T), J)
w = z.Writer(h)
w.take(loader, 5)
w.take(0, k)
assert w.pos == state
w.take(rs + 4 + T, 3 * W)
w.take(sk + ww + 4 * W, 5)  # S(W+T) in dictionary
w.take(rs + 4 + T + 3 * W, W + T)
w.take(sk + stage, J)
w.take(rs + 4 + T + 3 * W, W)
assert w.pos == p
mcmd = fill(w.bits, M)


def dprog(d, patch):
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
        # ww stores Wa0, Wb0, Wb1, Wa1
    elif d == 8:
        srcs = [re + 4, ra, ww + 3 * W, ww + W, rb + W, blank]
    else:
        srcs = [rc - T, c0 + 2 * W, ww + 3 * W, ww + W, rin, blank]
    w = z.Writer(rs + 4)
    for v, n in zip(srcs, [T, W, W, W, W, T]):
        w.take(v, n)
    assert w.pos == h - 8
    mid = emit(w.bits, 8, P - 17)
    pre = z.stored(4)

    def program(v):
        return pre + v + mid + force(lambda a: v + bytes(rsz) + a + patch) + patch

    a = force(program)
    ans = program(a)
    assert crc32(ans) == 0 and len(ans) == P
    return ans


def controls(length):
    """Build the dictionary, all ten tape words and their programs."""
    next_len = T * (length - 2)
    words = []
    progs = []
    for d in range(10):
        ins = emit(z.match(P - 4, p - sk - (pd + d * (P - 4))), 4, T - 13)
        post = emit(z.match(M, tail - sk - main), next_len, 9)
        patch = force(lambda v, ins=ins, post=post: ins + v + post)
        words.append(ins + patch + post)
        progs.append(dprog(d, patch))
    v = bytearray()

    def add(at, what):
        assert len(v) == at, (len(v), at)
        v.extend(what)

    add(0, bytes(44))
    for i in range(10):
        add(pd + i * (P - 4), progs[i][:-4])
    for i in range(3):
        ys = [words[(j & 6) + (0, 1 - j % 2, j % 2)[i]] for j in range(8)]
        add(cc + i * C, b"".join(ys) + wc[2 if i == 1 else i] + wc[i] + wc[i] + kc[i])
    for j in range(2):
        add(aa + j * A, wc[1 - j] + wa[j] + ka[j])
    for j in range(2):
        add(bb + j * A, wb[j] + we[j] + kb[j])
    add(ww, wa[0] + wb[0] + wb[1] + wa[1] + z.stored(W + T))
    add(blank, words[9])
    add(gaps, ke[1])
    add(loader, z.stored(k))
    add(main, mcmd)
    add(stage, jcmd + ke[0] + words[8])
    assert len(v) == k
    return bytes(v), words, progs


def prefix(data, s, d, nxt):
    v, words, progs = data
    c, a, b, e, x = s
    infl = decompressobj(-15)
    ans = infl.decompress(
        z.stored(k)
        + v
        + wc[c]
        + wa[a]
        + wb[b]
        + z.stored(W + T)
        + we[e]
        + words[x]
        + jcmd
        + we[e]
        + progs[d]
        + mcmd
        + words[nxt]
    )
    assert len(ans) == tape, (len(ans), tape)
    return ans


@lru_cache(16)
def frame(length):
    v, words, progs = controls(length)
    intro = fill(z.copy(T, tape + (length - 2) * T - (rs + 4)), G)
    end = len(close(intro, bytes(74)))
    total = tape + T * (length - 1) + end
    local, directory = records(h, total)
    footer = close(intro, directory)

    def mk(patch):
        return local + le(patch) + v[44:], words, progs

    def check(patch):
        return (
            crc32(
                prefix(mk(patch), m.State(2, 0, 0, 0, 0), 0, 0)
                + words[0] * (length - 1)
                + footer
            )
            ^ z.TARGET
        )

    patch = z.solve(check)
    return mk(patch), footer


def archive(n, t=0):
    length = m.width(n)
    s, f = m.phase(n, (t - 1) % n)
    _, y = m.tick(s, f[0])
    data, foot = frame(length)
    words = data[1]
    return (
        prefix(data, s, f[0], f[1])
        + b"".join(words[j] for j in f[2:] + bytes([y]))
        + foot
    )
