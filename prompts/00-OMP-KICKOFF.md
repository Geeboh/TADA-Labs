# OMP kickoff — TADA Labs / LAB-001

## Objective

Carry out the approved IDEA-034 Universal Numerical Data Storage & Adaptive Terrain Compression research in Geeboh/TADA-Labs as LAB-001. **The authoritative sixteen-item IDEA-034A–P register has been supplied and transcribed into [the live roadmap](../projects/LAB-001/ROADMAP.md).** See the [founding approval and reconciliation](../projects/LAB-001/FOUNDING-RECONCILIATION.md) for the original approval context. Do not treat these definitions as missing.

## Startup

1. Verify canonical checkout, origin, main head, pending work, worktrees, GitGuard and OMP settings. Preserve all changes; bounded temporary operational worktrees are permitted.
2. Read README.md, CHARTER.md, AGENTS.md, docs/PROJECT-REGISTRY.md, projects/LAB-001/CHARTER.md and ROADMAP.md.
3. The founding PR #1 was merged at `96dfd2c4c464eb333df626a78a653547fe0b18ad`. Reconcile the live checkout and any outstanding follow-up PRs; preserve later work and do not recreate the founding PR or renumber approved work. Confirm approved standards against authoritative TADA source before asserting compliance.
4. Inspect relevant TADA datasets and NEXUS/RESILIENCE/SENTINEL/CURRENT interfaces **read-only**. Do not alter TADA or delay its RC1.
5. Start with IDEA-034A, B, C, K: audit DEM format, grid/datum, precision/nodata and metadata; build representative real-data fixtures, source hashes, numerical and analytical fidelity tests, an optimized tiled GeoTIFF benchmark and reproducible harness.
6. Benchmark lossless-qualified LERC_ZSTD, ZSTD+predictor, Blosc2+Bitshuffle and lossless predictive residuals. Extend to other qualified codecs where useful. Verify availability and exactness instead of asserting they work.
7. Record storage bytes/sample, cold/warm geographic-window latency, I/O amplification, decode/encode throughput, peak memory, transfer bytes, update/recovery performance and analytical correctness. Include raw data, environment, commands and provenance.
8. Proceed by evidence through adaptive blocks, independent retrieval, shared numerical access, content IDs, multiresolution, recovery and universal numerical storage, preserving source-format independence.
9. Explicitly include IDEA-034P **SENTINEL and CURRENT** and NEXUS/RESILIENCE relationships when preparing interface proposals. Do not edit TADA without a separate admission decision.
10. Use scoped tests, independent review, reviewable PRs and exact-head merges under standing governance. Report commits, results, caveats, risks and next experiment.

## Non-negotiable

- Lossless authoritative numerical terrain by default. Quantization only when exactly reversible or explicitly qualified as lossy.
- Benchmark optimized GeoTIFF fairly; avoid a proprietary format unless measured evidence supports one.
- Preserve dataset units, datum, no-data, metadata, integrity, bounded recovery and resource-conscious execution.
- No TADA RC1 scope expansion, production deployment, destructive change or GitGuard bypass.
- No fabricated results or premature claim that IDEA-034 is implemented.
