"""One ternary digit at a time, with extra symbols for the small remainder.

Data symbols 0..8 carry the current trit and a comparison trit. SET encodes
a nonzero trit of R in unary. The end marker can be repeated for an extra
tick, saving a twelfth symbol and its entire lookup table.
"""

from functools import lru_cache

from ..machine import State, locate

END, SET = 9, 10


def raw(c, d):
    x = d % 3
    return d if d >= 9 else d - x + (0, (x + 1) % 3, x)[c]


def lt(b, d):
    """Update the running less-than comparison, including unary SET marks."""
    if d == END:
        return 6 + (b & 1)
    if b >= 6:
        b = 0
    if d == SET:
        return (b + 2) % 6
    x, r = d % 3, b // 2
    return int(x < r) if x != r else b & 1


def tick(s, d):
    c, a, b, e, h = s
    t = raw(c, d)
    if d == END:
        # Retain the final comparisons in tagged states so a second END
        # leaves the controller unchanged.
        c, a, e1 = 1 - a % 2, 2 + a % 2, b % 2
    else:
        e1 = e
        if d < 9:
            if c == 1 and d % 3 != 2:
                c = 2
            a = int(a != 0 and d % 3 == d // 3)
    return State(c, a, lt(b, d), e1, t), h if e else t


def trits(n):
    while n:
        n, t = divmod(n, 3)
        yield t


def valid(n, length):
    q, r = divmod(n, length)
    p = length - 1 - sum(trits(r))
    if p < 1 or q < 1 or r > q:
        return False
    return max(q, r + 1) <= power(p)


@lru_cache(40)
def power(p):
    return 3**p


# One division gives six trits. Recursively split long integers into halves to
# avoid a full-width division for every individual trit.
_UNPACK = tuple(bytes((x // 3**i) % 3 for i in range(6)) for x in range(729))


def base3(value, count):
    if not value:
        return bytes(count)
    if count > 240 and value == power(count) - 1:
        return b"\x02" * count
    if count > 240 and value == power(count) - 2:
        return b"\x01" + b"\x02" * (count - 1)
    if value < 729 and count >= 6:
        return _UNPACK[value] + bytes(count - 6)
    if count <= 240:
        out = bytearray()
        while value:
            value, low = divmod(value, 729)
            out.extend(_UNPACK[low])
        return bytes(out[:count]).ljust(count, b"\0")
    split = count // 2
    high, low = divmod(value, power(split))
    return base3(low, split) + base3(high, count - split)


@lru_cache(3)
def threshold(q, p):
    return base3((q - 2) % q, p).translate(
        bytes(i * 3 if i < 3 else 0 for i in range(256))
    )


def following(data, q, x):
    """Increment just the trits of x. Preserve the SETs and threshold trits."""
    new = bytearray(data)
    if x == q - 1:
        return data.translate(bytes(i - i % 3 if i < 9 else i for i in range(256)))
    for i, d in enumerate(data):
        if d == SET:
            continue
        if d % 3 != 2:
            new[i] += 1
            break
        new[i] -= 2
    return bytes(new)


def controller(q, x, r, j, data, delay):
    s = State(int(x != q - 1), 2 + int(x == q - 1), 6 + delay, delay, END)
    # Process the short part containing all SET marks, plus one data digit.
    first = min(j, len(tuple(trits(r))) + sum(trits(r)) + 1, len(data) - 1)
    for d in data[:first]:
        s, _ = tick(s, d)
    stop = min(j, len(data) - 1)
    if stop > first:
        # The remaining comparison trits of R are zero. Scan in bulk.
        tail = data[first:stop]
        c, a, b, e, _ = s
        if c == 1 and tail[:-1].translate(None, bytes([2, 5, 8])):
            c = 2
        pending = raw(c, tail[-1])
        if c == 1 and tail[-1] % 3 != 2:
            c = 2
        if a and tail.translate(None, bytes([0, 4, 8])):
            a = 0
        if b and tail.translate(None, bytes([0, 3, 6])):
            b = 0
        s = State(c, a, b, e, pending)
    if j == len(data):
        s, _ = tick(s, END)
    return s


def phase(n, t, length):
    """Return the controller, queue and preceding head symbol in one pass."""
    if n == 1:
        return State(2, 0, 0, 0, 0), bytes(length), 0
    x, j = locate(n, t, length)
    q, r = divmod(n, length)
    p = length - 1 - sum(trits(r))
    delay = int((x - 1) % q < r)
    # Sum trits in separate byte lanes. Each sum is at most eight.
    mask = threshold(q, p)
    if x == 0:
        digits = mask
    else:
        digits = (
            int.from_bytes(mask, "little") + int.from_bytes(base3(x, p), "little")
        ).to_bytes(p, "little")
    marked = bytearray()
    i = 0
    for d in trits(r):
        marked.extend(bytes([SET]) * d)
        marked.append(digits[i])
        i += 1
    data = bytes(marked) + digits[i:] + bytes([END])
    assert len(data) == length
    state = controller(q, x, r, j, data, delay)
    queue = data[j:]
    if j and delay:
        queue += bytes([END])
    if len(queue) < length:
        queue += following(data, q, x)[: length - len(queue)]
    return state, queue, data[j - 1] if j else END
