# LAB-F01 · Fringe Lab 01

**Mathematical representation and algebraic deduplication**  
Owner-approved research · F01-A–T on 25 December 2026, F01-U–AV on 26 December 2026. The source is the owner's LAB-F01 discussion, including the eight fringe hypotheses and the approval for systematic invariance testing. No parent IDEA number assigned.

[48 research directions](ROADMAP.md) · [Working experiments](../FRA-01/FRINGE.md) · [Knowledge transfer](TRANSFER.md) · [OMP mandate](../../prompts/fra-01.md)

## Problem

Several observations may share structure even where their bytes differ. Can we factor their mathematics, preserve exact distinguishing information and answer useful questions with less reading, computation, transmission or recovery work? Which properties emerge, and which disappear when an optimiser simplifies a description?

The number of equations alone is a poor objective. Count models, parameters, precision, dictionaries, residuals, masks, indexes, proofs, bootstrap dependencies and the effort of learning and executing each representation. Compare at equal fidelity, access and repair budgets. Keep alternatives when their strengths differ. A compact expression may require costly evaluation or concentrate failures in a single shared term.

## Discovery-ready architecture

1. Preserve source identity, units, coordinates, datum, sample convention, validity, time, provenance, precision and disagreements. Separate observations from hypotheses about a shared physical cause. An exact residual or opaque fallback preserves the source.
2. Give the mathematical description typed, versioned semantics. Equivalent real expressions can disagree under a machine arithmetic contract. Label the actual claim as bitwise, numerical, algebraic, query-specific, topological, observational or explicitly bounded.
3. Compile a purpose-specific view from that description. Declare supported questions and domain, required dependencies, whether a view is sufficient for full reconstruction, and what missing information does to an answer. A certain answer must hold in every admissible completion. Otherwise give a certified bound or UNKNOWN. A broken contract is an error.
4. Keep a small stable reference evaluator. Check replacement evaluators against preserved packets, source bits and promised secondary properties. Separate an evaluator upgrade on identical old bytes from rewriting an archive. Price migration, interruption and rollback separately. Do not optimise away secondary information carried by a choice of expression.
5. Keep knowledge reusable without requiring another project at runtime. Record counterexamples and negative results under [STD-KTR-01](TRANSFER.md). A new theorem, cheaper primitive or changed machine can reopen a rejected comparison.

## Experiments and acceptance

FRA-01 is the bounded testbed. The [first replication](../FRA-01/FRINGE.md) covers addressing, prefix limits, damage, alias parity, lost baselines, aggregates, terrain connectivity, compiling query views, integer arithmetic, invariance and deterministic search. The [FRA-01 charter](../FRA-01/CHARTER.md) governs its codec. An eight-bit result does not establish wider generality.

For sampled or learned models freeze development and evaluation families before interpreting results. For finite searches publish the exact bound, witnesses, ties and independent oracle. Compare compression and useful answers against ordinary compressed blocks, materialised answers, direct scans and existing repair methods. Measure costs through the final user-visible answer. Test missing shared primitives, changed coordinates, masked data, pathological numerical ranges, broken dependencies and interruption. Reject false certainty. Document unsupported cases and label estimated and unavailable quantities.

## Decision log

| Date | Evidence and disposition |
| --- | --- |
| 2026-12-25 | Incubate A–T independently of TADA. Explore factoring across every kind of structured information. |
| 2026-12-26 | Approve U–AV and cross-project discovery reuse. Keep the independent scopes of LAB-F01 and FRA-01. Use the latter as the first implementation. |
| 2026-12-26 | Retain early queries and selective resilience as experiments. Reject unmarked alias recovery. Revisit with independent profile protection. Reject blanket integer conversion and unconditional byte remapping. |

Use the repository [charter](../../CHARTER.md) and [agent rules](../../AGENTS.md). LAB-001 stays active and LAB-002 retains its queue. This work has no separate runtime installation. For any future package assess STD-LCM-01 via the FRA-01 lifecycle record, including a reference reader, migration and recovery. Release, external deployment and TADA admission remain separate decisions.
