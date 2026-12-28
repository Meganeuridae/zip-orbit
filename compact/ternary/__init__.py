"""Ternary counter with 20,322 trits of extra space per 31,950 bytes."""

from functools import lru_cache
from zlib import crc32

import zip_orbit as z

from ..commands import close, le, records
from ..register import syn
from . import boundary as gap
from . import counter as machine
from . import head
from . import register as regfile
from .tables import ABC, P

LETTERS = bytes(ABC) + bytes(256 - len(ABC))


def length(count):
    return regfile.L * count + 3


def size(count):
    return (
        head.first
        + P * (count - 1)
        + gap.LAST
        + len(close(gap.lastintro(), bytes(z.DIRECTORY)))
    )


def section(v, last, state, count):
    """Supply raw literals, then a boundary holding three buffered symbols."""
    _, tail = machine.tick(state, v[0])
    nxt = v + bytes([tail])
    old = bytes([last]) + v
    relay = gap.relay(nxt[-2])
    start = 0
    for j in range(count):
        width = regfile.L
        stop = start + width
        yield nxt[start + 3 : stop].translate(LETTERS)
        reg = syn(old[start:stop].translate(LETTERS))
        args = (reg, nxt[start], *nxt[stop : stop + 3], (old[start], old[stop]))
        if j == count - 1:
            part, updated = gap.terminal(*args)
        else:
            part, updated = gap.pieces(*args, relay=relay)
        assert updated == syn(nxt[start:stop].translate(LETTERS))
        yield part
        start = stop
    assert start + 3 == len(v)


@lru_cache(4)
def frame(count):
    """Tune one header for every state. Exponentiate the repeated CRC transform."""
    total = size(count)
    loc, directory = records(head.h, total)
    footer = close(gap.lastintro(), directory)
    k0, *rest = head.controls()

    def prep(patch):
        return loc + le(patch) + k0[44:], *rest

    state = machine.State(2, 0, 0, 0, 0)
    # A queue of zeros gives a reference CRC for each boundary. Only the
    # first and last pieces differ. The middle transformation can be reused.
    sample = min(count, 3)
    v = bytes(length(sample))
    parts = list(section(v, 0, state, sample))
    first = parts[0] + parts[1]
    middle = parts[2] + parts[3] if sample == 3 else b""
    last = parts[-2] + parts[-1] if sample > 1 else b""
    repeat = z.repeated_cells(max(0, count - 2), middle)
    assert total == head.tape + len(first) + max(0, count - 2) * len(middle) + len(
        last
    ) + len(footer)

    def error(patch):
        prefix = head.pre(prep(patch), state, v, 0)
        after = repeat(crc32(first, crc32(prefix)))
        return crc32(footer, crc32(last, after)) ^ z.TARGET

    patch = z.solve(error)
    return prep(patch), footer


def chunks(n, t, count):
    width = length(count)
    s, v, last = machine.phase(n, (t - 1) % n, width)
    info, footer = frame(count)
    yield head.pre(info, s, v, last)
    yield from section(v, last, s, count)
    yield footer
