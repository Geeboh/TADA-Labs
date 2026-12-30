# Release qualification stragglers and sparse evidence progress

STD-POC-01, STD-CSE-01, STD-ORS-01 and STD-KTR-01.

The receiving host displayed 834/842 checks with one active inherited-ACL
test at 57 seconds; release qualification completed in 77.8s. The test
deliberately creates its fixture on the staged source filesystem and checks
real ACL inheritance, private environment creation, durable receipt and
idempotent requalification. It was serialised inside the managed-storage
module. Hosted baseline cProfile: 0.092s real ACL test (15 fsync calls,
0.008s summed fsync; two interpreter checks, 0.065s subprocess time).
This does not reproduce the receiving filesystem delay.

The repair explicitly allowlists all 14 managed-storage cases. New tests
or shared fixtures disable splitting. Each job retains private scratch,
process group and exact identity; the real ACL test runs on the original
filesystem. Its 80s scheduling cost floor is not a timeout or speed claim.
Native PostgreSQL uses unique private state and a dedicated database
fixture with owned cleanup. No new authority, shared locks, or result reuse.
Existing per-job and global deadlines, bounded admission, cancellation,
exact outcome census, skip classification and fail-closed activation
remain. Every real fsync executes and errors propagate; report ACL probe,
fresh environment, fsync count/time and reuse timing without private paths.

Sparse evidence pages retain an explicitly stale frozen last estimate
for the identical action/count/total only. Live model remains unknown;
new progress recalculates. Child waiting notices remain in the log but
cannot contradict a new estimate. No watchdog or evidence proof changes.

Full hosted installer scheduler: 844 checks, 116 suites, 146 jobs,
9 bounded workers, 770 passed, 74 skipped, zero unclassified, 33.7s.
First-wave ACL: fresh 0.117s, 15 real fsyncs 0.048s, reuse 0.051s.
CI repeats the complete installer scheduler with required real ACL
coverage and exact IDs alongside existing serial, native and full-
cardinality Parquet checks. Not a matched physical-host speedup claim.

The remaining longest local serial group is manual lifecycle, which
uses real sockets and timeouts; do not split it without a separate
port/fixture concurrency audit. Any still-running required test must
complete before activation. Sparse page estimates do not accelerate
physical I/O; obtain receiving-host phase timings before tuning
durability/storage. No production tuning or deployment is authorised.
Transfer fixture isolation and stale-display patterns under STD-KTR-01
after receiving qualification.
