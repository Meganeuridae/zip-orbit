"""Byte-aligned instructions, calibrated switches and the common ZIP envelope."""

from struct import pack
from zlib import crc32

import zip_orbit as z


def le(x):
    return pack("<I", x)


def force(f):
    def error(x):
        return crc32(f(le(x)))

    return le(z.solve(error))


def emit(bits, n, budget=None):
    if budget and budget > len(bits) // 8 + 21:
        raw = emit(bits, n)
        return z.idle(budget - len(raw)) + raw
    for i in range(30):
        prefix = z.align(z.FIXED + bits + z.EOB + i * z.BLANK)[:-4]
        enc = prefix + z.stored(n)[1:]
        if budget is None or len(enc) == budget:
            return enc
        if len(enc) > budget:
            break
    for i in range(5, budget):
        try:
            pref = z.idle(i)
            rest = emit(bits, n, budget - i)
        except ValueError:
            continue
        return pref + rest
    raise ValueError("emit", budget, len(bits))


def activation(length, dist, budget):
    ins = emit(z.match(length, dist), 4, budget - 4)
    p = force(lambda v: ins + v)
    return ins + p, force(lambda v: v + p)


def close(intro, directory):
    """Quote the last instructions and emit the directory twice."""
    unit = 15

    def quote(n):
        return z.idle(unit - 5) + z.stored(unit * n)

    def repeat(n, d):
        return z.block(z.copy(unit * n, unit * d), budget=unit)

    quoted = intro + z.stored(len(intro) + 5)
    b = z.block(z.copy(len(quoted), len(quoted)), budget=unit)
    l0, l2, l4 = quote(0), quote(2), quote(4)
    r24, r42, r22 = repeat(2, 4), repeat(4, 2), repeat(2, 2)
    n = len(directory) + 4
    final = "110" + z.match(n, n) + z.EOB
    f = z.octets(final + "0" * (-len(final) % 8))
    assert len(f) == 4
    label = z.idle(unit - 5) + z.stored(n)
    return (
        quoted * 2
        + b
        + l0
        + l0
        + l4
        + b
        + l0
        + l0
        + l4
        + r24
        + l4
        + l0
        + l4
        + r24
        + l4
        + (r24 + l4) * 3
        + (r42 + l2) * 3
        + (r22 + label) * 2
        + (f + directory) * 2
    )


def records(header, total):
    compressed = total - header - z.DIRECTORY
    common = pack(
        "<HHHHHIIIH", 20, 0, 8, 0, 33, z.TARGET, compressed, total, len(z.NAME)
    )
    extra = header - 30 - len(z.NAME)
    local = (
        b"PK\x03\x04"
        + common
        + pack("<H", extra)
        + z.NAME
        + pack("<HH", 0x4F52, extra - 4)
    )
    central = b"PK\x01\x02" + pack("<H", 20) + common + bytes(16) + z.NAME
    end = b"PK\x05\x06" + pack(
        "<HHHHIIH", 0, 0, 1, 1, len(central), header + compressed, 0
    )
    return local, central + end
