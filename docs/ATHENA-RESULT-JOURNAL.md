# ATHENA — Partitioned append-only result journal pilot

Owner-approved priority in ATHENA-RESEARCH DATA / LAB-004 Adaptive Storage
Intelligence. This first implementation is an opt-in, journal-first **spool**,
not a replacement for the transactional scheduler or a new public discovery.

## Flow and boundaries

1. Existing SQLite claims reserve trial slots as before.
2. A normal lab worker completes its pinned experiment and publishes its
   entire result plus original claim, engine, runtime and attempt identity.
   The result is one immutable append-only segment in one of 48 deterministic
   hash partitions. Distinct records never overwrite one another. There is no
   global SQL writer or application-level shared lock in publication.
3. Acknowledgement requires file fsync, atomic hard-link publication with
   no replacement, and directory fsync. The key and body are checksummed,
   canonical JSON and bounded to 8 MiB per record.
4. The existing director validates and commits the result with its usual
   descendants and evidence. Only after FULL-synchronous SQLite commit and
   exact result/digest readback may the segment be retired. Historical
   evidence remains in SQLite. Technical studies retain their existing
   durable private reports; do not duplicate or migrate them.
5. Restart scans and replays published receipts **before** requeuing interrupted
   claims, including if the feature is turned off. A crash after commit but
   before acknowledgement is idempotent. A wrong attempt, runtime, digest,
   conflicting duplicate, corrupted record or unsupported durability mode
   holds the pending receipt; do not forcibly requeue or delete it.

This format uses a single immutable file per record to avoid shared append
locks and torn-frame ambiguity. It is an append-only queue before retirement,
not an indefinitely retained event history or optimized contiguous log.
A process killed before atomic publication can leave a .pending-* temporary;
it is not acknowledged or replayed. Such files are retained for diagnosis,
not automatically reclaimed. Integrity hashes detect accidental corruption,
not an adversary with write access to the runtime. A same-filesystem POSIX
hard link, fsync, and a local lab-owned filesystem are required.

The feature is off by default. Resource admission retains a conservative
additional reserve for all 64 possible executor threads and bounded record
size. Sustained disk failure or exhausted space halts ambiguous journal
claims; never silently drop evidence to maintain a slot count.

## Qualification

The unified research queue registers `data-journal-isolation` as its first
structural DATA comparison: eight matched synthetic records with a held SQLite
writer. It records denied publications for the direct arm and independently
durable receipts for the journal arm, then verifies identical projected output.
The numeric structural metric is denied publication attempts, not CPU work or
a speed claim. It runs through the existing scheduler and research receipt
pipeline; the 48-producer timing screen is deliberately separate to avoid
launching 48 nested writers from every research slot.

Run in a normal guarded TADA-Labs checkout on disposable lab-owned storage:

```sh
python3 -B -S -m unittest discover -s tests -p test_result_journal.py -v
python3 -B -S -m athena.journal_benchmark --workers 48 --records 16 --size 1024
```

The benchmark runs direct SQLite FULL/WAL and journal publication in matched
ABBA order. It reports publication percentiles, throughput, CPU, logical file
sizes and separate journal projection cost, verifying all outputs against the
same independent fixture. To compare filesystems use --scratch with an existing
lab-owned scratch directory on each filesystem; never use a shared data path
or a live ledger. Timings describe the test host, not physical I/O, energy,
ZFS, power-loss behavior or useful scientific throughput. Do not credit
performance gains unless the complete path improves under representative load.
The test suite directly witnesses 48 publications while a separate SQLite
connection holds BEGIN IMMEDIATE and includes process killing, duplicate
conflict, stale-claim and crash-window checks.

The [initial qualification evidence](../projects/LAB-004/journal-first-evidence.json)
records both ext4 and tmpfs outcomes, including a negative throughput result on
tmpfs. The ext4 screen showed lower publication tail latency and faster
complete ingestion, but neither observation substitutes for the host ZFS
screen or useful-science measurements.

## Pilot use and rollback

Only after guarded review and CI, first qualify on an isolated test runtime.
For a controlled foreground pilot after the existing director has drained:

```sh
ATHENA_RESULT_JOURNAL=on python3 -m athena start --continuous
```

Do not run against a shared production ledger or launch a second director.
For the pilot, disable automatic updates and ensure the exact compatible runtime
is retained. To stop new journal writes, drain cleanly, restart with
ATHENA_RESULT_JOURNAL=off (default), and confirm all receipts have been
projected. Recovery runs even when disabled. Never roll back to a version
without this replay code while published receipts remain; older versions
would treat those claims as interrupted. Preserve the journal directories,
matching runtime and ledger if replay fails. Do not delete stale evidence.

Publication and projection durations/errors flow into ATHENA's existing
instrumentation. Inspect the private result-journal-v1 directory for pending
receipts if recovery is blocked; no private data is published.

## Next engineering steps

The initial implementation decouples evidence publication but **does not
eliminate the SQLite scheduler's claim and projection contention**: completed
jobs still occupy their reserved ledger slots until their projection commits.
It does not support continued admissions during a database outage. Qualify
true segmented append logs with one exclusive writer per partition, adaptive
group commit and bounded background projection; measure actual 48-slot useful
research throughput, tail latency, disk reserve, interruption recovery and
historical queries against the baseline. Preserve assignment fairness, slot
accounting, evidence validation, STD-KTR-01, STD-BDL-01 and STD-MFE-01. Promote
the journal to authoritative storage only after explicit qualification and
a reversible migration plan, including rollback compatibility.
