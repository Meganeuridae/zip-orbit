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

## Why the period is exact

For `n > 1`, choose a length `L` and divide `n = Q L + R`, with `0 <= R < L`. Use the smallest `L >= 2` with `Q <= 2^(L-1)`, rounding up to a supported segment size for very long queues. This gives `1 <= Q` and `R <= Q`. For the minimum length, the last inequality follows immediately at `L = 2`. For `L >= 3`, failure at the preceding length gives `n >= (L-1)(2^(L-2)+1) >= L(L-1)`. For the segmented layout, `Q` is already much larger than the rounded length.

Each pass starts with a value `x` in the range `0 ... Q-1`. Its first `L-1` symbols each store three bits, starting with the least significant bit.

* One bit comes from `x`.
* One comes from `(Q-2) mod Q`, the value that signals a reset on the **next** pass.
* One comes from `R`, used to decide whether the **next** pass needs an extra step.

Each triple is a number from 0 through 7. Symbol 8 marks the end of the digits. Symbol 9 is an extra timing step, present exactly when `(x-1) mod Q < R`. There are exactly `R` such passes among the `Q` possible values of `x`.

The controller increments the digits with a carry, or writes zeros during the reset pass. It maintains two comparisons as it goes. If a new bit differs, that bit is more significant than all bits seen so far, so it determines the updated comparison. On a long pass, a one-symbol buffer first outputs 9 and delays the new digits by one step. This keeps the queue at a fixed length. The resulting head sequence spells the passes in order, wrapping from `Q-1` to zero.

After `QL+R` steps the controller and queue repeat. Every state also has a specific previous workspace and checksum register computed from the same cyclic sequence. A shorter return would repeat the future head sequence sooner. In a cycle the end marker after the digits of zero occurs exactly once, identifiable from the preceding `L-1` digits. Hence the cycle cannot close early. The period-one case uses a separate all-zero fixed point.

## Byte counts

Let `w` be the minimum queue length before segment rounding. The generator chooses the following layouts.

| Range | How the queue is stored | Total bytes, including ZIP headers |
| --- | --- | ---: |
| `2 <= w <= 1093` | A 22-byte instruction sequence for each additional position | `5203 + 22w` |
| `1094 <= w <= 19202` | One literal byte per additional position, plus one running checksum register | `28162 + w` |
| `w > 19202` | Groups joined by repeated DEFLATE code | `90385 + 31000s` |

Here `s = ceil((w - 5158) / 8906)` is the number of additional sections in the last layout. The actual queue length there is `5158 + 8906s`. The 32 KiB DEFLATE history limit forces a change after 19,202 positions. At that point the packed layout's last copy already reaches back 32,768 bytes.

Each additional section supplies 8,906 positions for 31,000 bytes. Since `w = log₂(n) - log₂(log₂(n)) + O(1)`, the long-run leading coefficient is **31,000 / 8,906 ≈ 3.4808 bytes per bit**. The change from 3,072 is a factor of about 883 in that coefficient. Individual file sizes include fixed overhead and rounding.

| Period | Original bytes | Compact bytes |
| --- | ---: | ---: |
| 7 | 14,336 | 5,269 |
| 1,000,003 | 66,560 | 5,577 |
| 10¹⁰⁰ | 1,028,096 | 12,353 |
| 2¹⁰⁰⁰⁰ − 1 | 30,725,120 | 38,150 |
| 2²⁰⁰⁰⁰ − 3 | 61,445,120 | 152,385 |
| 2⁸⁸⁶⁸⁵¹ − 3 | 2,724,411,392 | 3,159,385 |

This implements positive periods subject to classic ZIP32 limits. The 32-bit file sizes leave room for 138,545 sections, including the first. That is a format bound. The largest cases need substantial time and memory. The table gives exact sizes from the formulas. The last row was checked by building compact archives at selected states, including the last-to-first transition.

## How the bytes perform the work

1. **Instructions can copy instructions.** DEFLATE can output literal bytes and copy a run from earlier output. Two copy distances can select two different instructions for the next archive. The first part of the ZIP header has an extra field that serves as a dictionary and scratch area.
2. **A byte can quote itself.** The packed layouts use ten bytes that read the same forwards and backwards in binary. A carefully chosen Huffman table encodes each literal with its own eight bits. The first byte after a boundary finishes the distance of a copy, selecting one of ten programs. The rest reproduces itself one place further along the queue.
3. **A moving queue needs a checksum.** Short words have equal CRCs by design. The one-byte symbols have different CRCs, so the longer layouts maintain a 32-bit register per section. It tracks the CRC difference between that section and an equally long string of zeros. Removing the first byte, advancing by a byte and appending a byte can all be implemented with shifts and XOR. A row of copy instructions chooses between a value and its complement at each bit, implementing those XORs.
4. **The register must itself be included.** Its two representations are calibrated so the register's change cancels the queue's change in the whole ZIP. In the segmented layout the same 12-byte words appear in two byte orders. One order has equal CRCs for both alternatives. The other cancels the contribution of the appropriate register bit. The generator tunes four more bytes once per layout size to make the complete CRC-32 equal `12345678` in hexadecimal.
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
assert len(start) == 3159385
assert extract(archive(n, n-1)) == start
```

Start reading the code at [machine.py](compact/machine.py) for the queue and [compact_orbit.py](compact_orbit.py) for the interface. [short.py](compact/short.py) implements the smallest fixed overhead. [alphabet.py](compact/alphabet.py), [register.py](compact/register.py) and [packed.py](compact/packed.py) handle one-byte symbols. [segmented.py](compact/segmented.py), [head.py](compact/head.py) and [boundary.py](compact/boundary.py) extend the queue past one DEFLATE window.
