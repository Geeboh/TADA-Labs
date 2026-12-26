# FRA-01 · Complete 8-bit Representation Atlas & Novel Compression Research

**Owner-approved research, 26 December 2026.** The owner chose FRA-01 as the project code. No separate parent IDEA number was supplied. [Roadmap](ROADMAP.md) · [First experiments](BENCHMARK-EVIDENCE.md) · [OMP handoff](../../prompts/fra-01.md)

## Research question

How few mathematical rules do we need to describe a useful family of byte relationships, and when does a decoder save storage or work by exploiting them? A second question drives the instrumentation. Which recurring mistakes, near ties or surprising successes point to a relationship missing from the atlas?

The first [atlas](ATLAS.md) makes the distinction tangible. Seven primitives can reach every byte from zero within five operations. Increment alone also reaches every byte if allowed 255 operations. Neither result tells us how cheaply we can reconstruct a sequence. Choosing and encoding a rule can cost more than sending the byte. A bijection merely permutes the 256 symbols. For a lossless gain we need structure across symbols or a nonuniform source, with every piece of side information accounted for.

## Scope and evidence

The owner approved exhaustive exploration of the 8-bit domain, a novel lossless compressor as an experimental instrument, detailed observations on known corpora and a path to continuous self-improvement. The [A–Z register](ROADMAP.md), primitive choices, data splits, resource limits and specific corpus choices are working proposals and implementation decisions. They can change with evidence. The [LAB-F01 register](../LAB-F01/ROADMAP.md) retains its own IDs. The owner approved the eight [fringe experiments](FRINGE.md), expanded instrumentation, cross-project invariance testing and purpose-specific compilation in FRA-01 on 26 December 2026. Preserve the original research code and every versioned result.

| Claim | Evidence required | Limit |
| --- | --- | --- |
| Complete byte census | A declared grammar and bound, every program on every byte, full-table equivalence, inverse checks and a reproducible dataset. | The space of possible mathematical expressions is unbounded. Completeness always names a grammar, domain and cost. |
| Minimum basis | Define the starting state, budget, costs and coverage predicate. Enumerate every candidate subset and cross-check by an independent method. | Reaching every value does not establish minimal storage, prediction error or decoder work. |
| Exact compression | Recover every original byte with a separate decoder. Include lengths, framing, indexes if required, shared costs, checksums, exceptions and fallback. Keep malformed and interrupted cases visible. | A sample win applies only to its declared comparison. General novelty and production suitability remain open. |
| Useful learning | Preserve candidate rankings, failures, rejected alternatives and decisions. Reproduce a change from pinned development inputs and score a frozen selector independently. | Validation used for selection is development data. Repeatedly inspected tests become regression fixtures. |
| Useful access or resilience | Verify reads and recovery against originals. Price an index, recovery information, lost regions and reconstruction effort. | Detection alone cannot restore lost bytes. A known in-memory offset does not establish storage latency. |

The core experiment runs offline with Python 3.12 on Linux. It uses deterministic enumeration, simplification by full-map equality, binary matrix reconstruction, small-integer factorisation and measured predictor selection. None requires a language model. [FRA1](FORMAT.md) fixes the meaning of each program ID so archived packets can be read without the search history. The [cycle](CYCLE.md) selects among existing predictors locally. An optional continuing run may consume fresh authorised work within its bounds. It must leave code, historical evidence, evaluation data and decoder semantics intact. A new grammar or format gets separate compatibility tests and a new version when semantics change.

## Transfer in both directions · STD-KTR-01

Capture each transferable result in the [evidence log](BENCHMARK-EVIDENCE.md) or a linked experiment. Give the source and target project, revision, input identity, recovery contract, hypothesis, comparison, measured costs, failure conditions, replay command and disposition. Record what changed after the recipient tested it. Keep unsuccessful transfers available for reconsideration when data, algorithms or hardware change.

| Recipient or source | Proposed exchange |
| --- | --- |
| LAB-F01 | Export the exact basis frontier and whole-map aliases. Import candidate simplifications and check every byte before merging equivalence classes. |
| LAB-001 and LAB-003 | Offer block-local residual accounting and verified affine matrices. The [FRX residual comparison v1](evidence/residual-code-comparison-v1.md) is negative: one generated family gained, known suites expanded, and the candidate was not adopted. Import permitted predictor failures as small fixtures; require bitwise recovery under the original contract. |
| LAB-002 and LAB-004 | Compare sparse exception costs, directory overhead and local reads. Import examples where metadata erased a payload win. Preserve mask and hidden-sample semantics. |
| LAB-005 / ARGUS, PHOENIX and SISYPHUS | Offer decoder independence, small-block expansion and damage-boundary tests. Import constrained-memory budgets, bootstrap and partial-recovery cases. |
| TADA and other projects | Route applicable findings, including negative results, to their existing research backlogs. Prefer reproducible, data-free examples over raw traces. |

These are proposed transfers. They do not imply recipient adoption or permit cross-repository writes.

## Operating boundary and disposition

**Status (2026-12-27).** The [residual comparison v1](evidence/residual-code-comparison-v1.md) is negative for adoption. FRA1 wire and decoder remain unchanged; further residual work and broader LAB-F01 follow-ups remain open.

Follow [AGENTS.md](../../AGENTS.md) and the [Lab Charter](../../CHARTER.md). Keep one guarded checkout, isolated work and one integration writer. Preserve LAB-001's active work and LAB-002's queued handoff. The FRA-01 branch has its own research objective. No change to parent TADA, its release scope or its data is authorised. External inputs require permission and a stable, verified source. Keep paths, raw third-party data, traces and mutable state private in Lab-owned storage. Check sources before and after access, including failures. Invalidate a changed run and never repair a source.

**STD-LCM-01 assessment.** This is a source-tree experiment. The pinned revision and replay commands support reproduction. Before any packaged release, assess installation, version selection, status, diagnostics, help, update, transactional activation, rollback, old-packet and state migration, and ownership-aware removal. Test recovery from a failed update and preserve user evidence. No system installation, automatic deployment or production integration follows from this branch.

## Decision log

| Date | Decision and basis | Revisit when |
| --- | --- | --- |
| 2026-12-26 | Record the owner-approved FRA-01 programme and autonomous first experiment. Keep the [finite atlas](ATLAS.md) and [wire contract](FORMAT.md) separate. | A new representation has a reproducible advantage or exposes a correctness issue. |
| 2026-12-26 | Retain [program 166](data/search.json) in the pilot bank. It reduced bytes on both designed splits. Retain the seven rejected trials as evidence. | Fresh families and complete resource costs support retaining, replacing or retiring a predictor. |
| 2026-12-27 | [Residual-code comparison v1](evidence/residual-code-comparison-v1.md) found a gain on one generated family, no final-control gain, and larger packets on both known suites. Reject FRX integration; retain the separate candidate and unchanged FRA1 contract. | A fresh independent family or materially different code hypothesis justifies a new pre-outcome protocol. |

The present disposition is continued experimentation. A well-supported negative decision satisfies a research question. A release or admission to TADA requires a separate decision.
