"""Pack lookup tables and the first virtual boundary into the ZIP header."""

from functools import lru_cache

from . import boundary as g
from .alphabet import ABC
from .alphabet import dynamic as _dynamic

dynamic = lru_cache(64)(_dynamic)


def reserve(slots, start, end):
    r = []
    if not any(a <= start < end <= b for a, b in slots):
        raise IndexError((start, end))
    for a, b in slots:
        if b <= start or a >= end:
            r.append((a, b))
            continue
        if a < start:
            r.append((a, start))
        if b > end:
            r.append((end, b))
    return r


def bankspots(G0, K):
    t = [(44, K)]
    for a, b in [
        (1, g.f + 7),
        *((x - g.GAP, x + 7) for x in (g.d, g.j, g.r)),
        (g.e + 2 * g.EX + 7, g.e + 2 * g.EX + 7 + 186),
        (g.ss, g.ff),
        (g.ff + 32, g.ff + 36),
        (g.df - len(g.mid), g.df),
        (g.yf - len(g.mid), g.yf),
        (g.rf - len(g.mid), g.rf + 4),
        *((g.rf + 36 * i - 4, g.rf + 36 * i) for i in range(1, 4)),
        (g.act - len(g.stop), g.act),
        (g.mc, g.step),
    ]:
        t = reserve(t, G0 + a, G0 + b)
    return t


def pack(G0, K, over, labels):
    slots = bankspots(G0, K)
    for version in [24, 25, 26, 27, 28, 29]:
        _, a, b = dynamic(72, version, 0)
        for r in range(b):
            lookup = [K + over - a - b * c - r for c in ABC]
            try:
                u = slots
                for loc in lookup:
                    u = reserve(u, loc, loc + 72)
            except IndexError:
                continue
            out = {}
            for key, n in sorted(labels.items(), key=lambda kv: -kv[1]):
                cand = [(b - a, a, b) for a, b in u if b - a >= n]
                if not cand:
                    break
                _, i, _ = min(cand)
                out[key] = i
                u = reserve(u, i, i + n)
            else:
                return out, lookup, dynamic(72, version, r)[0], u
    return
