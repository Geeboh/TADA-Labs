# Agent instructions — TADA Labs

Read README.md, CHARTER.md, docs/PROJECT-REGISTRY.md, the active project's charter and roadmap before work.

- Work only in TADA-Labs unless a separately approved cross-repository change exists.
- Treat parent TADA datasets and shared data as strictly read-only. Do not modify, rename, delete, move, lock, or change permissions, metadata, indexes, caches, sidecars, or configuration beside or inside shared sources. Do not interfere with parent processes or operations.
- Keep machine-specific source paths outside tracked configuration. Write inventories, fixtures, benchmarks, caches, and other outputs only under lab-owned paths in TADA-Labs; never beside shared data.
- Before and after each read-only inventory or benchmark, detect source changes and record integrity evidence (path, size, and hash where feasible). Stop if a source changes unexpectedly; never repair or restore shared data.
- Preserve original IDEA IDs and approved scope; never invent IDEA-034A–P content.
- Keep one canonical persistent checkout per project; bounded temporary worktrees allowed, with GitGuard enabled.
- Use OMP Bash GitGuard. Before branch, commit, push, or PR actions, verify `NO_COLOR=1 omp config get bash.enabled` and `NO_COLOR=1 omp config get bash.gitGuard` both return `true`.
- Agents may merge qualified PRs under granted authority after independent exact-head review, required checks pass, and no material defects remain. If GitGuard refuses a protected canonical-checkout transition, the owner operator must perform it; never bypass GitGuard.
- Inspect existing source, repository state and tests before architecture or implementation.
- Use tests, benchmarks, reviewable PRs and evidence gates; record failure modes.
- Prefer conservative, reversible operations; seek owner approval for destructive changes, production rollout, release scope expansion and authority exceptions.
- No need to request repetitive approval for bounded routine implementation with passing checks and independent review; do not infer permission to cross protected boundaries.
- Keep experiments separate from claims of production readiness.

## Observability and feedback (ATHENA-META)

- Treat observability as part of implementation, not a future enhancement. New
  or substantially changed execution, lifecycle, persistence, publication,
  recovery, scientific-analysis and transfer paths must identify meaningful
  stages, work units, elapsed time, failures/retries, queue or blocking reasons,
  and resource/throughput measurements where applicable. Instrument existing
  paths when revisiting them; document any measurement gaps.
- Use the shared bounded instrumentation and existing META supervisor. No
  synchronous observer SQL/filesystem work in scheduler/worker producers; keep
  detailed samples separate from core counters and report dropped data.
- Diagnose before tuning. Compare like workloads, bound and reverse adaptive
  changes, prioritise verified useful throughput, and distinguish observed
  pressure from proven causes. Never use telemetry as an evidence proof,
  approval, progress-watchdog heartbeat, or permission to weaken safeguards.
- Verify measurement overhead, failure isolation, privacy, retention, exact
  result parity and recovery in regression tests. No raw payload, credentials,
  query text or private host paths in exports. Shared/global database settings
  require separate operational qualification.

- Apply [STD-POC-01](docs/STD-POC-01.md) to every material performance change:
  inventory the affected system, profile, rank, optimise, independently
  qualify, reprofile and repeat. Record measured and unmeasured paths,
  negative findings and the stopping reason. Transfer lessons across projects
  under STD-KTR-01 without cross-repository deployment or authority changes.

## Concurrency safety (STD-CSE-01)

- Apply [STD-CSE-01](docs/STD-CSE-01.md) **before** designing or changing shared
  state, concurrent work, resource ownership, lifecycle or recovery.
- Declare the invariant, atomic authority and lock order; do not use
  check-then-act, timing, advisory metadata or probes as ownership.
- Test adversarial interleavings at the actual boundary, including failure
  and recovery; independently review the exact head and block admission on
  material defects. Record unverified/legacy participants and transfer lessons
  under STD-KTR-01. Do not claim universal race freedom from tests alone.

## Operational responsiveness (STD-ORS-01)

- Apply [STD-ORS-01](docs/STD-ORS-01.md) before changing control planes,
  lifecycle, status, background analysis or resource allocation. Control-plane
  freshness, HTTP latency, scientific readiness, evidence integrity and useful
  throughput are separate qualification measures. Never allow scientific
  corpus scans to become the prerequisite for operator status; never let a
  status observation replace transactional authority or a durability gate.
