# Incremental Parquet evidence qualification — design and authority

The update screenshot showed 1,035,861 unchanged receipts, followed by an
expensive fresh tail. The current Parquet verifier discards successful hot
verification after returning; every subsequent doctor redownloads and
revalidates those still-hot receipts. The current ETA extrapolates historic
reuse into a contiguous fresh tail and can underestimate by an order of
magnitude. These are distinct costs from release test execution.

## STD-CSE-01 invariants (before implementation)

- The authoritative PostgreSQL read-only repeatable-read snapshot and existing
  tracked source/acknowledgement/catalog contracts remain the sole current
  inventory. Derived local proof records cannot reserve, change or approve
  research. A warm proof binds actual current hot bytes (server SHA-256,
  not a stored claimed digest), current row metadata, and validation context.
- Partition checkpoints authenticate an ordered cryptographic digest of every
  current metadata row, including hot-byte hashes, receipts' current ack and
  duplicate markers, archive pointers and reference authentication fields,
  inventory, validator and authority. On a mismatch use the same snapshot's
  row-level path, and revalidate all unproven items. Do not infer ownership
  or skip rows from a high-water mark. No new database trigger, migration or
  authority write. Explicit full scrub bypasses checkpoints.
- Acquire the existing owner-only nonblocking proof-cache lock **after** the
  read-only authority snapshot. No proof writer waits for another proof writer.
  The cache is disposable and full verification remains possible on cache
  failure. Commit authenticated hot-item checkpoints only after actual bytes
  and canonical content passed; publish partition proof only after the entire
  ordered partition passed. Crash leaves at most missing proof work.
- Parallel decoding/checking operates only on bounded copied bytes; the
  snapshot connection and proof cache are owned by the calling thread. Workers
  have no database/filesystem authority. Any worker failure blocks the
  affected partition, and no completion is inferred from telemetry.
- Retain all existing cold file reads required by the archived-payload
  integrity contract. A file path, stat token or previously verified manifest
  is not an immutable filesystem guarantee. No stat-only shortcut for data
  previously requiring a byte hash.

## STD-ORS-01 and STD-POC-01 boundaries

No change to control-plane services, scheduler, startup/readiness/lifecycle
ownership, native storage durability, deployment scope or qualification skips.
Measure actual current work, distinguish reuse from fresh and do not turn
progress into evidence. The partition digest still requires current indexed
metadata enumeration; hot bytes still require server-side hashing. This
design reduces payload transfer, application decoding and per-row proof work;
it does not claim sublinear authority scanning or certified host speedup.

## Implementation and fixture profile

- Existing private proof cache: hot proofs bind actual server-computed bytes,
  metadata, mutation generation, authority and verifier code. Seven-day
  proof expiry and unsafe/unavailable cache fallback remain intact.
- Ordered 512-row checkpoint: server-side SHA-256 over an ordered sequence
  of per-row SHA-256 digests, including current receipt ack/duplicate fields.
  Authenticate count, last position, unique count, registry and verifier
  context. A new partition avoids unnecessary summary preflight; an existing
  checkpoint is only a planning hint until authenticated. On a miss, recheck
  the snapshot's exact leaf digest and retain valid row-level hot proofs.
- Canonical hot payload verification occurs in bounded COPY batches. Spawned
  pure worker processes, capped at four and by existing qualification CPU
  affinity/quota/memory policy, are only used for batches of at least 8 MiB.
  Never fork a process holding the authority connection. A process/IPC
  failure causes a complete serial recheck of that batch with no prior
  proof save; an evidence validation failure is not ignored.
- ETA: sustained fresh cohorts no longer extrapolate prior cached coverage;
  current recent rate bounds the fresh-tail estimate, and resumed reuse resets
  the assumption. The screenshot regression forecasts at least 1,474s
  remaining at 384/s (565,751 receipts), instead of roughly three minutes.

Local Python 3.12, generated data (no user evidence): 12,000 canonical
receipts, 34,190,307 payload bytes and 24 checkpoints. Application-side ABBA
baseline canonical verification 2.827/3.169s, warm checkpoint authentication
0.0034/0.0010s, with identical admitted count. **Excludes PostgreSQL digest
construction, transport, file inventory/hash checks and startup costs**;
this is an isolated cost decomposition, not an end-to-end speedup. Native
fixture tests compare actual hot transfer counts and record counterbalanced
elapsed times; no hardware-independent SLA is asserted.

Independent worker screening, 80 receipts / 4,899,337 bytes: threaded
serial/parallel/parallel/serial 0.439/0.428/0.354/0.360s (below repeatable
5% threshold); spawned-process 0.393/0.777/0.119/0.362s, including worker
startup on the first parallel pass. Rejected threads as default, and
amortise process startup by limiting parallel work to large byte batches.
Resource and IPC overhead remain measurable; small batches stay serial.
No full production-scale measurement or ZFS-specific guarantees.

Partition qualification still enumerates and hashes current metadata, and
unprepared hot payloads still undergo server-side hashing. Full file hashes
required by the preexisting cold-payload contract remain mandatory. A truly
sublinear proof would require a separately qualified transactional partition
root maintained at mutation time, or independently attested immutable
storage; neither is inferred from metadata or introduced here. This avoids
repeated transfer/decoding, not all physical reads. No production migration.

## Adversarial review correction

Prepared-only Parquet inventory uses existing size-only checks. An older
validator initially requires exact archived-object revalidation; sealing
that partition would otherwise hide a later same-size file mutation. The
independent review blocked the first candidate. The corrected verifier never
seals a partition containing a stale-validator reference (even when cold
segments are currently hashed), and binds prepared/compacted mode into the
proof context. Regression tests corrupt a same-size prepared file after a
successful stale-validator check and require rejection on the next pass.

The SQL hash prefix is also bounded by the existing 16 MiB hot byte budget,
in addition to 512 metadata rows. An individual row may use its existing
maximum. An explicit materialized prefix prevents hashing an entire
pathological 512-row window of maximum-sized payloads before reporting.

## Research transfer and stopping boundary

Under STD-KTR-01 the measured fixture findings and negative thread-scaling
result may inform all projects; receiving-project qualification is mandatory.
No cross-repository deployment or frozen TADA release change is authorised.
Stop optimisation iteration at this evidence boundary: production-volume
measurement is the next dependency before any further performance claims.

## Owner-approved successor for compacted archive physical reads

The 31 December owner-approved [independent archive integrity contract](ATHENA-ARCHIVE-INTEGRITY.md)
supersedes only the earlier requirement to hash every cold segment during
every routine release and startup admission. The exact immutable kernel seal,
authenticated byte receipt, periodic full scrubs, fail-closed fallback and
full on-access verification are required together. All hot-byte, canonical
and metadata gates above remain in force.
