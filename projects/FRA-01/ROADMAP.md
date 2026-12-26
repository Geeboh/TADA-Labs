# FRA-01 · A–Z research roadmap

[Charter](CHARTER.md) · [Atlas](ATLAS.md) · [Wire format](FORMAT.md) · [Benchmark protocol](BENCHMARK.md) · [Evidence](BENCHMARK-EVIDENCE.md) · [Cycle](CYCLE.md) · [OMP handoff](../../prompts/fra-01.md)

The programme and FRA-01 identifier come from the owner. The letters and titles below preserve the proposed organisation of that programme. They do not create additional IDEA IDs, release gates or a claim that the whole agenda is complete. **Measured** means a bounded result is available. **Pilot** means only part of the workstream is exercised. **Open** means a proposed experiment remains.

## Proposed register

| ID | Workstream | Evidence and next experiment |
| --- | --- | --- |
| FRA-01A | Formal definition of the 8-bit information space | **Measured.** All 256 unsigned values, zero start state, modular arithmetic and unit operation costs. Keep the domain explicit in every comparison. |
| FRA-01B | Mathematical primitive registry | **Measured.** Fifteen invertible primitives plus identity. Preserve stable IDs and compare new operations by the maps they add. |
| FRA-01C | Representation enumeration engine | **Measured.** Evaluate all 241 programs of length zero to two on 256 bytes. Replay the 61,696 outputs before increasing the bound. |
| FRA-01D | Canonicalisation and equivalence classes | **Measured.** Retain 197 distinct full maps and all 44 aliases. Test whether eliminating repeated evaluations affects cost or tie outcomes. |
| FRA-01E | Symmetry and invariant discovery | **Measured.** Thirty rotation/reflection classes and 99 distinct GF(2)-affine maps. Test whether orientation metadata consumes any saving. |
| FRA-01F | Representation relationship graph | **Measured.** Enumerate 3,840 labelled edges and shortest witnesses from zero. Compare other starting states and charge their selection. |
| FRA-01G | Algebraic deduplication | **Pilot.** Whole-map equality removes duplicate search candidates. Measure sharing across blocks including identifiers, access and failure costs. |
| FRA-01H | Transformation composition | **Measured.** Test every ordered pair, its inverse and cycle structure. Screen longer expressions for shorter equivalents before enlarging the decoder. |
| FRA-01I | Minimal mathematical basis discovery | **Measured.** All 32,768 primitive subsets checked through eleven steps. Compare tied minima under description length, observed CPU cost and predictor utility. |
| FRA-01J | Computational cost modelling | **Pilot.** Separate unit steps, stored bytes, warm CPU and wall time. Calibrate cycles, memory traffic and energy on named hardware where available. |
| FRA-01K | Representation search and optimisation | **Pilot.** Rank marginal discovery gains and replay on validation. Compare greedy additions with removals, replacements and the exhaustive byte-cost control. |
| FRA-01L | Recursive and hierarchical representations | **Open.** Describe the atlas using its own repeated structure. Price the bootstrap, depth bound, expansion and complete independent reconstruction. |
| FRA-01M | Alternative information addressing | **Pilot.** Read an independent block at a supplied offset. Compare stored offsets, checkpoints and calculated addresses over a pinned query trace. |
| FRA-01N | Emergent resilience investigation | **Pilot.** Corruption and truncation checks exercise explicit checksums. Compare with and without redundancy to isolate any intrinsic detection or recovery. |
| FRA-01O | Novel lossless compressor | **Pilot.** FRA1 tries exact, sparse, bitmap and packed predictions with raw fallback. Separate block selection gains from framing loss and external baselines. |
| FRA-01P | Reference decoder and correctness verification | **Pilot.** Independently implement the maps and decode frozen vectors. Extend exhaustive short-input, malformed-packet and cross-version checks. |
| FRA-01Q | Comprehensive research instrumentation | **Pilot.** Record candidate errors, ties, cost gaps, winners, components, timings and trace overhead. Measure trace I/O and retention costs independently. |
| FRA-01R | Standardised corpus benchmarking | **Pilot.** Use separate synthetic partitions and pinned historical corpora. Expand only with verified inputs, licences, overlap checks and declared controls. |
| FRA-01S | Automated secondary discovery | **Pilot.** Use discovery-block alternatives to propose local bank changes. Mine co-occurring primitives and recurring residuals for a new falsifiable hypothesis. |
| FRA-01T | Negative results and anomaly analysis | **Pilot.** Preserve rejected IDs and expansion cases. Reduce each anomaly to a replayable fixture with a plausible cause and a counterexample. |
| FRA-01U | Cross-corpus relationship discovery | **Pilot.** Check exact overlap before interpreting results. Compare per-family gains, losses and rankings on unrelated sources without feeding test scores back into selection. |
| FRA-01V | Retroactive mathematical optimisation | **Open.** Replay an old packet with its original decoder. Encode a separate candidate, verify equality and include migration work, temporary space and rollback costs. |
| FRA-01W | Scaling beyond 8 bits | **Open.** Compare composed byte rules against a bounded 16-bit control, including cross-byte carry and byte order. Keep wider-domain claims separate. |
| FRA-01X | Reproducibility and independent verification | **Pilot.** Cross-check bit-parallel coverage by ordinary set traversal. Repeat the frozen experiment in a second clean environment and explain any discrepancies. |
| FRA-01Y | Distributed mathematical discovery | **Open.** Partition a finite search into reproducible local shards. Reject duplicate or missing work, replay contributions and compare with a single-worker result before considering distribution. |
| FRA-01Z | Cross-project knowledge transfer and publication | **Pilot.** Record evidence and proposed recipients under [STD-KTR-01](CHARTER.md). Track recipient replay and rejection. External publication needs appropriate permission. |

## Approved LAB-F01 extension · 26 December 2026

All eight fringe questions and expanded measurements are part of FRA-01. The [48-item register](../LAB-F01/ROADMAP.md) tracks the broader research. [Replay results and limitations](FRINGE.md) supersede earlier Open labels only for the bounded experiments below. Preserve historical results and IDs.

| FRA-01 work | Current implementation and unresolved question |
| --- | --- |
| D, E, G, H, P, V | Full-map invariants, alias failures and old decoder checks. Test a second evaluator on unchanged packets. |
| I, J, K, Q, S, T | First-answer distributions, exact limits, alternative layouts, optimiser history, counterexamples and operation costs. Measure physical reads and energy where available. |
| L, M, N, W | Early mask queries, signed 16-bit pairs, multibit errors, grouped losses, aggregate repair and minimax forests. Test independently framed streams. |
| O, R, U | **Pilot.** [Residual-code comparison v1](evidence/residual-code-comparison-v1.md) measured one separate order-0 code on frozen generated roles and known pinned suites; FRX lost overall. Remaining composition questions and other follow-ups stay open. |
| X, Y, Z | Independent oracles, loss under even-only sampling, shared uncertainty and [recipient tests](../LAB-F01/TRANSFER.md). Distribution and external adoption remain open. |

## Order of work

1. **Establish the baseline.** Regenerate [atlas v1](data/atlas.json) and [the first search](data/search.json). Compare exact bytes, test independent reconstruction and isolate any discrepancy before using that run. Preserve old vectors, failed alternatives and evidence files.
2. **Test a frozen selector.** Fit only on discovery and validation. Use the separate synthetic test and pinned Canterbury and Calgary members for evaluation. Compare complete bytes per case against raw, zlib, bzip2 and Zstandard when available. Record optional controls that could not run. Preserve provenance, duplicate findings, access costs and limitations.
3. **Exercise local learning.** Run bounded work first. Verify restart, duplicate handling, state integrity, candidate rejection and rollback. Confirm previously encoded packets remain usable. For optional continuous operation, wait for new authorised inputs when work is exhausted. Avoid repeating an unchanged search. Keep evaluation corpora out of automated selection.
4. **Choose the next experiment from evidence.** A repeated miss suggests a predictor hypothesis. A frequent tie suggests simplification. Raw fallback concentrated around boundaries suggests a block-size comparison. Change one factor at a time, keep the previous selector as a control and use a fresh unseen family for a new generalisation claim. Publish the negative finding internally if the added work cannot pay for itself.

A bounded run ends with the tested revision, input identities, exactness and corruption outcomes, relative and absolute costs, unresolved dependencies, disposition and a replay command. Missing external data leaves that comparison open. Continue independent work and identify the precise missing input. Continuous monitoring and the open research questions have separate lifetimes from the first reproducible experiment.
