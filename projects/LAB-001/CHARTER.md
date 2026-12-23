# LAB-001 — Universal Numerical Data Storage & Adaptive Terrain Compression

**Origin:** TADA IDEA-034  
**Status:** Owner-approved architectural direction and IDEA-034A–P roadmap; one exploratory, source-aligned codec trial recorded; full benchmark qualification pending.
**Roadmap:** [Exact approved item register](ROADMAP.md)

## Thesis

GeoTIFF already stores numerical terrain, but is a general-purpose raster container. The lab will determine whether exploiting terrain's spatial correlation, predictable gradients, locally small elevation differences, sparsity and meaningful numerical precision improves compression, selective retrieval, memory use and recoverability. Optimized GeoTIFF remains the primary fair baseline and a valid possible final choice.

## Proposed data flow

- **Source acquisition / interoperability:** GeoTIFF, BigTIFF, COG, ASCII Grid and LiDAR-derived DEMs.
- **NEXUS:** Intelligent acquisition, processing and transfer.
- **Universal Numerical Data Store:** Manifests; coordinate and vertical references; grid and unit semantics; provenance; spatial/multidimensional index; source resolution and masks; self-describing, independently decodable numerical blocks; adaptive lossless encoding; content identity and integrity; bounded multiresolution and recovery metadata; optional derived-product caches.
- **Numerical Terrain Store:** The first specialist use, shared among hillshade, slope, contours, flood/hydrology, radio coverage, solar exposure, 3D, routing and export.
- **Interfaces:** NEXUS and RESILIENCE architecture; **SENTINEL and CURRENT** integration as explicitly approved in IDEA-034P.

## Shared-data boundary
Keep parent TADA datasets read-only. Keep machine-specific source paths outside tracked configuration. Store inventories, fixtures, benchmarks, caches and outputs only under lab-owned TADA-Labs paths, never beside shared sources. Do not alter source files, metadata, permissions, indexes, sidecars or caches. Do not disrupt parent processes. Before and after inventories and benchmark runs, record source path, size, and hash where feasible. Stop on unexpected source changes. Never repair shared data.

## Candidate research

Horizontal/vertical delta, Lorenzo 2D prediction, MED, Paeth, plane and polynomial prediction, bit packing, per-block integer offsets, Zstandard, LERC/LERC_ZSTD, ZFP, SZ3, SPERR, Blosc2, Bitshuffle, FPZIP, FPC, ndzip and ALP. Evaluate Zarr and TileDB as chunked numerical storage, distinct from compression codecs. Explore adaptive per-block selection, sparse blocks and multiresolution residuals.

None is preselected. Source-format independence, optimized GeoTIFF compatibility, measurable random-window access and honest codec capability checking are mandatory.

## Fidelity and operational rules

1. Authoritative analytical data is **lossless by default**. Preserve original numerical values; where bitwise fidelity matters preserve their exact representation, including floating-point edge cases and mask semantics.
2. Quantization is lossy unless original values are exactly representable at the selected scale. Error-bounded modes require explicit qualification by consumer; 5 cm elevation error does not guarantee equivalent hydrology, gradient or drainage topology.
3. Use independent blocks and bounded reconstruction dependencies so damage to coarse or shared data cannot make an unbounded region unrecoverable.
4. Measure storage, decode, transfer, window latency, read amplification, memory, energy where possible, fidelity, recovery, update and standard interoperability against optimized source formats.
5. Maintain provenance, licensing, datum, units, numerical precision and no-data metadata; enable standard import/export.
6. Never delay or amend TADA RC1, deploy TADA changes or assume a new proprietary binary format is needed.

## Approval context and evidence state

Approval record: IDEA-034A–P and capability titles and priorities supplied in TADA Labs on 22 December 2026. At the time of approval, the standards record was 66 foundational and 15 UI standards (81 total), with STD-51–66 cited as the architectural foundation. Verify current TADA standards text before claiming implementation conformance. See the [founding approval and reconciliation](FOUNDING-RECONCILIATION.md) for the owner-supplied source extract and review record.

Previous source links: [discussion one](https://chatgpt.com/s/t_6b29eb2952908191b07db7dce74f2964) and [discussion two](https://chatgpt.com/s/t_6b29eaf353a88191abc0d7f97e4120bf).

Full raster inventory, full precision audit, benchmark qualification, and TADA integration testing remain incomplete. Five-window codec trial remains exploratory.
