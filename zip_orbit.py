#!/usr/bin/env python3
"""Make ordinary one-member ZIPs of period n under extraction.

    python3 zip_orbit.py 7 -o start.zip
    python3 zip_orbit.py 1000003 --state 1000002 -o last.zip
    python3 zip_orbit.py inspect last.zip
    python3 zip_orbit.py verify start.zip --full

Python 3.9+ with only the standard library. The sole entry is go.zip.
Given 0 <= x < n, archive(n, x) inflates to archive(n, (x+1) % n).
The generator is not needed to take a step. The DEFLATE stream does the work.

Layout     4096-byte local header (including a private extra field)
           k identical-size 3072-byte bit cells, least significant first
           950 bytes of finishing instructions
           74-byte central directory and end record
Here k = max(1, (n-1).bit_length()). All the byte coordinates below are
zero-based. The construction uses ZIP32 and avoids its ZIP64 marker value.
"""

import argparse
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from struct import pack
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import crc32

HEADER = 4096
CELL = 3072
END = 1024
DIRECTORY = 74
MAX_BITS = (0xFFFFFFFE - HEADER - END) // CELL
NAME = b"go.zip"
TARGET = 0x12345678


def width(period):
    if not isinstance(period, int) or period < 1:
        raise ValueError("The period must be a positive integer")
    k = max(1, (period - 1).bit_length())
    if k > MAX_BITS:
        raise ValueError(f"The ZIP32 limit here is {MAX_BITS:,} counter bits")
    return k


def size(period):
    return HEADER + width(period) * CELL + END


# ------ Small RFC 1951 assembler --------------------------------------------
# Bit strings use transmission order. Huffman codes are sent MSB-first.
# All other integer fields, including extra bits, go LSB-first.

LENGTHS = (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31,
           35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227)
DISTANCES = (1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129,
             193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097,
             6145, 8193, 12289, 16385, 24577)


def low(value, bits):
    assert 0 <= value < (1 << bits)
    return f"{value:0{bits}b}"[::-1] if bits else ""


def octets(bits):
    assert len(bits) % 8 == 0
    return int(bits[::-1], 2).to_bytes(len(bits) // 8, "little")


def field(value, bases, group):
    i = max(i for i, base in enumerate(bases) if base <= value)
    return i, low(value - bases[i], max(0, i // group - 1))


def literal(b):
    return f"{b+48:08b}" if b < 144 else f"{b+256:09b}"


def match(length, distance):
    assert 3 <= length <= 258 and 1 <= distance <= 32768
    i, a = (28, "") if length == 258 else field(length, LENGTHS, 4)
    j, b = field(distance, DISTANCES, 2)
    code = f"{i+1:07b}" if i < 23 else f"{192+i-23:08b}"
    return code + a + f"{j:05b}" + b


def copy(length, distance):
    """Split a long back-reference into legal matches of 3 to 258 bytes."""
    bits = ""
    while length:
        part = length if length <= 258 else min(258, length - 3)
        bits += match(part, distance)
        length -= part
    return bits


def stored(n):
    return pack("<BHH", 0, n, n ^ 65535)


EMPTY = stored(0)
FIXED = "010"  # non-final block, fixed Huffman codes
EOB = "0000000"
BLANK = FIXED + EOB


def align(bits):
    # Begin an empty stored block and skip to the next byte boundary.
    bits += "000"
    return octets(bits + "0" * (-len(bits) % 8)) + EMPTY[1:]


def idle(n):
    """n bytes of valid DEFLATE instructions producing no output."""
    for i in range(4):
        lead = align(i * BLANK) if i else b""
        left = n - len(lead)
        if left >= 0 and left % 5 == 0:
            return lead + EMPTY * (left // 5)
    if n >= 13:
        return idle(6) + idle(n - 6)
    raise ValueError(f"Cannot fill a {n}-byte gap")


def block(bits, blanks=0, budget=None):
    raw = align(FIXED + bits + EOB + BLANK * blanks)
    return raw if budget is None else raw + idle(budget - len(raw))


class Writer:
    """Record compressed instructions, tracking the cursor in the output."""

    def __init__(self, start=0):
        self.pos = start
        self.bits = ""

    def take(self, source, length):
        self.bits += copy(length, self.pos - source)
        self.pos += length

    def clone_to(self, end):
        # Reuse the preceding cell's unchanged bytes. The two-byte
        # instruction prefixes between adjacent wires are too short for COPY.
        gap = end - self.pos
        if 0 < gap < 3:
            assert WORK <= self.pos and end <= PAD
            self.bits += "".join(literal(b) for b in BOARD[self.pos-WORK:end-WORK])
            self.pos = end
        else:
            self.take(self.pos - CELL, gap)

    def emit(self, blanks=0):
        result = block(self.bits, blanks)
        self.bits = ""
        return result


# ------ A one-bit switch inside an ordinary COPY instruction ----------------
# After the two-byte prefix the low seven bits of the next byte complete
# the distance field. The rest closes the block and emits nothing. These two
# patterns were chosen by varying empty blocks and their ignored padding.
# Same length + same CRC means either word can replace the other anywhere.


def solve(error, variables=32):
    """Cancel a 32-bit affine error by flipping selected input bits."""
    base = error(0)
    basis = {}
    for i in range(variables):
        mask = 1 << i
        delta = error(mask) ^ base
        while delta:
            pivot = delta.bit_length()
            if pivot not in basis:
                basis[pivot] = delta, mask
                break
            value, change = basis[pivot]
            delta ^= value
            mask ^= change
    if variables == 32 and len(basis) != 32:
        raise ArithmeticError("Unexpected CRC rank")
    x = 0
    while base:
        if base.bit_length() not in basis:
            raise ArithmeticError("No solution for these padding bits")
        value, change = basis[base.bit_length()]
        base ^= value
        x ^= change
    return x


def bit_words(x):
    """Two 17-byte layouts with 29 padding bits available between them."""
    def empty_stored(padding):
        nonlocal x
        free = low(x & ((1 << padding) - 1), padding)
        x >>= padding
        return "000" + free + "0" * 16 + "1" * 16

    zero = (low(33, 7) + EOB + empty_stored(7) +
            empty_stored(5) + empty_stored(5))
    one = (low(71, 7) + EOB + BLANK + empty_stored(5) +
           BLANK * 3 + empty_stored(7))
    return octets(zero), octets(one)


def bit_error(x):
    zero, one = bit_words(x)
    return crc32(zero) ^ crc32(one)


BIT = bit_words(solve(bit_error, 29))
WORD = 17
assert len(BIT[0]) == len(BIT[1]) == WORD and crc32(BIT[0]) == crc32(BIT[1])


def switch_prefix(length, d0, d1):
    codes = [FIXED + match(length, distance) for distance in (d0, d1)]
    assert codes[0][:16] == codes[1][:16]
    for code, token in zip(codes, BIT):
        assert code[16:] == low(token[0], 7)
    return octets(codes[0][:16])


SELECT = switch_prefix(WORD, 418, 456)
# In a scratch slot the same bit can sit behind a different prefix. Then
# both possible sources contain identical padding, so reading it is harmless.
DISCARD = {n: switch_prefix(n, 835, 911) for n in (3, 4)}

# ------ The counter circuit -------------------------------------------------
# Within a cell, from the start of that cell:
#     0..719   setup instructions in the first cell, idle elsewhere
#   720..1439  idle space, copied into the next cell's first 720 bytes
#  1440..2541  58 slots of scratch space (19 bytes per slot)
#  2542..2636  idle padding
#  2637..2655  shift one reset flag toward the low bit
#  2656..3071  reproduce a program and evaluate this bit's ten switches

START = 720
WORK = 1440
PAD = 2542
FLAG = 2639    # bit itself, immediately after its two-byte prefix
PROGRAM = 2656
PADDING = idle(19) * 5

# Number slots backwards from PAD. A switch writing to slot j reads the
# bit in slot j+22 or j+24, since 418 = 22*19 and 456 = 24*19.
# Three input bits select the gates: x (old counter), m (comparison
# constant), first (least significant cell). Each output is a whole BIT.
# 'different' means the bits seen so far disagree with the threshold.
GATES = {
    # slot: (output, selector)        # if selector=0     if selector=1
    34: ("diff_if_one", "m"),         # 1                 different
    32: ("diff_if_zero", "m"),        # different         1
    29: ("run", "first"),             # previous run      incoming flag
    28: ("carry", "first"),           # previous carry    incoming flag
    11: ("m_copy", "m"),              # 0                 1
    10: ("different", "x"),           # diff_if_zero      diff_if_one
    7:  ("no_carry_out", "x"),        # run               previous no_carry
    6:  ("new", "x"),                 # carry             previous no_carry
    4:  ("carry_out", "x"),           # 0                 carry
    3:  ("first_copy", "first"),      # 0                 1
}
INPUTS = {58: "different", 56: 1, 54: "different", 53: "flag", 52: "flag",
          51: "run", 50: "carry", 35: 1, 33: 0, 31: "no_carry",
          30: "no_carry", 27: 1, 26: 0, 25: 0, 19: 1, 17: 0}
OUT = {"run": 29, "different": 10, "carry": 4, "no_carry": 7}
CODE_INPUT = {"m": 11, "first": 3, "x": 6}
SLOTS = sorted(GATES.keys() | INPUTS.keys(), reverse=True)


def wire(j):
    return PAD - 19 * j + 2


def blank_board():
    board = bytearray(idle(19) * 58)
    # Two overlapping places from which the scratch slots can copy the same
    # 95-byte output. Twelve four-byte copies plus fourteen three-byte copies
    # produce 90 bytes. The final COPY also supplies the next SELECT prefix.
    board[-931:-665] = idle(20) + idle(19) * 9 + idle(75)
    for index, j in enumerate(SLOTS):
        off = wire(j) - WORK
        head = DISCARD[4 if index < 12 else 3]
        board[off-2:off+WORD] = head + BIT[INPUTS.get(j) == 1]
    board[-19:] = block(copy(7, CELL), budget=19)
    assert board[-835:-740] == board[-911:-816] == PADDING
    return bytes(board)


BOARD = blank_board()


def reproduce(writer, fields):
    """Copy a program, filling its ten live selectors from the new scratch bits."""
    start = writer.pos
    for j, offset in fields.items():
        writer.clone_to(start + offset)
        source = CODE_INPUT[GATES[j][1]]
        writer.take(start - PROGRAM + wire(source), WORD)
    writer.clone_to(start + CELL - PROGRAM)


def compile_program():
    # Input is one cell ahead as the reset flags travel backwards.
    # The fixed 63-byte prologue finishes the preceding cell. The remainder
    # builds this cell's work area using constants and already written wires.
    writer = Writer()
    writer.take(START - CELL, START)
    writer.take(START - 5, START)
    fields = {}
    body = b""
    for j in SLOTS:
        if j in INPUTS:
            src = INPUTS[j]
            if isinstance(src, int):
                continue  # included in the next run of invariant bytes
            writer.clone_to(wire(j))
            origin = FLAG if src == "flag" else wire(OUT[src])
            writer.take(origin - CELL, WORD)
        else:
            writer.clone_to(wire(j))
            body += writer.emit() + SELECT
            fields[j] = 63 + len(body)
            body += BIT[0]
            writer.pos += WORD  # this SELECT will emit 17 bytes
    writer.clone_to(PAD)
    body += writer.emit(blanks=1)
    prologue = Writer(PROGRAM - CELL)
    reproduce(prologue, fields)
    front = prologue.emit()
    assert len(front) == 63 and prologue.pos == 0
    return front + body + idle(CELL - PROGRAM - len(front) - len(body)), fields


TEMPLATE, FIELDS = compile_program()
assert len(TEMPLATE) == CELL - PROGRAM


@lru_cache(maxsize=256)
def evaluate(first, x, m, flag, run, carry, no_carry, different):
    """Materialize the scratch bytes left over from the preceding extraction."""
    controls = {"first": first, "x": x, "m": m}
    wires = {"flag": flag, "run": run, "carry": carry,
             "no_carry": no_carry, "different": different}
    board = bytearray(BOARD)
    slots = {}
    for j in SLOTS:
        if j in INPUTS:
            source = INPUTS[j]
            value = source if isinstance(source, int) else wires[source]
        else:
            value = slots[j + 22 + 2 * controls[GATES[j][1]]]
        slots[j] = value
        off = wire(j) - WORK
        board[off:off+WORD] = BIT[value]
    return (bytes(board), slots[6], slots[29], slots[4], slots[7], slots[10])


@lru_cache(maxsize=8)
def live_program(first, x, m):
    controls = {"first": first, "x": x, "m": m}
    result = bytearray(TEMPLATE)
    for j, p in FIELDS.items():
        result[p:p+WORD] = BIT[controls[GATES[j][1]]]
    return bytes(result)


# ------ Start and end of the self-reproducing stream ------------------------

def encode_board():
    """Greedily compress the constant scratch template for the first cell."""
    # The last 720 bytes of history are the startup code being assembled.
    # Exclude that interval as a source. TEMPLATE and idle are already known.
    prefix = TEMPLATE + idle(START) + bytes(START)
    data = prefix + BOARD
    p = len(prefix)
    bits = ""
    while p < len(data):
        best = 2
        key = data[p:p+3]
        j = data.rfind(key, 0, p+2) if len(key) == 3 else -1
        while j >= 0:
            if j < len(prefix) - START or j >= len(prefix):
                limit = min(258, len(data) - p)
                if j < len(prefix):
                    limit = min(limit, len(prefix) - START - j)
                length = min(3, limit)
                while length < limit and data[p+length] == data[j+length]:
                    length += 1
                if length > best:
                    best, where = length, j
            j = data.rfind(key, 0, j+2)
        if best >= 3:
            bits += match(best, p - where)
            p += best
        else:
            bits += literal(data[p])
            p += 1
    return bits


def starter_code():
    # The first 591 bytes were just emitted literally. Write a template,
    # then the startup code itself, then the initial scratch space.
    w = Writer(591)
    w.take(44 + FIELDS[3], WORD)
    w.take(44, len(TEMPLATE))
    w.take(584, 5)
    w.take(w.pos - 5, START - 5)
    assert w.pos == HEADER - CELL + START
    w.take(460, 5)     # stored(591)
    w.take(0, 591)
    w.take(465, 119)   # a copy of this very block
    w.take(584, 5)
    assert w.pos == HEADER - CELL + WORK
    result = block(w.bits + encode_board(), blanks=3)
    assert len(result) == 119
    return result


STARTER = starter_code()
REST = idle(START) + BOARD + PADDING + SELECT + BIT[0] + TEMPLATE
NEUTRAL = idle(START) + REST
assert len(NEUTRAL) == CELL


def opening(local, patch):
    """Return the header up to its one live bit and the first cell's startup."""
    seed = local + pack("<I", patch) + TEMPLATE + stored(591) + STARTER + EMPTY + SELECT
    launch = stored(591) + seed + STARTER + EMPTY
    header = (seed + BIT[0] + TEMPLATE + idle(START) + launch +
              BOARD + PADDING + SELECT)
    assert len(seed) == 591 and len(launch) == START
    assert len(header) == HEADER - WORD - len(TEMPLATE)
    return header, launch


def closing(directory):
    # No further cell will supply a flag. Insert the 'different' wire:
    # a zero launches the reset signal exactly k extractions before wrap.
    w = Writer(PAD)
    w.clone_to(FLAG)
    w.take(wire(10), WORD)
    reproduce(w, FIELDS)
    intro = w.emit()
    assert len(intro) == 69

    # Finish with a small DEFLATE quine. The first stored block quotes the
    # intro and its own header. Then a chain of equal-size commands changes
    # from repeating code behind the output cursor to quoting the ZIP footer.
    unit = 24

    def quote(n):
        return idle(unit - 5) + stored(unit * n)

    def repeat(n, d):
        return block(copy(unit * n, unit * d), budget=unit)

    quoted = intro + stored(len(intro) + 5)
    b = block(copy(len(quoted), len(quoted)), budget=unit)
    l0, l2, l4 = quote(0), quote(2), quote(4)
    r24, r42, r22 = repeat(2, 4), repeat(4, 2), repeat(2, 2)
    n = len(directory) + 4
    final = "110" + match(n, n) + EOB
    f = octets(final + "0" * (-len(final) % 8))
    assert len(f) == 4
    label = idle(unit - 5) + stored(n)
    tail = (quoted * 2 + b +
            l0 + l0 + l4 + b + l0 + l0 + l4 +
            r24 + l4 + l0 + l4 + r24 + l4 +
            (r24 + l4) * 3 + (r42 + l2) * 3 +
            (r22 + label) * 2 + (f + directory) * 2)
    assert len(tail) == END
    return tail


def records(k):
    """ZIP32, no data descriptor. The extra field is local to the file header."""
    total = HEADER + CELL * k + END
    compressed = total - HEADER - DIRECTORY
    common = pack("<HHHHHIIIH", 20, 0, 8, 0, 33, TARGET,
                  compressed, total, len(NAME))
    extra = HEADER - 30 - len(NAME)
    local = (b"PK\x03\x04" + common + pack("<H", extra) + NAME +
             pack("<HH", 0x4F52, extra - 4))
    central = b"PK\x01\x02" + pack("<H", 20) + common + bytes(16) + NAME
    end = b"PK\x05\x06" + pack("<HHHHIIH", 0, 0, 1, 1, len(central),
                                 HEADER + compressed, 0)
    assert len(local) == 40 and len(central + end) == DIRECTORY
    return local, central + end


# ------ One archive checksum for every state --------------------------------

def apply(columns, x):
    result = 0
    while x:
        index = x.bit_length() - 1
        result ^= columns[index]
        x ^= 1 << index
    return result


def repeated_cells(count, cell=NEUTRAL):
    """CRC transform for appending count neutral cells, by repeated squaring."""
    # Appending a fixed string maps a running CRC to matrix * CRC XOR bias.
    # This avoids generating a huge file just to find four initial bytes.
    bias = crc32(cell)
    columns = [crc32(cell, 1 << i) ^ bias for i in range(32)]
    powers = []
    while count:
        if count & 1:
            powers.append((columns, bias))
        count >>= 1
        bias ^= apply(columns, bias)
        columns = [apply(columns, col) for col in columns]

    def update(c):
        for matrix, offset in powers:
            c = apply(matrix, c) ^ offset
        return c

    return update


@lru_cache(maxsize=16)
def frame(k):
    # Any choices for the live wire values have exactly the same CRC.
    # Solve once per width, using zero in every live selector.
    local, directory = records(k)
    tail = closing(directory)
    append_cells = repeated_cells(k - 1)

    def error(patch):
        header, launch = opening(local, patch)
        c = crc32(header + BIT[0] + TEMPLATE + launch + REST)
        return crc32(tail, append_cells(c)) ^ TARGET

    patch = solve(error)
    assert error(patch) == 0
    header, launch = opening(local, patch)
    return header, launch, tail


# ------ Public interface ----------------------------------------------------

def chunks(period, state=0):
    """Yield a complete ZIP in small pieces. Any state can be generated directly."""
    k = width(period)
    if not isinstance(state, int) or not 0 <= state < period:
        raise ValueError("State must be an integer from 0 through period minus one")

    # The previous state's work space is visible in the current ZIP. Recreate
    # it in one pass. A zero flag moves one position left on each extraction.
    previous = (state - 1) % period
    threshold = (period - k - 1) % period
    header, launch, tail = frame(k)
    marker = period - 1 - state
    flag = int(previous != period - 1)
    yield header + BIT[flag] + TEMPLATE
    run = carry = no_carry = different = 0
    # Convert once so reading bit i costs O(1) even for very large periods.
    old, new, mask = (v.to_bytes((k + 7) // 8, "little")
                      for v in (previous, state, threshold))
    for i in range(k):
        byte, shift = divmod(i, 8)
        first = int(i == 0)
        x = (old[byte] >> shift) & 1
        m = (mask[byte] >> shift) & 1
        board, y, run, carry, no_carry, different = evaluate(
            first, x, m, flag, run, carry, no_carry, different)
        assert y == (new[byte] >> shift) & 1
        flag = int(i != marker)
        yield ((launch if first else idle(START)) + idle(START) +
               board + PADDING + SELECT + BIT[flag] + live_program(first, y, m))
    yield tail


def archive(period, state=0):
    """Return one ZIP as bytes. Use chunks() for very large archives."""
    return b"".join(chunks(period, state))


def extract(data):
    """One ordinary ZIP extraction in memory, including the CRC check."""
    with ZipFile(BytesIO(data)) as z:
        if z.namelist() != [NAME.decode()] or z.infolist()[0].file_size != len(data):
            raise ValueError("Expected one same-size go.zip member")
        return z.read(z.infolist()[0])


def read_bit(cell, offset):
    b = cell[offset:offset+WORD]
    if b not in BIT:
        raise ValueError("Unrecognized bit encoding")
    return int(b == BIT[1])


def identify(stream, length):
    """Read the comparison constant, counter and first reset bit from a stream."""
    k, r = divmod(length - HEADER - END, CELL)
    if r or not 1 <= k <= MAX_BITS:
        raise ValueError("Unexpected orbit archive length")
    x = bytearray((k + 7) // 8)
    m = bytearray(len(x))
    stream.seek(HEADER)
    for i in range(k):
        data = stream.read(CELL)
        if not i:
            first_flag = read_bit(data, FLAG)
        b, j = divmod(i, 8)
        x[b] |= read_bit(data, PROGRAM + FIELDS[6]) << j
        m[b] |= read_bit(data, PROGRAM + FIELDS[34]) << j
    state = int.from_bytes(x, "little")
    period = int.from_bytes(m, "little") + k + 1
    if k == 1 and state == 0 and not first_flag:
        period = 1
    if width(period) != k or state >= period:
        raise ValueError("Invalid counter or comparison constant")
    return period, state


def inspect(data):
    """Recover (period, state) and check this exact archive representation."""
    stream = BytesIO(data)
    period, state = identify(stream, len(data))
    if data != archive(period, state):
        raise ValueError("The file differs from the expected orbit state")
    return period, state


def compare(stream, period, state):
    for expected in chunks(period, state):
        if stream.read(len(expected)) != expected:
            raise ValueError("Bytes differ from the expected orbit state")
    if stream.read(1):
        raise ValueError("Unexpected trailing bytes")


def examine(path, check_next=False):
    """Verify a file, optionally checking the next state by streaming unzip."""
    with path.open("rb") as src:
        length = src.seek(0, 2)
        n, x = identify(src, length)
        src.seek(0)
        compare(src, n, x)
        if check_next:
            src.seek(0)
            with ZipFile(src) as z:
                (info,) = z.infolist()
                if (info.filename != NAME.decode() or info.file_size != length or
                        info.compress_type != ZIP_DEFLATED or info.CRC != TARGET):
                    raise ValueError("Unexpected ZIP metadata")
                with z.open(info) as member:
                    compare(member, n, (x + 1) % n)
    return n, x


def verify_cycle(data):
    """Exhaustive test, costing n extractions. Use for modest n."""
    n, start = inspect(data)
    current = data
    for step in range(1, n + 1):
        current = extract(current)
        if current != archive(n, (start + step) % n):
            raise ValueError(f"Wrong output at extraction {step}")
        if (current == data) != (step == n):
            raise ValueError(f"Wrong return time at extraction {step}")
    return n


def parse_integer(text):
    text = text.replace("_", "")
    if "^" in text:
        base, exponent = map(int, text.split("^"))
        if base < 2 or exponent < 0 or (base.bit_length()-1) * exponent > MAX_BITS:
            raise ValueError("Power outside the supported range")
        return pow(base, exponent)
    return int(text, 16 if text.lower().startswith("0x") else 10)


def display(n):
    if n.bit_length() <= 2000:
        return f"{n:,}"
    if (n & (n - 1)) == 0:
        return f"2^{n.bit_length()-1}"
    return f"0x{n:x}"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", metavar="PERIOD|inspect|verify",
                        help="positive period, e.g. 37, 10^100 or 2^256")
    parser.add_argument("file", nargs="?", type=Path, help="file to inspect or verify")
    parser.add_argument("--state", help="starting position, counted from zero")
    parser.add_argument("-o", "--output", type=Path, help="new file, default start.zip")
    parser.add_argument("--full", action="store_true",
                        help="verify all n extractions, intended for small periods")
    args = parser.parse_args()
    try:
        if args.command in ("inspect", "verify"):
            if not args.file or args.output or args.state is not None:
                parser.error("Use inspect FILE or verify FILE [--full]")
            path = args.file
            n, x = examine(path, args.command == "verify")
        else:
            if args.file:
                parser.error("Use -o FILE to choose the output path")
            n = parse_integer(args.command)
            width(n)
            x = parse_integer(args.state or "0")
            if not 0 <= x < n:
                raise ValueError("State must be between 0 and n-1")
            path = args.output or Path("start.zip")
            with path.open("xb") as f:
                for chunk in chunks(n, x):
                    f.write(chunk)
            if examine(path, True) != (n, x):
                raise ValueError("Incorrect initial state")
        print(f"{path}   {size(n):,} bytes   period {display(n)}   state {display(x)}")
        if args.command != "inspect":
            print(f"Checked go.zip -> state {display((x+1) % n)}   CRC-32 {TARGET:08x}")
        if args.full:
            verify_cycle(path.read_bytes())
            print(f"Verified all {display(n)} extractions and exact first return")
    except (ValueError, OSError, BadZipFile, ArithmeticError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
