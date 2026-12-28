#!/usr/bin/env python3
"""Build a compact ZIP of exact period n using only Python 3.9+.

    python3 compact_orbit.py 7 --full -o seven.zip
    python3 compact_orbit.py 1000003 --state 1000002 -o last.zip
    python3 compact_orbit.py '10^100' --size

The only member is go.zip. Each extraction advances the state by one.
Run with --size to choose a layout without writing or inflating any ZIP.
"""

from argparse import ArgumentParser, RawDescriptionHelpFormatter
from pathlib import Path
from typing import NamedTuple
from zlib import crc32

from compact import machine
from zip_orbit import TARGET, extract

# Sizes include the complete local header, compressed stream and directory.
SHORT_FIXED = 5203
PACKED_FIXED = 28162
PACKED_LIMIT = 19202  # Last possible back-reference at distance 32768.
FIRST_SIZE = 94042
STEP_SIZE = 31950
STEP_WIDTH = 20322
MAX_SECTIONS = 1 + (0xFFFFFFFE - FIRST_SIZE) // STEP_SIZE
SECTION_BITS = (3**STEP_WIDTH).bit_length()
MAX_BITS = MAX_SECTIONS * SECTION_BITS + 36


class Layout(NamedTuple):
    name: str
    width: int
    size: int
    sections: int = 1


def layout(n):
    """Choose the smallest supported encoding for this period."""
    w = machine.width(n)
    if SHORT_FIXED + 22 * w <= PACKED_FIXED + w:
        return Layout("short", w, SHORT_FIXED + 22 * w)
    if w <= PACKED_LIMIT:
        return Layout("packed", w, PACKED_FIXED + w)
    from compact.ternary.counter import valid

    # Even ignoring SET marks, n < 2^36 * 3^(count*STEP_WIDTH).
    # Start at a safe integer lower bound and test the exact capacity.
    count = max(1, (n.bit_length() - 36 + SECTION_BITS - 1) // SECTION_BITS)
    while count <= MAX_SECTIONS:
        length = count * STEP_WIDTH + 3
        if valid(n, length):
            return Layout(
                "ternary", length, FIRST_SIZE + (count - 1) * STEP_SIZE, count
            )
        count += 1
    raise ValueError("Period exceeds this generator's ZIP32 capacity")


def size(n):
    """Exact byte length of any state of the given period."""
    return layout(n).size


def chunks(n, state=0):
    """Yield ZIP bytes in order. The segmented layout emits one section at a time."""
    plan = layout(n)
    if not isinstance(state, int) or not 0 <= state < n:
        raise ValueError("State must be an integer between 0 and n-1")
    if plan.name == "short":
        from compact import short

        yield short.archive(n, state)
    elif plan.name == "packed":
        from compact import packed

        yield packed.archive(n, state)
    else:
        from compact import ternary

        yield from ternary.chunks(n, state, plan.sections)


def archive(n, state=0):
    """Jump directly to any state in the cycle, returning the complete ZIP."""
    return b"".join(chunks(n, state))


def verify(data, n, state=0, full=False):
    """Check the canonical start, next archive and optionally the first return."""
    if len(data) != size(n) or crc32(data) != TARGET or archive(n, state) != data:
        raise ValueError("Unexpected starting ZIP")
    current = extract(data)
    if current != archive(n, (state + 1) % n):
        raise ValueError("Extracted bytes differ from the expected next ZIP")
    if full:
        for step in range(1, n):
            if current == data:
                raise ValueError(f"Early return after {step} extractions")
            current = extract(current)
        if current != data:
            raise ValueError("No exact return after n extractions")


def parse_integer(text):
    text = text.replace("_", "")
    if "^" in text:
        base, exponent = map(int, text.split("^"))
        if base < 2 or exponent < 0 or (base.bit_length() - 1) * exponent > MAX_BITS:
            raise ValueError("Power outside the supported range")
        return pow(base, exponent)
    return int(text, 16 if text.lower().startswith("0x") else 10)


def main():
    parser = ArgumentParser(
        description=__doc__, formatter_class=RawDescriptionHelpFormatter
    )
    parser.add_argument("period", help="positive integer, e.g. 7, 0x11 or 10^100")
    parser.add_argument("--state", default="0", help="initial state, counted from zero")
    parser.add_argument(
        "-o", "--output", type=Path, help="new ZIP path, default start.zip"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--full", action="store_true", help="follow all n extractions in memory"
    )
    mode.add_argument("--size", action="store_true", help="report exact size only")
    args = parser.parse_args()
    try:
        n = parse_integer(args.period)
        t = parse_integer(args.state)
        spec = layout(n)
        if not 0 <= t < n:
            raise ValueError("State must be between 0 and n-1")
        if args.size and args.output:
            parser.error("--size does not write a file")
        print(f"{spec.name}   {spec.size:,} bytes   {spec.width:,} queue positions")
        if args.size:
            return
        path = args.output or Path("start.zip")
        if path.exists():
            raise FileExistsError(f"File already exists: {path}")
        data = archive(n, t)
        verify(data, n, t, full=args.full)
        with path.open("xb") as out:
            out.write(data)
        result = "exact first return" if args.full else "next state"
        print(f"{path}   CRC-32 {TARGET:08x}   verified {result}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
