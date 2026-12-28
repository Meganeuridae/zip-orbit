"""A dynamic DEFLATE block whose data bytes also encode themselves.

The ten bytes are bit palindromes. With fixed eight-bit literal codes
0..253, they survive the reversal between Huffman and byte order. The first
byte instead supplies the high bits of a distance, selecting a dictionary row.
"""

from zip_orbit import BLANK, DISTANCES, LENGTHS, field, low, octets

ABC = bytes([0, 24, 36, 60, 90, 102, 126, 153, 165, 189])


def huff(seq):
    symbols = sorted((n, i) for i, n in enumerate(seq) if n)
    last = code = 0
    lut = {}
    for n, i in symbols:
        code <<= n - last
        lut[i] = f"{code:0{n}b}"
        code += 1
        last = n
    return lut


def dyn(size, group=24, skew=0, offset=0):
    i, p = field(size, LENGTHS, 4) if size < 258 else (28, "")
    number = 257 + i
    perm = (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1)
    seq = [0] * 19
    for b in (16, 17, 18, 0, 8, 1):
        seq[b] = {16: 1, 1: 3, 17: 4, 18: 4}.get(b, 3)
    cl = huff(seq)

    def zeros(n):
        if n <= 2:
            return cl[0] * n
        if n <= 10:
            return cl[17] + low(n - 3, 3)
        return cl[18] + low(n - 11, 7)

    base = (
        "001"
        + low(number - 256, 5)
        + low(group, 5)
        + low(len(perm) - 4, 4)
        + "".join(low(seq[j], 3) for j in perm)
    )
    rest = zeros(2) + cl[8] + zeros(i) + cl[8] + zeros(group) + cl[1]
    k = group // 2 - 1
    prefix = "11111111" + p + "0" + low(skew, k - 8)
    options = []
    for a in range(6):
        for b in range(10):
            run = cl[8] * (2 + b * 6) + (cl[16] + "11") * (42 - b)
            s = BLANK * a + base + run + rest + prefix
            if (len(s) + offset) % 8 == 0:
                options.append(s)
    if not options:
        raise ValueError("alignment")
    s = min(options, key=len)
    return s, DISTANCES[group] + skew, 1 << (k - 8)


def dynamic(size, group=24, skew=0):
    s, a, b = dyn(size, group, skew)
    return octets(s), a, b
