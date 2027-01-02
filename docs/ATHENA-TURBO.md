# ATHENA TURBO — first measured increment (2 January 2027)

Owner-approved performance programme; pinned baseline
`4d5f0d063b1a2fe6cb8916e0b200098d256841c4`. This is a bounded candidate,
not a declaration of full programme completion or production readiness.
No live host access, database/global tuning, installation, evidence mutation,
release-scope change or research interruption. GitGuard remains required on
the owner host; publication uses the already approved isolated PR exception.

## Profile and compare (STD-POC-01)

The supplied snapshot reports p95: durable receipt reconciliation 107.26 s,
native receipt lookup 92.68 s, archive integrity 13.64 s, scheduler readiness
7.99 s, historical scheduler 7.98 s, discovery history 6.63 s, documentation
4.41 s and ledger claim 0.405 s. These operations overlap and have different
work units. The history sample transferred 737.72 MiB and revalidated 116,805
packets. No live query plan or causal attribution is available.

An initial cProfile experiment on the compatibility fixture containing
116,805 generated records found 1.664 s for ten history turns; 1.436 s in
cross-lab mining and 1.393 s in SQLite execute calls. An initial forced rowid
plan improved the dense fixture but was **discarded** because sparse eligible
history can regress and PostgreSQL has a separate planner. The retained portable
candidate batches original-study leads across a bounded turn and requests only
the used cross-lab packet/provenance fields. No forced plan, new index, schema
change or source validation bypass.

Reproduce using baseline files recovered from the pinned revision, in an
isolated checkout:
```sh
python scripts/benchmark-athena-turbo.py /path/to/baseline/athena/discovery_frontier.py
python scripts/benchmark-athena-turbo-receipts.py /path/to/baseline/athena/result_journal.py
```

The history fixture injects 116,805 rows (including unrelated, rejected,
corrupt and valid matched cases) and 128 historic original studies. Fresh
identical copies are used for four subprocesses; the timed kernel is **20
bounded history turns**, not an exhaustive corpus scan. Fixture creation,
copy and output comparison are outside the timer. Source, output and
environment hashes are preserved in [ABBA evidence](ATHENA-TURBO-HISTORY-EVIDENCE.json).
Exact ordered logical lead/link/cursor/merit rows and provenance matched.
Mean elapsed 1.274 -> 1.019 s (20.0%); minimum matched pair gain 18.2%;
mean CPU 1.268 -> 1.019 s; peak RSS 100,245,504 bytes. A separately traced
comparison found fewer SQL calls; tracing was not used for the admitted
timing. These are local synthetic SQLite compatibility results, **not live
PostgreSQL speedups**, nor a benchmark of full turn scheduling or I/O pressure.
Native fixture parity is added to existing PostgreSQL CI.

Receipt experiment: remove the second canonical serialization for already
exactly matched direct receipts in the projector. Retained canonical decode,
locked readback and acknowledgment validation in the experiment. The
16-receipt local recovery fixture (512 KiB synthetic padding per receipt)
preserved exact committed receipt bodies, trial results/digests and
acknowledgments with idempotent replay, but average elapsed 0.485 -> 0.512 s,
minimum matched gain -39.2%. This short noisy test does not support adoption;
the serialisation change **has been removed**. [Negative evidence](ATHENA-TURBO-RECEIPTS-REJECTED.json)
retains the experiment's implementation hash; the candidate script profiles
future variants against a pinned baseline. Only the recovery and canonical
drain timing labels and the tampered-native-byte regression remain. No
durability barriers, archive proofs, drain assertions or native write path
changed. A native-scale recovery benchmark remains required.

## STD-CSE-01 / STD-ORS-01

Historical cursor, source observations and derived lead/link writes remain
inside the same existing writer transaction. First-seen logical lead order
and all unique provenance links are retained by the existing bounded
`_leads` batching primitive; no new mutex, reservation or lock order is
introduced. For PostgreSQL the existing serializable transaction and retry
mechanism remains the authority; for compatibility fixtures the existing
BEGIN IMMEDIATE transaction remains authoritative. Failure rolls back cursors
and lead writes together; prior historical records and rejected evidence are
not changed. Physical surrogate sequence gaps are not scientific identities.

The operational snapshot and observer are not new authority. The profile
priority table ranks estimated elapsed work (calls × mean) from the latest
existing bounded sample. Overlapping/nested durations must **not** be summed
as host utilisation or treated as causal proof. No new SQL, sampling, tuning
action, database configuration, raw evidence, query text or private host paths
are exported. Existing META tuning, qualification and rollback gates remain.

## Coverage register / stopping boundary

| Area | Current decision / next qualifying measurement |
|---|---|
| Receipt reconciliation and native lookup | Add recovery/drain timing, retain negative encoding result and exact byte regression. Existing optional native worklist and canonical fallback retained; measure worklist adoption cost, authoritative drain and pending recovery at ~1.74m identities and actual payload widths. |
| Incremental archive and startup | Existing immutable seal/expiry/generation fences and pinned lifecycle recovery retained. Measure cold/warm/mixed segment I/O, full verification and startup stages on actual corpus; do not replace a byte proof with stat metadata. |
| History and PostgreSQL | Batched original lead projection and narrowed cross-lab row fields; native parity test. Need native ABBA query plans, lock waits, WAL and sparse/late review cases under concurrent writer load. |
| DuckDB analytical projection | Existing authenticated summary, source fingerprint and reader/writer locking remain. Partial projection and raw transfer are unresolved; measure cache availability, valid hit rate, source bytes and analysis freshness during sustained load. |
| Scheduler/readiness/journal ingestion | Existing queue, batching, adaptive admission and durable commits unchanged. Instrumented historical turn and receipt recovery. Need sustained 64-slot mixed-admission, backlog, crash/replay, p95 and scientific throughput on native server. |
| Documentation | Existing separate service, cadence and independent witness verification retained. Need render/publish profiles on representative library; do not skip existing evidence. |
| Monitoring and self-optimisation | Added bounded advisory rank without producer I/O. Need longitudinal comparison and actual host pressure correlations before tuning. |
| Hardware, ZFS and memory | No settings changes; measure physical I/O, CPU, memory and resource reserve on receiving installation. |

The programme is open, not at diminishing returns: the executor lacks the
production PostgreSQL/DuckDB dependencies and data, so native/production
qualification gates cannot be inferred from the local benchmark. Preserve
STD-KTR-01/STD-KSE-01, negative findings, all research and owner controls.
Repository CI and independent exact-head review are necessary before merge;
production configuration changes remain separately authorised. Do not deploy
this candidate or imply the dashboard p95 targets have been achieved.
