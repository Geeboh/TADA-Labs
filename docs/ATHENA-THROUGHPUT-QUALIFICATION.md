# ATHENA throughput starvation — offline qualification

Audited main: `856569efb0a449087b3f3b051161ec6277727c9d`.
Reported live snapshot: one of 64 occupied slots, 258 queued tasks, 66,764
completed experiments, 65,093 pending trial reviews, no accepted/rejected
trials, 16,921 discovery leads and 1,602 follow-ups.

## Source audit

- #41 unified dispatch, then #42 introduced the autonomous reservoir.
  A due timing study drains technical jobs after a fixed 192 admissions.
  It may consume a long wall-time window while a single slot is visible;
  ordinary labs can continue only where they still have eligible trials.
  The fixed admission count does not account for the relative durations.
- #43's result journal is explicitly opt-in; its durability checks and
  serial projection boundary are unchanged. The screenshot does not prove
  a SQLite or journal bottleneck.
- #44/#46 display combined research counts, but the META telemetry sampler
  counted only ordinary trial slots. The new sample includes both.
- #47 handles proposed-work decisions. Trial reviews remain independent,
  explicit, replay-checked decisions. A zero count is not evidence of an
  autonomous trial-review worker failure. Existing single decisions replayed
  the target through a full-history child-link scan, and regenerated the
  reviewed edition on every decision. Batch and index improvements remove
  those avoidable costs without auto-accepting evidence.
- #48 lifecycle rollback is unchanged.

## Candidate regression and controlled performance

The new test uses real SQLite admission, 64 concurrent controlled workers,
four waves (256 attempts), a synthetic 65,093-row pending review history,
and another connection polling live status. Every wave reserves exactly 64
slots and drains to zero. The controlled workers deliberately return no
scientific result; this is a scheduler/recovery regression, not evidence of
256 useful discoveries. Separate tests check timing duty and phase preference,
pause reasons and atomic digest-pinned batch decisions. Existing integration
tests execute actual guarded probes, enforce heavy reservations, recover
interrupted claims and test journal persistence.

A local ten-pair alternating microbenchmark used a single verified trial and
65,093 unrelated historical child links, identical database and output.
Target record lookup/reconstruction (excluding scientific replay and rendering):

| Implementation | Median | Maximum |
|---|---:|---:|
| Base main | 82.065 ms | 93.871 ms |
| Candidate | 0.165 ms | 1.879 ms |

This approximately 497x median improvement is for the targeted record lookup on
this synthetic fixture only. It is not an end-to-end review or live host speedup.

The first full offline run passed 503 of 504 tests, with the one hosted-runner
skip; the final candidate is subject to a fresh complete local run and GitHub
CI. No live ATHENA host, production ZFS, real-corpus throughput, power-loss
test, or host OMP configuration was accessed. The owner expressly authorised
connector-only draft publication; no protected checkout transition is implied.

Independent review of the draft surfaced false recovery on a no-op admission
pass, review-queue starvation behind deferred evidence, repeated resource-
deferred storage drains, and a false recovery immediately after restart.
The revised candidate uses a distinct starvation incident with evidence-
bound recovery, cursor-based review packets, and measured storage-resource
preflight following a refusal. Tests cover all four paths. The original draft
ran 510 tests (509 passed, one hosted-runner-only skip) before these reviewed
corrections. The revised head must pass its own complete suite and CI.

## Execution/projection separation

Host evidence showed 62 reserved slots but only 3–4 unfinished workers, 58–59
awaiting projection, a projection batch limit of one, and a mean wait of about
52 seconds. Successful journal commits were absent from the old throughput
counter. The new regression retains three full 64-slot waves of durable
receipts while reusing execution capacity, exercises real synthetic
measurements and independent review with 66,000 historical placeholders, and
checks the outstanding-claim bound, external-connection isolation, retirement,
and exact scientific/review counters. Historical placeholders are not
scientific evidence. This is controlled qualification; it does not establish
live-host throughput, actual disk durability or an end-to-end speedup.
