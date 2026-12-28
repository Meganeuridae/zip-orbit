"""Build two byte-for-byte ZIP quines using only the Python standard library.

Run in a fresh directory with Python 3.9+. The files are created exclusively.
The 200-byte archive has member "m". The 216-byte one has member "U.Zip".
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


def build(extension, x):
    # These 27 bits can vary without changing any match length or distance.
    name = bytes([x & 127]) + extension
    made_by = 0x0400 | ((x >> 7) & 255)
    flags = ((x >> 15) & 3) << 1 | ((x >> 17) & 1) << 11
    time_byte = (x >> 18) & 255
    padding = x >> 26

    width = 30 + len(name) + 5  # local header H and stored-block header S
    size = 2 * width + 28       # compressed size, exactly half the ZIP length
    shift = 1 if extension else 2
    end = "0000000"  # fixed Huffman end-of-block code

    # The first stored block emits H S. The next block doubles that pair,
    # copies seven bytes of its own code from the timestamp and CRC, then
    # copies S to supply the final five bytes, including the next block length.
    middle = octets(
        "010" + copy(width, width)
        + copy(7, (2 if extension else 1) * width - 11)
        + copy(5, 12 if extension else 12 + width)
        + end + "000" + low(padding, 1)
    )
    stored = middle[7:] + pack("<HH", width, width ^ 65535)
    timestamp_crc = bytes([time_byte]) + middle[:7]
    common = (pack("<HHH", 20, flags, 8) + timestamp_crc
              + pack("<IIHH", size, 2 * size, len(name), 0))
    header = b"PK\x03\x04" + common + name
    directory = b"PK\x01\x02" + pack("<H", made_by) + common + bytes(14) + name
    trailer = directory + b"PK\x05\x06" + pack(
        "<HHHHIIH", 0, 0, 1, 1, len(directory), len(header) + size, 0
    )

    # The second stored block supplies a dictionary for the final block.
    # Copy the final code itself and the first five directory bytes, reuse
    # the local header, extend its zeros, then copy the filename and end record.
    final = octets(
        "110" + copy(16, 16) + copy(25 + shift, 2 * width + 25)
        + copy(16 - shift, shift + 1) + copy(width - 16, width + 57)
        + copy(3, 1) + end
    )
    dictionary = trailer[46:-3] + final + trailer[:5]
    assert len(dictionary) == width and len(final) == 11
    return (header + stored) * 2 + middle[:7] + stored + dictionary + final + trailer


def solve(extension):
    # CRC-32 on equal-length inputs is affine over GF(2). Flip one input bit
    # at a time, then use binary Gaussian elimination to cancel the CRC error.
    def error(x):
        archive = build(extension, x)
        return crc32(archive) ^ int.from_bytes(archive[14:18], "little")

    target = error(0)
    basis = {}
    for i in range(27):
        mask = 1 << i
        delta = error(mask) ^ target
        while delta:
            bit = delta.bit_length()
            if bit not in basis:
                basis[bit] = (delta, mask)
                break
            row, changes = basis[bit]
            delta ^= row
            mask ^= changes
    x = 0
    while target:
        row, changes = basis[target.bit_length()]
        target ^= row
        x ^= changes
    return build(extension, x)


def verify(archive, member):
    with ZipFile(BytesIO(archive)) as z:
        assert z.namelist() == [member]
        info = z.getinfo(member)
        assert info.CRC == crc32(archive) == int.from_bytes(archive[14:18], "little")
        assert z.read(member) == archive
        start = 30 + len(member)
        raw = decompressobj(-15)
        assert raw.decompress(archive[start:start + info.compress_size]) == archive
        assert raw.eof and not raw.unused_data and not raw.unconsumed_tail


if __name__ == "__main__":
    for filename, member, suffix in [("m.zip", "m", b""), ("U.Zip", "U.Zip", b".Zip")]:
        data = solve(suffix)
        verify(data, member)
        with Path(filename).open("xb") as output:
            output.write(data)
        print(f"{filename}  {len(data)} bytes  CRC-32 {crc32(data):08x}")
