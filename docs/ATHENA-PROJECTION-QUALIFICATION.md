# ATHENA native projection and contention qualification

## Why a faster database was insufficient

The native adapter originally retained a single projector, wrapping a result's
claim transition, immutable evidence acknowledgement, follow-up generation,
trend scans, discovery merit and cross-lab writes into one serializable
transaction. At 64 slots, the durable 192-slot safety bound could be exhausted
while all workers were idle. One retry also disabled all admission. PostgreSQL
can overlap independent transactions, but serializable predicate dependencies
and shared trigger rows can still abort otherwise unrelated writes.

## Path audit

| Path | Change or retained boundary |
| --- | --- |
| Worker publication and validation | Pure trial, review and comparison validation no longer opens a redundant catalog-verified session. Generated method validation retains its database replay. Immutable receipt fsync and archive verification are unchanged. |
| Receipt projection | Separate trial, structural comparison, review stripes, and special-method/timing lanes; bounded independent retries and lane-specific adaptive batch sizes. Narrow native result-only transactions lock exact claim rows (trial before review), retaining checks and triggers. |
| Scientific derivation | Ordinary trial and structural comparison outcomes commit first; a namespaced pending obligation and the original journal remain until scientific derivation commits. Derivations, generated methods, owner decisions and admissions retain serializable isolation. |
| Timing and lifecycle | Timing studies wait for outstanding native receipt/derivation work. Stop drains work, journal replay precedes recovery, and storage transfer rejects unresolved obligations. No schema change or evidence rewrite. |
| Research reservoir and methods planning | Native continuous operation schedules replenishment and method planning off the admission loop; existing control, resource and scientific eligibility checks remain. |
| Knowledge exchange, extraction, editor, META and status API | Existing independent workers and bounded/streaming reads retained; overlapping transaction failures do not justify bypassing the evidence, approval or schema contract. |
| Supervision | Distinguish primary projection debt, committed evidence awaiting derivation and independent lane conflicts. Preserve configured physical slots and the existing three-wave durable debt ceiling. Scientific admission leaves measured review headroom only while independent review demand and memory availability are observed; it is released as derivation debt or demand recedes. |

A result marked complete is durable evidence, not an accepted scientific result
or permission to publish. A retained analysis obligation is not a separate
scientific receipt. It requires the original pinned record and is removed
atomically with its derivation. An orphan obligation fails closed on startup.

## Qualification

Run the complete offline qualification, native PostgreSQL contract and
operational tests, including three overlapping 64-slot mixed waves with actual ABBA
measurements and independent verification against a 66,000-row historical
ledger. Hold a row of one review lane while a structural result commits.
Check the actual aggregate durable debt against the 192-slot bound. Exercise replay across the acknowledgement/analysis/retirement boundaries.
Check the source and evidence manifests, and confirm no autonomous acceptance
or rejection of scientific trials.

The fixture is not a production throughput benchmark. The host's CPU, ZFS,
database configuration, receipt mix and concurrent analysis determine the
actual rates. After deployment, observe sustained slot occupancy, oldest
receipt and derivation age, completed trials and independent reviews per five
minutes, per-lane conflict counts, and drain time. A full ledger audit or
storage checkpoint is intentionally not a normal scheduling operation.
