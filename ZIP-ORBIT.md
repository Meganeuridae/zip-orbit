# A ZIP that counts

Pick a positive integer `n`. This construction gives you one ZIP with a single file named `go.zip` inside it. Extracting that file advances the counter once. After exactly `n` extractions, you get a byte-for-byte copy of the starting archive.

The count happens inside ordinary DEFLATE. The Python program builds the first ZIP and can jump to any state. You can leave it closed for every extraction.

## Try it with seven states

Open `orbit-lab.html` in a current browser. Choose **7**, then **Jump to the reset signal**. You land on 4. Press **Unzip once** three times and watch the highlighted signal move as the counter goes through 5, 6 and 0. **Save ZIP** downloads the exact bytes of the current state. Everything works offline.

If you're using a file manager, extract into a fresh folder each time. Each member has the same name, so you can preserve the preceding state by keeping the files in different folders.

With Python 3.9 or later, you can create, inspect and test the same files. These commands use only the standard library and write a new file without overwriting an existing one.

```sh
python3 zip_orbit.py 7 -o start.zip
python3 zip_orbit.py inspect start.zip
python3 zip_orbit.py verify start.zip --full
```

To check one real extraction with Info-ZIP, run the following in a fresh directory.

```sh
unzip -p start.zip > second.zip
python3 zip_orbit.py inspect second.zip
```

Now try a much longer period. These commands generate the first and last states directly. The last command prints a confirmation if extracting the last ZIP recovers every byte of the first one.

```sh
python3 zip_orbit.py 1000003 -o first.zip
python3 zip_orbit.py 1000003 --state 1000002 -o last.zip
unzip -p last.zip | cmp - first.zip && echo "Back at the start"
```

For a googol of states, run `python3 zip_orbit.py '10^100' -o huge-period.zip`. The usual build includes a one-step check. Only use `--full` if you actually want to wait for all `n` extractions.

## Why the size grows logarithmically

A position from 0 through `n−1` fits in `k = ceil(log₂ n)` bits. The period-one case uses a single bit as well. One 3,072-byte group of DEFLATE instructions handles each bit. Each group also carries one bit of the comparison constant, one reset flag and a fixed amount of working space.

| Part | Bytes |
| --- | ---: |
| ZIP local header, including an extra field that holds starting data | 4,096 |
| One group per binary digit | 3,072 × k |
| Last DEFLATE instructions | 950 |
| Central directory and end record | 74 |
| **Entire ZIP** | **5,120 + 3,072 × k** |

For example, 7 positions take 14 KiB, 1,000,003 positions take 65 KiB, and a googol takes 1,004 KiB. Every state of a given cycle has the same length. The byte count increases by 3 KiB when you go from `2^k` to `2^k + 1`.

This growth rate is optimal in order. If a fixed-length file has `L` bytes, there are at most `256^L` possible byte strings. To represent `n` distinct states you need at least `log₂(n)/8` bytes. Even allowing shorter files gives fewer than `256^(L+1)` strings in total. The constants in this particular implementation leave room for improvement.

The physical format has finite size fields. This generator uses classic ZIP32, supporting up to 1,398,099 counter bits, or any positive period through `2^1398099`. The bound describes how the construction scales within that range. Large files also need sufficient memory or storage. The Python writer can stream large archives in pieces.

## How a copy makes a decision

A DEFLATE decoder can emit literal bytes or copy bytes from the output it has already written. There is no general-purpose arithmetic instruction. The important observation is that the bytes specifying a copy distance are themselves part of the next ZIP.

Two 17-byte sequences represent a zero and a one. In the active part of the stream, the same two-byte prefix followed by either sequence decodes as one of these operations.

| Bit | Instruction | Effect |
| --- | --- | --- |
| 0 | `COPY(17, 418)` | Copy the 17 bytes starting 418 bytes back |
| 1 | `COPY(17, 456)` | Copy the 17 bytes starting 456 bytes back |

The two sources hold the possible answers. As an example, putting a one at the first source and a zero at the second source flips the bit. Putting a zero at the first source and the previous carry at the second computes a logical AND.

The program places these values in 19-byte slots. Since 418 equals 22 slots and 456 equals 24 slots, the decoder can select an earlier answer simply by looking back 22 or 24 slots. Working bits have a different prefix when encountered as input. That prefix chooses between two copies of identical padding, so consuming the old working space causes no further state changes.

## Incrementing and resetting

The decoder handles the least significant bit first. Consider the ordinary operation of adding one to a binary number. A zero becomes one and absorbs a carry. A one becomes zero and passes a carry to the next place.

The ZIP carries two signals for this calculation. Call them `C` for carry and `D` for no carry. A third bit `R` permits counting. At the start of an ordinary increment they are `C=1, D=0, R=1`. At a reset they are all zero. The bit group makes the following selections.

| Old bit | New bit | Next C | Next D |
| --- | --- | --- | --- |
| 0 | C | 0 | R |
| 1 | D | C | D |

When counting, C and D stay opposite and these choices implement addition by one. When resetting, C and D both remain zero, so every output bit is zero. The first bit group takes its starting values from the reset flag. Every subsequent group takes them from its predecessor.

### The problem of knowing when to reset

The decoder has a timing problem. It must produce the lowest bit before it has seen all the high bits. It would be too late to discover at the very end that this extraction should have reset the entire number.

The solution is **advance warning**. Compare the current counter to `q = n−k−1` during the same pass. This number is fixed for the whole orbit. A running bit records whether any digit so far differs from the corresponding digit of q. If there was no difference, the decoder puts a reset marker in the highest slot of the next file.

Each extraction shifts the marker one slot toward the lowest bit. At that end it triggers a reset. The stream is arranged so it can read a flag in the next group before it finishes writing the previous group. Each DEFLATE copy still reads only older output bytes.

With seven states, k is three and q is three. The three positions below run from high bit to low bit. A dot is an ordinary flag and a star is the reset marker.

| State | Counter | Markers | What the next extraction does |
| ---: | --- | --- | --- |
| 0 | 000 | `...` | Count to 1 |
| 1 | 001 | `...` | Count to 2 |
| 2 | 010 | `...` | Count to 3 |
| 3 | 011 | `...` | Count to 4 and insert the marker |
| 4 | 100 | `*..` | Count to 5 and shift |
| 5 | 101 | `.*.` | Count to 6 and shift |
| 6 | 110 | `..*` | Reset to 0 |

### Proof of exact period

Number the flag slots 0 through `k−1` starting at the low bit. In state `x`, slot `i` is marked exactly when `x = n−1−i`. Internally a marked flag has value zero.

* Slot 0 therefore requests a reset exactly at `x = n−1`. The next value is `y = (x+1) mod n`.
* For each `i < k−1`, the new flag at i is the old flag at `i+1`. It is marked when `x = n−2−i`, exactly when `y = n−1−i`.
* The new flag at `k−1` is marked when `x = n−k−1`, exactly when `y = n−k`. At wraparound no marker remains. For `n=1` the comparison constant is taken modulo 1 and the single flag always requests reset.

This preserves the flag rule inductively. Each new file includes the working bytes from the preceding calculation. The generator initializes those bytes using the cyclic predecessor `(x−1) mod n`, even at state zero. The constants reproduce themselves, the instructions receive the new selector bits, and the working bytes are uniquely determined by the preceding state. This makes the entire archive return at step n. Earlier return is impossible because distinct counter values occupy distinct bit positions in the code.

## Why the CRC stays valid

The two 17-byte words are distinct yet have identical CRC-32. They complete a DEFLATE instruction and then use empty blocks with different ignored padding. The code derives them in `bit_words` using binary linear algebra over 29 choices of padding bit. The encodings are

```text
0   21 00 54 00 00 ff ff f8 00 00 ff ff 28 00 00 ff ff
1   47 80 00 d8 00 00 ff ff 02 08 20 00 02 00 00 ff ff
```

For equal-length words, the difference in CRC when substituting one for another is independent of the bytes before them. Appending an identical suffix carries a zero difference forward as zero. All changing bits in the ZIP, including the working space, use these complete words. Consequently every archive of a given width has the same checksum.

The generator also tunes four bytes of the header's extra field, reproduced by the opening instructions, to set the whole-file CRC-32 to `12345678` in hexadecimal. Both ZIP checksum fields store that value. The 32 adjustable bits have full rank, which the generator checks. Adding more cells appends a common suffix to the changes produced by those bits. Advancing a CRC difference across a fixed length is invertible, so this preserves the rank. The work depends on the bit width rather than the number of states. CRC equality alone would be poor evidence of identical archives, so the tests compare the actual bytes.

## Finding the parts in the source

* `zip_orbit.py` contains the assembler, generator, inspector and verifier. `GATES` and `INPUTS` describe one bit. `compile_program` encodes the actual switches. `evaluate` reconstructs the work bytes for a direct jump to any position.
* Each bit group starts at byte `4096 + 3072*i`. The word at relative offset 2983 stores the current bit, 2778 stores the comparison bit, and 2639 stores its flag. All offsets start at zero. The first byte of each word is hexadecimal `21` for zero or `47` for one.
* The launch sequence puts a template in the local ZIP extra field. The next groups reuse nearby pieces of the preceding output, so even a file larger than DEFLATE's 32 KiB history window works. The ending finishes the high bit, quotes its own instructions and reproduces the ZIP directory.
* `python3 -m unittest -v test_zip_orbit.py` checks all 256 local switch input combinations using the actual compressed instructions, whole small cycles, larger periods, reset boundaries, file sizes and CRCs.

The [DEFLATE specification](https://www.rfc-editor.org/rfc/rfc1951) describes stored blocks in section 3.2.4, length and distance pairs in 3.2.5, and fixed Huffman codes in 3.2.6. The [ZIP format specification](https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT) describes the local header, directory and extra fields in section 4.

## Reproducing the million-step check

The sample of period 1,000,003 is small enough to follow exhaustively. An independent C verifier reads the raw DEFLATE data with zlib, checks both CRC fields, reads the actual counter and flag bits at each step, and compares the final file against the starting bytes. It keeps just three archive buffers. With a C compiler and zlib development headers, run the following commands in a fresh directory containing the source files.

```sh
python3 zip_orbit.py 1000003 -o prime.zip
cc -O3 -std=c99 verify_orbit.c -lz -o verify-orbit
./verify-orbit prime.zip 1000003
```

The test starts at state zero. The Python generator also supports starting at any other state. The generator and the browser tool produced identical sample files. The complete million-step test passed. For the googol-period example, selected transitions and the final return were checked directly.
