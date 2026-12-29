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

## Direct native receipt intake (second contract)

A new PostgreSQL authority retains the complete canonical receipt in the
portable `receipt_objects` table. An existing authority first updates to
this release in its exact legacy catalog. After that update succeeds,
`athena storage receipts --start` stops admission, drains the dashboard and
activates the additive catalog under exclusive lifecycle and authority locks.
It can be repeated. The old runtime refuses the new catalog; the current
release can still export and reverse-transfer to SQLite, retaining complete
receipt records. A software rollback across the catalog boundary requires
a compatible release. No historical journal, archive or decision is deleted.

On the normal native continuous path, one bounded intake writer coalesces
validated records by attempt into a synchronous commit (at most 32 records
and 16 MiB per batch). A worker retains its slot until the database
acknowledges the exact record or the bounded local journal fallback is
durable. Reconnecting and comparing the exact attempt, checksum and bytes
resolves an uncertain commit. Conflicting records, authority changes and
integrity failures fail closed. SQLite and finite execution retain the
journal path. Old content-addressed archive references remain verified.

The existing asynchronous projection and derivation workers then verify and
apply each durable object. Independent structural receipts can be projected
on idle writers; shared scientific derivations remain serialized. Restart
projects unacknowledged native objects, outstanding analysis markers and
fallback files before recovering interrupted claims. A fallback file and an
identical committed object produce one result. Successful parameterized
studies avoid a second standalone report file. Root, timing and failed
reports retain their file contracts.

The safety cap remains three times the configured slot count. Sustained
receipt delay, conflict or slow intake triggers bounded pacing and fewer
additional study writers where supported by the measured cause. Healthy
observations restore capacity. The configured slots, approval authority and
memory, disk and timing isolation constraints are unchanged. Each automatic
sample contains bounded stage durations, CPU/I/O/memory pressure,
authority-scoped PostgreSQL waits and database or cluster counters where
available. A separate watchdog notices a blocked director even when its
normal sampling loop cannot advance. `athena diagnose` collects seven samples
over 30 seconds plus recent automatic slowdown records, or
`athena diagnose --seconds 0` takes one sample. It does not export credentials,
SQL text, job identities or raw evidence.

Shutdown reports worker and receipt counts separately from the active join
stages. Native receipt writers, scientific analysis, publication and other
pools must finish before the dashboard lock authorizes handover. No lock file
should be manually removed. The first upgrade still drains the previously
running version and may show only legacy counts.

## Benchmark interpretation

Isolated PostgreSQL fixtures with 100,000 historical studies demonstrated
that set-wise structural primary projection reduces the 32-result batch from
289 adapter calls to approximately ten, before additional native receipt
checks. Derived follow-ups required approximately 336 calls versus roughly
900. Full META analysis of 12,000 synthetic packet-shaped trials averaged
1.05 seconds versus 3.43 seconds on the previous implementation. Separate
indexed history and review queries avoided full-history hash joins.
Independent directory syncs overlap at most four-way without skipping
required durability barriers on the fallback path.

These measurements establish isolated improvements. They cannot determine
the live host's storage latency or attribute system-wide I/O pressure to a
specific device. The supplied six live samples showed roughly 52–57% full
I/O pressure over 10-second windows, with CPU and memory pressure near zero
and no blocked PostgreSQL sessions captured. A short sample may miss
intermittent database waits. The diagnostics preserve that distinction; no
automatic cluster-wide setting or storage device change is made.

Qualification includes both receipt paths over three overlapping 64-slot
waves with a 66,000-trial history, replay after interruption, exact
acknowledgement, archive and native evidence verification, old-catalog
activation, reverse transfer and conflict isolation. A production measurement
on the actual ATHENA host remains essential.
