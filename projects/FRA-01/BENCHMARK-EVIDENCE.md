# FRA-01 · Pilot evidence · 26 December 2026

**Decision.** Keep the atlas and FRA1 as an instrument for testing predictors. The new predictor saved 3,915 bytes on deliberately related validation data. It produced no saving on the synthetic test, Canterbury or Calgary. The historical suites concentrate most of their gain in the same fax file. General storage adoption remains unsupported.

## Findings that change the next experiment

1. Of 241 programs, 197 represented distinct whole-byte permutations and 99 of those had an affine binary-matrix representation. Among all 32,768 primitive subsets, there were 67 minimum sets of seven that reached all 256 bytes from zero in five steps. With eleven steps available, two primitives sufficed. See the [atlas evidence and bounds](ATLAS.md). These are reachability results under a unit cost.
2. The [search](data/search.json) selected `166 = inc(mul3(x))` modulo 256. The two development orbits follow that rule by construction. The search saved 4,092 bytes on discovery and 3,915 on validation. Seven other choices improved discovery only. Selection stopped at eight attempts. A stronger rule could exist.
3. The [automatic comparison](data/findings.json) found the same 513,216-byte file under two names. Direct byte comparison confirmed the match. The original 25 entries contain 24 distinct files. The common file became 127,905 bytes, saving 385,311. **Without it, Canterbury saved 27,416 bytes and Calgary expanded by 4,580 bytes.** Six Canterbury members and seven Calgary members expanded even with raw fallback. The packet still pays for headers and per-block framing.
4. The separate synthetic test saved 1,744 bytes overall. Sparse flags saved 1,879 bytes. The other three files together grew by 135 bytes. The learned rule never won a block in any of the three evaluation suites. Treat these suites as regression data for future development.

## Complete per-file packets, summed in bytes

| Suite and raw report | Raw | Initial FRA1 | Selected FRA1 | zlib 9 | bzip2 9 | Zstandard 3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [Discovery](evidence/discovery.json) | 12,288 | 9,371 | 5,279 | 3,592 | 4,604 | 3,541 |
| [Validation](evidence/validation.json) | 12,285 | 6,215 | 2,300 | 2,420 | 2,830 | 2,263 |
| [Synthetic test](evidence/test.json) | 12,930 | 11,186 | 11,186 | 4,726 | 3,919 | 4,791 |
| [Canterbury, 11 files](evidence/canterbury.json) | 2,810,784 | 2,398,057 | 2,398,057 | 727,820 | 542,710 | 634,602 |
| [Calgary, 14 files](evidence/calgary.json) | 3,141,622 | 2,760,891 | 2,760,891 | 1,017,835 | 828,347 | 1,016,307 |

Every measured compressed object recovered its input byte for byte. Each codec encodes whole files separately. FRA1 resets every 1,024 bytes. No decoder needs a learned dictionary, atlas JSON, log or persisted index. Packet sizes include all wire bytes. Externally supplied offsets are used for isolated-read timing only. Other codecs have different access and recovery properties. The comparison excludes program binaries, transfer and experiment logs.

**Measurement conditions.** Linux x86-64, CPython 3.12.16, Python zstandard 0.25.0. The reports identify the actual libraries and contain raw CPU and elapsed nanoseconds from three repeats after warm-up, input and output digests, mode costs, peak process RSS, trace overhead with a null sink and the last-block probe. Median of the three sums of per-file encode times was 1,677 ms on Canterbury and 1,757 ms on Calgary. Decode took 338 ms and 116 ms respectively. Ordered trials on a shared host are descriptive only. No energy, cold I/O or per-codec memory claim is supported. The two detailed local JSONL traces took 2,713,011 and 2,997,639 bytes. Retaining them alongside each packet set would cost more than the measured saving.

**Inputs.** The [University of Canterbury descriptions](https://corpus.canterbury.ac.nz/descriptions/) define membership. The [pinned GitHub mirror](https://github.com/pfalcon/canterbury-corpus/tree/c380ef9dc1dc62691757fdfeebdc2f85710e1e46) supplied the files. The four older Calgary extras are excluded. Each selected member matched the mirror's inventory. The single non-ASCII character in the text transport of `cp.html` was restored to its original single-byte encoding before verification. The benchmark checked pinned sizes and SHA-256 before and after. Manifests and measurements are included. No third-party corpus content is redistributed.

## Reproduce, reject or extend

Use [the entry point](README.md) for `start`, `fetch` and `bench --known`. A frozen replay checks the original bytes, selected packet identities, byte components and trial statistics. `start` recalculates findings from archived reports. Repeating the public benchmarks requires the corresponding pinned files. [Method](BENCHMARK.md) · [Wire format](FORMAT.md) · [Failure and restart protocol](CYCLE.md).

Corruption tests cover truncation, malformed records with recomputed checksums, invalid lengths and padding, bit damage and unaffected block reads. The common header is a shared point of failure. CRC detects accidental damage with finite coverage. It cannot repair damage or independently establish file identity. Campaign tests cover a failed write, a second writer, changed sources, blocked test reuse, an invalid job followed by a valid one, interrupt and restart. All 65,536 byte pairs round-tripped under the short-input test policy. All 241 predictor tables agreed with the independent decoder.

**Next bounded test.** Use the raw-block traces to compare one additional residual coder against the same predictor bank, raw framing, direct compression of originals and equal-sized independently compressed blocks. Track whether re-encoding only the mistakes pays for its mode byte, compute and reset cost. Keep prior packets readable. Predeclare fresh test families before making a generalisation claim.

**STD-KTR-01.** Offer LAB-F01 the verified equivalence and basis results. Offer LAB-002 the example where one repeated mask-like raster dominates two apparent gains, and LAB-001 the measured expansion on the height-grid control. Offer ARGUS and SISYPHUS the known-offset damage tests and the common-header limitation. These are candidate research transfers with reproducible fixtures. Recipient replay, adoption and any changes in other repositories remain open.
