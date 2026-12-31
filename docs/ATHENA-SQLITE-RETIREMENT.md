# SQLite retirement — first candidate; not a release declaration

Owner approval 31 December 2026; current baseline main f51843d3accbdd35050e8d193402852f0885d3a7.
STD-CSE-01, STD-ORS-01, STD-POC-01, STD-KTR-01 and STD-MFE-01 apply.

## Evidence and scope

Host trial profile: metadata 2.661s, current-byte hash 0.612s, root 0.709s,
validation 33.787s, checkpoint 15.566s (one batch). 264 authenticated
partitions reused, two reconciled. One PostgreSQL backend was sampled
idle in transaction / ClientRead, not blocked on a SQL lock. This supports
investigating local proof storage; it does not establish that every second
of validation or every receipt stall was SQLite or fsync.

| Path | Disposition |
| --- | --- |
| PostgreSQL native ledger, Parquet cold evidence, DuckDB analytics | Unchanged authority and existing admission/validation. |
| Doctor and learning caches | Candidate replacement with bounded memory-first authenticated append journal. |
| Legacy proof database | Read-only one-time import under existing exclusive lock, same HMAC/authority/expiry; retained byte-for-byte. |
| Engineering jobs / lifecycle, telemetry and daily summaries | OPEN: preserve all existing records, exact migration and reverse compatibility. |
| Legacy evidence conversion archive | OPEN: durable archive, not a disposable cache. Preserve and qualify equivalent recovery/restore before retiring. |
| SQLite ledger fallback | OPEN: audit native admission and explicit recovery/host provisioning, no silent fallback. |
| Migration/recovery, portable fixtures, storage experiments, schema introspection | Explicitly retain isolated compatibility. |

No claim of complete SQLite retirement or production admission.

## Ownership and safety

The existing owner-only nofollow single-link proof key, directory and file
checks, exclusive lock and read-only authority snapshot are retained.
No second authority, new scheduler lock, external source, or database
configuration change. Validating functions and proof fingerprint, HMAC,
expiry, namespace, authority and source context checks remain unchanged.
A memory hit still authenticates the exact current input; missing, corrupted,
expired, evicted and differently scoped proofs cannot authorize evidence.

New caches append only independently MAC-authenticated completed-record
proofs. Group up to 8192 entries / 8MiB / 30s between durable checkpoints
(checked when a validated entry arrives); orderly exit/cancellation flushes
completed proofs. Hard death may lose only unflushed derived work, not evidence.
Actual writes/fsync are measured; no invented progress heartbeat. A torn
tail is isolated; cache I/O failure falls back to revalidation. Compact
only disposable proof records under the existing lock via temp write, fsync,
atomic replace and directory fsync; original scientific evidence, old
SQLite database/key and existing archive are never deleted. Retain four
derived journal namespaces per cache directory; discard only older matching
owner-private proof journal files, never legacy database or authority state.
Old software may read its retained SQLite proofs (new proofs will miss and
be revalidated). The learning worker can reuse one bounded in-process
index only if file identity and version, namespace and key match under
the existing cache lock. No persistent raw research history is changed.

## Qualification and remaining blockers

Synthetic standalone ABBA fixture: 134,458 trials plus 1,713,321 receipts,
3,610 partition proofs; baseline 226 durable commits vs one candidate
checkpoint, with 2ms per-durable-batch latency model explicitly injected.
Local observed seconds: baseline .644, journal .300, journal .121,
baseline .624. These are not physical ZFS timings. Native PostgreSQL
production-cardinality gate now exercises the actual journal cache
including cold flush and warm reopen. Local native fixtures unavailable.

Pre-publication independent review identified capacity/compaction,
count dictionary memory, and dynamic memo budget concerns; addressed
with bounded compaction/namespace retention, zero-category deletion and
memo reuse subject to current budget, with corresponding tests. Exact-head draft review additionally found orphan
compaction scratch, reopen retention ordering, and memo regrowth issues; the
follow-up candidate adds private scratch cleanup, chronological compaction,
recency ordering, and reloading when memory materially recovers.
A warm-cache coverage blocker remains for a very large individual
hot-payload corpus under constrained memory: evicted valid proofs safely
fall back to actual verification but may cause major throughput
regression. A bounded disk-backed lookup/index and repeated-learning
pressure comparison are still required. The compacted-pointer census
does not establish that behavior. Do not merge solely on this fixture.

Other outstanding durable history requirements: fence old writers,
copy every Engineering job ID/stage/update/JSON event, atomically publish
and verify new records, preserve rollback authority and reverse export;
for telemetry preserve chronological samples/notices/scans, UTC daily
counts and retry idempotency, with independent readers and no synchronous
observer I/O in producers. Explicit migration/recovery compatibility
must not be mistaken for live active SQLite retirement.

No production host writes, deletion, service changes or cross-project
deployment; GitGuard exception is connector-only for this isolated draft.
