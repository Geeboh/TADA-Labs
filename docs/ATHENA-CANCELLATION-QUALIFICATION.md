# Candidate Doctor cancellation and manual ownership

STD-CSE-01, STD-ORS-01, STD-POC-01 and STD-KTR-01.

## Reproduced incident

The receiving host had one managed dashboard, an automatic maintenance
supervisor as its child, and a detached read-only Doctor as the supervisor's
child. The PostgreSQL client was active on DataFileRead with a long read-only
transaction; the nine postmaster/background processes were normal. The
separate TADA terrain process was unrelated and is outside this scope.
Cancelling the manual update did not cancel the independently scheduled
automatic update. The automatic supervisor previously checked session
eligibility before staging and after Doctor, not during the long scan.
Two candidate scans could contend for the same corpus and storage.

## Authority and cancellation

- Each supported candidate Doctor holds a private nonlinked runtime
  candidate-qualification flock from before interpreter selection until the
  child has finished or cancellation cleanup returns. No proof reuse or
  activation is authorized by the lease.
- The manual installer retains its outer installation lock. Automatic
  staging retains updater ownership, and its Doctor takes the candidate
  lease nonblocking. Its periodic installation-lock probe is strictly
  advisory for cancellation, never approval: it cannot wait for the outer
  lock. Thus a manual owner can wait for the inner lease without a blocking
  cycle. Automatic activation still takes exclusive installation ownership
  and repeats the existing session, current-release, CI revision, compatibility
  and drain gates. The inner lease is released before activation.
- Automatic qualification rechecks session, opt-out, shutdown, selected
  launcher and manual installation contention before spawning, every two
  seconds during progress-aware Doctor and before accepting completion.
  The expensive authenticated director-mode query is throttled to 30
  seconds during the scan; actual session withdrawal is observed on the
  cheap poll. Before staging/Doctor and at exclusive activation the
  existing fresh director-mode check remains. Failure or withdrawal rejects qualification,
  releases the lease and reports the reason. The managed dashboard may
  withdraw its session without waiting for the supervisor during its own
  activation/drain. No observer is an evidence or watchdog heartbeat.
- During a supported Doctor the synchronous parent records INT, TERM and
  HUP rather than interrupting Popen or cleanup. Cancellation requests
  graceful INT (including psycopg query cancellation), then TERM, then
  KILL with the existing five-second grace budget. The exclusive group
  leader is not reaped before signalling inherited helpers, preventing
  reuse of its PID during cleanup. No global process or PostgreSQL backend
  is killed by identity guessing. Errors and timeouts remain failures.
- No changes to canonical receipt obligations, evidence validation, proof
  publication, fsync or rollback. Partial cache commits remain verified
  reconstructible proofs; interrupted work is requalified. No live ledger,
  host tuning or parent TADA source is changed.

## Qualification and boundaries

Hosted full scheduler before mode-probe throttling: 850 checks, 775 passed,
75 classified skips, zero unclassified, 31.2s. Tests exercise an actual process group and stubborn helper, supervisor
SIGTERM, lease contention, session withdrawal, manual preemption, existing
watchdog and manual/automatic recovery. Native CI uses a dedicated
PostgreSQL fixture to cancel a read-only active query, requiring its backend
to exit. Existing native integrity and production-cardinality Parquet gates
remain mandatory. A host or kernel scheduling guarantee is not asserted.

Legacy installed supervisors or candidates lacking the new cancellation
contract may finish their existing bounded qualification before observing
withdrawal; they cannot be retroactively fenced. The change applies to
supported candidate Doctor scans, not arbitrary direct operator Doctor
invocations or independent research/service workers. Release fixture
staging retains its existing bound and eligibility is rechecked afterward.
Uncatchable supervisor SIGKILL, machine failure, or uninterruptible kernel
I/O are outside the orderly cancellation guarantee; do not force-delete
locks or kill unrelated processes. No production rollout follows from the
fixture results. Transfer the verified process-ownership pattern only after
receiving-project qualification.
