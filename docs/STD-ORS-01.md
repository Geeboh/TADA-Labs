# STD-ORS-01 — Operational Responsiveness and Service Isolation

Owner-approved standing standard (30 December 2026). Applies to TADA Labs
and knowledge-transfer recommendations under STD-KTR-01. This is not permission
to deploy across repositories, change machine-wide settings or weaken evidence,
GitGuard, lifecycle gates, STD-CSE-01, STD-POC-01, STD-MFE-01 or STD-BDL-01.

## Service contract

- Separate an operator's control plane, execution observations, durable evidence,
  scientific analysis, and publication. Never require a complete historical
  analysis or rendered discovery library to report operational availability.
- Distinguish HTTP reachability, settings freshness, admission readiness, worker
  roster freshness and scientific snapshot freshness. Unknown is not zero.
  Keep the last complete scientific edition labelled with its age.
- Instrument startup, recovery, ongoing settings refresh, receipt lookup and
  control-plane requests. No SQL or filesystem read in the operational snapshot
  response itself; use bounded single-flight producers and explicit stale states.
- Target operational HTTP p95 below 250 ms and p99 below 1 s under qualified
  representative load; qualify controls separately against their existing
  priority transaction and durable-commit rules. Neither HTTP reachability
  nor a cached sample authorises a write or scientific admission.
- Avoid a background stampede during startup. Slow settings reads are advisory
  feedback to the existing META scheduler: back off scientific derivation lanes
  and receipt pacing within the existing hard safety limits, then recover after
  healthy observations. Do not terminate work or discard durable receipts.
- Do not promise an unavailable database can commit a control. During an
  installation/shutdown transition, the lifecycle owner retains control rights;
  actual changes acquire the same nonblocking installation lock, and the UI
  reports the hold. A probe is advisory, never an ownership grant.
- Require adversarial tests for blocked science reads, stale samples, startup
  handoff, concurrent requests, failure and restart. Record p95/p99,
  throughput tradeoffs, limits and production evidence gaps. No machine-wide
  CPU, database or filesystem tuning without separate qualification.

## ATHENA implementation and boundaries

`/api/operations` provides the process-local startup stage and live scheduler
sample independently of full status/history/rules. It samples settings via one
bounded background reader. The scientific API returns an explicit availability
error during startup rather than triggering competing corpus reads. Managed
service checks wait for scheduler readiness. The director still completes pinned
engine checks, full archive integrity verification, durable receipt reconciliation,
and interrupted claim recovery before admission. A supervised release still
requires director readiness; manual launch confirms current HTTP/settings and
reports science separately. The initial bound ledger initialisation and mode
write must still succeed before service; exclusive installation/shutdown may
temporarily hold controls. The target is not a real-time OS guarantee.

An opt-in, rebuildable PostgreSQL receipt obligations worklist accelerates
identification of uncommitted or underived receipts. It is installed under
exclusive drained lifecycle authority, with source/derived exact comparison,
transactional source triggers (including replica role), and guarded catalog
fingerprints. A source transaction updates only its own value on the common
key, preserving either insert/ack order. No receipt payload is copied. It is
not a proof of drain: canonical receipt/ack and analysis-obligation checks still
run before interrupted claims reset, and replay falls back to the canonical
source if the worklist misses work. Full doctor verifies the projection.
Default index activation does not add the optional write amplification; explicitly
use `athena storage indexes --receipt-queue` after shutdown to qualify it,
or `--without-receipt-queue` to remove it after draining. Existing activation
state is retained by ordinary index maintenance.

## Measured fixture evidence

PostgreSQL 16.2, 1,034,520 generated receipt identities and short archive pointer
placeholders, five interleaved warm samples each (not production storage):
median source/worklist lookup 1,095.84/0.642 ms drained and 1,520.49/0.902 ms
with three sparse pending keys. Worklist size 213,065,728 bytes; initial
installation 12.64 seconds. These measure lookup only, not full startup,
archive readback, canonical drain proof, or live experimental throughput.
A blocked scientific status request and 20 independent HTTP operational
requests observed sub-500 ms fixture latency (see test output for the maximum).
No production saturation or OS scheduling benchmark was available. Because
mixed steady-state write cost is not yet quantified, the extra index is opt-in.

The owner subsequently approved [separate immutable archive admission and
physical scrubbing](ATHENA-ARCHIVE-INTEGRITY.md): the director still performs
archive integrity admission before science, reusing only authenticated current
kernel-immutable segment proofs and otherwise hashing actual bytes. Periodic
full scrubs, retrieval-time byte validation, and failure/expiry drain are
distinct from software and control-plane availability. Explicit full checks
remain full checks.
