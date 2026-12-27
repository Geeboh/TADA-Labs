# When does a different representation pay?

These are proposed follow-ups to the [bit experiments](../athena/atlas_bits.py) and [existing programmes](ATHENA-NEXT-PHASE.md). They add no scheduler entries or qualification claims. Start with generated fixtures. A promising crossover belongs in the receiving lab’s independent replay, with its original source permissions, sequencing and fidelity contract intact.

## Pay for a shift once

The most informative competitor for arbitrary bit matching may be a byte parser with a **shared phase**. For a 256-byte prefix and 32-bit copies, the current byte parser spends eight address bits and the bit parser spends eleven. When every reference begins at the same residue modulo eight, store that residue once. Then a reference with byte index $j$ addresses bit $8j + r$. With $k$ copies this saves $3(k-1)$ address bits against the full bit parser before tags, edge literals, alignment and padding. The decoder still needs an exact destination cursor.

Generate streams with identical repeated payloads but independently vary the number of one-bit insertions, deletion locations and repeated run lengths. Keep the insertion map hidden from the encoder. Compare byte, bit, per-block phase and per-run phase parsers with identical copy lengths, checks and fallback. Fit a shortest-path parse on small inputs using actual token costs, including phase switches and final padding. Compare greedy decisions with that optimum under the same grammar. If the advantage disappears when a phase changes more often than it repeats, report the measured break-even run length.

## Separate repetition from access

A [string attractor](https://arxiv.org/abs/1710.10964) marks positions such that every distinct substring has at least one occurrence containing a mark. For short binary fixtures, enumerate substrings through length 16 and check proposed marks against their occurrences. First restrict marks to bit positions divisible by eight, counting from zero. Then allow every position. Some patterns may have no occurrence containing an allowed mark in the first case. Report these as uncovered. A small set of marks establishes coverage only. A decoder still needs symbols and instructions.

Compare independently compressed blocks, backward copies with restart points, and an acyclic grammar whose rules carry expansion lengths. [Grammar random access](https://arxiv.org/abs/1001.1565) motivates descending only into rules covering the requested interval. Check every interval on tiny strings, then replay identical isolated-point, adjacent-window and seam-crossing requests on larger streams. Charge lengths, directories, checkpoint contents and the largest live expansion stack. Lose one shared rule and count affected windows. Reject cyclic references, overlong expansions and invalid offsets before allocating output. A short grammar that makes a single lost rule disable the archive has a different recovery cost.

## Distinguish terrain structure from floating-point layout

The [LAB-001 roadmap](../projects/LAB-001/ROADMAP.md) already includes these controls. [ALP](https://github.com/cwida/ALP) exploits decimal-origin values through integer conversion and also offers a high-bit dictionary path. [Bitshuffle](https://github.com/kiyo-masui/bitshuffle) transposes corresponding bits across elements before a compressor sees them. [GeoTIFF Predictor 3](https://gdal.org/en/stable/drivers/raster/gtiff.html) with Zstandard remains the container control.

Construct matched Float32 tiles from a decimal grid, exact dyadic steps, smooth surfaces crossing exponent boundaries and independent low-bit noise. Permute each tile to preserve its histogram while destroying spatial adjacency. Compare raw words, horizontal XOR, plane transposition, and the same transforms after reversible spatial prediction. Hold block boundaries and entropy backend fixed where possible. Report native ALP and GeoTIFF results separately, including format overhead and the precision types actually supported by each build.

Compare original 32-bit words and masks independently, including signed zeros, subnormals, infinity, distinct NaN payloads and hidden invalid samples. Save exceptions by position and original word. A conversion that changes one bit requires an exact correction or fallback. A shuffle that retains its gain after permutation suggests a shared word layout. A predictor that loses its gain points to neighbourhood structure. Neither observation alone qualifies a terrain archive.

## Use one sparse index for several questions

Try a shared ordered list of positions for sparse residuals, mask changes and blocks needing refinement **only when the sets coincide**. For nearly equal sets, price a common list plus each difference against separate lists. Compare bitmaps with rank samples, run lengths, delta-coded offsets and [partitioned Elias–Fano](https://doi.org/10.1145/2600428.2609615). Elias–Fano splits monotone positions into packed low bits and a unary-coded high portion. Local partitions can exploit clusters, at the cost of another directory.

Sweep equal-density masks with stripes, islands, random scatter and alternating bits. Include empty and full blocks. Ask for membership, the position of the $i$th exception, and all exceptions in a window. Count index bytes, decoded values and pages visited against an independent scan. A loss of the shared index should expose exactly which questions become unavailable. Never infer validity from a colour value. Transfer the negative cases to [TESSERA’s mask study](../projects/LAB-002/ROADMAP.md) without advancing its queue.

## Preserve an answer while discarding distinctions

Two arrays can share every range-minimum **position** while differing in every elevation. [Fischer’s range-minimum encoding](https://arxiv.org/abs/0812.2775) shows why the position query can survive without the original magnitudes. For terrain profiles, fix a leftmost tie rule and exclude invalid cells. Keep a validity index, a structure answering minimum positions on valid samples, and a separately priced lossless stream of original words. An all-invalid range returns an explicit empty result.

Exhaust tiny arrays with ties and every mask. Then remove the magnitude stream. The surviving view must still identify each winning position, while an absolute-height request returns unknown. Shift all valid elevations by a common integer to create a witness with identical positions but different threshold answers. Compare the combined bytes and time to first certified answer against plain compressed arrays and cached minima. This distinguishes a useful early service from full data recovery.

## Make the selector pay its own way

Use a [minimum description length](https://doi.org/10.1006/jmps.1999.1280) comparison based on a decodable model description plus the data given that model. Factor the experiment into representation and entropy backend. Run raw and transformed symbols through the same static frequency model family, then compare a range coder and [asymmetric numeral systems](https://arxiv.org/abs/1311.2540) with matched context, normalisation precision and resets. Include frequency tables, escape handling, model IDs, terminal states, reverse buffering and checkpoints. A bijection on individual byte values simply relabels histogram counts. A zero-order gain needs an explanation such as unequal model overhead.

Split generators, scenes and dates before searching. Deduplicate overlapping windows across splits. Use discovery to fit, validation to freeze a choice, then evaluate once on untouched families. Preserve the fixed baseline, the executable selector and a hindsight minimum as separate rows. [Selection bias](https://jmlr.org/papers/v11/cawley10a.html) can turn repeated inspection into training. Route subsequent retuning to fresh families and retain the previous tests as regression cases.

## Locate the hardware crossover

Compare scalar extraction, [SIMD block unpacking](https://arxiv.org/abs/1209.2137) and, where available, BMI2 extraction on identical packets. Record CPU model and dispatch path. [PEXT measurements](https://uops.info/html-instr/PEXT_R64_R64_R64.html) vary by microarchitecture. Include unaligned tails, cache-resident and streaming data, plus a fused threshold query that avoids a decoded intermediate. On a supported accelerator, compare resident batches with full host round trips, charging setup, transfer and synchronisation as [AMD’s HIP guidance](https://rocm.docs.amd.com/projects/HIP/en/latest/how-to/performance_guidelines.html) suggests. Keep unsupported paths explicitly unmeasured.

For a serial read, shrinking a request by $s$ bytes at measured bandwidth $b$ saves at most $s/b$ seconds of transfer at constant throughput. Charge added decoding, extra seeks and queueing separately. For overlapped stages, measure the end-to-end critical path. Replay cold and warm reads on disposable lab files under [STD-MFE-01](STD-MFE-01.md). Record p50 and p95 latency, peak memory, logical bytes and independently measured physical I/O and joules where available. Preserve slower cases, especially isolated reads where a smaller payload occupies the same storage pages.
