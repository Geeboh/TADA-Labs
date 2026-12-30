# ATHENA performance audit — 30 December 2026

Baseline: c5b13ce970c43d73485316809dbe8bfd99865214. Scope: source review of
ATHENA and isolated Python 3.12 / PostgreSQL 16 / DuckDB fixtures. No live
host, ZFS, installation or production database changes. The live corpus and
actual research, learning, publication and resource rates are not available.

## Iterations and qualification

Receipt preparation previously parsed the same validated JSON more than once,
reparsed the factored result, encoded or hashed identical bytes repeatedly,
and decoded authenticated pointers twice. Return already validated objects;
retain canonical checks, identity, address, checksum, reconstruction, and
byte-exact archive equivalence. Existing proof contracts remain identical for
only the three exact return-only function source changes. Future validator
edits invalidate proofs. Unrelated cache hits can now proceed during one
bounded cache miss; misses retain full segment and object validation and
recheck file identity before publication. No change to durability barriers.

Matched synthetic receipt preparation (512 x 4 KiB, 96 x 80 KiB, 24 x 1 MiB;
canonical envelope overhead extra), same exact output digest and bytes, using
baseline cold_storage.py in the candidate dependency environment. Independent
review additionally compared 1,500 deterministic valid/invalid receipt/trial
cases and reconstructed the old proof contract. Benchmark checks the timed
kernel, not a full migration, PostgreSQL COPY or ZFS sync. Three short ABBA
experiments: 16.2%, 8.6%, and -7.6% minimum pair gain (last inconclusive).
Longer eight-repeat ABBA: 3.006 s -> 2.633 s mean elapsed (12.4% reduction),
2.999 s -> 2.624 s CPU, minimum matched gain 8.2%, peak RSS ~68 MiB across
arms. The longer run decreases short-stage noise; no universal speed claim.
The reproducible script is scripts/benchmark-athena-performance.py; the
qualification record includes exact input, source and output hashes.

Native inbox iteration: compared exact readback baseline vs server-side
comparison CTE, then binary-bound CTE, then binary-bound insert with exact
readback. The first CTE regressed 1 MiB receipts (baseline 0.74–0.80 s vs
candidate 0.87–1.07 s per 24 receipts), despite output parity. Binary CTE
remained mixed. Binary insert initially improved the largest fixture, but
with ordered production-sized batches the 1 MiB repeat included a regression
(0.853 -> 0.974 s). Smaller fixtures were inconsistent. All variants rejected;
unchanged native receipt write path and exact readback retained, including
ambiguous commit retry. Added a wide-batch exactness/conflict rollback test.
No extrapolation from cached proof rows/s to newly streamed bytes/s.

## Coverage and remaining measurements

| Paths examined | Outcome and remaining work |
|---|---|
| Doctor, cold storage, evidence, publication barriers | Remove duplicate validation work; exact parity, cold restore, compaction and warm cache concurrency tests. Measure source COPY, actual bytes/s, compression, sync and full startup inventory on live storage. |
| PostgreSQL ledger/native receipts, pending/restart and indexing | Rejected unqualified native write variants. Existing qualified indexes, catalog/authority checks and drain retained. Live query plans, WAL, locks, checkpoints and physical reads/writes not measured. |
| Director, unified scheduler, admission, shutdown, editorial | Editorial generation polled only when refresh can run; queued trial scoring avoids redundant fetch and zero update. Final edition check retained. Measure eligible idle time, throughput and drain on real load. |
| Result projection, derivation, review, recovery | Existing durable claims, bounded workers and retry limits unchanged; independent review identified possible serializable contention and corpus-dependent costs. Need matched production-sized stage benchmarks. |
| META, analytics, forecasts, lineage, discovery and knowledge transfer | Full corpus scans and sequential forecasts remain measurement candidates; no skipped historical records/decisions or approximated science. Measure evidence consumed, learning lag and predictive qualification. |
| Dashboard, publication, knowledge library | Existing coalesced snapshots and independent publication unchanged; measure HTTP tail latency, source freshness and export work. Witness verification must not be skipped. |
| Installer and shutdown | Existing watchdog, qualified pinned runtime, and drain/reclamation safeguards preserved. Measure installation phases on actual corpus. |
| Host resource topology and storage | No relocation or tuning changes. User's supplied ZFS snapshot showed 92% pool allocation and high variable write latency. No fixture establishes live storage bottleneck contribution. |

The stop reason is a measurement/authority boundary, not whole-system
diminishing returns. Under STD-POC-01, retained negative results and unresolved
paths must feed the next profile. Keep official research, historical decisions,
all release/approval controls and host GitGuard intact. Transfer the method
under STD-KTR-01; receiving-project adoption is separately qualified.
