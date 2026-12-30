# ATHENA production-cardinality qualification regression
Owner-approved repair; STD-POC-01, STD-CSE-01, STD-ORS-01 and STD-KTR-01.

## Observed evidence and diagnosis
Host: 134,458 finished trials and 1,713,321 receipts, PostgreSQL 18.7,
compacted archive enabled. During qualification the 82/s initial observation
recovered; a later receipt observation was 54/s at 105,985 unchanged and zero
fresh/streamed bytes. The 30-second host samples showed 0 blocked sessions,
0 memory pressure, ~9–12% total CPU use, and one active PostgreSQL session
waiting on I/O throughout. Query attribution was unavailable, I/O timing was
disabled and table counters did not advance during the open transactions.
These observations establish an I/O-associated bottleneck, not exact causal
attribution to one statement or disk. Historical cumulative counters are not
current rates. The previous 512-row hot-tail microbenchmark did not qualify
this archived-reference-heavy workload.

Source audit of PR97 found duplicated warm-miss metadata/hash queries,
materialized window/JSON hash layers on even archive-only pages, unnecessary
source/registry probes, overlapping metadata-window reads on large hot rows,
and one private FULL SQLite transaction per partition. Remove these costs
rather than change host PostgreSQL tuning, durability or shared storage.

## Change and safety boundary
* One bounded indexed metadata census per page, no SQL JSON/root aggregation.
  In compacted mode, a pointer is the existing authenticated proof. For
  these rows only, omit the version/ref registry probes that _ref deliberately
  ignores. Continue current identity, pointer MAC, registry membership,
  receipt acknowledgement and distinct/duplicate checks. For prepared/hot
  rows retain current mutation-stamp and prepared-ref probes.
* Hot IDs only: indexed bounded LATERAL hash query in the same read-only
  repeatable-read snapshot, actual current bytes and per-row length checked,
  exact requested identity set. Split fetched metadata into non-overlapping
  byte windows; progress before next hot window. COPY and pure worker
  qualification remain bounded and fully validated before proof writes.
* Ordered canonical JSON root includes all qualifying metadata and current hot
  hashes; partition identity, counts, registry, authority, epoch, key, mode and
  validator bind HMAC proofs. Never issue a partition seal for a stale-validator
  reference. Old partition roots are intentionally invalidated. Exact reviewed
  validation/hash path and module guards retain compatible PR97 hot proofs;
  mismatch falls back to new context. Existing MAC and expiry remain mandatory.
* Group up to 16 fully qualified partition seals per private synchronous
  transaction; losing a partial group on interruption causes revalidation,
  never acceptance. Hot batch proof persistence is unchanged. No authority
  writes, producer I/O, extra diagnostic SQL, new locks, or cross-repo changes.
  Same single snapshot, private cache lock, pure spawned worker ownership;
  full segment inventory checks and explicit full scrub remain unchanged.
* Emit census/hash/root/validation/checkpoint times and bounded counts on
  success/failure. No raw payload, query text, credentials or paths. Withhold
  evidence ETA until at least 64 records (or completion for small datasets).

## Required production-cardinality gate
PostgreSQL 18 disposable CI fixture: 134,458 trial and 1,713,321 receipt
identities, real signed compacted pointers, 707,459 version and 1,146,086
prepared-ref index rows, acknowledgement and duplicate keys. Full reference
census ABBA against pre-PR97 indexed reference path; assert exact counts,
cold pass no more than 5% elapsed regression, warm pass >=5% improvement,
no registry probes for archived-pointer pages in native EXPLAIN ANALYZE.
Includes actual HMAC validation and private durable cache operations. It
models the cardinality and reference path, not production physical files or
host/ZFS latency; standard PostgreSQL/DuckDB native doctor tests separately
cover actual Parquet prepare/reclaim, full scrubs, hot/cold mixed and
corruption, concurrent snapshot, cancellation, cache corruption and byte
boundaries. No production-scale speed SLA or claim that one synthetic
fixture reproduces production I/O. Real host timings remain required before
further optimisation. Preserve negative and inconclusive comparisons.

Under STD-KTR-01 all projects may reuse the measured approach after receiving
qualification. No parent TADA frozen-scope changes or host deployment.
