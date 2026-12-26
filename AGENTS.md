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

- Apply [STD-BDL-01](docs/STD-BDL-01.md) across all projects when recording or revising bounded discoveries. Generate a short, interactive offline page from reviewed evidence, including controls, limits and negative outcomes. Follow STD-KTR-01 for reuse. Preserve project isolation and scope freezes.
