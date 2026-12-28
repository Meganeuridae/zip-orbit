# ZIP Orbit

What if unzipping a file gave you the very same ZIP, right down to the checksum? What if it took seven extractions to get back, or a million and three?

Each archive here has one member. Its bytes form the next archive. The ZIP reader does all the work using ordinary DEFLATE instructions. You only need the generator to make a starting file or jump directly to a particular state.

## Try a 196-byte quine

With Python 3.9+ and the standard library, run the following in a fresh checkout. The last command uses Info-ZIP and `cmp`.

```sh
python3 sub200.py
unzip -p stdin.zip | cmp - stdin.zip && echo 'Identical'
```

[Walk through all 196 bytes](QUINE.md) to see how a timestamp doubles as instructions and how the checksum works.

The single member has an empty name, which the ZIP specification allows for input from a stream. Use `unzip -p` or Python's `ZipFile.read("")`. Some graphical extractors require a filename. For a named member, try `python3 zip_quine.py` and look at `m.zip` (200 bytes).

## Build a compact cycle

A period of **1,000,003** fits in **5,577 bytes** per ZIP. The compact generator picks one of three layouts. For very large periods, each additional 31,950 bytes supplies 20,322 ternary digits. That works out to **0.992 bytes per bit** in the leading term. A complete 9,647,092-byte example has a period requiring 9,662,909 bits to index.

```sh
python3 compact_orbit.py 7 --full -o seven.zip
python3 compact_orbit.py 1000003 -o first.zip
python3 compact_orbit.py 1000003 --state 1000002 -o last.zip
unzip -p last.zip | cmp - first.zip && echo 'Back at the start'
```

[How the compact counter works](COMPACT.md) explains the exact period, file sizes, checksum register and practical limits. The original generator below provides a more direct view of the counter bits.

## Explore the original counter

```sh
python3 zip_orbit.py 7 -o start.zip
unzip -p start.zip > second.zip
python3 zip_orbit.py inspect second.zip
python3 zip_orbit.py verify start.zip --full
```

Open [orbit-lab.html](orbit-lab.html) locally for an interactive, offline version of this counter. [A ZIP that counts](ZIP-ORBIT.md) explains the switches, the reset signal and the CRC-32 calculation.

**Extract one level at a time.** The files stay the same size and the sequence cycles forever. Use a fresh output path for each step you want to keep. Avoid tools that recursively expand nested archives without a depth limit.

## What's here

| Generator | What it makes |
| --- | --- |
| [sub200.py](sub200.py) | The 196-byte quine and an experimental 199-byte named variant with unusual header fields |
| [zip_quine.py](zip_quine.py) | Named quines of 200 and 216 bytes |
| [zip_cycle.py](zip_cycle.py) | Two-cycles as small as 233 bytes per ZIP. Add `--write` to save them |
| [compact_orbit.py](compact_orbit.py) | The compact generator with direct access to any state. Use `--size` for a byte count |
| [zip_orbit.py](zip_orbit.py) | A counter for any positive period within ZIP32 limits, with 3,072 bytes per bit plus 5,120 fixed bytes |
| [verify_orbit.c](verify_orbit.c) | An optional independent full-cycle check using zlib |

Run `python3 -m unittest -v` to check the examples. The generators create new files exclusively. Generated archives are left out of version control. The sizes are working constructions, with no claim of minimality.
