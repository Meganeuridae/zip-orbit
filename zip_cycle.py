"""ZIP two-cycles in ordinary DEFLATE, requiring only Python 3.9+.

Run 'python3 zip_cycle.py' in a fresh directory. Add '--write' to write
the examples. No files are extracted to disk by the verification code.

    A.zip -> B.zip -> A.zip        two different names and CRCs
    X.zip -> Y.zip -> X.zip        one 18-byte section changes
    fixed-X.zip and fixed-Y.zip    the same construction with two slots swapped
    short-X.zip <-> short-Y.zip    a slightly smaller version

Except for A and B, the examples use the empty member name permitted for
standard input in APPNOTE 4.4.17.1. Read those with unzip -p or ZipFile.read("").
The compressed instructions below are specific to these exact layouts.
"""

from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path
from struct import pack
from zipfile import ZipFile
from zlib import crc32, decompressobj


def little(value, width):
    """Bits in the order DEFLATE sends ordinary integers."""
    assert 0 <= value < (1 << width)
    return format(value, f"0{width}b")[::-1] if width else ""


def octets(bits):
    assert len(bits) % 8 == 0
    return int(bits[::-1], 2).to_bytes(len(bits) // 8, "little")


def symbol(value, bases, group):
    i = max(i for i, base in enumerate(bases) if base <= value)
    extra = max(0, i // group - 1)
    return i, little(value - bases[i], extra)


def copy(length, distance):
    """A fixed-Huffman length/distance pair. Only the needed codes are listed."""
    a, extra_len = symbol(length, (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15,
                                  17, 19, 23, 27, 31, 35), 4)
    b, extra_dist = symbol(distance, (1, 2, 3, 4, 5, 7, 9, 13, 17, 25,
                                     33, 49, 65, 97, 129, 193), 2)
    # RFC 1951 sends the actual Huffman codes high bit first.
    return f"{a + 1:07b}" + extra_len + f"{b:05b}" + extra_dist


def block(copies, padding=0, final=True):
    bits = ("110" if final else "010")
    bits += "".join(copy(n, d) for n, d in copies)
    bits += "0000000"  # end-of-block symbol
    if not final:
        bits += "000"  # the next stored block begins here
    return octets(bits + little(padding, -len(bits) % 8))


def stored(length, first_byte):
    return first_byte + pack("<HH", length, 65535 - length)


def records(name, compressed_size, time_byte, middle, creator, flags=0):
    """ZIP wrapper for one member. Both archives of a pair have the same size."""
    total = 98 + 2 * len(name) + compressed_size
    # Stash seven bytes of the middle block in the timestamp and the CRC.
    common = (pack("<HHH", 20, flags, 8) + bytes([time_byte]) + middle[:7]
              + pack("<IIHH", compressed_size, total, len(name), 0))
    header = b"PK\x03\x04" + common + name
    directory = b"PK\x01\x02" + pack("<H", creator) + common + bytes(14) + name
    end = b"PK\x05\x06" + pack("<HHHHIIH", 0, 0, 1, 1, len(directory),
                                  len(header) + compressed_size, 0)
    return header, directory + end


def named(bits):
    """297 bytes per file. The first stored block reverses the header order."""
    ma = block([(40, 80), (7, 29), (5, 12)], final=False)
    mb = block([(40, 80), (7, 29), (5, 52)], final=False)
    assert ma[-1:] == mb[-1:]
    s = stored(80, ma[-1:])
    a, tail_a = records(b"B.zip", 189, 0, ma, 45)
    b, tail_b = records(b"A.zip", 189, bits & 255, mb, (bits >> 8) & 255)
    a += s
    b += s
    fa = block([(18, 24), (24, 226), (16, 1), (5, 128), (22, 109)], 1)
    fb = block([(18, 64), (24, 226), (16, 1), (5, 64), (22, 109)])
    # Literal data shared by both archives. Each final instruction stream
    # fetches the other stream and the other member name from this table.
    table = bytearray(80)
    table[:4] = pack("<I", bits >> 16)
    table[10:15] = b"A.zip"
    table[16:34] = fa + tail_a[:6]
    table[34:56] = tail_a[-22:]
    table[56:74] = fb + tail_b[:6]
    table[74:79] = b"B.zip"
    return (a + b + a + ma + s[1:] + table + fa + tail_a,
            b + a + b + mb + s[1:] + table + fb + tail_b)


def streams(bits, short=False):
    """A shared prefix with two possible endings. The first copy selects one."""
    length = 53 if short else 54
    middle = block([(35, 35), (7, length - 11), (5, length - 23)],
                   bits & 1, final=False)
    s = stored(length, middle[-1:])
    flags = ((bits >> 1) & 3) << 1 | ((bits >> 3) & 1) << 11
    time_byte = (bits >> 4) & 255
    bits >>= 12
    if short:
        made_x = 0x0400 | (bits & 255)
        bits >>= 8
    else:
        made_x = bits & 65535
        bits >>= 16
    made_y = bits & 65535
    bits >>= 16
    pad_x, pad_y, spare = bits & 15, (bits >> 4) & 3, bits >> 6
    n = 29 + 2 * length
    h, tx = records(b"", n, time_byte, middle, made_x, flags)
    _, ty = records(b"", n, time_byte, middle, made_y, flags)
    if short:
        fx = block([(18, 19), (26, 167), (14, 4), (17, 111), (5, 32)], pad_x)
        fy = block([(17, 36), (23, 132), (18, 2), (17, 111), (5, 35)], pad_y)
        table = tx[46:-5] + fx + tx[:5] + fy + ty[:6] + bytes([spare])
    else:
        # The first 155 output bytes are complete when this block runs.
        # X copies bytes 136..153 (Y). Y copies bytes 101..118 (X).
        fx = block([(18, 19), (24, 134), (16, 2), (17, 94), (5, 27)], pad_x)
        fy = block([(18, 54), (26, 169), (14, 7), (17, 94), (5, 22)], pad_y)
        table = fx + tx[:6] + tx[46:-5] + fy + ty[:6] + bytes([spare])
    assert len(table) == length and len(fx) == len(fy) == 12
    first = h + s
    prefix = first + (first * 2)[:length] + middle + s[1:] + table
    return prefix + fx + tx, prefix + fy + ty


def solve(build, width):
    """Solve the two crossed CRC equations together as a 64-bit error vector."""
    def error(bits):
        a, b = build(bits)
        mismatch_a = int.from_bytes(a[14:18], "little") ^ crc32(b)
        mismatch_b = int.from_bytes(b[14:18], "little") ^ crc32(a)
        return (mismatch_a << 32) | mismatch_b

    # At fixed length these errors are affine in the chosen bits. Each
    # single-bit experiment gives a column of a binary linear system.
    base = error(0)
    basis = {}
    free = []
    for i in range(width):
        mask = 1 << i
        delta = error(mask) ^ base
        while delta:
            pivot = delta.bit_length()
            if pivot not in basis:
                basis[pivot] = (delta, mask)
                break
            row, changes = basis[pivot]
            delta ^= row
            mask ^= changes
        if not delta:
            # This combination of bits has no net effect on either CRC error.
            free.append(mask)
    bits = 0
    while base:
        row, changes = basis[base.bit_length()]
        base ^= row
        bits ^= changes
    # Of the equivalent solutions, pick one with ordinary ZIP version
    # numbers and registered host-system codes in both directories.
    def sensible_version(archive):
        directory = int.from_bytes(archive[-6:-2], "little")
        version, system = archive[directory+4:directory+6]
        return 20 <= version <= 63 and system <= 19

    for i in range(1 << len(free)):
        if i:
            bits ^= free[(i & -i).bit_length() - 1]
        pair = build(bits)
        if all(sensible_version(p) for p in pair):
            assert error(bits) == 0
            return pair
    raise ValueError("No compatible pair of version fields")


def swap_slots(data):
    """Exchange the two literal 18-byte recipes in one 235-byte archive."""
    assert len(data) == 235
    x, y = data[101:119], data[136:154]
    assert x != y and crc32(x) == crc32(y)
    return data[:101] + y + data[119:136] + x + data[154:]


def verify(archive, target, name):
    """Check the CRC fields, ZIP extraction and the bare DEFLATE stream."""
    directory = int.from_bytes(archive[-6:-2], "little")
    assert archive[directory:directory+4] == b"PK\x01\x02"
    assert archive[14:18] == archive[directory+16:directory+20] == pack("<I", crc32(target))
    with ZipFile(BytesIO(archive)) as z:
        assert z.namelist() == [name]
        assert z.testzip() is None and z.read(name) == target
    raw = decompressobj(-15)
    assert raw.decompress(archive[30+len(name):directory]) == target
    assert raw.eof and not raw.unused_data and not raw.unconsumed_tail


def examples():
    result = {}
    for label, size, pair in [
        (("A.zip", "B.zip"), 297, solve(named, 48)),
        (("X.zip", "Y.zip"), 235, solve(streams, 58)),
        (("short-X.zip", "short-Y.zip"), 233, solve(lambda x: streams(x, True), 50)),
    ]:
        a, b = pair
        assert len(a) == len(b) == size and a != b
        verify(a, b, label[1] if size == 297 else "")
        verify(b, a, label[0] if size == 297 else "")
        result.update(zip(label, pair))
    x, y = result["X.zip"], result["Y.zip"]
    assert x[:155] == y[:155] and x[173:] == y[173:]
    for label in ("X.zip", "Y.zip"):
        fixed = swap_slots(result[label])
        verify(fixed, fixed, "")
        result["fixed-" + label] = fixed
    return result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="create ZIP files in the current directory")
    args = parser.parse_args()
    for filename, archive in examples().items():
        print(f"{filename:14s} {len(archive)} bytes    CRC-32 {crc32(archive):08x}")
        if args.write:
            with Path(filename).open("xb") as f:
                f.write(archive)
