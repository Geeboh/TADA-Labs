# FRA-01 byte atlas, version 1

[Dataset](data/atlas.json) · [Generator](fra01/atlas.py) · [Independent checks](tests/test_atlas.py)

**Seven of the fifteen primitives suffice to reach every byte from zero in at most five steps.** There are 67 such minimum sets. No subset can achieve this in four steps. With eleven steps available, just increment and multiplication by three suffice. These are exact statements about a fixed set of byte operations, one starting point and a unit cost per operation.

For example, the byte 42 has 20 shortest derivations. The recorded witness starts at zero, adds one, XORs with 85 to obtain 84 and rotates right by one. This path is three operations long. Representing it on disk may cost *more* than the original byte. The compression experiment asks whether a common predictor across many bytes repays its selection and residual costs.

## Reproduce and inspect

Run from `projects/FRA-01` using Python 3.12. The generator needs no model, network, external data or installed packages. Replay compares in memory and leaves the tracked file intact.

```sh
python3 -B -m unittest discover -s tests -p test_atlas.py -v
python3 -B - <<'PY'
from pathlib import Path
from fra01 import atlas
if atlas.serialize() != Path("data/atlas.json").read_bytes():
    raise SystemExit("atlas differs")
print(atlas.dataset()["values"][42])
print(atlas.minimal_bases(5)[0])
print(atlas.tables()[1][255])  # byte 255 under increment
PY
```

The dataset is generated entirely from the definitions below. It is 65,001 bytes of UTF-8 JSON with LF endings. Its SHA-256 is `873d4ce0ce91b735e203e4ca9687f9461e45a6bfd8d6e92f2166774956bc0ac6`. The additional digest in `summary.maps_sha256` covers the concatenation of all 241 tables in ID order, each in ascending input order. All experiments use unsigned bytes with arithmetic reduced modulo 256. Logical shifts discard bits outside the byte.

## Experiment 1 · Whole transformations

The grammar admits the empty program, 15 single operations and all 225 ordered pairs, including repeats. Program 0 is the identity. For primitive IDs `a` and `b` from 1 to 15, program `16 + 15*(a-1) + (b-1)` computes `b(a(x))`. ID order is part of the codec contract. Changing any mapping requires a new version and compatibility tests.

| ID | Operation on byte x | Inverse ID |
| --- | --- | --- |
| 1, 2 | Add one, subtract one | 2, 1 |
| 3 | Complement all bits | 3 |
| 4, 5 | Rotate one bit left, right | 5, 4 |
| 6, 7 | Gray code `x ^ (x >> 1)`, inverse Gray code | 7, 6 |
| 8 | XOR with `0x80` | 8 |
| 9 | Exchange the two nibbles | 9 |
| 10 | Reverse the eight bits | 10 |
| 11, 12 | Multiply by 3, multiply by 171 | 12, 11 |
| 13, 14 | `x ^ (x << 1)`, inverse of that map | 14, 13 |
| 15 | XOR with `0x55` | 15 |

The two inverse Gray operations successively XOR the current byte with itself shifted by 1, 2 and 4 places in the corresponding direction.

All 61,696 input/program combinations were evaluated. There are 197 distinct permutations and 44 redundant programs. For instance, program 17 increments then decrements and has the same table as program 0. Equal outputs at a single byte do not justify replacing one predictor with another. The generator compares all 256 entries to establish each alias.

Each `programs[id]` row includes the following fields.

| Field | Interpretation |
| --- | --- |
| `id`, `ops` | Stable program number and primitive sequence in execution order. The operation count is the length of this list. |
| `first`, `inverse` | Earliest equal map and earliest inverse, using length then numeric ID to break ties. |
| `cycles`, `order` | Pairs of cycle length and count, then their lengths' least common multiple. Applying the map this many times gives identity. |
| `gf2` | For affine maps only, an offset followed by eight binary matrix columns as bytes. XOR the offset with each column whose input bit is one, starting with the least significant bit. This reconstruction was checked on all 256 inputs. |

Exactly 99 distinct maps admit this affine representation over GF(2). The atlas derives the matrix from the images of zero and the eight unit vectors. It rejects the representation if any predicted output differs. Whether these matrices reduce actual compute or storage cost remains open.

## Experiment 2 · Individual values

The graph has 256 vertices and 3,840 labelled directed edges. Each primitive contributes one outgoing edge per vertex. Here operations may be reused beyond pairs. A breadth-first traversal from zero, expanding primitive IDs in ascending order, records one lexicographically first shortest `path` per value and the number of shortest labelled sequences in `ways`. There are 1, 4, 18, 79, 148 and 6 bytes at distances 0 through 5 respectively.

Each `values[x]` also records the unsigned value, eight binary digits, population count, prime factors with multiplicity, and the smallest byte obtainable by bit rotations and reflection (`bracelet`). Zero has no prime decomposition and uses JSON null. One uses an empty product. The 30 bracelet classes preserve orientation ambiguity, so the representative alone cannot restore the byte. The `images` count and `fixed_by` ID list refer to the **197 distinct bounded programs** in experiment 1.

## Experiment 3 · Exact basis search

| Maximum steps | Subsets covering all 256 bytes | Minimum primitive count | Tied minima | One minimum set of IDs |
| ---: | ---: | ---: | ---: | --- |
| 0–4 | 0 | — | — | — |
| 5 | 4,907 | 7 | 67 | 1, 2, 5, 7, 8, 9, 12 |
| 6 | 19,135 | 5 | 62 | 2, 7, 8, 9, 11 |
| 7 | 26,766 | 4 | 44 | 1, 3, 6, 11 |
| 8 | 29,697 | 3 | 5 | 2, 7, 11 |
| 9 | 30,778 | 3 | 51 | 2, 6, 8 |
| 10 | 31,217 | 3 | 126 | 1, 2, 5 |
| 11 | 31,403 | 2 | 4 | 1, 11 |

All 32,768 subsets, including the empty one, are examined simultaneously. For each vertex, a bit set records which subsets reach it. Initially every subset reaches zero alone. For each labelled edge, propagate the source's set intersected with all subsets enabling that label. Keep prior reachability and collect updates in a separate layer so each pass adds at most one step. Intersect the sets across all 256 vertices to find covering subsets. This recurrence considers every allowed last edge. A second implementation independently searches each subset using ordinary sets and checks counts and all minimum ties at every depth.

The JSON `basis` rows store feasible budgets, coverage counts, ties and the first minimum example in ascending subset-mask order. Call `atlas.minimal_bases(steps)` to recover every tied solution for any budget from 0 through 11. These minima concern reachability from zero. They give no guarantee about retaining a whole permutation, prediction quality, energy or bit rate. Extending the grammar or changing the cost model opens a new experiment.
