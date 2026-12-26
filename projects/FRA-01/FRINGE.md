# FRA-01 · What survives half a byte?

Owner-approved extension · 26 December 2026 · [LAB-F01 register](../LAB-F01/ROADMAP.md) · [OMP mandate](../../prompts/fra-01.md) · [Replay pins](data/fringe-v1.json) · [Offline interactive demonstration](demos/FRA-01-Half-a-Byte.html)

## Explore the findings

The [interactive discovery library](discoveries/index.html) follows [STD-BDL-01](../../docs/STD-BDL-01.md). Checked runs generate a private edition and print its index path. The [reproduction guide](library/README.md) distinguishes freshly evaluated results from the pinned comparisons for the other arms.

## Run it

Use CPython 3.12 on Linux from `projects/FRA-01`. All imported algorithms are tracked in this checkout. The offline command generates its own fixtures. The two optional corpus commands use local files verified against the existing [manifest protocol](BENCHMARK.md).

```sh
python3 -B -S -m fra01 fringe --check
python3 -B -S -m unittest discover -s tests -v

# If these corpora are not cached, acquire them with the existing fetch commands first.
python3 -B -S -m fra01 fringe --known canterbury --check
python3 -B -S -m fra01 fringe --known calgary --check
```

Each invocation prints its private directory. Only a completed run has `complete.json`. Use `audit.json` for before/after code and pin identities and the private `audit.jsonl` for external sources. Compare reproducible results separately from `cost.json`, which records environment, stage CPU and elapsed time including JSON serialisation, and process-lifetime peak RSS. Energy, hardware cycles and physical I/O remain unavailable. The evidence directory contains deterministic outputs only. No raw third-party data, local paths or personal traces are needed. Open the downloaded HTML in a browser for the standalone demonstration. It recomputes the original four layouts, the Python census adds the corners control and more damage cases.

FRA1 v1, its reference decoder and the original controls at `cd51226fb177a77ececdf92e366fe0f5df672534` remain unchanged. Upgrading code changes the existing cycle's context fingerprint. Use a fresh campaign and retain old checkpoints with their original implementation.

## Questions, measurements and decisions

### How much can an address tell us?

[Code](fra01/halfbyte.py) · [All mappings, outcomes and optimisation traces](evidence/fringe/halfbyte.json)

Treat one byte as two rows of four cells in reading order. A set bit is open. A crossing connects left and right through orthogonal neighbours. The initial census weights every mask equally. A prefix is certain only when all compatible masks agree. A result of UNKNOWN is an honest refusal to guess. It differs from an undetected flip.

| View or baseline at four bits | Certain crossings out of 256 |
| --- | ---: |
| First four raw cells | 16 |
| Best fixed subset | 144 |
| Best adaptive decision tree | 192 |
| Grouped by crossing | 240 |
| Joint layout after swaps | 240 |

A four-bit prefix holds 16 possible maps. Of 41 crossings and 215 non-crossings, only 2 + 13 complete groups can be certified. The rest contain 9 yes and 7 no cases. This proves the 240 bound under the stated bijection. Counting analogous whole groups bounds any categorical query. The joint code certifies 192 counts and 176 complete (crossing, count) answers at four bits. All 256 original maps still require distinct codes. Compare 25 classes of corner connectivity at six bits using the corners layout in the evidence.

The search scored 17,280 count orders in a constrained family. It accepted 280 swaps within equal answer classes. Directed one-bit cell damage fell from 7,352 to 5,384 over 2,048 trials. At the original-mask level, 241 improved and 7 worsened. The top-left query's four-bit coverage fell from 96 to 32. Every nonempty flip subset and corresponding known-erasure pattern is checked by weight. Single flips change 248 crossings and 860 counts versus 304 and 2,048 on raw maps. No layout corrects silent flips. The raw layout changes only one cell per flip. Minimising the crossing boundary under uniform one-bit flips agrees with [Harper's inequality](https://yuvalfilmus.cs.technion.ac.il/Manuscripts/Harper.pdf).

For one uniform batch, progressive crossing answers cost 65 byte-padded payload bytes under shared state. Four bits followed by ambiguous suffixes cost 136. A sender computing just the crossing bitmap uses **32** bytes. Plain maps use 256. A lookup implementation costs another 256 bytes per direction for a nontrivial layout, before framing. The answer bitmap wins if it is the only desired product. Test the price of retaining multiple capabilities.

### Does this extend to numerical pairs?

[Signed ranking, inverse and minimax implementation](fra01/terrain.py) · [All lengths, threshold counts, terrain trials](evidence/fringe/terrain.json)

Rank all 65,536 ordered byte pairs by signed, nonwrapping difference, breaking ties by first byte. Eight bits settle whether b > a in 65,280 cases versus 61,440 for interleaved MSBs and 256 for raw a first. Nine settle all signs. Each of 512 thresholds (including the two constants) at 17 prefix lengths meets its whole-group bound. A directed one-bit change alters the sign predicate in 67,328 of 1,048,576 ranked cases versus 130,560 raw. The worst absolute difference error increases from 128 to 255. Protect sign, magnitude and individual samples as separate contracts.

### Eight fringe hypotheses

| Hypothesis | Bounded result and next discriminating test |
| --- | --- |
| 1. Send the mountain passes first | A synthetic 24×24 grid with 16 terminals reduced to 28 nodes and 27 edges. All 34,816 terminal-pair threshold answers per case matched flood fill. The model costs 259 B for the whole forest, 316 B for a direct table, 692 B for the grid and 944 B for the two local forests with their seam. Rejoining and reducing returns to 259 B. A missing column leaves 15,232 pair-levels uncertain. Test seam and exterior-path costs. This supports static connectivity only, with no raster, routing-safety or flood prediction claim. |
| 2. Use equivalent equations for repair | [Recovery experiments](fra01/recovery.py) used 16 identity IDs to carry a parity relation across three constant 64-byte records. All 768 tested known single-record erasures were repaired with a 41-byte packet and trusted shared profile. Normalising the packet then assuming the profile survived gave **765 wrong repairs**. A one-byte profile tag equals the price of explicit XOR here. Three seeds and XOR alone cost four bytes given fixed geometry. Reject unsafe inference. Test independently protected profiles and corrupted survivors. |
| 3. Make the index a repair equation | A 20-bit sum answers an exact 64×64 byte-tile mean and repairs any one known missing byte given the other 4,095. Repair alone costs eight parity bits. At 224 packed bytes, line sums fixed 64 entire erased rows and 4,096 tested substitutions. Four missing rectangle corners have an ambiguity witness. Compare independently placed checks and equal-cost parity on correlated losses. |
| 4. Learn what an operation cannot see | [Invariance results](evidence/fringe/invariants.json) cover all 241 programs × 197 distinct input transformations × four observations, each checked on all 256 bytes. On a 2×2 generated fixture the actual LAB-001 scalar query passed hidden and visible mutation controls. A missing common offset leaves one gradient field and 228 means. Check independent offsets and clipping before skipping any work. |
| 5. Use a compressor to discover mathematics | The deterministic optimiser records every accepted swap, rejected/tied counts, gross gains, costs and unintended regressions. Each successful learning job now also records a bounded metamorphic experiment, isolated from selection. Require a new family for a generalisation claim. |
| 6. Infer structure from an unknown stream | In each eligible file, choose among 13 strides on a first 4 KiB window. Check equal-byte matches on the next disjoint 4 KiB against stride one. Five of nine eligible Canterbury files and eight of fourteen Calgary files improved. One Calgary prediction regressed by 166 matches. These are structural hints only. Test shuffled and deliberately interleaved controls. |
| 7. Improve an old archive with new mathematics | All atlas maps are checked against the standalone decoder. Canonicalising an ID changed 27 wire outputs on a constant probe while preserving all 241 decoded answers. Preserve old evaluators and metadata. A measured speedup on unchanged archived packets remains open. |
| 8. Distribute observations by independence | All 8,388,608 positioned cyclic adjacent pairs recovered the 32,768 odd-step generated sequences. Every even-only observation had two admissible sources despite containing 128 bytes. The 15-bit representation uses all its codes. Test loss of model identity, positions or one exception. |

[All recovery outcomes and counterexamples](evidence/fringe/recovery.json) · [Transfer and reuse](../LAB-F01/TRANSFER.md)

### Compile the same observations for different purposes

[Compiler and stride screen](fra01/purpose.py) · [Synthetic](evidence/fringe/purpose-synthetic.json) · [Canterbury](evidence/fringe/purpose-canterbury.json) · [Calgary](evidence/fringe/purpose-calgary.json)

Use two independent arms. A prefix table derived from a fixed bijection gives exact logical read lengths on **uncompressed** codes. A second arm applies this same bijection before ordinary FRA1, reverses it after decode and verifies the original bytes. A prefix of a compressed packet does not provide the mask guarantee. The two arms share semantics without sharing a performance claim.

| Suite | Raw bytes | Crossing known at 4 bits | Original FRA1 | Remapped FRA1 | Extra bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| 12 synthetic cases | 37,503 | 35,728 | 18,765 | 33,808 | 15,043 |
| Canterbury | 2,810,784 | 2,678,744 | 2,398,057 | 2,398,437 | 380 |
| Calgary | 3,141,622 | 2,911,607 | 2,760,891 | 2,761,337 | 446 |

Each file includes FRA1 framing. The remapped arm already loses before paying for signalling or the shared 256-byte inverse. The same fax accounts for 282 extra bytes in each historical suite. Remove it before aggregating across suites. Do not interpret ordinary text bytes as actual terrain. These files are regression controls. **Reject unconditional remapping for compression.** Keep the earlier-answer view as a separate candidate. Use meaningful task labels and physical read measurements next.

### Integer-first arithmetic

[Exact integer pilot](fra01/integer.py) · [Measurements](evidence/fringe/integer.json)

Every finite binary32 value equals an integer times 2^-149. Decode the sign, exponent and fraction using integers and remove a common power of two per block. Preserve negative zero, infinities and all NaN words as raw escapes. A five-byte header, escape bitmap and byte-aligned signed coefficients make the reference cost explicit. The inverse rejects nonrepresentable values. Validity masks, units and coordinate semantics remain independent.

The quarter-step fixture used 293 versus 1,024 raw bytes. The nine-word extremes used 167 versus 36. The 2,048-word exponent screen used 71,662 versus 8,192. The full finite range may need 278 signed bits on one common lattice. This is a storage reference, not an IEEE operation emulator. Rounding after every source operation differs from computing the exact result and rounding once. Bound intermediate width, quotient/remainder, ties, saturation and modular arithmetic separately. Use an unmodified fallback whenever needed.

[Ozaki Scheme II on Intel Arc](https://arxiv.org/abs/2610.26945) and [the CPU study](https://arxiv.org/abs/2609.27831) motivate a separate measured experiment for dense products. They do not establish acceleration on other hardware or guarantee the bits of a particular legacy evaluator. Use a checked integer oracle, preserved original semantics and measured costs before selecting any accelerated target.

## Automation and replay contract

The new [sweep adapter](fra01/invariants.py) takes pure named observations and changes, records first counterexamples by identity, and distinguishes required invariance, required sensitivity and exploration. It compares canonical JSON observations directly. The exhaustive program search applies the transform **before** the program and observation. An early implementation instead transformed answer labels, changing 550 of 964 lists. The corrected census has an independent per-value oracle in [the tests](tests/test_fringe.py). Preserve this failure as a lesson in operation ordering.

Report distributions of earliest exact answers, equivalence classes, estimated transfer, each damage weight, worst cases, per-query trade-offs, accepted rewrite deltas, failures, timing and limits. Use the original [benchmark protocol](BENCHMARK.md) for full codec cost. A logical prefix is neither a physical disk read nor elapsed time. When measuring energy, include the observation boundary and uncertainty. Leave unverifiable figures null. See the [next bounded campaign](../../prompts/fra-01.md) for powered hardware, error envelopes, holdouts and costed comparisons.
