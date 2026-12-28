"""A serial counter. One extraction reads one symbol and appends one symbol.

A pass has L-1 low-to-high data bits, a delimiter, and sometimes one extra
timing symbol. Each data symbol holds one bit each of the value, the comparison
constant and the remainder. See COMPACT.md for the period argument.
"""

from typing import NamedTuple

DELIM, SKIP = 8, 9
RESET, CARRY, PASS = 0, 1, 2


class State(NamedTuple):
    carry: int  # RESET writes zeros, CARRY increments, PASS copies
    same: int  # equality with the comparison constant so far
    less: int  # below the remainder so far
    delay: int  # buffer one output symbol during an extended pass
    pending: int


def tick(s, d):
    """One controller transition, independent of the DEFLATE implementation."""
    c, a, b, e, h = s
    if d == SKIP:
        return s, DELIM
    if d == DELIM:
        return State(RESET if a else CARRY, 1, 0, b, SKIP), h if e else DELIM
    x, m, r = d & 1, (d >> 1) & 1, d >> 2
    y = (0, 1 - x, x)[c] | (d & 6)
    next_c = PASS if c == CARRY and not x else c
    return State(next_c, a & (x == m), b if x == r else r, e, y), h if e else y


def width(n):
    """Smallest L >= 2 with floor(n/L) <= 2^(L-1)."""
    if not isinstance(n, int) or n < 1:
        raise ValueError("Period must be a positive integer")
    bits = max(1, (n - 1).bit_length())
    length = max(2, bits - bits.bit_length())
    while (n // length - 1).bit_length() > length - 1:
        length += 1
    return length


def locate(n, t, length):
    """Return the pass and the offset in it, without iterating through t states."""
    q, r = divmod(n, length)
    assert 0 < q <= 1 << (length - 1) and 0 <= r <= q
    if r == q:
        return divmod(t, length + 1)
    if t < length:
        return 0, t
    if t < length + r * (length + 1):
        x, j = divmod(t - length, length + 1)
        return x + 1, j
    return divmod(t - r, length)


def head(n, t, length):
    """Recover just the symbol at the head of an earlier queue."""
    if n == 1:
        return 0
    x, j = locate(n, t, length)
    if j >= length - 1:
        return DELIM if j == length - 1 else SKIP
    q, r = divmod(n, length)
    m = (q - 2) % q
    return ((x >> j) & 1) | (((m >> j) & 1) << 1) | (((r >> j) & 1) << 2)


# Spread each input byte across eight output bytes. Distinct lanes let us
# combine three bit strings with two ORs, including for million-bit periods.
_SPREAD = tuple(sum(((i >> j) & 1) << (8 * j) for j in range(8)) for i in range(256))


def digits(x, m, r, count):
    size = (count + 7) // 8
    values = (v.to_bytes(size, "little") for v in (x, m, r))
    out = bytearray(8 * size)
    for i, (a, b, c) in enumerate(zip(*values)):
        group = _SPREAD[a] | (_SPREAD[b] << 1) | (_SPREAD[c] << 2)
        out[i * 8 : i * 8 + 8] = group.to_bytes(8, "little")
    del out[count:]
    out.append(DELIM)
    return bytes(out)


def phase(n, t=0, length=None):
    """Return the controller and exactly L upcoming symbols for state t."""
    if length is None:
        length = width(n)
    if n == 1:
        return State(PASS, 0, 0, 0, 0), bytes(length)
    x, j = locate(n, t, length)
    q, r = divmod(n, length)
    m = (q - 2) % q
    delay = int((x - 1) % q < r)
    following = (x + 1) % q
    data = digits(x, m, r, length - 1)
    if delay:
        data += bytes([SKIP])

    # Recover the controller after the lower j bits, including the output
    # that would still be in its one-symbol buffer.
    bits = min(j, length - 1)
    mask = (1 << bits) - 1
    carry = RESET if x == q - 1 else (CARRY if x & mask == mask else PASS)
    pending = (
        SKIP if not bits else (data[bits - 1] & 6) | ((following >> (bits - 1)) & 1)
    )
    s = State(
        carry,
        int((x & mask) == (m & mask)),
        int((x & mask) < (r & mask)),
        delay,
        pending,
    )
    if j == length:
        s, _ = tick(s, DELIM)

    queue = data[j : j + length]
    if len(queue) < length:
        queue += digits(following, m, r, length - 1)[: length - len(queue)]
    return s, queue
