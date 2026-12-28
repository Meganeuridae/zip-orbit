# How a 196-byte ZIP unzips into itself

A **quine** reproduces its own bytes. In this case the program doing the running is an ordinary ZIP extractor. Ask for the one file inside `stdin.zip` and you get all 196 bytes of `stdin.zip` back, including the checksum.

Run `python3 sub200.py` in a fresh directory with a copy of the script. You can check the result without installing anything else.

```python
from pathlib import Path
from zipfile import ZipFile
from zlib import crc32

original = Path("stdin.zip").read_bytes()
with ZipFile("stdin.zip") as archive:
    extracted = archive.read("")
    assert archive.namelist() == [""]
    assert archive.getinfo("").CRC == crc32(extracted) == 0x06CC1C54
assert extracted == original
```

## First, find the 98 bytes that do the work

A ZIP file is a container. In this example it has four parts. The positions below count from zero and include both ends of each range.

| Positions | Bytes | What's there |
| --- | ---: | --- |
| 0–29 | 30 | Local header. It says how to decompress the file, what size to expect and which checksum to check. |
| 30–127 | 98 | DEFLATE instructions. These are the only bytes that the decompressor reads. |
| 128–173 | 46 | Central directory. It describes the member a second time and gives the location of its header. |
| 174–195 | 22 | End record. It tells a ZIP reader where to find the directory. |

Most ZIPs put a filename after the header and again in the directory. This one uses the zero-length name allowed for a stream in section 4.4.17.1 of the [ZIP specification](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT). That's why we read it with `archive.read("")` or `unzip -p`. For a regular filename see the 200-byte version in [zip_quine.py](zip_quine.py).

## Two instructions are enough

A *stored block* says “take the next few bytes of input exactly as they are.” Its five-byte header here contains a length and a second copy of that length with every bit flipped.

A *match* says “go back a certain distance in the output you have written so far and copy a certain number of bytes.” For example, `COPY(5, 12)` copies five bytes beginning twelve bytes back. A distance of one repeats the most recent byte. This works because each new output byte is immediately available to copy again.

The DEFLATE stream alternates between stored blocks and blocks of matches. Watch how the **output** positions grow.

| Output | Operation | Where the bytes come from |
| --- | --- | --- |
| 0–34 | Store 35 | Input 35–69, a literal copy of the file header and the first stored block's own five-byte header |
| 35–69 | `COPY(35, 35)` | Output 0–34. This reproduces the literal copy itself. |
| 70–76 | `COPY(7, 24)` | Output 46–52, hidden in the date, time and CRC fields |
| 77–81 | `COPY(5, 12)` | Output 65–69, another copy of that same stored-block header |
| 82–116 | Store 35 | Input 82–116, a small table for the final instructions |
| 117–132 | `COPY(16, 16)` | Output 101–116, the last instructions and the start of the directory |
| 133–159 | `COPY(27, 95)` | Output 38–64, reusing fields common to the header and directory |
| 160–173 | `COPY(14, 1)` | Fourteen more zero bytes |
| 174–191 | `COPY(18, 91)` | Output 83–100, most of the end record |
| 192–195 | `COPY(4, 1)` | The last four zeros |

The first stored block puts the opening bytes within reach. One copy then covers the cost of storing them literally. The second stored block does the same job for the ending. The most delicate part is the seven bytes in between.

## The seven-byte coincidence

Look at the bytes beginning at position 11 in the local header. Then look at the start of the block of matches at position 70.

```text
11    22 42 09 54 1c cc 06
70    22 42 09 54 1c cc 06
```

The first three bytes are part of a valid timestamp, 2 October 1984 at 04:17:48. The next four hold the member CRC-32. ZIP uses the low byte first, so `54 1c cc 06` represents `06cc1c54`. The same seven bytes at position 70 encode almost the entire block of three matches. Its last bits share byte 77 with the next stored block, whose unused alignment bits let the two encodings fit together.

## Why the checksum is real

The extractor checks the CRC-32 of the file it produces. Here that file includes its own checksum, twice in the outer ZIP metadata and again in the literal data. Changing a field can change the very checksum you need.

[The generator](sub200.py) fixes the instruction layout and varies 27 bits in padding, one time byte, a spare byte of the second table and the creator version. It measures how each individual change affects the difference between the computed and recorded CRCs. At a fixed length these effects combine by exclusive OR. Binary Gaussian elimination finds a combination that cancels the difference. This particular layout has a solution. There is no guarantee that any choice of 27 bits will work.

The generator checks the raw compressed stream, both ZIP checksum fields and the entire extracted byte string. The 196-byte result is a working upper bound. Whether a smaller construction exists is open here.

## From one file to two

[zip_cycle.py](zip_cycle.py) puts two possible endings in a shared table. In the 235-byte example, the first 155 output bytes are already in place when the last block starts. X copies 18 bytes from position 136, choosing Y's ending. Y copies 18 bytes from position 101, choosing X's ending. Swapping the two table entries turns each archive into a fixed point.

For an ordinary named pair, try the following. Each side is 297 bytes and has a different checksum. The checksum recorded in A must match B, and the one recorded in B must match A.

```sh
python3 zip_cycle.py --write
unzip -p A.zip | cmp - B.zip && echo 'A produces B'
unzip -p B.zip | cmp - A.zip && echo 'B produces A'
```

For larger periods the [serial counter](COMPACT.md) avoids storing a separate ending for every state.
