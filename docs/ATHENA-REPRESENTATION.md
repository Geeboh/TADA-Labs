# When does a new number system pay for itself?

**FRA-01 and LAB-F01 · 28 December 2026 · Synthetic research edition 1**

[Try the experiments offline](representation/v1/index.html) · [Structural evidence](representation/v1/evidence.json) · [Prior art and next controls](REPRESENTATION-FRONTIERS.md) · [Operations](ATHENA-RESEARCH.md) · [Continuation](../prompts/athena-representation.md)

An address is useful when its **next value is cheap to predict**, or when its ordering lets a reader skip work. A short-looking digit string alone is weak evidence. In this experiment a De Bruijn predictor saved 148 bytes against incrementing the previous byte. An encoder using the actual overlap saved a further 521 bytes over the cycle. Both examined exactly the same five streams.

The strongest lead for real storage is to measure **when the best representation changes**. A range spanning 124 to 131 needs only three residual bits after subtracting 124, yet can vary every bit of a byte. Conversely, a block using only 3, 7, 131 and 135 varies two bit planes while spanning a wide range. The two controls reverse the outcome. A local choice needs a selector, an exact decoder and an access budget.

## What ran

The [next-phase agenda](../athena/next_phase.py) includes the atlas alongside CE, UKR, ER and RA, with possible handoffs to ASI. The [managed director](ATHENA-RESEARCH.md#fra-01-representation-experiments) uses the 20 initial outcomes to schedule bounded follow-ups and keeps those measurements separate from this edition. Every topic below labelled **Pilot** has a real kernel and an ABBA comparison. **Related** means a facet of another comparison is available. **Open** is a specific follow-up, without a scheduled implementation. The inventory reads all 61 local package keys here. They do not allocate lab or IDEA identifiers or change earlier approvals. NUM organises the previously unnumbered unconventional-number questions.

The historical [FRA-01 register](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/FRA-01/ROADMAP.md) already covers primitive enumeration, whole-map aliases, rotation/reflection orbits, signed pair ordering, a compressor, residual coding and local learning. The [48 LAB-F01 directions](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/LAB-F01/ROADMAP.md) already include query views, secondary meaning, lost observations, algebraic optimisation and retroactive evaluation. The [negative FRX comparison](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/FRA-01/evidence/residual-code-comparison-v1.md) is a precedent for rejecting a promising single-family gain. These studies use separate frames and leave FRA1 and the old vectors intact. The directorate integration baseline is main [3438164](https://github.com/Geeboh/TADA-Labs/commit/343816412521e2f81f75e98ff238ede43c0fd656).

A is the control, B the alternative. Each result compares **one** primary cost with the same verified answer. The first 17 rows use bytes. The other three name their own units. Do not sum results across rows. Some deliberately force a bad mode to expose its expansion. No host telemetry, third-party corpus or parent data enters this edition.

| Topic | Control → alternative | A | B | What changed and where it fails |
| --- | --- | ---: | ---: | --- |
| [BIT-02](representation/v1/BIT-02.html) | Byte → arbitrary bit copies | 4,523 | 3,469 | Seven shifted copies saved 154 each. Already aligned cost 24 more. Noise tied. |
| [BIT-03](representation/v1/BIT-03.html) | Frame of reference → invariant planes | 413 | 397 | Scattered values saved 94. Crossing the carry lost 78. |
| [BIT-04](representation/v1/BIT-04.html) | Raw → transform or literal tags | 131,083 | 137,466 | Only 4,824 of 65,536 ordered pairs hit. There were 2,776 tied hits. |
| [BIT-06](representation/v1/BIT-06.html) | Raw or zlib → also local alphabet and its zlib composition | 16,033 | 11,049 | All savings came from shuffled blocks. The second layer was never selected. |
| [BIT-13](representation/v1/BIT-13.html) | Frozen starter bank → one trained addition | 192 | 78 | Second differences won on one quadratic test block. Three other blocks tied. |
| [RAD-01](representation/v1/RAD-01.html) | Raw → fixed digit slots | 67,320 | 118,584 | Four bases tied, 251 expanded. The 255 packets encode the same byte census once each. |
| [RAD-02](representation/v1/RAD-02.html) | Binary options → signed radix options | 19,904 | 20,510 | Across 127 scales, 51 lowered cost, 65 raised it, 11 tied. Totals also include two controls. |
| [RAD-03](representation/v1/RAD-03.html) | Independent fields → mixed ranks | 1,005 | 879 | One mixed schema saved 126. Binary cardinalities and a singleton tied. |
| [RAD-08](representation/v1/RAD-08.html) | Raw masks → weight plus rank | 256 | 315 | Four weight bits per mask erased the advantage of many small ranks. |
| [RAD-14](representation/v1/RAD-14.html) | Best of six modes → also explicit local alphabet | 18,095 | 8,418 | The table beat the bank at 122 of 127 scales. A 256-symbol table would cost 521 instead of 264. |
| [NUM-01](representation/v1/NUM-01.html) | Cartesian → fixed quater-imaginary slots | 256 | 320 | Half the grid needs a fractional slot. Fixed formatting charges every point. |
| [NUM-03](representation/v1/NUM-03.html) | Discrete step → tangent and exact residual | 12 | 12 | Raw zlib residual streams only. All errors changed from zero to one, still constant. |
| [CON-02](representation/v1/CON-02.html) | Literals → independent constant addresses | 1,060 | 1,441 | A hit takes 11 bits and a miss 9. Neither beats 8 here. |
| [CON-05](representation/v1/CON-05.html) | Literal → shared stride or literal | 511 | 263 | Four planted generators won. A near miss and two unrelated controls tied. |
| [CON-08](representation/v1/CON-08.html) | Increment → cyclic successor | 1,102 | 954 | Cycle helped overlapping windows, hurt a ramp. |
| [CON-09](representation/v1/CON-09.html) | Direct overlap → same cyclic successor | 433 | 954 | One new bit suffices on a one-bit slide. |
| [CON-12](representation/v1/CON-12.html) | Exact stride → allow one correction | 336 | 276 | The single planted near miss went from 73 to 13. Two changed endpoints triggered fallback. |
| [BIT-11](representation/v1/BIT-11.html) | Contiguous → separated invalid byte codes | 1,884 | 1,840 | Undetected single flips of 1,944. Four-bit detection regressed. |
| [NUM-02](representation/v1/NUM-02.html) | Numeric → low-bit-first order | 1,536 | 1,536 | Logical page visits. Residue queries and prefix queries exchanged costs. |
| [RAD-09](representation/v1/RAD-09.html) | Dense Morton → Gaussian radix order | 443 | 410 | Cold 16-byte block visits. At 64 bytes, 295 → 314. |

## Four calculations worth carrying forward

1. **Bit phase has a break-even point.** For these templates let p be the fraction shifted among non-noise copies. Expected savings per such block are 154p − 24(1−p). The bit-only choice first wins above 24/178, about 13.48%, ignoring any new policy cost. A more demanding competitor sends one shift per block, then uses aligned copies. Intermittent slips are the discriminating fixture.
2. **There is an exact detection ceiling.** Five trits use 243 valid bytes. If the other 13 are all invalid, each borders at most eight valid neighbours at distance one. The number of flagged directed flips cannot exceed 104. Choose 13 truth tables of affine Boolean functions on three inputs. Each distinct pair differs in four or eight places, so the bound is achieved simultaneously at distances 1, 2 and 3, with 104, 364 and 728 flags. At distance four the count falls from 900 to 766 of 17,010. A valid received code can still be wrong. Reserving these codes for escapes instead changes the contract. A lookup table, if deployed, is a separate shared cost.
3. **An implicit dictionary still has an address bill.** For a specified n-bit word in fair independent bits, waiting time depends on self-overlap. For instance a run of n zeros has mean completion time 2^(n+1)−2, not exactly 2^n. No statistical assumption about π is needed here. Using 1,024 fractional bits gives 1,017 overlapping eight-bit windows. π, e, √2 and φ missed 2, 5, 6 and 4 values respectively. Even a complete 256-entry cyclic dictionary needs eight fixed address bits. A shared generator must explain multiple symbols to earn its parameters.
4. **Order can dominate the alphabet.** For the 127 three-value scales, permuting samples preserves every histogram. On the periodic blocks, direct zlib cost 2,921 bytes against 8,128 for forced alphabet packing. After shuffling, the totals changed to 13,112 and 8,128. Forcing zlib after alphabet packing cost 3,428 and 9,491 respectively. The gain from the enlarged selector says nothing about a benefit from recursion. Compare a run model and a context coder next.

## Experiment register

Read the final column as a falsification test. Any wider scope needs a new fixture identity. Current lab order and the [approved coordination programmes](ATHENA-NEXT-PHASE.md) are preserved.

### Bit-level structures and reusable transforms

| Key | Question | Stage | Existing work and next test |
| --- | --- | --- | --- |
| BIT-01 | What belongs to a byte orbit? | Related | FRA-01D/E. BIT-04 recovers 36 rotation, 30 rotation/reflection, 20 rotation/complement and 18 full classes. Include member and inverse costs before claiming savings. |
| BIT-02 | Are arbitrary bit offsets useful? | Pilot | FRA-01G/M, ASI-04. Vary slip frequency and length. Compete with one phase per block, content-defined chunks and shortest-path parses at fixed RAM. |
| BIT-03 | Which bit planes can be factored? | Pilot | F01-H, LAB-001/003. Compare fixed planes, differences, carry-aware ranges and Bitshuffle on synthetic masks and exact Float32 bit patterns before a real-window trial. |
| BIT-04 | Can many values share a reversible transform? | Pilot | FRA-01D/H. Action choices are rotation, reflection and complement flags with 32 IDs. Hits use six bits after the seed, misses nine. Require more than one third hits to beat raw before padding. Try coding the tied choices across blocks. |
| BIT-05 | Can shared Boolean subexpressions pay? | Open | CE-01/02, F01-B/F/M. Compare truth tables, reduced decision diagrams and exact small XOR bases. Count gates, fan-out, serialised graph and evaluation memory. Reject any full-map disagreement. |
| BIT-06 | When should a representation be compressed again? | Pilot | FRA-01L. Keep the two-layer cap. Add equal-histogram clustered runs, separate descriptor streams and a fixed decompression bound. Reject expansion after pricing depth tags. |
| BIT-07 | Can dictionary costs cross dataset boundaries? | Open | F01-C/O, UKR. Train on separate partitions, measure cold start, shared version cost, stale dictionaries, independent eviction and absence. Exclude duplicated evaluation chunks. |
| BIT-08 | Does sub-byte packing survive a page read? | Open | ASI-04/05/06. Simulate 512/4096-byte alignment, lengths, directories, partial writes, torn tails and rewrite amplification in a file-backed fixture. No raw devices. |
| BIT-09 | Can a query skip reconstruction? | Related | CE-07, F01-S/AG. Compare count, threshold and rank/select directly on paid masks with full expansion and a materialised answer. Certify ambiguity if summaries are lost. |
| BIT-10 | Which machine primitives change the answer? | Open | FRA-01J, RA. Compare portable scalar, vector shuffle, bit slicing, popcount and optional PEXT/PDEP on identified CPUs. Test aligned and misaligned tails. Include conversion, launch and transfer for GPU/FPGA. |
| BIT-11 | Can an unused word flag damage? | Pilot | F01-V/AS, ER-07. Extend the finite bound to biased source ranks and contiguous bursts. Compare explicit checks at equal cost. Detection cannot be counted as repair. |
| BIT-12 | What should select a representation? | Related | F01-T/Z, RA. Retain non-dominated choices across bytes, read cost and damage. Compare unconditional choice, priced selector and oracle upper bound under distribution shift. |
| BIT-13 | Can a compressor learn without corrupting evaluation? | Pilot | FRA-01K/O/Q/S/T. Freeze a finite menu after development and validation. Retain trials, stable IDs and vetoes. Compare on an unseen non-polynomial family and a fixed second-difference control. |
| BIT-14 | Can discoveries be verified and explored? | Related | FRA-01X/Z, STD-BDL-01. The offline catalogue uses structural replay. Intentionally alter a digest, answer and control. Reject stale pages. Managed data stays private. |
| BIT-15 | What should another project inherit? | Related | F01-AC/AV, STD-KTR-01. Transfer the smallest reproducer including failed cases and revisit conditions. Require independent recipient replay. |

### Radices, geometry and indexing

| Key | Question | Stage | Existing work and next test |
| --- | --- | --- | --- |
| RAD-01 | Does changing integer base save storage? | Pilot | FRA-01A. Across 256 × 255 cases only 2, 4, 16, 256 tie with fixed slots. Compare packed multi-value ranks and frequency coding next. |
| RAD-02 | When do signed digits remove planes? | Pilot | F01-N. Test two’s complement, ZigZag, sign magnitude, −2 and balanced trits. Add −3 and hold out scales between powers of three. |
| RAD-03 | Can constrained fields share space? | Pilot | F01-AH. For 3×5×7×3×2 states use 11 binary field bits, 10 rank bits or 75 bits per eight records. Charge final group padding and measure one-record edits. |
| RAD-04 | Do equal digit strings indicate reusable structure? | Open | F01-AR. Compare repeated repunits in bases 2–36 against delta codes and direct polynomial evaluation. Charge base, length, exceptions and discovery search. |
| RAD-05 | Can families use a common generating rule? | Open | F01-A/B. Fit degree ≤3 on development integers, then beat finite differences on held-out integer blocks after coefficient encoding. |
| RAD-06 | Are Fibonacci or factorial digits useful? | Open | FRA-01M. Use unique non-adjacent Fibonacci terms for positive gaps and factoradics for permutations. Compare Rice codes and permutation ranks with length and reset costs. |
| RAD-07 | Can residues improve access or recovery? | Related | ER-07. Extend 16/17 witnesses with a redundant third modulus. Lose a residue, then corrupt one without identifying it. Require unique reconstruction or explicit ambiguity. |
| RAD-08 | Is mask weight free? | Pilot | F01-AH. Two set bits give 28 ranks, five bits if weight is known and nine with four weight bits. Try one shared weight per tile and sparse positions at identical query budgets. |
| RAD-09 | Does complex radix improve locality? | Pilot | F01-D/P. Compare −1+i with compact Morton ranks on the same support. Repeat on rectangles with holes and price the address maps. Treat fractional radix as a separate exactness test. |
| RAD-10 | Which axis deserves which base? | Open | LAB-003. Independently choose spatial, band and temporal residual bases. Compare one global choice at fixed headers and preserve order, masks and hidden samples. |
| RAD-11 | Can conversion repay its execution cost? | Open | RA, CE-06. Compare division, reciprocal multiplication with exact corrections and bounded tables. Include warm/cold cache, table construction and short tails. |
| RAD-12 | Can the query stay in digit space? | Open | CE-07. Test compare, sum and count with carry propagation versus decode, including negative digits, boundary ranks and overflow. |
| RAD-13 | Does representation affect failure radius? | Related | BIT-11, ER-03/04. Flip headers separately from payload, compare random access after a missing group and report probability of silent error alongside value displacement. |
| RAD-14 | Is a different alphabet more useful than a different base? | Pilot | FRA-01O. Compete with paid local symbol tables. Repeat with larger cardinalities, runs and shuffled held-out blocks. BIT-06 provides the first order control. |
| RAD-15 | Can search learn a stopping rule? | Open | FRA-01K/S, ATHENA-META. Compare predicted marginal gain against exhaustive short-block mode search. Record missed winners, rejected costs and selector regret on fresh data. |

### Unconventional number systems

“Unreal numbers” is a prompt to explore different mathematical structures. Complex numbers, non-Archimedean metrics, finite algebras and symbolic orders answer different questions. An infinite representation is usable here only through a finite, versioned description with a bounded evaluator. Distinguish exact equality of values, equality of encodings and equality of a declared observation.

| Key | Question | Stage | Existing work and next test |
| --- | --- | --- | --- |
| NUM-01 | Can a Gaussian integer use base 2i? | Pilot | Even powers are real, odd positive powers have even imaginary part. For odd imaginary coordinates a fractional digit 2 contributes −i. Compare conditional fractional slots with an explicit low bit and a compact rectangular rank. |
| NUM-02 | Does a 2-adic neighbourhood improve access? | Pilot | F01-AH. Sharing k trailing bits means equality modulo 2^k. Reversing the key makes this a prefix. An equal query mix cancels the gain. Sweep the residue share and compare two paid indexes. |
| NUM-03 | Can dual numbers replace a gradient layer? | Pilot | F01-J. The nilpotent term gives the derivative of a known polynomial. A step of one adds curvature. Compare f(x+h) with a higher-order expansion, including every residual. Independent measured gradients remain independent data. |
| NUM-04 | Do alternative finite-field bases save work? | Open | CE-08, ER-06. Compare equivalent byte-valued linear interpolation or erasure evaluators, including both basis conversions and table bytes. Verify all inputs in the chosen domain. Modular arithmetic modulo 256 has different semantics. |
| NUM-05 | Are four-component rotations useful? | Open | LAB-003. Compare fixed-point quaternion tracks with explicit ordered rotations. Check sign aliases, cancellation, normalisation drift and exact side information. |
| NUM-06 | Are larger algebras justified? | Open | LAB-F01. Compare an eight-component octonion calculation with eight explicit scalar channels. Fix parentheses and use reassociation as an adverse control. Reject models with no compact repeatable relationship. |
| NUM-07 | Can split-complex coordinates decouple channels? | Open | LAB-003. Turn x+yj into sum and difference with j²=1. Preserve parity for inverse division by two. Compare integer lifting and handle zero divisors explicitly. |
| NUM-08 | Can tropical arithmetic skip path computation? | Open | F01-P/AN. Compare min-plus composition of small cost grids with independent exhaustive paths. Preserve unreachable states and tie identity. Price the summary against direct traversal. |
| NUM-09 | Does an algebraic number beat fixed precision? | Open | F01-N/AE. Encode a minimal polynomial and isolating interval plus a rounding rule. Test close roots, sign and repeated precision requests. Include exact exceptions and reject ambiguous intervals. |
| NUM-10 | Can a logarithmic representation save multiplies? | Open | CE-06. First admit exact signed powers of two, zero and escaped values. Measure the cost of addition, inverse conversion, exceptions and unsupported ranges. |
| NUM-11 | Can surreal-style cuts share a graph? | Open | F01-B/E. Use finite dyadic cuts only, references to prior nodes and a bounded decoder. Compare sorted gaps and a plain DAG. Reject cycles, nonordered bounds or underspecified selections. |
| NUM-12 | Can infinitesimal reasoning simplify ties? | Open | F01-AG. Represent priority and tie-breaking as finite lexicographic pairs, compared with a stable sort. Test reordered ties and exact winner identity. No assumption that an arbitrary hyperreal fits in memory. |
| NUM-13 | Can ordinal constructions simplify addresses? | Open | F01-AH. Try bounded trees with deterministic traversal and mixed-radix ranks. Insert nodes and measure address churn. Transfinite language supplies no extra finite states. |
| NUM-14 | Can a small custom algebra earn its table? | Open | F01-Y, METHODS. Enumerate the 16 binary operations on a two-element set and, separately, its 256 ternary operations, group relabellings, test required identities exhaustively and price inverse witnesses. Require a cross-block use before growing the domain. |
| NUM-15 | Do exact fractional-base rules expose hidden structure? | Open | F01-E/N. Try golden-ratio digit rewriting with a canonical finite subset and integer coefficient pairs. Compare Zeckendorf and ordinary integer ranks. Reject nonterminating or ambiguous encodings. |

### Constant-derived references

Treat a dictionary as a contract covering generator, radix, rounding certificate, starting convention, window width, stride and version. Changing a constant, digit order, direction or precision without changing its identity silently changes an address. Exact defined physical constants have finite specified values in chosen units. Measured constants require an edition, uncertainty and frozen finite digits.

| Key | Question | Stage | Existing work and next test |
| --- | --- | --- | --- |
| CON-01 | Which constants are reproducible? | Related | CON-02 certifies π, e, √2 and φ. Consider √3, ln 2, ζ(3), Catalan, Euler–Mascheroni, Khinchin and Feigenbaum only with independent interval bounds. Separate measured G and α from defined c, h, elementary charge, k and Avogadro constant. |
| CON-02 | Does first occurrence compress a byte? | Pilot | Four 1,024-bit fractional prefixes. Price literal misses, constant selector, fixed width, padding and checks. Compare shared address deltas and truncated variable-length ranks on fresh sequences. |
| CON-03 | Is a new base independent information? | Open | Reuse exact prefixes for grouped power-of-two bases. Generate other radices separately with certified intervals. Avoid counting regroupings as independent replications. |
| CON-04 | Where do references first occur? | Related | CON-02 records misses, lower median and last first occurrence. Compare the full censored distribution with equal-length generated streams and self-overlap classes. |
| CON-05 | Can a stride replace many references? | Pilot | Compare one paid start and step to raw on four planted cases and three controls. Challenge with shifted, reversed and interleaved held-out data, including a direct progression generator. |
| CON-06 | Is random digit access worth computing? | Open | Compare certified BBP hexadecimal extraction with sequential prefixes and bounded cached pages at cold and warm offsets. Verify overlapping windows independently. Budget offset-dependent work and reject unresolved rounding. |
| CON-07 | Do transformations improve dictionary use? | Open | BIT-04 against the same literals and a random dictionary. Price inversion, reversal, stride and search trials. Condition on existing raw matches. |
| CON-08 | Does a universal cycle help? | Pilot | Every byte appears once in the order-eight cycle. Compare cyclic successor against increment on sliding windows and a ramp. Charge any resident tables and their regeneration separately. |
| CON-09 | Can we optimise cycle topology? | Pilot | Direct overlap beat the current cycle. Optimise only on training transitions, store the cycle or generator choice and test held-out transitions against overlap, a Markov control and a shuffled order. |
| CON-10 | Can we generate sequences recursively? | Open | Compare Champernowne, prime concatenation, recurrence and substitution sequences. Test direct ordinal lookup against explicit generation. Charge seeds, checkpoints, skip tables and recursion limits. |
| CON-11 | Can two constants share a generator? | Open | Distinguish identities such as φ=(1+√5)/2 from empirical coincidences. Require a certificate, correct carries and comparison against independent evaluation. |
| CON-12 | How much damage can a rule tolerate? | Pilot | A paid position and replacement restored the planted near match. Test variable exception runs and compare direct deltas. Two endpoint changes already defeat this version on the fixture. |
| CON-13 | Can a lost dictionary be regenerated? | Open | ER-08. Lose stored prefixes, then generator version, then references. Verify clean regeneration independently. Missing source-specific addresses or residuals cannot be recovered from the constant alone. |
| CON-14 | Can hardware make generation cheap? | Open | RA. Measure full generation, transfer and certified readback including software fallback and contention. Compare independent digit requests against shared pages before vectorisation. |
| CON-15 | When should a node cache rather than compute? | Open | RA, MFE. Sweep reuse distance, memory, cold boot and power budget. Preserve candidate frontiers if joules or physical I/O cannot be measured. |
| CON-16 | Can discovery continue without matching noise? | Open | FRA-01S/T. Limit generators, offsets, strides and costs before search. Record the whole search count, use negative streams and freeze the next unseen benchmark. Reopen only with changed evidence. |

## Evidence, measurement and decision rules

Use a Linux CPython 3.12 **source checkout** from this edition for the offline commands. The managed installer does not stage the research book. The [capture](representation/v1/evidence.json) records exact source sizes and SHA-256 identities, zlib runtime, fixture and output digests, both arm details and the four measured totals. The replay verifies the study sources before and after the run. A zlib change can change bitstreams and costs. A different implementation needs its own versioned record. Synthetic replay acquires the existing locks and has no ledger or dashboard side effects beyond those lock files.

```sh
python3 -B -S -m athena.atlas_replay --check
python3 -B -S -m athena.atlas_replay --topic BIT-11
python3 -B -S -m unittest discover -s tests -v
python3 -B -S docs/representation/build.py --check
```

**Accounting.** B1 charges 11 bytes per frame, C1 nine, radix and composition eight. BIT-13 charges six. Known counts and common profiles are explicit in the contracts. NUM-01 and RAD-08 are fixed experiments with packed payloads, NUM-03 measures only zlib residuals. The comparable cost for NUM-02 and RAD-09 is logical page visits assuming the declared address maps. A net layout benefit is unproven until index bytes, map generation and random reads are measured. CRCs detect many errors and do not establish correction. No row measures distribution of decoder software or migration of old archives.

**Execution.** Each managed arm runs with the existing deadline and address-space ceiling. Collect elapsed and process CPU time including construction and oracle checks, plus lifetime peak RSS. These are research process costs. Do not infer latency of a decoder alone. Physical I/O, energy, transfer and recovery fraction remain unknown in these probes. The committed synthetic record contains deterministic outputs only. Private runtime reports retain the resource data. Exact output, semantic contract, implementation, repeated deterministic metrics and input identities must agree before interpreting a comparison. An interrupted study has no conclusion. A reproducible loss is valuable evidence.

**Promotion.** All inputs have now been inspected. Treat them as development fixtures. Before a claim on real data, freeze a new control, application workload, score, budget and holdout family. Report the distribution of per-block changes and adverse outliers, including general codecs such as Zstandard with matched frames. Group samples by independent source, area or acquisition to avoid train/test leakage. Include raw fallback, selector bytes, dictionary installation, cold and warm queries, unequal decoder capabilities, interrupted writes and the maximum valid expansion. Reject any mismatch. Change one factor per ablation. Use a fresh family for a new generalisation claim. Preserve the old FRA1 reader and compatibility vectors.

**Transfer.** A positive local study can become an existing STD-KTR-01 lead after ATHENA rechecks it. The register also preserves negatives. Offer the carry and scale reversals to LAB-001 and LAB-003, the mask penalty to TESSERA after the LAB-001 handoff, and prefix/residue reversal to LAB-004. PHOENIX, SISYPHUS and ARGUS should test loss of the generator, damaged references and ambiguity before considering shared recovery profiles. WEAVE may test the small predictor bank as a costed reuse example. VIGIL and ATHENA-META can compare negative-result retention and selector regret. PRISM, SPECTRE, LIMEN, PolyStrataLXC and other receivers require a matching workload and a local independent oracle. No adoption, publication of private data, cross-repository edits or release change is implied.

## Research sources and controls

- [Grünwald, minimum description length](https://arxiv.org/abs/math/0406077) motivates paying for the chosen model and its residual. [Cover, enumerative source encoding](https://isl.stanford.edu/~cover/papers/transIT/0073cove.pdf) gives a constructive rank-based control. [Duda, asymmetric numeral systems](https://arxiv.org/abs/1311.2540) motivates distribution-aware coding after the representation test.
- [Gilbert, complex bases and fractal similarity](https://www.math.uwaterloo.ca/~wgilbert/Research/GilbertQuebec.pdf), [the p-adic metric](https://www.math.uchicago.edu/~may/VIGRE/VIGRE2011/REUPapers/Karger.pdf) and [Baydin et al., automatic differentiation](https://jmlr.org/papers/v18/17-468.html) distinguish geometry, divisibility and derivatives. The bounded results above are our own tests.
- [Bailey, the BBP algorithm](https://davidhbailey.com/dhbpapers/bbp-alg.pdf) describes access to distant hexadecimal digits. The implemented prefix study uses [Machin's formula](https://personal.math.ubc.ca/~feldman/m121/pi.pdf), factorial bounds and integer square roots. The tests independently use Decimal and Gauss–Legendre. See [pattern waiting times](https://arxiv.org/abs/1302.4859), [prefer-one cycles](https://debruijnsequence.org/db/greedy) and [NIST on defined versus measured constants](https://www.nist.gov/publications/codata-recommended-values-fundamental-physical-constants-2018).
- [FastCDC](https://www.usenix.org/conference/atc16/technical-sessions/presentation/xia), [Bitshuffle](https://arxiv.org/abs/1503.00638), [ALP](https://ir.cwi.nl/pub/33334) and [string attractors](https://arxiv.org/abs/1710.10964) supply relevant alternative explanations and controls. [Follow-up experiments](REPRESENTATION-FRONTIERS.md) describe how each could disprove a proposed advantage.

The [URO edition](ATHENA-URO.md) adds 20 comparisons alongside this original set. The original discovery pages and evidence stay frozen. On the newer checkout the replay checks these results and original kernels using the URO edition's implementation manifest.
