# OMP execution prompt — LAB-001 adaptive lossless terrain prediction

Continue in `/code/tadaproject/TADA-Labs` (https://github.com/Geeboh/TADA-Labs).

The owner has approved all the predictor, transformation and Zstandard-level investigations proposed in the 23 December 2026 discussion on GeoTIFF Predictor 3 and two-dimensional terrain prediction. Incorporate them into the existing LAB-001 / IDEA-034 roadmap and begin implementation and measurement now.

The main objective is to determine how far lossless terrain compression can improve upon the **best measured, properly tuned GeoTIFF Predictor 3 + ZSTD baseline**, using the five existing Tasmanian DEM windows. Preserve bit-exact Float32 elevations, masks and spatial semantics. Optimise storage, encode/decode costs, selective access and recovery together. A negative result is valuable evidence.

## 1. Reconcile and preserve the project

- Inspect the live repository, origin, branch, status, worktrees, relevant instructions, registry, LAB-001 charter, ROADMAP.md, BENCHMARK-EVIDENCE.md, existing tests and open/merged PRs. Reuse completed work and any existing verified numerical kernels. The last inspected main was `b5f7715f064a8000ad6d8bb47e7dd3bcd90183dd` (PR #5). Treat this as a historical reference, not a checkout target.
- Extend the existing priority 3 numerical-codec research from the broader TADA-Labs roadmap. Retain IDEA-034A–P and all existing approved work, including Pco, FPcompress, Blosc2, indexing, compressed-domain processing and recovery research. Cross-reference IDEA-034B/C/D/E/F/G/I/J/K/M/N as applicable. Do not renumber approved IDs, invent new standards or create another Lab project for this experiment.
- Record research approval separately from implementation, measurement qualification and adoption. Update the existing roadmap with the candidate matrix, execution order, acceptance criteria, evidence locations and outstanding work.
- Follow the established GitGuard/reconciliation workflow. Verify `NO_COLOR=1 omp config get bash.enabled` and `NO_COLOR=1 omp config get bash.gitGuard` return true before guarded Git actions. Keep existing work safe, one canonical persistent checkout and a single integration writer. Use bounded temporary operational worktrees only where authorised by the actual repository rules and needed for safe isolation. No force operations, protected-transition workarounds or global configuration changes.
- Use the existing Lab environment and compatible installed GDAL. Add only well-justified pinned direct dependencies in its existing isolated environment. Do not introduce a second build ecosystem, new storage service or custom production format. Prefer portable reference implementations, then profile before native optimisation.
- Use up to four workers where useful. Keep review independent and review the actual PR head. Follow the existing authority for scoped commits, non-force pushes, PRs and squash merging. Verify all configured required checks, report absent CI as absent/not passed, and verify the merged tree and post-merge smoke. Do not invent gates or stop merely because optional tooling is missing. If a guarded checkout transition requires the owner, preserve the work and give the exact minimal transition command. Continue any independent authorised work.

## 2. Preserve data and establish the experiment contract

Parent TADA at `/code/tadaproject/The-Adaptive-Disaster-Appliance`, its archives, caches, manifests and stores are strictly read-only. Prevent sidecars, locks, metadata writes and source mutation. No production changes, whole-state DEM download, release or deployment. Use the existing source contract and ignored Lab-owned temporary/evidence paths.

Reuse exactly the five benchmark windows, including their existing pixel offsets, dimensions, source identity and verified sample/mask digests.

| Window | Dimensions | Total cells | Prior P3+ZSTD complete TIFF bytes |
| --- | ---: | ---: | ---: |
| Currie core | 512 × 512 | 262,144 | 626,504 |
| Currie boundary | 1280 × 1280 | 1,638,400 | 3,423,328 |
| Whitemark | 1280 × 1280 | 1,638,400 | 2,345,923 |
| Kunanyi | 1280 × 1280 | 1,638,400 | 3,142,850 |
| Hobart coordinate | 1280 × 1280 | 1,638,400 | 3,912,378 |
| Total | | 6,815,744 | 13,457,900 |

These are historical measurements. Use the source definitions in the repository as authoritative. The Hobart window is a DEM sample, not a DSM or routing qualification. The 2 m Float32 product includes differing source detail. Do not infer per-pixel measurement accuracy from Float32 precision.

Find matching retained data read-only first. Otherwise acquire the established bounded remote windows once using existing authorised byte, request, deadline and validation limits. Pin source identity, validate returned ranges and verify every expected sample/mask hash. A changed validator or hash must fail the affected run. Missing validators cannot establish identity by equality to another missing value. Preserve old evidence. Stage verified inputs in Lab-owned scratch for all offline codec trials. No repeat network reads for each candidate.

Record the actual source metadata, geotransform, dimensions, CRS, vertical datum provenance, scale/offset, NoData semantics, type and byte order. Preserve signed zero, subnormals, infinities, NaN payloads and raw words in invalid cells, as well as the independent mask bytes. A reconstructed numerical value must equal the original bits. Do not round to centimetres or use a NoData substitution that discards original words.

## 3. Reproduce and tune the GeoTIFF baseline

Historical reference from PR #3 on the five windows:

- Plain ZSTD: 20,336,565 complete-file bytes.
- Predictor 3 + ZSTD: 13,457,900 complete-file bytes, 1.9745 bytes per total sample.
- Median of window medians for read/decode: 10.30 ms plain ZSTD and 29.41 ms with Predictor 3. Three trials per window. Cache state was unqualified.
- Historical benchmark.py specified COMPRESS=ZSTD and PREDICTOR=3 without ZSTD_LEVEL. GDAL documents default level 9. Treat that as the inferred historical level. A lossless decode or a ZSTD frame header alone does not establish the historical encoder level.

Inspect the live GDAL/libtiff/ZSTD build, advertised creation options and actual encoding path. Reproduce the default, explicitly encode ZSTD_LEVEL=9, and compare outputs, including extracted tile payloads. Report whether they match in the current environment. Record explicit level and runtime versions for every future run. See https://gdal.org/en/stable/drivers/raster/gtiff.html and https://github.com/facebook/zstd/blob/dev/programs/zstd.1.md.

Benchmark both plain ZSTD and PREDICTOR=3 at **every integer level 1 through 22** on all five windows at the prior 512 × 512 block size, where supported. Retain historic uncompressed, DEFLATE, LZW and qualified codec controls; do not call LERC configuration-verified on the basis of its previous exact decode alone. Include existing zlib transforms, direct ZSTD on raw Float32, and direct byte/bit shuffle + ZSTD. Use genuine Blosc2 Shuffle/Bitshuffle + ZSTD with recorded library/version and settings when available.

Run direct native ZSTD at levels -1, -2, -4, -8, -16, and every positive integer 1–22. Add further supported negative levels only where the results warrant it. Negative levels are native fast presets; do not assume the GeoTIFF driver accepts them. Inspect supported levels and explicitly report unavailable cases. Level 0, if used, is a library-default control and is not a distinct compression-quality level. Levels 20–22 are native ultra levels. Keep threads fixed at one for the primary comparisons, and bound memory use. Compare multithreading separately where useful.

Measure actual effective settings and output bytes. Control ZSTD framing options, known/unknown input size, dictionary, checksum, content-size flags and block boundaries. Use an identical direct-ZSTD API and settings across transform comparisons. Also compare the actual GDAL-written TIFF with its extracted compressed tiles. If the direct P3 reference differs from GDAL due to encoder behaviour or tile padding, record and explain that discrepancy. Match independent decoding units and sample coverage. Account for TIFF edge padding; do not silently compare a padded tile with an unpadded region as if the payloads were equivalent.

## 4. Implement the approved predictor and transform candidates

Treat each transform as an independently testable forward/inverse pair and compose it through the existing numerical benchmark infrastructure. Retain raw fallback. The following are approved research candidates, not selected production codecs.

### Core reference matrix

1. Raw Float32 + ZSTD.
2. Existing byte-shuffle, bitshuffle and previous-word XOR controls.
3. Exact single-band TIFF Predictor 3 reference + ZSTD.
4. Predictor 3 + vertical byte differences + ZSTD. Apply the reversible modulo-256 difference between P3-transformed consecutive rows and reverse it before undoing P3.
5. One-dimensional ordered-integer horizontal and vertical predictors.
6. Two-dimensional ordered-integer Lorenzo predictor.
7. 2D predictor + MTF.
8. 2D predictor + BWT.
9. 2D predictor + BWT + MTF.

For P3, shuffle each scanline by byte significance, then difference the resulting byte stream modulo 256 in accordance with libtiff; verify against GDAL tiles. Reset state on independently decodable block boundaries.

For the primary 2D implementation, use the following bit-exact design. It reproduces the approach in the owner-approved standalone prototype without requiring the original ChatGPT execution environment.

- Reinterpret each Float32 word as uint32 u. Use the reversible ordered mapping v = u XOR 0xffffffff when the sign bit is set, and v = u XOR 0x80000000 otherwise. Inverse: XOR the high bit when v has its high bit set, otherwise XOR all bits.
- Calculate horizontal differences with the first column retained. Calculate vertical differences of those horizontal differences with the first row retained. All arithmetic is modulo 2^32. The interior residual is v(y,x) - v(y,x-1) - v(y-1,x) + v(y-1,x-1). The first cell and first-row/first-column differences provide the anchors. Do not depend on neighbouring storage blocks.
- ZigZag map each signed two's-complement residual into an unsigned word with explicitly defined wraparound. Separate the corresponding significance bytes and pass the result to ZSTD.
- Invert byte separation, ZigZag, vertical and horizontal differences by modular prefix sums, then reverse the ordered mapping. Validate complete Float32 word equality. Avoid signed overflow, floating-point conversion and implementation-defined behaviour.
- Test an alternative exact predicted-Float32/XOR residual if its arithmetic and bitwise inverse can be specified deterministically, with a safe fallback. Ordinary Float32 subtraction followed by addition must never be assumed lossless.

The 2021 ndzip integer Lorenzo work (https://dps.uibk.ac.at/~fabian/publications/2021-ndzip-a-high-throughput-parallel-lossless-compressor-for-scientific-data.pdf) is a research reference. Preserve attribution. The approved prototype used an ordered bit mapping, ZigZag and separated bytes and is a research reference, not an assertion of algorithmic novelty.

### Additional approved predictors and representations

Implement and screen MED (median edge detector), Paeth, second-order horizontal/vertical differences, reversible local plane modelling, per-block reference elevations, exact integer scaling, variable-width residual packing, ZigZag alternatives and reversible bit-plane separation. Compare prediction with useful alternative traversal orders, including column/row and optional Morton order where invertible. Evaluate Rice/Golomb coding with bounded unary/escape paths and all coding parameters charged.

Exact binary scaling may use a common power-of-two scale and offset only if every word is provably reconstructable with checked intermediate widths. Test exponent-band splitting and decimal-grid reconstruction only with bit-exact round-trip proof. Store exceptions or use raw fallback when needed. Preserve nonfinite values, signed zero and invalid-cell words. Use constant and fully-NoData block modes only when the original words and mask can actually be recovered.

Inspect exponent/mantissa distribution, trailing zeros, residual entropy, residual widths and outliers before choosing kernels. Local planes should carry deterministic integer or otherwise exactly specified reconstruction parameters plus exact correction data. Charge model coefficients and selection cost. No lossy numerical rounding in this programme.

### Burrows–Wheeler and Move-to-Front

Run identity, MTF alone, BWT alone and BWT followed by MTF on matching 2D residual byte streams. Also screen P3 residuals and byte/bit planes separately where helpful. Start with byte alphabets and deterministic initial symbol order; reset state per tile or explicitly defined sub-block. Preserve the BWT primary index (or equivalent inverse metadata), stream boundaries, alphabet parameters, mode flags and all overhead. Compare each method at the same ZSTD level. Optionally screen zero-run/RLE before entropy coding and a bzip2-style BWT/MTF entropy-coded reference to separate the benefit of transformation from the backend.

Use a bounded block-sorting implementation, such as suffix-array construction with deterministic tie handling. Never construct all cyclic rotations in memory for practical blocks. Test repeated symbols, periodic streams, short inputs, arbitrary binary data and malformed primary indexes. Verify inverse reconstruction and bound working memory and output size. Charge BWT sorting and inversion time. Do not add a new native dependency unless the existing implementation or an isolated vetted library justifies it. Original reference: https://www.cl.cam.ac.uk/teaching/0304/DSAlgs/SRC-124.pdf.

### Multiresolution research

Retain IDEA-034J. Prototype a reversible integer multiresolution/lifting or prediction-and-correction representation on independently bounded regions once the core matrix is running. Prove every full-resolution Float32 word is recoverable; define the coarse-level semantics separately. Charge anchors, residual levels and spatial indexes. Measure selective low-resolution reconstruction and the dependency/repair cost. If a viable exact candidate cannot be demonstrated within the bounded research increment, document the concrete limitation and retain the approved item in the roadmap. Do not block the core results on a multiresolution adoption decision.

## 5. Experimental order and bounded execution

1. Verify existing tests and correct any measured correctness or quadratic validation defects that affect this experiment. Add regression tests before correction. Preserve previously valid evidence.
2. Prepare and verify the five inputs offline. Perform a fast synthetic/special-value control and one-window smoke. Extend the existing harness and shared block representation instead of creating disconnected benchmarking tools.
3. Complete the full positive-level GeoTIFF baseline sweep and native-level sweep for the core transformations in section 4 at 512-pixel blocks, across all five windows, including negative levels for supported native modes.
4. Screen 32, 64, 128, 256 and 512-pixel independent blocks. Compare all core transforms at level 9 and their best observed native levels. Screen the additional approved predictors at a representative level set including 1, 3, 9, 15 and 19. Extend the full sweep to promising candidates, retaining measured negative results. Do not turn this into an unbounded cross-product of every optional transform, parameter, codec and block size. Record the tested matrix and every untested combination.
5. Retain Pco, FPcompress, ndzip and other previously approved specialised-codec comparisons in the roadmap. Reuse actual modern codec results if already available. Include executable controls where practical without making them prerequisites for the new predictor results.
6. For promising candidates, perform repeated matched full-store and window-access comparisons against the strongest measured standard-format baseline. Report both payload-only results and complete representations. Run synthetic smooth planes, slopes, noisy surfaces, discontinuities and special-value controls independently from the five real windows.
7. Evaluate per-block adaptive choice. First measure the exact best-size oracle with all mode identifiers, parameters, checksums and selection time. Compare it with a single globally chosen predictor, a fixed per-window predictor, and a cheap deterministic selector using observable block features. Use spatially separated training/validation blocks or whole-window holdout, and report selection overhead and held-out performance separately. The exhaustive oracle is an optimistic upper bound, not a deployable policy. Choose compression level only where benefits justify its cost.

Use budgeted, restartable batches. Perform one verified size-screen pass for all required configurations; run at least three measured repetitions after a warmup for the baseline level 9, best-size baseline, core level-9 comparisons, shortlisted candidates and operating-point comparisons. Verify each encoded result on decode, including trial repetitions. Increase repetitions for noisy timings. Record all individual trials, medians and spread. Do not imply a full statistical tail distribution from three trials.

Use the existing ignored .runtime diagnostics area or equivalent Lab-owned scratch. Stream/block-process large outputs, retain only required fixtures and compact verified reports, and clean owned temporary outputs. Make checkpoint keys include source digests, candidate specification, version, block size and level. Never replace last-known-good evidence with a partial or failed run. Resume from validated checkpoints after interruption. If a trial exceeds resource limits, record the resource/unsupported reason and continue independent trials. Every required run must be explicitly accounted for. Complete the actual measurements, not only the roadmap edit or a single synthetic result.

## 6. Fidelity, independent access and measurement requirements

Add deterministic tests for every transform and inverse. Include random raw uint32 patterns, extreme exponents, signed zero, infinities, NaN payloads, subnormals, constant tiles, planar tiles, noisy and edge-heavy surfaces, positive/negative values, arbitrary masks, partial edge blocks, 1×N and N×1 blocks, corruption/truncation and overflow cases. Check exact sample and mask bytes after every complete encode/decode. Verify output grid metadata and standard GeoTIFF export using the shared existing contract. Re-run slope/aspect/hillshade exact comparisons where the Lab already supports them. Do not claim contour, drainage or routing qualification absent the relevant consumer tests.

Use independently retrievable and decodable blocks, strong integrity checks within the existing format contract and bounded allocations. Corrupt one block or its index and test fail-closed behaviour, isolation of damage and recovery from verified data. A corrupted stream must not return apparently valid terrain. Exercise offline restoration with no encoder, original GDAL source or network dependency, using the recorded decoder and format dependencies. Retain standard format interoperability.

Record per candidate and window:

- Raw sample bytes, raw mask bytes, compressed sample payload, encoded mask, frame overhead, tile padding, mode/parameter/exception bytes, checksums, seek/spatial index, metadata, full representation, and any dependency/dictionary storage. Avoid counting the same mask twice. Distinguish logical bytes from measured allocated bytes. Report bytes per total and valid sample and compression ratio.
- Transform time, codec-only time, inverse time, integrity/validation time, end-to-end encode/write, open, decode/read, throughput and CPU time. Isolate native-inclusive peak process RSS for each candidate. Record version, CPU, available memory, concurrency, clock and actual run commands. Measure joules only if reliable instrumentation exists; otherwise mark energy unknown and report CPU work separately.
- Full scan, isolated point, small window, aligned/misaligned block-boundary-crossing window, repeated/overlapping windows and route-corridor-shaped access. Verify identical returned samples and masks. Record useful bytes, bytes fetched/read/decoded, decoder blocks touched, read amplification and time to first verified answer. Label actual cache conditions; do not drop host-wide caches or claim cold/warm tests without evidence.
- Encoder memory, decoder memory, worst observed block expansion, bytes changed by a small controlled region update, and failure/recovery scope. Count adaptive selection time, index creation and any additional storage. Identify situations in which faster or simpler standard GeoTIFF wins.

Separate compression-only comparisons from real container operations. A prototype without equivalent framing, masks, grid metadata and seek index cannot establish a full-store saving. Prefer reusing a standard format where it supports the measured winner. Keep an experimental block-frame decoder small and portable. Do not design or deploy a proprietary production container merely to declare success.

## 7. Evidence and decisions

Update ROADMAP.md and BENCHMARK-EVIDENCE.md using compact, reproducible evidence and machine-readable results. Preserve earlier findings. Include the exact test and benchmark commands, versions, hashes, test counts, timings, all failed/unsupported/unqualified cases and the physical versus calculated cost distinctions.

Produce, at minimum:

1. Actual GDAL default/explicit-level evidence and a table of plain and P3+ZSTD GeoTIFF sizes across levels 1–22 for each window, plus reproducible native negative-level results.
2. A predictor-by-window comparison at level 9 and matched levels, and a predictor-by-level comparison using the best tested settings. Show BWT alone, MTF alone and combined effects versus the same predictor without either.
3. A block-size and adaptive-selection comparison including complete representation overhead. Show the oracle separately from practical selection.
4. Size, write and read/decode Pareto frontiers, including memory and selective-access trade-offs. Identify the best measured candidates for fast acquisition, frequent random access, distribution and archival. These are recommendations for further qualification, not deployed defaults.
5. A quantified per-window and aggregate improvement against both the historical level-9 reference and the best measured tuned GeoTIFF baseline with equivalent fidelity, coverage and recovery boundaries. State the comparison denominator precisely.
6. A negative-results table, remaining gaps, repeatable commands, and a decision per candidate: retain for qualification, defer or reject, with reasons.

The owner approved comparison targets of 5%, 10%, 20%, 30% and 40%+ additional storage reduction over optimised GeoTIFF. Treat these as research ambitions, not passing thresholds or forecasts. At the historical 1.9745 B/sample, 10% would mean about 1.777 B/sample and 20% about 1.580 B/sample. Demonstrate actual improvement or honestly establish that it was not achieved. A small gain with better latency or recovery may still be worthwhile. Do not extrapolate five windows into a statewide savings claim.

The standalone ChatGPT prototype used Jacksboro integer elevations cast exactly to Float32 and smooth/noisy synthetic hills (256 × 256 tiles), ZSTD 1.5.7, seven transforms, ten levels and a separate special-bit fixture. Its 280 round trips were exact. At level 9, 2D ordered-word prediction reduced the three P3 payloads by 11.3%, 42.3% and 12.9%. BWT+MTF reduced the smooth-hill 2D payload further by 42.8% but increased the Jacksboro and noisy-hill payloads by 14.7% and 2.3%. These are external exploratory results and exclude full representation overhead. They are not Tasmanian results or mandatory reproduction targets. The original prototype and CSV are now tracked under `projects/LAB-001/research/adaptive-terrain-predictors/`. Reuse them as exploratory references and reproduce their results before extending the existing Lab harness. Read the accompanying README for the exact command, pinned measurement environment and limitations.

## 8. Close the work cleanly

Deliver this through small scoped reviewable increments, preserving valid work even when further research remains. First integrate the roadmap, exact reference implementation, tests and baseline-level harness. Next integrate the completed five-window results, then additional predictor and adaptive experiments with their own evidence. Reuse the existing PR/branch when appropriate; do not duplicate work or create a monolithic research PR.

Run the current configured tests, focused strict fidelity and failure-handling checks, benchmark smoke and exact-head independent review. Under existing merge authority, merge scoped verified increments and verify the resulting trees and post-merge smoke without requesting routine approval again. If a protected transition needs an owner action, give the checked command and continue all independent work available. Never represent a completed-unqualified result as fully qualified. No new release, production format selection, live integration or parent TADA changes are authorised by this research approval.

Report repository, branch, exact commit and PR/merge status, actual test counts, source verification, completed matrix, best candidates and savings, costs and outstanding gaps. Record the next executable command for any genuinely deferred work.

**Begin now. Reconcile the existing LAB-001 checkpoint, update the roadmap, verify the five input digests and run the first executable predictor/level comparison. Continue through the five-window evidence and reviewable increments. Do not stop at planning.**
