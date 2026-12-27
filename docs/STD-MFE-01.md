# STD-MFE-01 — Adaptive Memory-First Execution

**Approved:** 27 December 2026 · **Applicability:** all current and future projects, prospectively and retrospectively as scoped research and engineering assessment. **Status:** governing design and qualification standard; implementation conformity is separately demonstrated per project and release. No release-scope extension, deployment, resource reservation change or production migration is authorised by this standard.

> Maximise useful, verified work per byte, cycle, joule and unit of elapsed time. Use available resources where they provide a measured overall advantage; never confuse utilisation with efficiency.

## Requirements

| ID | Mandatory requirement |
|---|---|
| MFE-01 | Classify every intermediate as authoritative/durable, recoverable/reconstructible, or disposable before choosing storage. Unknown is durable. Persist source, authoritative evidence, queues, journals, checkpoints and final results with existing durability guarantees. |
| MFE-02 | Prefer avoidance of unnecessary data movement and materialisation: reuse immutable fixtures, bounded views, streaming or stage fusion, then RAM-backed scratch where measured beneficial. |
| MFE-03 | Choose resource placement using actual available memory, cgroup limits, filesystem headroom, task footprint, I/O latency and competing workloads. Consider CPU, RAM, storage, bandwidth and energy jointly; do not consume spare capacity merely to raise utilisation. |
| MFE-04 | Reserve headroom for independent workloads, enforce process/time/concurrency/size limits, monitor pressure and adapt or defer before exhaustion. Unknown resource availability must fail closed for volatile allocations. Never globally change swap, zram, kernel settings or resource quotas as an incidental optimisation. |
| MFE-05 | Use private bounded scratch and isolated writable state. Share immutable content only when identity and lifetime are verified, without sharing mutable test state or skipping qualification checks. Release temporary resources on normal exit, cancellation and crash. |
| MFE-06 | Provide conservative disk fallback for reconstructible or disposable work; defer if safe resources are unavailable. Never move a durable artifact to volatile storage to satisfy a performance objective. |
| MFE-07 | Use matched baselines with the same workload, checks, output identity, correctness, durability class, resource budgets and provenance; include setup and teardown where material. Record elapsed time, CPU time, RSS, physical writes where available, and uncertainty. Energy claims require measured energy. No universal speedup claims from synthetic data. |
| MFE-08 | Independently assess fallback, interruption, pressure, integrity, concurrency, compatibility and recovery before admitting a change. Preserve GitGuard, test coverage, exact revisions, CI, rollback and owner release-scope authority. |
| MFE-09 | Retain negative and inconclusive evidence. Re-test as hardware, workload or software changes; prefer measured trade-offs rather than universal RAM-first overrides. |
| MFE-10 | Apply STD-KTR-01: record transferable candidates with evidence ID, exact implementation revision, matched workload, resource cost, limitations, possible receiving projects and qualification status. Receiving projects perform independent verification and admission; transfer is not deployment authority. Private host evidence stays private unless explicitly approved for export. |

## ATHENA implementation

The permanent MFE programme runs at most one four-arm ABBA comparison per day and rotates through four topics. Each arm uses a fixed deterministic 4 MiB corpus, four independent tasks scheduled on at most two helper threads (bounded by half the available qualification worker allowance), 20-second guarded wall deadline, a 256 MiB process address-space ceiling, anonymous temporary files, conservative 512 MiB free-memory and filesystem reserves plus 64 MiB workload budget (memory admission additionally reserves the whole 256 MiB process ceiling), and lower process priority. Visible cgroup maximum/high bounds participate in admission. Unknown headroom defers the study. Qualification, database and memory-first benchmarks share the qualification-study exclusion. No external model, package or production workload is invoked.

| Topic | Baseline | Candidate |
|---|---|---|
| RAM-backed fixtures | Private temporary file on the installation scratch filesystem | Anonymous tmpfs file; identical writes, syncs, readback |
| Copy avoidance | Buffered file-to-file transfer | Kernel sendfile where available; equivalent output |
| Immutable sharing | Four independent full fixture reads | Read-only shared mapping with independent task digests |
| Adaptive placement | Fixed non-tmpfs scratch | RAM only with recent supported same-revision fixture evidence and live headroom; otherwise defer the comparison |

The measurements are end-to-end for the synthetic operations (including temporary file setup and close); deterministic input construction and reference hash generation are outside the measured interval. CPU and physical-write counters cover the measured interval; process peak RSS includes setup. sendfile is a kernel transfer interface, not a claim that every underlying filesystem/kernel path is physically zero-copy. An anonymous temporary file is not durable across system failure, even if sync is exercised for an equivalent temporary workload; never infer durable database or journal performance from this study.

A result is supported only if all four arms complete, filesystem/method identity, worker count, fixture size and expected/actual digests agree, both matched pairs improve elapsed time by at least 15%, CPU cost stays within 25% and incremental peak RSS stays within the experiment budget. Supported results are evidence for more engineering investigation, not measured target-host production improvements. Adaptive placement is a research-only pilot and does not write an installer or director policy. A recent supported memory-placement comparison may prioritise one existing installer A/B storage study when a complete successful qualification on the same revision actually took at least 30 seconds on disk. No extra study is admitted outside the existing cooldown, and an explicit storage pin is respected. Only the existing complete unchanged-test qualification can adopt a policy; synthetic evidence alone cannot.

Reports are committed atomically and synced to installation-owned private persistent state under `.runtime/athena/memory-research`. The UI exposes the latest bounded history, progress and current-revision supported handoff candidates. Engineering receives these as advisory evidence, with priority relevance limited to matching operational problems; existing repair synthesis, CI and updater admission remain mandatory. No automatic cross-repository modifications, public evidence publication, or high-model requests.

## Project adoption

Use the [opportunity audit](STD-MFE-01-AUDIT.md) as a backlog, not a release change order. First establish the bottleneck, classify artifact durability and compare like-for-like outcomes. If the present project release scope is frozen, record and defer the implementation to a separately scoped maintenance or post-release PR. Existing approvals and owner permissions continue to govern any change.
