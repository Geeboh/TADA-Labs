# STD-CSE-01 — Concurrency Safety Engineering

**Owner approved:** 30 December 2026. Applies prospectively and retrospectively
to every TADA Labs project, including ATHENA and receiving projects under
STD-KTR-01. Preserving evidence, authority, GitGuard, STD-BDL-01, STD-MFE-01 and
STD-POC-01 takes precedence over convenience. No production change or
cross-repository deployment follows from this standard.

## Design before implementation

Race prevention is a release requirement, not an optional fix after failure.
For every shared resource or externally visible transition, document:

- Participants (threads, processes, independent programs, database sessions,
  supervisors and operators), shared mutable state, invariants and ownership.
- The authoritative state and linearization point for each operation. Prefer
  single ownership, immutable snapshots, transactional constraints and atomic
  operations. A read/check followed by a separate action is not a reservation.
  A status file, readiness line, timestamp, queue count or successful probe is
  not ownership. Use an atomic compare-and-set, unique constraint, transaction
  or held lock spanning the decision and mutation.
- Lock/transaction ordering and lifetime, including acquisition, publication,
  cancellation, recovery and release. Do not hold an outer coordination lock
  while waiting for work that must reacquire it to complete. The same ordering
  applies on rollback, exceptions and shutdown.
- Retry and deduplication semantics, stale-session fencing, ambiguous commits,
  process death, restart, duplicate delivery, interruption, external contention
  and rollback. Never infer committed evidence from an acknowledgment alone.
  Preserve outstanding obligations, use bounded retries and fail closed when
  authority or integrity is uncertain. Never delete a live lock or force a
  transition based on elapsed time.
- If separate authorities cannot participate in a common atomic transaction,
  define durable recovery records and idempotent compensation; do not describe
  the composite action as atomic. Document legacy and external participants
  that cannot follow the protocol.

## Required qualification

1. Inventory affected concurrent paths and record invariants and expected
   happens-before relationships in the change evidence. Include negative cases
   and the actual observed failure when repairing a defect.
2. Prove or demonstrate the critical transitions with deterministic adversarial
   interleavings (barriers/events or explicit lock ownership, not timing sleeps
   as synchronization). Exercise both contenders winning, stale/missing
   metadata, cancellation during transitions, faults, process recovery and
   rollback as applicable. Real filesystem/database/process fixtures are
   required for the boundary being claimed safe. Stress/soak testing and
   static/dynamic race tools supplement but do not replace those tests.
3. Independently review the exact candidate head for TOCTOU, lost updates,
   double execution, partial publication, lock inversion, starvation and
   failure/recovery semantics. Record unresolved findings. Do not merge an
   unresolved material concurrency defect or a candidate with missing required
   checks. Preserve existing scientific qualification and authority gates.
4. Instrument wait, ownership transition, retry/rollback and failure reasons,
   without treating telemetry as authorization. Use STD-POC-01 to profile
   contention and tune while maintaining the invariants.
5. ATHENA-META/Engineering records defects and counterexamples, transfers
   patterns under STD-KTR-01, and scopes retrospective audits by risk:
   evidence/authority and lifecycle first, then scheduler, analysis, publication
   and independent tools. A receiving project must independently qualify and
   admit the transferred change. Do not execute a cross-repository modification
   merely because a standard applies.

No finite test suite or review establishes absence of all possible races.
For a claim of race freedom, specify the protocol, assumptions and supported
participants, and provide the appropriate proof or evidence. A previously
passing test is not permission to skip concurrency review of later changes.
