# Corpus-scaling qualification and database roles

## Evidence and diagnosis

The two operator-supplied performance intervals showed approximately 1,023 to
758 durable receipts/min and 977 to 666 scientific derivations/min. PostgreSQL
block reads over the comparable intervals rose from 6.01 to 57.55 GiB. The
corpus had grown; research job sequential tuple visits (38.45 million),
receipt visits (9.07 million), and merit group probes (1.45 million) were
disproportionate to the number of completed operations. About 95.6% of the
derivations were processed in a single lane. These observations motivate
query-path changes, not a claim that the database engine itself is saturated.

## Operational changes

- The admission debt query keeps authoritative running claims and the bounded
  in-flight acknowledgement lookup in one statement/snapshot. It uses indexed
  point lookups instead of building a join against the whole receipt history.
- The live transfer view, recent/queued job lists, history measurement
  verification, and merit ranking use bounded native index probes. Dense
  merit selection retains the small top-score fast path; sparse selection
  uses the active group registry when installed. Exact tie ordering and the
  full fallback remain intact.
- Idle scientific derivation lanes refill independently, with active and
  skipped predecessor footprints as conflict barriers. Unknown footprints
  and retries remain ordered. Neither the durable ceiling nor approval gates
  are increased. Native direct receipt coalescing responds to measured commit
  cost and demand; restart recovery advances a keyset and retains the exact
  final unprojected-receipt check.
- Optional PostgreSQL status projections maintain sharded counts of trial,
  review, research and discovery state inside the same durable transactions.
  Their auxiliary schema is separate from the portable ledger inventory.
  Counts are exact, not estimates, and never authorize scheduler claims,
  review decisions or release of evidence. Guarded activation verifies the
  complete counts against authoritative source rows. Manifest/catalog checks
  protect the triggers and auxiliary schema, including reused writer sessions.
  The projection has write and vacuum costs; qualification measures these
  separately from polling savings. Maintenance verifies the counts again;
  explicit deactivation drops only derived objects.
- Private analytical sessions adapt work memory up to 8/16 MiB where local
  memory headroom warrants it. Explicit drained index activation may set
  missing conservative autovacuum/analyze scale factors on large ATHENA-owned
  relations **only** in the verified managed local installation. Caller
  reloptions and durability settings remain intact.
- Diagnostics expose optional numeric query fingerprints/counters from an
  already usable pg_stat_statements extension (no SQL, parameters, extension
  installation or server restart). They include bounded suggested cluster
  trials; these are not applied settings. Cluster counters can include other
  workloads, and headroom is not equivalent to PostgreSQL RAM allocation.

Install after gated release, on the PostgreSQL ATHENA host:

```sh
athena shutdown && athena update && athena storage indexes --start
athena storage status
```

Confirm `status_projection: true`, `throughput_indexes: true` and
`merit_projection: true`. A fresh PostgreSQL migration also requires this
explicit activation for the optional count projection. For a controlled A/B
comparison or before rolling back to older software, use:

```sh
athena shutdown && athena storage indexes --without-status-projection --start
```

Re-enable with `athena shutdown && athena storage indexes --start`. A backup
and the normal GitGuard/lifecycle safeguards remain necessary. No pruning,
state reset, acceptance, or forced claim retirement is part of this change.

## Qualification

The mandatory PostgreSQL fixture compares source and projected counts at
100,000 synthetic history rows with exact update/delete, current-review,
group reassignment and transactional rollback parity. It inspects query
buffer touches and preserves the native and portable export contracts.
Run the same fixture against a dedicated disposable PostgreSQL 16+ database
at 1,000,000 or 5,000,000 rows using `ATHENA_TEST_SCALE_ROWS`; these sizes may
take substantially longer than the standard CI gate. Never point this test
at an operational ATHENA authority.

```sh
ATHENA_TEST_SCALE_ROWS=1000000 python -B -m unittest discover -s tests -p test_pg_indexes.py -v
```

Set the existing private fixture DSN first. The suite also retains the
sustained mixed 64-slot journal and direct PostgreSQL regression with the
projection installed, concurrent native derivation, recovery/rollback,
portable export and evidence qualification. Synthetic corpus measurements
are not a prediction of real disk I/O or scientific yield.

For live qualification compare identical 120-second captures at equivalent
configured slots, workload mix and database statistics reset epochs:

```sh
athena diagnose --seconds 120 > athena-performance.json
```

Measure durable and derived receipts/min, physical block reads per receipt,
queue oldest age, effective derivation concurrency, conflicts, p95 latency,
scheduler/resource pressure and retained-data consistency. Reject a
regression; never increase the receipt safety bound merely to hide it.

## Choosing a database by role

PostgreSQL remains the operational authority for exact claim, receipt,
review, approval and lineage transactions; it already supports independent
writers, MVCC, indexes and durable commits. SQLite remains an interchangeable
portable/test authority. The evidence store retains content-addressed
objects; the existing verified DuckDB/Parquet snapshot path is appropriate
for historical, cross-corpus scans and analytical qualification. Avoid
putting every dashboard poll or full-corpus analysis on the correctness-
critical transactional path. The database is not the scheduler.

If the analytical workload outgrows DuckDB's local bounded snapshot model,
evaluate a separate columnar engine (e.g. ClickHouse) on derived immutable
measurements and incremental aggregates. Compare identical verified data,
full and selective scans, ingest, disk, memory, recovery and operational
complexity. It must not become an unqualified approval/claim authority,
dual writer, or replacement for the canonical evidence. No external engine
is installed or selected by this change. PostgreSQL cluster-wide tuning
also requires a separate measured host qualification.

Release qualification also uses [corpus-scale evidence verification](ATHENA-DOCTOR-VERIFICATION.md).

For the next role-specific storage phase, see
[Role-specific storage and corpus-scaling qualification](ATHENA-ROLE-SPECIFIC-STORAGE.md).

## Follow-up: read amplification and learning progress

The operator's 120-second interval showed about 54.25 GiB of trial relation
block reads, 201 trial sequential scans/15.18 million sequential tuple visits,
114 review sequential scans/4.09 million visits and seven projected-receipt
scans/3.6 million visits. Database temporary writes were approximately 2.21
GiB. Buffer reads do not necessarily mean physical device reads. Query
attribution was unavailable and several qualified index names were absent.
The census advanced only five studies, with no completed reconciliation pass.

- Improvement planning now uses exact transactional sharded counts rather
  than separate completed/queued corpus counts on each turn. The uninstalled
  projection retains an exact source fallback. Existing blocked-replay
  cooldown is checked before counts.
- Match native latest-trial, funding, escalation, retry and forecast indexes
  to the actual predicates and NULL order. Funding limits rows before
  recipient evidence checks; retry ties have deterministic identity/attempt
  order. The study-pending lookup can use the existing partial receipt index.
- Bound study and transfer joins to unique key probes. Native LATERAL is a
  plan-shape safeguard, not a demonstrated speedup. Adaptive study batches
  use measured cost, cap at 64 and the scheduler budget, and stop after an
  indivisible row crosses a two-second replay slice. Resume from the actual
  cursor; never skip a row. Occasional forecast scoring runs under pressure.
- The director owns maintenance task scheduling. On native census and
  forecast-only turns, refill may overlap after the frontier writer
  transaction closes, signalled by a thread-safe event. SQLite and larger
  turns that can nominate work retain writer exclusion. A failed frontier
  transaction never opens the overlap gate. Existing admission/transactions,
  timing isolation and drain ownership remain intact.
- Exports expose actual status/receipt/rank/cold feature activation, missing
  performance indexes, query-counter availability, and census fetch, replay
  and forecast timing, without exporting SQL or research data.

Local disposable PostgreSQL 16.2, UTF-8, fsync/full_page_writes enabled:
100,000 synthetic trials, counterbalanced ABBA census milliseconds/buffer
touches: source 33.758/8334, projection 5.432/3020, projection 4.461/3020,
source 35.108/8334. Exact counts matched before and after updates; the new
latest-trial index was used. About 64% fewer buffers and 6–8x lower elapsed.
For 70,000 synthetic studies the old/new/new/old joins took
0.051/0.088/0.060/0.047 ms, all 133 buffers. No material LATERAL speedup was
demonstrated; bounded plan and exact parity were verified.

Remaining STD-POC-01 gaps: query attribution requires accessible
pg_stat_statements. Review/theme/report scans, receipt reconciliation,
archive readback, structural replay, write amplification, other consumers
and real PG18/ZFS cache and I/O need post-activation measurement. These
fixtures cannot qualify live throughput, useful learning yield, storage
reclamation or global database settings. Stop at the live measurement
boundary, not a claim of diminishing returns. No evidence, approval
authority, storage tier or durability configuration is changed. Run the
guarded index activation and matched diagnostic commands above.
