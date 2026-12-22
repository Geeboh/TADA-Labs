# LAB-001 — Proposed execution roadmap

**Interpretation:** This is a proposed sequencing for the approved IDEA-034 programme, **not** a replacement for the original IDEA-034A–P roadmap. Reconcile the original item descriptions and IDs first.

## Phase 0 — Discovery and source reconciliation
- Import authoritative IDEA-034 and A–P definitions with original wording, approvals, dependencies and source links.
- Inspect existing TADA terrain, numerical, NEXUS, source-window and relevant codec contracts read-only.
- Inventory terrain samples: varied resolutions, datatypes, nodata, highly compressible and difficult rasters.
- Record current hardware and resource constraints; freeze baseline versions and dataset hashes.
- Exit: traceable research matrix, acceptance tests and benchmark methodology.

## Phase 1 — Baseline harness
- Establish deterministic codecs/GeoTIFF baselines with consistent block sizes, preprocessing and checksums.
- Measure whole-file and representative window access, warm/cold caching, throughput, CPU, peak RSS, disk overhead and corruption handling.
- Exit: reproducible raw results, scripts, versions and machine profile.

## Phase 2 — Experimental numerical representations
- Evaluate reversible transform families: predictors, delta/residual, exact integer scaling where valid, bit packing and specialized entropy codecs.
- Compare per-block adaptive selection vs globally fixed choices, including metadata/index cost.
- Exit: comparative report and falsifiable decision criteria.

## Phase 3 — Indexed numerical store
- Prototype stable content identities, persistent dataset handles, independent blocks, spatial index, range coalescing, aligned windows and cache lifetimes.
- Evaluate deduplication, multiresolution layers, and streaming ingest without unbounded RAM.
- Exit: well-defined API, corruption/recovery test vectors and measurable bounded access.

## Phase 4 — Recovery and resilience
- Test checksums, partial block failures, restart/resume, interrupted imports, dependency depth, backward compatibility, garbage collection and reconstruction.
- Exit: recovery report and time/space/fidelity guarantees.

## Phase 5 — Consumer integration contract
- Prototype a read-only interface supporting numerical window queries for routing and terrain workloads.
- Record adapter requirements for NEXUS and existing TADA module architectures without modifying their released code.
- Exit: compatibility and resource budget report.

## Phase 6 — Qualification and disposition
- Repeat benchmarks across representative hardware and datasets, confirm reproducibility, compare trade-offs and prepare a candidate adoption dossier.
- Exit: independent acceptance review, documented limitations and explicit adopt/defer/reject recommendation.

## Evidence policy

Do not mark a phase complete from a design document or synthetic benchmark alone. Report dataset provenance, hashes, tool versions, command lines, cold/warm semantics, hardware, compression settings, and any quality/error tolerance. Keep raw results accessible and compare exact-equivalence cases fairly.
