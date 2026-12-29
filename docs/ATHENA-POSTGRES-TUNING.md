# PostgreSQL operational tuning

The objective is sustained **completed and scientifically interpreted** evidence,
not merely a high instantaneous worker count. Native PostgreSQL is the
operational authority; SQLite remains a supported portable engine. ATHENA
does not automatically modify cluster-wide settings, restart the server, reset
monitoring statistics, disable durability or rewrite a deployment's configuration.

## Measured query and I/O changes

- Native analysis sessions already disable JIT for the small operational queries.
  Analysis reads that carry full experiment packets retain 16 rows per
  server-cursor fetch. The narrower history-lineage and rule-evidence reads
  fetch at most 128 rows; this saves round trips without increasing the
  peak buffer for large experimental packets.
- The research preview issues two indexed detail queries per batch of up to
  256 displayed discovery-job IDs, replacing two database round trips per
  displayed job. This applies to both backends and does not rescan trial
  results. A retained historical alias does not duplicate the displayed job.
- In direct-receipt mode, a successful parameterized follow-up need not fsync
  a second private study report in addition to its durable authoritative
  receipt. Incomplete reports and seed/root reports continue to be retained.
  If a durable direct/fallback handoff fails, the worker retains the study
  report for the existing recovery path. Historical files are not removed.
- A disposable PostgreSQL 16 test with a warm, synthetic 70,000-row history
  measured the narrower lineage query at a median of about 264 ms with 16
  rows per fetch and 152 ms with 128 rows per fetch (42% lower elapsed time,
  four runs per size). A 256-row fetch was slightly slower. Changing the
  planner's cursor tuple fraction on this fixture produced no change in the
  plan; it did not justify a session-level override. These are isolated
  query results, not a live-host speedup or end-to-end throughput guarantee.

## Diagnose before changing settings

From the deployed ATHENA workspace:

```bash
athena diagnose > athena-diagnose.json
```

Native samples report `postgres_performance` when available. Each observation
uses a bounded read-only session and exports an allowlist of settings and
numeric cumulative counters; it never prints queries, connection credentials
or arbitrary settings. Values have separate scopes:

- `settings` includes durability, JIT, memory, checkpoint, WAL and I/O
  configuration observed by the sampling session. Boolean settings are
  booleans; e.g. shared buffers, effective cache size, WAL buffers and WAL
  writer flush units are 8 KiB blocks, work memory is KiB, min/max WAL size
  are MB, checkpoint timeout is seconds, WAL writer delay is milliseconds
  and commit delay is microseconds. Unsupported settings/units are omitted.
- `database_counters` has transaction counts, block reads/cache hits,
  temporary files/bytes, deadlocks and block I/O time in milliseconds from
  the current database (not merely ATHENA's schema).
- `cluster_wal_counters` has WAL records, full-page images, bytes and buffer-full
  events for the whole PostgreSQL cluster. Activity elsewhere can affect
  these counters.
- Both counter families export the stats-reset epoch in seconds if available.
  Compare differences across samples only within a common reset epoch. Missing
  fields or an unavailable section are not zero.
- Authority-specific PostgreSQL wait counts are reported separately, as are
  host pressure, native receipt stage, and projection/analysis diagnostics.

High I/O pressure with few blocked sessions points toward measuring disk
latency, WAL/checkpoint pressure, temp spill, analytical read volume and
competing workload rather than increasing workers indiscriminately. A
trade-off exists between buffering, memory use and sustained writes: increasing
`work_mem` is particularly risky under concurrency because it applies per
operation, not one total server allocation. Likewise, enabling I/O timing,
increasing checkpoint/WAL limits or changing server memory requires a
representative before/after qualification and is a separate operator-approved
deployment decision. Do not trade away `fsync`, `full_page_writes` or
synchronous commit to claim better throughput.

Repeat the diagnostic during equivalent saturated workloads; compare admitted,
durably committed, projected and scientifically derived results per elapsed
minute, queue age and drain time as well as host pressure. The deployed
storage, CPU, memory budget and competing services cannot be inferred from a
unit test. Qualification on the ATHENA host therefore remains essential.

The local managed PostgreSQL outage path has bounded retry counts and
SQL lock/statement deadlines. These are not a hard network deadline for
arbitrary externally supplied TCP connection strings: a silent half-open
remote socket may delay a retry until the transport detects failure.
Remote deployments should qualify transport keepalives and failure latency
separately before claiming bounded end-to-end failover time.

## Independent pipeline pacing and scientific derivation

A 30-second host export showed only 4–6 live slots (64 configured), with
60 durable claims, including 42 deferred scientific derivations. The pacing
limit of 64 was previously applied to the **combined** debt. A new native
execution window applies the adaptive limit to the primary claims alone,
while the existing absolute three-cohort bound still includes every
unprojected/acknowledged-inflight/deferred claim and the normal physical
slot cap still applies. With 18 primary and 42 derivation slots, a primary
limit of 64 gives 46 remaining admission slots, not four (before other
eligibility and safety constraints). At 192 combined slots, no new claim
is admitted. Review reservations and timing exclusions still apply.

Primary and derivation ages/rates are reported independently. Normal
analysis lag cannot by itself lower primary admission; genuine primary
receipt stalls still reduce the primary limit. The historical census and
frontier refill use the existing maintenance executor, not the live
derivation executor. Historical passes remain bounded and paced. Scientific
proposal planning is deterministic and computed in independent result
workers when possible; replay re-computes it from the same verified
measurement. A failed optional plan cannot prevent durable storage.
Only homogeneous acknowledged discovery derivation batches combine lead
inserts, with bounded SQL chunks and original first-seen provenance order.
Merit contributions and receipt-marker deletion remain in the same
serializable transaction. The single shared-state writer dynamically
batches up to 16 results, shrinking slow batches; it is not unsafe
parallel modification of shared scientific state.

Direct intake adapts its coalescing window between 4 and 12 ms; existing
32-record and byte limits, full synchronous durability, group
acknowledgement, retries, and journal fallback remain. A reused native
writer verifies manifest identity, all three durability settings and all
five catalog sections before each batch. The checks now use two round
trips rather than nine; catalog hash bytes and existing migration
manifests are unchanged. Catalog verification tests compare the previous
five-query fingerprint and detect a modified catalog.

Diagnostics expose installed collector build where known, primary claim
limit, combined bound, headroom, rolling receipt rates, inbox batching
and verification/commit timings, process-visible memory headroom,
mount-root cgroup limits (not necessarily the PostgreSQL process limits),
scoped table scan/dead tuple/maintenance counters, and cluster checkpoint
counters where available. Automatic slowdown captures include selected
table scan and checkpoint counters. They never export SQL text, credentials,
filesystem paths or research identities.

The host's 128 MiB shared_buffers, 4 MiB work_mem, 1 GiB max_wal_size and
disabled I/O timing merit a controlled deployment-specific qualification.
This change does not modify cluster settings: determine PostgreSQL's actual
memory/cgroup allowance and storage latency before increasing memory or WAL
budgets, and retain fsync, full_page_writes and synchronous_commit. Collect
a representative diagnostic after updating; compare receipt/derivation
rates, stage ages, cache hit/read and temp/WAL deltas over the same workload.
Fixture qualification proves bounded continued admission and crash/replay
integrity, not a specific live-host speedup.

## Indexed scientific throughput and reservoir supervision

Native PostgreSQL catalogs additionally qualify eight narrow/partial
indexes for ready research, completed geometry, lead provenance, merit
membership, recoverable research and summary queries. Existing databases
continue to run without these indexes. To install them, first update ATHENA
and then use the guarded lifecycle command:

```bash
athena update && athena storage indexes --start
```

The command stops admission, drains durable work, verifies the active
authority, obtains exclusive local and PostgreSQL locks, checks the previous
manifest, builds only the named indexes, updates the catalog fingerprint
atomically, runs scoped ANALYZE, verifies again and restarts. This is not a
research row migration; repeated activation is idempotent. Do not bypass
the drain or manually alter the catalog. Index builds may take time and
require disk headroom on the deployed database. Newly migrated native
catalogs already have the indexes. `athena storage status` reports their
presence.

Native ranked claim selection uses a bounded source-key lookup instead of
allowing a history-wide merit source scan. The ninth native index is on a
transactionally maintained, nullable group membership of **pending** leads.
Source-before-lead, lead-before-source, reparenting and source removal all
update the mapping within the same transaction. The activation transaction
backfills and verifies the derived mapping against authoritative sources.
The SQLite contract and canonical export remain unchanged; a native session
without the projection uses an exact lead-driven query instead.

Ranking reads up to 16 groups with pending leads and uses a 17th group to
prove the cutoff; otherwise it runs an exact pending-lead/aggregate join.
Ties retain rowid order. No historical source scan is required for the
qualified path. After activation, verify `merit_projection: true` in
`athena storage status`. New native migrations include it by default.

Ready reservoir refill starts earlier based on observed projection rate
and refill latency, even while all execution slots are occupied. Rate
peaks decay gradually rather than collapsing the watermark between bursts.
Bounded grammar batches keep scalar identity, deduplication and cursor order
while reducing round trips. Old-revision recovery stops rescanning only
after a successful short page; a new director rechecks it. Refill does not
recount historical completions on every managed turn. Historical learning retains bounded independent
turns even if the reservoir is exhausted. Native homogeneous deferred
discovery analysis verifies claim identities and all receipt markers,
batches measurement/lead writes and retires markers atomically. It can
use a second worker only with a conservatively proven disjoint work
footprint, including skipped predecessors; overlapping or unknown work
remains ordered, while independent later work can proceed. PostgreSQL
serialization errors are retried and reduce parallelism temporarily.
Independent groups may interleave lead arrival order, but a given
signature retains first-seen provenance and each group retains receipt
order. Durable bounds, exact evidence verification, historical decisions,
research approval and timing isolation remain in force.

Diagnostics include stage timing, reservoir watermark/queued/additions,
active historical and refill work, estimated refill rate, recovery pending,
individual analysis lane throughput,
allowlisted native index activity and heap/index/TOAST block counters.
No global PostgreSQL settings are changed, no historical evidence is
discarded and exact reporting still has corpus-dependent queries.

Qualification uses a dedicated PostgreSQL 16 fixture, with 70,000 historical
members plus dense and sparse pending frontiers, native concurrency and
canonical export checks, and six waves of 64 unique native admissions.
Admission-only fixture records are not scientific evidence. Runtime
throughput and PostgreSQL 18/ZFS resource tuning still require live-host
qualification. No shared-cluster settings or durability guarantees are
weakened.

## Scientific throughput: independent derivation turns

A live 120-second comparison after the previous index release exposed a
new downstream constraint: the reservoir improved but committed and derived
throughput fell, and the oldest scientific debt increased. The director now:

- batches native merit source membership and aggregate updates (including
  first-seen condition deduplication, labels, and exact chronological floating
  arithmetic), while retaining the original scientific transaction, evidence
  validation, and proposal ordering;
- dynamically admits one to four scientific writers, independently from
  primary receipt writers. Only fully prepared, footprint-disjoint receipts
  can use parallel tails, including transitive dependencies on skipped
  predecessors. Unknown work remains ordered. Two pressured observations can
  increase capacity; contention, primary stalling or measured host pressure
  reduce it. The hard combined three-wave debt bound is unchanged;
- first probes a bounded merit-ordered page to find the highest scoring active
  groups. For sparse frontiers, it enumerates up to 65 groups directly using the
  pending membership index, skipping historical members and duplicate groups.
  Larger frontiers and score ties retain exact fallback paths;
- installs additive partial indexes for analysis markers, recent completed
  studies and recent terminal reviews. Catalog and durability verification
  still runs on every reused writer turn, combining manifest and catalog
  inspection into one round trip; no fingerprint fields are omitted;
- fetches only a bounded worklist of native receipt keys/digests before loading
  large evidence records during recovery, and adjusts group-commit coalescing
  within the existing 4–12 ms envelope using measured turn cost.

Scientific writers of a verified locally managed PostgreSQL installation (or
a Unix socket connection) may use a private 8 MiB work-memory profile when
at least 2 GiB of conservative host/cgroup memory headroom is known and the
operator's existing value is lower. This setting is scoped to those
connections and cannot alter the PostgreSQL server configuration; remote
or unknown location/headroom uses the existing setting. The live PostgreSQL
cluster may serve other workloads. Global shared buffers, WAL/checkpoint and
I/O timing remain measured operator qualification candidates, not automatic
configuration changes. Durability is never reduced.

The dashboard and diagnostics show actual and permitted scientific writers,
the current adjustment reason, conflicts, and recent index counters. Status
lifetime totals remain exact queries; we deliberately avoid introducing
hot singleton counters into the scientific or approval writer path. Compare
equivalent 120-second diagnostics across the next deployment before making
further cluster-wide settings changes.

For an already migrated PostgreSQL installation, activate the new indexes
only through the guarded, drained lifecycle:

```sh
athena shutdown && athena update && athena storage indexes --start
```

The index activation is atomic and repeatable. No existing research is
rewritten; SQLite remains supported. Check `athena storage status` for
`throughput_indexes: true`. A 64-receipt native fixture exercises four actual
independent derivation workers, failure rollback, replay and exact marker
retirement; corpus fixture timings are not live-host throughput measurements.

The next corpus-scaling stage adds independently verified, optional sharded
status projections and bounded native query probes; see
[corpus-scaling qualification and database roles](ATHENA-CORPUS-SCALING.md)
for activation, reversal, telemetry and the size-ladder fixture.
