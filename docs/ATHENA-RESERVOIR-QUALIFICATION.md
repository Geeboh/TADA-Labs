# Reservoir and learning performance qualification

Baseline: 718a4b6cd8c045dd8fc6619cfab11667614bbfea.
The two 120-second operator exports showed 5.15 and 2.97 GiB of database
block reads (previous 65.53 GiB), but only 1664 and 1033 native receipts.
The latest queue was empty in 17/25 samples. A learning step reported
6.076 s elapsed with 0.034 s scanning. These observations are not a matched
production benchmark or a proof of the cause of unmeasured time.

## Concurrent boundaries (STD-CSE-01, before implementation)

The director remains the only scheduler. Refill candidates are speculative,
not commitments. The existing SERIALIZABLE writer or SQLite BEGIN IMMEDIATE
transaction owns cursor advancement, deduplication, parent lookup, insertion
and removal of a lead. A preparation cursor must match the authoritative
cursor inside that transaction; otherwise discard the preparation and
regenerate. No external snapshot can authorize work or erase a lead.
Pause, pin, timing fairness and hard claim budget checks remain unchanged.
The single historical worker owns the learning state file; the cache lock
precedes use, and writes are subordinate to verification, never authority.
HTTP and SQL observers use bounded in-memory samples, consumed asynchronously;
no new request-side disk I/O or SQL. The observer reports missing samples.
Global database and filesystem settings are not changed by the runtime.

## Matched qualification

PostgreSQL 16, fsync, synchronous commit and full-page writes enabled.
65 distinct leads plus duplicate/already-asked aliases; scalar/batch/batch/
scalar rollback transactions, exact question, recipe, lineage and provenance
parity: 43.866 / 11.028 / 13.015 / 45.143 ms. Independent reviewer repeated:
50.779 / 9.259 / 7.488 / 42.602 ms. This establishes a repeatable local win,
not a live throughput guarantee. Native claim and recovery batches retain
ordered pages, IDs, parent depth and unique stamps; a stale prepared cursor
cannot authorise new work. Native history backfill retains exact first-seen
merit accumulation and source uniqueness.

Rejected alternatives: split lateral ranked-claim lookups were slower on
sparse 70k history. A server-side INSERT RETURNING byte-compare receipt
variant failed the matched gate (32 x 64+ KiB receipts, ABBA elapsed ms
107.613 / 124.011 / 65.290 / 61.489). Keep exact locked readback and synchronous
commit unchanged; add separate decode, insert, readback and commit timings.
No evidence guarantees are traded for speed.

The warm analytical fixture (2,000 rows) took 0.125 / 0.773 / 0.104 s for
source/cold/warm reports, moving 8,571,000 -> 0 packet payload bytes on
warm reuse. This measures existing warm-cache benefits, not a new full
census speedup. Opportunistic cache refresh remains bounded and nonblocking
on lock acquisition; disk save cost must be measured.

## Coverage / remaining qualification

| Path | Local outcome and next measurement |
| --- | --- |
| Admission/replenishment | Matched lead fixture and exact recovery/cursor tests; measure real useful throughput, eligible idle time, refill p95 and serializable retry rates. |
| Native receipt/derivation | Preserve exact verification; new phase observations distinguish decoding, SQL, readback and durable commit; measure actual bytes/s and WAL stalls before modifying the protocol. |
| Historical/predictive learning | Bounded overlapping native census turns, nomination every fourth eligible zero-debt turn, proof/cache parity, and timings for open, scan, proof, forecast, nomination and publication; measure complete census duration, predictive sample size and baseline-relative error. |
| Read amplification | Existing catalog-verified indexes/projections retained; bounded call-site timings for execute calls >=2ms or failures; excludes stream/hydration and fast calls, no raw SQL/binds. Obtain actual live attributed query plans. |
| Dashboard | HTTP p95/p99 and operational endpoint stage; measure availability/freshness and real user-visible latency under saturation. |
| PostgreSQL/ZFS | No storage relocation, global mutation, durability relaxation or production DDL. Existing session profile and qualified table/index maintenance remain; cluster settings need live ownership, memory/disk budget, reversible measured trial. |
| Lifecycle, approvals, publications, transfers | No new authority or contract changes; exact-head CI plus independent gate required; publication freshness and end-to-end recovery need live observation. |

Stop reason: live measurement/authority boundary, not whole-system
diminishing returns. Under STD-POC-01, retain negative results and
reprofile using comparable live exports. Transfer lessons under STD-KTR-01
without modifying receiving projects or their approval authority.
