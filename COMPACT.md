# A compact ZIP counter

An orbit of period `n` is a loop of `n` distinct files. Each ZIP here holds one file called `go.zip`. Extract it once to advance one step. Extract the last one to recover the first, down to the last byte. A normal ZIP reader also checks the member's CRC-32 on every step.

```sh
python3 compact_orbit.py 37 --full -o thirty-seven.zip
python3 compact_orbit.py 1000003 -o first.zip
python3 compact_orbit.py 1000003 --state 1000002 -o last.zip
unzip -p last.zip | cmp - first.zip && echo 'Back at the start'
python3 compact_orbit.py '10^100' --size
```

A normal build checks the chosen ZIP against the next state generated independently by index. The optional `--full` follows all `n` actual extractions, rejects early returns and compares the final bytes with the starting bytes. Use it only for manageable periods. The CLI keeps the archives in memory.

## What changed

The [original counter](ZIP-ORBIT.md) has a separate set of instructions for each bit. In the compact counter, **one set of instructions processes a queue of digits**. Each extraction reads the front digit and moves a new one to the back. A full pass takes several extractions. The trick is to make those intermediate steps count as distinct states of the desired orbit.

Take `n = 37`. Use a queue of length 5 and count from 0 through 6. Seven passes of five extractions give 35. Make two of those passes one step longer. Now there are exactly 37 steps.

| Pass value | 0 | 1 | 2 | 3 | 4 | 5 | 6 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Starting state | 0 | 5 | 11 | 17 | 22 | 27 | 32 |
| Extractions | 5 | 6 | 6 | 5 | 5 | 5 | 5 |

For a direct look at this model, try the following in Python.

```python
from compact.machine import phase, tick

s, queue = phase(37)
for t in range(37):
    print(t, list(queue))
    s, new = tick(s, queue[0])
    queue = queue[1:] + bytes([new])
assert (s, queue) == phase(37)
```

## Why the period is exact in the binary layouts

For `n > 1`, choose a length `L` and divide `n = Q L + R`, with `0 <= R < L`. Use the smallest `L >= 2` with `Q <= 2^(L-1)`, for either of the two binary layouts. This gives `1 <= Q` and `R <= Q`. For the minimum length, the last inequality follows immediately at `L = 2`. For `L >= 3`, failure at the preceding length gives `n >= (L-1)(2^(L-2)+1) >= L(L-1)`.

Each pass starts with a value `x` in the range `0 ... Q-1`. Its first `L-1` symbols each store three bits, starting with the least significant bit.

* One bit comes from `x`.
* One comes from `(Q-2) mod Q`, the value that signals a reset on the **next** pass.
* One comes from `R`, used to decide whether the **next** pass needs an extra step.

Each triple is a number from 0 through 7. Symbol 8 marks the end of the digits. Symbol 9 is an extra timing step, present exactly when `(x-1) mod Q < R`. There are exactly `R` such passes among the `Q` possible values of `x`.

The controller increments the digits with a carry, or writes zeros during the reset pass. It maintains two comparisons as it goes. If a new bit differs, that bit is more significant than all bits seen so far, so it determines the updated comparison. On a long pass, a one-symbol buffer first outputs 9 and delays the new digits by one step. This keeps the queue at a fixed length. The resulting head sequence spells the passes in order, wrapping from `Q-1` to zero.

After `QL+R` steps the controller and queue repeat. Every state also has a specific previous workspace and checksum register computed from the same cyclic sequence. A shorter return would repeat the future head sequence sooner. In a cycle the end marker after the digits of zero occurs exactly once, identifiable from the preceding `L-1` digits. Hence the cycle cannot close early. The period-one case uses a separate all-zero fixed point.

## How a ternary digit saves space

Long queues count in base three. A ternary digit, or trit, has three possible values. A single symbol from 0 through 8 can hold both the current trit and the corresponding trit of the reset constant. Each queue position now handles about 1.585 bits of the pass value.

What about the remainder `R`? Because `R < L`, it has very few digits compared with a long queue. Instead of reserving space for it in every symbol, put zero, one or two copies of symbol 10 immediately before each matching digit, according to that trit of `R`. If `R = 5`, for example, its low-to-high trits are 2 and 1. The queue begins with two 10s before the first digit and one 10 before the second. There are no more 10s in that pass.

Symbol 9 ends the pass. An extended pass uses a second 9. The controller remembers its final comparisons so that reading this second marker leaves the controller unchanged. As in the binary counter, a one-symbol delay during the longer pass ensures that the output queue has the right length.

The same `QL + R` counting argument applies. There are `Q` pass values and exactly `R` extended passes. The head sequence identifies each pass by its data trits and the first end marker after them. In particular, the end of the all-zero value occurs exactly once per cycle.

## Byte counts

First compute `w`, the minimum **binary** queue length defined above. The generator uses it to choose the layout.

| Range | How the queue is stored | Total bytes, including ZIP headers |
| --- | --- | ---: |
| `2 <= w <= 1093` | A 22-byte instruction sequence for each additional position | `5203 + 22w` |
| `1094 <= w <= 19202` | One literal byte per additional position, plus one running checksum register | `28162 + w` |
| `w > 19202` | A ternary queue in `c` sections | `94042 + 31950(c-1)` |

At 19,202 positions, the packed layout's last copy already reaches back 32,768 bytes, the DEFLATE history limit. The next layout places new instructions and a checksum register in each section to stay within reach.

For the ternary layout, choose the smallest positive section count `c` satisfying all of these conditions.

1. Set `L = 20322c + 3` and divide `n = QL + R`, with `0 <= R < L`.
2. There must be at least one pass and `R <= Q`.
3. Leave one position for the end marker and one for each unary mark. This gives `p = L - 1 - sum_of_ternary_digits(R)` data trits. Require `p >= 1`, `Q <= 3^p` and `R < 3^p`.

Only logarithmically many positions in `L` are needed for the marks. As `n` grows, the leading term of the size is therefore **31,950 / (20,322 × log₂ 3) ≈ 0.99194 bytes per binary bit**. That coefficient is about 3,097 times smaller than the original 3,072. It includes every repeated section boundary. The fixed overhead and rounding to whole sections matter for individual files.

| Period | Original bytes | Compact bytes |
| --- | ---: | ---: |
| 7 | 14,336 | 5,269 |
| 1,000,003 | 66,560 | 5,577 |
| 10¹⁰⁰ | 1,028,096 | 12,353 |
| 2¹⁰⁰⁰⁰ − 1 | 30,725,120 | 38,150 |
| 2²⁰⁰⁰⁰ − 3 | 61,445,120 | 94,042 |
| 2⁸⁸⁶⁸⁵¹ − 3 | 2,724,411,392 | 956,692 |
| 6,096,603 × 3⁶⁰⁹⁶⁶⁰² | Beyond the original generator's ZIP32 limit | 9,647,092 |

This supports positive periods subject to classic ZIP32 limits. The file size fields leave room for 134,425 ternary sections, including the first. That is a format bound. The largest cases need substantial time and memory. The table gives exact sizes from the formulas. The last two rows were checked at selected states, including the last-to-first transition.

The earlier binary segmented counter remains in [compact/segmented.py](compact/segmented.py). Each additional 31,000 bytes in that version supplies 8,906 binary positions, about 3.48 bytes per bit. The default generator uses the smaller ternary design for this range.

## How the bytes perform the work

1. **Instructions can copy instructions.** DEFLATE can output literal bytes and copy a run from earlier output. Two copy distances can select two different instructions for the next archive. The first part of the ZIP header has an extra field that serves as a dictionary and scratch area.
2. **A byte can quote itself.** The packed binary layout uses ten bytes that read the same forwards and backwards in binary. The ternary version assigns eleven literal codes to the bit reversals of their respective bytes. In both layouts a literal is encoded with the same eight bits that it produces. The first byte after a boundary finishes the distance of a copy, selecting one of ten programs. The rest reproduces itself one place further along the queue.
3. **A moving queue needs a checksum.** Short words have equal CRCs by design. The one-byte symbols have different CRCs, so the longer layouts maintain a 32-bit register per section. It tracks the CRC difference between that section and an equally long string of zeros. Removing the first byte, advancing by a byte and appending a byte can all be implemented with shifts and XOR. A row of copy instructions chooses between a value and its complement at each bit, implementing those XORs.
4. **The register must itself be included.** Its two representations are calibrated so the register's change cancels the queue's change in the whole ZIP. In the ternary layout each selector is a three-byte instruction. Two additional rows of three-byte words per bit let us balance the CRC changes of the register, including its working space. The generator tunes four more bytes once per layout size to make the complete CRC-32 equal `12345678` in hexadecimal.
5. **Keep each copy within reach.** A boundary repeats the dictionary, updates a register and passes the new tail symbol toward the end of the file. Some lookup tables live inside the description of a dynamic Huffman block. The decoder reads that table and immediately reaches the end of the block, producing zero bytes. These blocks declare only literals and the end marker, for compatibility with Info-ZIP.

## Reproduce the checks

```sh
python3 -m unittest -v
cc -std=c99 -O3 verify_orbit.c -lz -o verify-orbit
./verify-orbit first.zip 1000003
```

The independent C verifier takes the starting ZIP and the expected period. It checks the raw DEFLATE stream, both checksum fields, the absence of an early return and final byte equality. It uses three archive buffers. Run the first example above to create `first.zip` before using the verifier.

For the large example, direct jumps let you check wraparound without following the entire cycle.

```python
from compact_orbit import archive, extract
n = 2**886851 - 3
start = archive(n)
assert len(start) == 956692
assert extract(archive(n, n-1)) == start
```

The last example in the table is large enough for the entire ZIP to average less than one byte per bit. Here is a direct check of the size and the two steps on either side of the starting point.

```python
from compact_orbit import archive, extract, layout

L = 6_096_603
n = L * 3**(L - 1)
assert layout(n).sections == 300
start = archive(n)
assert len(start) == 9_647_092 < (n - 1).bit_length() == 9_662_909
assert extract(archive(n, n-1)) == start
assert extract(start) == archive(n, 1)
```

## Source guide

Start reading the code at [machine.py](compact/machine.py) for the queue and [compact_orbit.py](compact_orbit.py) for the interface. [short.py](compact/short.py) implements the smallest fixed overhead. [alphabet.py](compact/alphabet.py), [register.py](compact/register.py) and [packed.py](compact/packed.py) handle one-byte symbols. The [ternary generator](compact/ternary/) extends the queue past one DEFLATE window. Its [controller](compact/ternary/counter.py) describes the model, [tables.py](compact/ternary/tables.py) assembles the custom codes and [boundary.py](compact/ternary/boundary.py) connects neighboring sections.
