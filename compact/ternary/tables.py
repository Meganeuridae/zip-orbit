"""Custom dynamic trees for 24-bit instructions and eleven self-quoting bytes.

A three-byte command copies another three-byte command. A whole row of
commands can also be read as the code lengths in a literal-only block.
On the queue, the code for a literal is its own bit reversal. The first
literal instead completes an aligned distance and selects a template.
"""

from collections import Counter

import zip_orbit as z

from ..alphabet import huff
from ..storage import precode

perm = (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15)

ALPHA = (0, 5, 6, 7, 8, 9, 10, 11)
ROW = 116
FD = 492
DX = 389
P = 31950


def choose(sel, items):
    return b"".join(items[sel >> i & 1] for i in range(32))


def lengths(seq):
    from itertools import groupby

    parts = []
    for n, items in groupby(seq):
        count = len(list(items))
        if n == 0:
            while count >= 11:
                w = min(138, count)
                parts.append((18, z.low(w - 11, 7)))
                count -= w
            if count >= 3:
                parts.append((17, z.low(count - 3, 3)))
                count = 0
        else:
            parts.append((n, ""))
            count -= 1
            while count >= 3:
                w = min(6, count)
                parts.append((16, z.low(w - 3, 2)))
                count -= w
        parts += [(n, "")] * count
    return parts


def best_lengths(items, offset=0):
    # length-limited Kraft search for code alphabet
    import heapq

    hist = Counter(k for k, x in items)

    def coded(hist):
        tree = [(a, i, [i]) for i, a in hist.items()]
        heapq.heapify(tree)
        out = [0] * 19
        j = 19
        while len(tree) > 1:
            a, _, p = heapq.heappop(tree)
            b, _, q = heapq.heappop(tree)
            for e in p + q:
                out[e] += 1
            heapq.heappush(tree, (a + b, j, p + q))
            j += 1
        return out

    def options():
        for extra in range(6):
            h = hist.copy()
            for key in [*hist, None]:
                if key is not None:
                    h[key] += 1 + extra
                lens = coded(h)
                if max(lens) > 7:
                    continue
                code = huff(lens)
                p = "".join(code[x] + v for x, v in items)
                lim = max(4, 1 + max(perm.index(t) for t, n in enumerate(lens) if n))
                for l in range(lim, 20):
                    q = (
                        z.low(l - 4, 4)
                        + "".join(z.low(lens[i], 3) for i in perm[:l])
                        + p
                    )
                    for lead in range(4):
                        if (len(q) + 10 * lead + offset) % 8 == 0:
                            yield (len(q) + 10 * lead, lead, q)

    return min(options())


def dyntree(lit, dist, ending=""):
    """Encode legal literal and distance trees, choosing a byte-aligned precode."""
    assert sum(1 << (15 - i) for i in lit if i) == 32768
    assert sum(1 << (15 - i) for i in dist if i) == 32768 or dist[-1] == sum(dist) == 1
    pre = "001" + z.low(len(lit) - 257, 5) + z.low(len(dist) - 1, 5)
    _, n, q = best_lengths(lengths(lit + dist), len(pre) + len(ending))
    return z.octets(z.BLANK * n + pre + q + ending)


def bank_codes():
    distances = [0] * 30
    distances[:6] = [4] * 4 + [8, 8]
    distances[15:] = [3, 3, 3, 8, 8, 7, 7, 6, 6, 5, 5, 4, 4, 4, 4]
    tree = [0] * 286
    tree[257] = 14
    # Give symbol 257 the required fourteen-bit pattern (16303).
    tree[:157] = [15] * 157

    def ll(n, k):
        i = 28 if n == 258 else z.field(n, z.LENGTHS, 4)[0]
        tree[257 + i] = k

    for n, k in [(4, 15), (13, 14), (20, 12), (35, 13), (109, 11), (258, 7), (48, 12)]:
        ll(n, k)
    tree[256] = 12
    gap = (1 << 15) - sum(1 << (15 - t) for t in tree if t)
    for i in range(157, 255):
        if not gap:
            break
        bits = gap.bit_length() - 1
        assert bits >= 1
        tree[i] = 15 - bits
        gap -= 1 << bits
    assert gap == 0
    l, d = huff(tree), huff(distances)
    assert l[257] == f"{16303:014b}" and d[16] == "001"
    return dyntree(tree, distances), l, d


HEAD, LL, DD = bank_codes()


def mat(n, d):
    i, a = (28, "") if n == 258 else z.field(n, z.LENGTHS, 4)
    j, v = z.field(d, z.DISTANCES, 2)
    return LL[257 + i] + a + DD[j] + v


def mc(n, d):
    """An aligned match in the custom dynamic tree."""
    code = mat(n, d)
    assert len(code) % 8 == 0, (n, d, code)
    return z.octets(code)


WX = [mc(3, DX - i * ROW) for i in range(2)]
WF = [mc(3, FD - i * 2 * ROW) for i in range(2)]


def inert(row, alpha, eob, sz):
    assert len(row) == 96
    h, cl, weights = precode(alpha)
    ws = [v // 2 for v in weights]
    v = int.from_bytes(row, "little")
    vals = [ws[(v >> i) & 7] for i in range(0, 768, 3)]
    weight = 1 << (max(alpha) - eob)
    assert sum(vals) + weight == 1 << max(alpha), (sum(vals), weight)
    code = sum(t for t in vals if t >= weight) // weight
    bits = cl[eob] + cl[0] + f"{code:0{eob}b}"
    for i in range(4):
        b = bits + z.BLANK * i
        out = h + row + (z.octets(b) if len(b) % 8 == 0 else z.align(b))
        try:
            return out + z.idle(sz - len(out))
        except ValueError:
            pass
    raise ValueError("fit", len(row), sz)


def row(v):
    """31 selector words and one feedback word in an inactive DEFLATE block."""
    return H + choose(v, WX)[:-3] + WF[(v >> 31) & 1] + T


def mask(v):
    return row(v)


x = inert(WX[0] * 31 + WF[0], ALPHA, 7, ROW)
H, T = x[:7], x[103:]
assert all(row(x) == inert(row(x)[7:103], ALPHA, 7, ROW) for x in (-1, 0, 255))


def tape_tree(size, letters, group, offset=0):
    # Literal codes are assigned to exactly match the bit-reversed byte.
    def rev(x):
        return int(f"{x:08b}"[::-1], 2)

    k = rev(letters[0]) - letters[0]
    assert not k % 2
    cs = k // 2
    elements = [8] * 256
    pos = 0
    for x, r in zip(letters + [256], [rev(x) for x in letters] + [254]):
        need = x - pos - (r - k)
        assert 0 <= need <= x - pos
        for j in range(pos, pos + need):
            elements[j] = 7 if cs > 0 else 0
            cs -= cs > 0
        k = r + 1
        pos = x + 1
    assert cs == 0
    i, t = z.field(size, z.LENGTHS, 4)
    elements += [8] + [0] * i + [8]
    dist = [0] * group + [1]
    for x in letters:
        assert huff(elements)[x] == z.low(x, 8)
    assert huff(elements)[256] == "11111110"
    width = group // 2 - 1
    ending = "11111111" + t + "0" + z.low(offset, width - 8)
    return (
        dyntree(elements, dist, ending),
        z.DISTANCES[group] + offset,
        1 << (width - 8),
    )


ABC = [6, 22, 46, 62, 81, 105, 121, 141, 157, 179, 203]
