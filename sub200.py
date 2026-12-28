"""Build two ZIP quines in a fresh directory with Python 3.9+.

stdin.zip is 196 bytes. It uses the empty filename for streams described
in PKWARE APPNOTE 4.4.17.1. Read its member with unzip -p or ZipFile.read('').

equals.zip is 199 bytes. Its member is named "=". It is an experimental
construction with a noncanonical DOS time (minute 63) and unused flag bits
8 and 10 set. Both checksums and both DEFLATE streams are exact.
"""
from io import BytesIO
from pathlib import Path
from struct import pack
from zipfile import ZipFile
from zlib import crc32, decompressobj


# Write strings of bits in transmission order. DEFLATE transmits the Huffman
# codes high bit first and the other fields, including extra bits, low bit first.
def low(value, width):
    assert 0 <= value < (1 << width)
    return format(value, f"0{width}b")[::-1] if width else ""


def octets(bits):
    assert len(bits) % 8 == 0
    return int(bits[::-1], 2).to_bytes(len(bits) // 8, "little")


def code(value, bases, group):
    index = max(i for i, base in enumerate(bases) if base <= value)
    width = max(0, index // group - 1)
    return index, low(value - bases[index], width)


def copy(length, distance):
    """One RFC 1951 fixed-code match, limited to the ranges used here."""
    i, n = code(length, (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17,
                         19, 23, 27, 31, 35), 4)
    j, d = code(distance, (1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49,
                           65, 97), 2)
    return f"{i + 1:07b}" + n + f"{j:05b}" + d


def build(named, x):
    """Set the variable bits in each fixed layout from the integer x."""
    end = "0000000"  # fixed Huffman end-of-block code
    if named:
        name = b"="
        # The stored block omits the last FF of its own header. The fixed
        # block supplies that byte as a literal, then copies the other 35.
        middle = octets("010" + "111111111" + copy(35, 36) + copy(7, 25)
                        + copy(6, 48) + end + "000")
        time_crc = middle[:7] + bytes([x & 255])
        spare = bytes([(x >> 8) & 255])
        made_by = 0x0403
        needed = 20 | (((x >> 16) & 3) << 8)
        flags = ((x >> 18) & 1) << 8 | ((x >> 19) & 1) << 10
        last = (copy(15, 15) + copy(27, 96) + copy(15, 2)
                + copy(19, 91) + copy(4, 1))
    else:
        name = b""
        # With no filename the first 35 bytes fit exactly. The last
        # three bits of the next stored-block header are padding here.
        middle = octets("010" + copy(35, 35) + copy(7, 24) + copy(5, 12)
                        + end + "000" + low(x & 7, 3))
        time_crc = bytes([(x >> 3) & 255]) + middle[:7]
        spare = bytes([(x >> 11) & 255])
        made_by = 0x0400 | ((x >> 19) & 255)
        needed = 20
        flags = 0
        last = (copy(16, 16) + copy(27, 95) + copy(14, 1)
                + copy(18, 91) + copy(4, 1))

    # The final fixed block emits itself, then the ZIP directory and trailer.
    final = octets("110" + last + end + "0" * (not named))
    stored = middle[-1:] + pack("<HH", 35, 65535 - 35)
    n = len(name)
    common = (pack("<HHH", needed, flags, 8) + time_crc
              + pack("<IIHH", 98 + n, 196 + 3 * n, n, 0))
    header = b"PK\x03\x04" + common + name
    directory = b"PK\x01\x02" + pack("<H", made_by) + common + bytes(14) + name
    tail = directory + b"PK\x05\x06" + pack(
        "<HHHHIIH", 0, 0, 1, 1, len(directory), 128 + 2 * n, 0
    )

    # The second stored block is a 35-byte dictionary. It gives the last
    # block access to its own instructions and both ends of the directory.
    dictionary = spare + tail[46:-4] + final + tail[:5-n]
    assert len(dictionary) == 35 and len(final) == 11
    return (header + stored + (header + stored)[:35] + middle
            + stored[1:] + dictionary + final + tail)


def solve(named):
    # The CRC error is affine in the variable bits for each layout. Compute
    # one column per bit and reduce the error using binary Gaussian elimination.
    def error(x):
        data = build(named, x)
        return crc32(data) ^ int.from_bytes(data[14:18], "little")

    base = error(0)
    basis = {}
    for i in range(20 if named else 27):
        mask = 1 << i
        delta = error(mask) ^ base
        while delta:
            bit = delta.bit_length()
            if bit not in basis:
                basis[bit] = (delta, mask)
                break
            row, changes = basis[bit]
            delta ^= row
            mask ^= changes

    x = 0
    while base:
        row, changes = basis[base.bit_length()]
        base ^= row
        x ^= changes
    return build(named, x)


def verify(data, member):
    """Check both CRC fields and both ZIP and raw DEFLATE extraction."""
    offset = int.from_bytes(data[-6:-2], "little")
    assert data[offset:offset+4] == b"PK\x01\x02"
    assert data[14:18] == data[offset+16:offset+20] == pack("<I", crc32(data))
    start = 30 + len(member)
    raw = decompressobj(-15)
    assert raw.decompress(data[start:offset]) == data
    assert raw.eof and not raw.unused_data and not raw.unconsumed_tail
    with ZipFile(BytesIO(data)) as z:
        assert z.namelist() == [member]
        assert z.read(member) == data


if __name__ == "__main__":
    for path, member in [("stdin.zip", ""), ("equals.zip", "=")]:
        data = solve(bool(member))
        verify(data, member)
        with Path(path).open("xb") as f:
            f.write(data)
        print(f"{path}  {len(data)} bytes  CRC-32 {crc32(data):08x}")
