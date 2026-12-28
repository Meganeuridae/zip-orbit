"""Tune ignored DEFLATE padding bits to a specified CRC difference."""

import zip_orbit as z

from .register import check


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
