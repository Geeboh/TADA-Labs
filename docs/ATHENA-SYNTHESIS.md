# ATHENA-SYNTHESIS — Knowledge & Discoveries

Open **ATHENA Intelligence → Knowledge & Discoveries**. This extends
ATHENA-META, not a second experiment scheduler, department ledger or public
publication pipeline. It uses the existing bounded historical census and
authenticated packet/replay caches where available. No schema migration.

- Index digest-checked non-rejected trial questions across **all** labs,
  retaining negative/mixed/inconclusive outcomes. The graph selects exact
  question matches, not fuzzy semantic equivalence, and exposes source trial
  references, observed review state and recorded input-hash matches.
- The rotating hash-ranked sample has bounded question and witness capacity;
  disclose omitted observations and witnesses. Results are a rolling view,
  not a live authoritative snapshot. New/revised evidence is reconciled on
  subsequent passes; no original record is deleted or modified.
- Structural comparisons use the existing replay and proof cache, with
  source-family witnesses. On alternate existing nomination turns, propose
  composition of two replayed methods across families. Recheck their exact
  source snapshots in the existing admission transaction; existing dedup,
  running/pause policy, frontier and independent qualification still apply.
  A composite lead is not a finding, success or general proof.
- Existing exchange routes are shown with source and target references,
  including pending/failed/rejected targets. Existing Decision Centre handles
  denied/deferred reconsideration; the synthesis screen does not change any
  decision. STD-KTR-01 applies to every receiving project, not only TADA.
- Throughput and frozen/current source sequence spans are measured with
  existing historical-learning instrumentation. Spans include gaps and
  unfinished records, and are not exact completion backlogs. Batch budgets
  adapt to occupancy and journal debt; no extra worker or paid model is
  launched. Qualification of sustained capacity on a production-sized ledger
  must precede any assertion of live throughput parity.

## Concurrency and authority (STD-CSE-01, STD-ORS-01)

The existing historical-learning executor serialises its own passes. The
derived cache and graph are published together at the existing atomic
replacement point. Readers never obtain ownership from the cache; a missing
or invalid cache is advisory unavailable. A legacy in-flight pass cannot
claim full synthesis coverage. No database schema or authority transition,
new database writer, control lock, scheduler producer I/O, or dashboard
corpus scan is added. The bounded read-only query completes before replay or
nomination; nomination follows the existing transaction/admission ordering.
Exact-head review, independent rechecks and receiving admission are still
required. Source mutations during a rolling census can be visible until the
next reconciliation; graph status explicitly records observed, not live,
review. No paid deep dive is started or approved by synthesis.

## Qualification boundaries

This initial implementation is a bounded local synthesis increment, not a
claim of exhaustive semantic extraction or a universal relationship graph.
Public discovery publication and the comprehensive inventory/transfer
contracts continue through existing services. Cross-project links outside
the current authoritative ledger require separate evidence ingestion.
Current rate is a batch measure, not a sustained end-to-end throughput claim.

### Local profile and qualification evidence

The source snapshot was reconstructed from the connector at
`f9bd8ac5d582f06e1fa80c9215e218bc03799be4` and every original blob verified.
An isolated Python 3.12 synthetic microprofile of 100,000 index observations
(2,000 distinct question strings, seven labels) processed the input in
approximately 0.73 seconds, with a 238,392-byte JSON index; 128 question
groups retained, 93,600 observations explicitly omitted by capacity.
This is an index-only measurement, not ledger/host or sustained throughput.
The high omission rate on diverse inputs motivates increasing coverage via
future separately benchmarked indexed projections; no scientific result is
deleted. Tests cover real WAL writer contention, withdrawal reconciliation,
legacy partial coverage, raw/projection parity, sample limits, bounded
allocation, composite provenance and stale source refusal.
