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
