# Role-specific storage and corpus-scaling qualification

PostgreSQL is the transactional authority for claims, durable receipts,
evidence, review decisions, lifecycle state and approvals. Keep its native
direct-write path and existing bounded outage fallback. The SQLite backend
remains interchangeable for portable, isolated tests. Neither the scheduler
nor the approval authority is moved into an analytics engine.

## First operational separation: historical packet analytics

META's read-only history analysis uses the pinned DuckDB dependency for a
private, rebuildable columnar projection. No additional PostgreSQL write,
trigger, service, configuration change, or authority migration is required.
The existing transactional extraction source identity is checked for **every**
current trial in a consistent native read snapshot. A cold scan verifies packet
identity, digest and outcome with the existing rules and saves compact
authenticated summaries. Repeated analysis streams current metadata and
the local summaries together, reading raw PostgreSQL packet bodies only for
misses. No result is omitted merely because a high-water mark has advanced.
Review, state, current lineage and timing come from the current snapshot,
not from stale cached metadata. Source changes, missing source identities,
invalid MACs, expired summaries and validation-contract changes require
revalidation.

This is a derived analytical projection, not a physical evidence audit:
the extraction source identity tracks authorised SQL mutations. The
independent doctor still hashes and verifies actual evidence bytes. The
cache uses a private local database, one thread, bounded DuckDB memory,
no external access or spill; an unavailable or unsafe cache uses the
authoritative source path. It does not grant acceptance, rejection, execution,
or publication authority. The dashboard and performance export distinguish
cache hits, misses and logical UTF-8 bytes transferred; these are not
physical disk/block counters. On an authority restore, rebuild the derived
cache before reuse. No automatic deletion of historical evidence is allowed.

## Cold doctor optimisation

The operator observed 25,217 of 105,800 trial rows at 71/s, with no
unchanged proofs and an estimated 1,135 seconds remaining. On a cold or
sparsely populated proof cache, the verifier now streams the actual payload
once in bounded batches, calculating the same exact-byte fingerprints and
performing the same validations locally. It checkpoints authenticated
proofs during the scan without a per-small-batch durable commit.
The warm path still independently hashes the live bytes and checks
acknowledgements; existing proof identities and validation contract remain
compatible. Never bypass doctor or interrupt a progressing cold verification
merely to install this optimisation.

## Work eliminated in scientific execution

- Linear frame-directory offset calculation replaces repeated prefix sums;
  the encoded frame directory and independent reconstruction checks remain
  identical.
- Bounded memoisation of pure transform-chain compilation returns independent
  mutable copies. Each experiment still measures its data and verifies exact
  reconstruction.
- Reuse of derived comparison orientation across merit objectives eliminates
  redundant classification while retaining the existing metric decisions.

## Qualification and limits

Native parity tests compare source and derived reports, including actual
payload mutation with an unchanged claimed digest, current reviews and
timestamps, missing source identity, invalid/expired cached summaries, and
consistent snapshots. Large native worker qualification uses the same
512 MiB address-space limit as operational META. The pinned native DuckDB binding
avoids the Python package's hardware-sized default connection; the worker
also bounds its glibc allocator arenas without raising that limit. Normal tests never connect
to the live research database. The initial 20,000-row fixture transferred
85,710,000 logical payload bytes in the cold scan and zero on an unchanged
pass (source 0.837 s, cold 5.277 s, warm 0.588 s). A separate 100,000-row
synthetic doctor scan took 4.860 s cold and 1.939 s with exact-byte proofs.
These small-payload local results are not throughput promises for the
live storage device. Cold cache construction has a cost and recurring
history still scans compact metadata and performs Python aggregation.
Unneeded cache entries are harmless but not yet automatically reclaimed.

## Next qualification stages

1. Measure logical vs physical byte traffic and learning cadence on the
   actual host using paired performance exports. Audit remaining
   lineage joins and historical aggregate rebuilds; move them to
   incrementally maintained projections only when exact parity is proven.
2. Study immutable payload deduplication and verified content-addressed
   evidence references. Do not delete the original representation until
   bidirectional restore, digest and historical decision parity qualify.
   Prefer portable Parquet snapshots for bulk export and offline analysis.
3. Consider a separately managed analytical engine such as ClickHouse only
   if local DuckDB fails the measured analytical concurrency, corpus-size,
   or memory requirements. No external service is currently needed for
   this projection. A wholesale PostgreSQL replacement would expose the
   transactional authority and recovery contracts to unnecessary risk.

Release and migration remain subject to GitGuard, independent exact-head
review, the existing CI gates, STD-KTR-01, STD-BDL-01, STD-MFE-01, and
STD-LCM-01. No live research or PostgreSQL settings were changed.
