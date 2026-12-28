"""Hide a table in the description of a literal-only dynamic Huffman block.

The 96 payload bytes describe 256 literal code lengths, three bits each.
Reserve the very last leaf of a depth-12 tree for the end-of-block marker.
The resulting block emits no data. All 256 lengths plus the marker must fill
the tree exactly. No length/distance matches are declared, even unused ones.
"""

from functools import lru_cache
from itertools import combinations

import zip_orbit as z

from .alphabet import huff

ORDER = (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12)
ALPHA = (0, 6, 7, 8, 9, 10, 11, 12)
# Three bits per precode symbol, with Huffman bit order reversed on the wire.
REVERSE = (0, 4, 2, 6, 1, 5, 3, 7)
TAIL = "111000" + "1" * 12  # length 12, no distance codes, then EOB


@lru_cache(64)
def precode(alpha):
    lengths = [3 if i in alpha else 0 for i in range(19)]
    header = "001" + z.low(0, 5) + z.low(0, 5) + z.low(9, 4)
    head = z.octets(header + "".join(z.low(lengths[x], 3) for x in ORDER))
    weights = [0 if not alpha[i] else 1 << (12 - alpha[i]) for i in REVERSE]
    return head, huff(lengths), weights


def score(payload, alpha=ALPHA):
    """Count depth-12 leaves occupied by this part of the table."""
    weights = precode(alpha)[2]
    n = int.from_bytes(payload, "little")
    return sum(weights[(n >> i) & 7] for i in range(0, len(payload) * 8, 3))


def inert(payload):
    assert len(payload) == 96 and score(payload) == 4095
    return precode(ALPHA)[0] + payload + z.align(TAIL)


@lru_cache(128)
def static(data, size=110):
    """Keep a contiguous byte string and use the spare lengths to fill the tree."""
    data += bytes(-len(data) % 3)
    room = 256 - len(data) // 3 * 8
    assert room >= 0
    # Try the normal alphabet first. Some long payloads need shorter codes.
    options = [(0,) + sizes + (12,) for sizes in combinations(range(4, 12), 6)]
    for alpha in [ALPHA] + options:
        remaining = 4095 - score(data, alpha)
        if remaining < 0:
            continue
        head, codes, _ = precode(alpha)
        fill = []
        for length in alpha[1:]:
            count, remaining = divmod(remaining, 1 << (12 - length))
            fill.extend([length] * count)
        if remaining or len(fill) > room:
            continue
        fill.extend([0] * (room - len(fill)))
        raw = data + z.octets("".join(codes[i] for i in fill))
        for blanks in range(4):
            bits = TAIL + z.BLANK * blanks
            block = (
                head + raw + (z.octets(bits) if len(bits) % 8 == 0 else z.align(bits))
            )
            try:
                return block + z.idle(size - len(block))
            except ValueError:
                continue
    raise ValueError("Cannot fit this table into the given byte budget")
