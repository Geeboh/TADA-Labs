# LAB-001 — Approved IDEA-034 roadmap

**Programme:** Universal Numerical Data Storage & Adaptive Terrain Compression  
**Status:** Formally approved by owner, all sixteen items A–P. Implementation qualification pending.  
**Authoritative evidence:** Owner supplied complete IDEA-034 proposal and approval text in TADA Labs conversation, 22 December 2026.

## Exact approved capability register

| ID | Capability | Priority | Status |
| --- | --- | --- | --- |
| IDEA-034A | Existing terrain format and precision audit | Critical | In progress |
| IDEA-034B | Numerical compression benchmark suite | Critical | In progress |
| IDEA-034C | Optimized GeoTIFF baseline | Critical | In progress |
| IDEA-034D | Specialized numerical codec evaluation | High | Approved |
| IDEA-034E | Lossless predictive residual encoding | High | Approved |
| IDEA-034F | Scaled integer and bit-packed representations | High | Approved |
| IDEA-034G | Adaptive per-block encoding | High | Approved |
| IDEA-034H | Shared numerical terrain access API | High | Approved |
| IDEA-034I | Independent block retrieval and decoding | High | Approved |
| IDEA-034J | Multiresolution residual storage | Research | Approved |
| IDEA-034K | Analytical fidelity qualification | Critical | In progress |
| IDEA-034L | Numerical content-addressed storage | High | Approved |
| IDEA-034M | Recovery-aware numerical compression | High | Approved |
| IDEA-034N | Standard format import and export | High | Approved |
| IDEA-034O | Universal Numerical Data Store | High | Approved |
| IDEA-034P | SENTINEL and CURRENT integration | High | Approved |


## Current checkpoint — IDEA-034A

Exploratory five-window codec trial completed unqualified; full benchmark and audit remain unqualified. See [benchmark evidence](BENCHMARK-EVIDENCE.md) for detailed checkpoint, provenance, exact trial results, hashes, caveats and limitations.


## Reproducible local environment

Use the single ignored `projects/LAB-001/.venv` with `--system-site-packages`; preserve system GDAL and NumPy. Install only direct codec pins from `projects/LAB-001/requirements.txt`; `requirements.lock` records the inspected transitive/runtime snapshot. Run tests, one-window smoke, and the bounded five-window candidate run with that environment as shown in the repository README. The numerical screen remains experimental and does not replace Predictor3+ZSTD GeoTIFF evidence.
## Proposed execution phases (sequencing does not amend approval)

### Phase 0 — Inventory and integrity (IDEA-034A, K)

Read-only inventory of existing TADA elevation sources, CRS, vertical datum, grid, types, precision, nodata, provenance and licences. Prepare representative Tasmanian coastal plains, mountains, forests, urban/DSM and nodata-boundary fixtures. Define bitwise and numerical fidelity, plus analytical comparison for slopes, hydrology and routing terrain costs. Record hashes and metadata.

**Exit gate:** Reproducible source inventory and fidelity/analytical test protocol.

### Phase 1 — Honest baselines (IDEA-034B, C)

Establish reproducible tests against source BigTIFF and tiled GeoTIFF with DEFLATE, ZSTD, predictor+ZSTD, LERC and LERC_ZSTD when supported. Verify actual lossless modes, supported predictors and driver capabilities. Measure bytes/sample, cold and warm window latency, read amplification, transfer volume, encode/decode throughput, peak RSS, update costs, CPU/energy when measurable, recovery and interoperability.

**Exit gate:** Raw results, environment profile, reproducible scripts and baseline interpretation.

### Phase 2 — Numerical codecs and representations (IDEA-034D–G)

Evaluate LERC, ZFP, SZ3, SPERR, Blosc2+Bitshuffle, FPZIP, FPC, ndzip, ALP, residual predictors + ZSTD, and other compatible techniques. Investigate horizontal, vertical, Lorenzo, MED, Paeth, plane/polynomial and adaptive prediction. Assess exact scaled-integer and bit-packed encoding; any not-exact conversion must be labelled lossy and separately qualified. Compare per-block adaptation against its metadata and decoding costs. Consider Zarr and TileDB as stores, not codecs.

**Exit gate:** Measured trade-offs and justified shortlist; no premature proprietary format.

### Phase 3 — Numerical access and identity (IDEA-034H, I, L, N)

Prototype shared window access, independent decoding, block indices, persistent dataset handles, content-addressed identities, caches, range coalescing, source-aligned processing and interoperable import/export. Cover sparse/no-data and incremental update cases.

**Exit gate:** Bounded-memory, independently verifiable window queries on real sources.

### Phase 4 — Multiresolution and recovery (IDEA-034J, M, O)

Explore coarse plus finer residual layers with bounded reconstruction dependencies. Test corruption, recovery groups, missing metadata, interrupted ingestion, restart/resume, checksums, incremental synchronization and graceful degradation. Evolve the Universal Numerical Data Store for spatial, temporal and multidimensional numerical datasets with units, semantics and precision contracts.

**Exit gate:** Proven bounded failure domain and documented recovery costs.

### Phase 5 — Integration readiness (IDEA-034K, H, O, P)

Prepare compatibility contracts for NEXUS and RESILIENCE; explicitly include the approved SENTINEL and CURRENT integration scope. Evaluate routing, hillshade, hydrology and additional numerical consumers. Provide an adoption dossier only after independent review and benchmarking.

**Exit gate:** Evidence-backed adopt/defer/reject recommendation; TADA admission is a separate decision and **RC1 scope stays unchanged**.

## Non-negotiable qualification criteria

- Lossless authoritative analytical data by default; define bitwise exactness versus numerical equality, especially for floating-point special values, signed zero and nodata masks.
- Lossy representations require explicit purpose-specific opt-in, numerical error bound and analytical qualification. Elevation error alone cannot establish hydrological or slope equivalence.
- Benchmark on identical samples, blocks, caches, resolution, precision and hardware; include index/metadata overhead, random windows and corruption handling.
- Store numerical information according to its intrinsic characteristics, not merely the arrival format.
- Existing approved STD-51–66 govern the research; no new foundational standards are needed.
- No change to TADA RC1 scope or deployment.

## Initial priority

IDEA-034A/B/C/K first: format and precision audit, numerical benchmark suite, optimized GeoTIFF baseline, and analytical fidelity. Next benchmark candidates: LERC_ZSTD, predictor+ZSTD, Blosc2+Bitshuffle and lossless predictive residuals. Follow evidence, not presumed compression improvements.

## Priority-1 offline replay checkpoint

Range replay used synthetic bytes across nine query families and four policies. Outputs matched exactly; replay preserved all 18 interval boundaries/order and pinned source identity. Timings were single-sample with no warmup. Whole-CLI high-water RSS was 801,955,840 B, not per policy. Cold/warm cache counts are model outputs; physical I/O, historical timing, and decoder metrics remain unknown. No production savings are claimed.

Receipt-size targets and `compare_strategies()` counters are synthetic. Full-object SHA-256 is `null`. Generated/retained/write-amplification values describe model outputs, not production receipts or physical I/O. IDEA-034A–P register/status and prior GeoTIFF baseline remain unchanged; no capability is marked complete.

## Priority-2 offline synthetic query/shard checkpoint — unqualified

Offline synthetic 256×192 Float32 local-pixel fixture only; no real TADA sample. High-match-fraction threshold -1000 returned 46,441/49,152 (94.5%); low-match-fraction threshold 10,000 returned 1/49,152 (0.002%). Scalar scanned 49,152 cells for both. Flat-block and k² hierarchy matched exactly and decoded equal sample/mask cells for all leaf sizes; hierarchy showed no additional cell reduction. Source validation cost 245,760 B per indexed query.

Raw uncompressed independent-record and packed-index layouts were measured for small and full-with-hole/island polygons. `query_cells` and threshold matches are separate; metadata, indexes, block payloads and checksums are included in complete-size/read accounting. Physical I/O is unknown. One-cell COW figures are modeled object assumptions, not performed writes; no format selected.

Decision: keep flat summaries for further tests; defer k² hierarchy because it showed no synthetic advantage; retain both shard layouts only as synthetic candidates. Proposed grouping name: Intelligent Slicing & Data Pruning. This is not P2 qualification and adds no LAB ID or IDEA. No approved capability is marked complete.

## Priority-3 final bounded numeric screen — exploratory, unqualified

The resumed final five-window screen completed with validated source HEAD and sample/mask hashes. It reused three prepared windows and fetched the two remaining windows once each. Fourteen candidate categories completed; Pco 1.1.0 was bitwise exact across tested blocks. Complete candidate sizes, timing, RSS, fallback outcomes, and reproducibility inputs are in [benchmark evidence](BENCHMARK-EVIDENCE.md). The prior preliminary evidence file remains preserved; final output uses the specialized numeric evidence path.
Network-free random reads on the prepared Currie window preserved Float32 bits and masks across nine Pco/GTiff blocks. Warm `/vsimem` results do not support production I/O claims or format selection; benchmark evidence records measurements and artifacts. No IDEA is complete.

This is unqualified screening, not format selection or P3 qualification. The external FPcompress CPU pilot used five verified windows and bitwise-exact Float32 decode. Its local binaries compiled with `g++`, C++17, OpenMP, `-O3 -march=native`; only Linux x86_64 was built. Compiler version and compile time were not retained; portable builds, maintenance, platform support, and random-chunk access remain unassessed. The local libtiff probe reads only standard compression tag 259. GDAL custom tag 42112 is no longer read through the unsafe variadic ctypes probe. Numeric `MAX_Z_ERROR` remains independently unverified; no undocumented offsets are used. No LAB ID or IDEA changed, and no approved capability is marked complete.

## Priority-4 vector-tile comparison — open
Lab-only read-only inventory found no local OSM PBF, MVT/MLT, or tile artifacts and no pinned compatible renderer/client; no remote data was fetched. Equal-geography/zoom MVT-vs-MLT, update, render, and fidelity measurements were not run.
Next bounded action: identify/acquire two authorized versioned OSM snapshots and pinned client metadata, verify identical geography, feature semantics, and zoom locally, then compare. P4 remains open; no IDEA IDs or statuses changed.

## Priority-5 EOX payload deduplication — blocked
Lab-only search found no local EOX 2016 payload archive, MBTiles/SQLite store, JPEG payloads, or served-key inventory. Parent tracked docs name dataset `eox-2016-wmts-v2` and report `$TADA_DEV_ROOT/evidence/m1-eox-wmts-2016/cache-report.json`; `TADA_DEV_ROOT` was unset here, so the report, payloads, and served keys were not accessed. No live data or payload was read; deduplication, exact sharing, Tessera, and whole-MBTiles reconstruction were not measured.
Next bounded action: obtain a resolvable authorized static report path or stage a Lab-owned EOX sample plus matching served keys and status/attribution/version records; verify hashes and byte equality before sharing. P5 remains open; no IDEA IDs or statuses changed.

## Priority-6 synthetic telemetry pilot — open, unqualified
Attempt 07 corrected missing-value handling and checked all query paths against an independent scalar reference. Synthetic CLP v0.14.1 (`clp-s`, Apache-2.0) produced 84,206–84,210 B archives for the original 6,000-record fixture; event order was not preserved, though record_id restored all records exactly. The separate numeric-value variant matched 2,345 scalar-reference IDs. CLP had no index/ordered storage here; physical I/O, energy, and security coverage remain unassessed. P6 stays open and unqualified; no format or IDEA selected.

## Priority-7 exact reuse/delta pilot — blocked
The required two-version base/target pair is absent from the Lab-only inventory recorded for P4. No exact reuse, delta, Preflate, or VCDIFF experiment ran; P7 remains open.

## Priority-8 scalar embedded pilot — unqualified
An 8,192-sample synthetic raw Int32 control and block-local delta/signed-varint candidate round-tripped and resumed exactly; delta saved 14,675 B but was slower in the scalar run. Sprintz commit `a056cdb67d049669875ab5487359aca99ae873ea` (Apache-2.0) was manually compiled with g++ 13.3.0 on x86_64; upstream does not document/support Linux. The first ASan scalar 8-bit probe found an 8-byte heap write past a 1-byte allocation in `sprintz_decompress_delta_8b` (`cpp/Compress/sprintz_delta_lowdim.cpp:510`, allocation line 477). Reject that decoder path for memory safety; no further executions. P8/Sprintz qualification, S3, flash footprint, radio latency, and hardware energy remain open/unknown; no architecture selected.

## Priority-9 seasonal detector pilot — synthetic, unqualified
The synthetic 90-day trace used a 60-day training profile and 30-day held-out set. All four Zstandard representations restored exactly and matched detector decisions; the held-out threshold pilot found 8 TP, 0 FP, 0 FN. No CURRENT/SYNAPSE data or operational claim; P9 remains open and no architecture is selected.

## Priority-10 numeric-exact profiling — exploratory
One accepted prepared block showed `numeric_exact` slower and larger than Pco; the five-window numeric-exact+fallback candidate remains unselected. No deployed end-to-end hotspot justifies native optimization. See profile evidence; no IDEA or format completion.
