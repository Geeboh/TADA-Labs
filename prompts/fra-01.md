# OMP execution mandate · FRA-01

Work autonomously in **Geeboh/TADA-Labs** on **research/fra-01**. The owner approved FRA-01 and requested a working first complete bounded 8-bit atlas, an instrumented lossless compressor, real corpus experiments and an unattended improvement cycle. Reproduce the branch first. Finish the bounded development cycle below, including code, measurements and verification. Continue through recoverable blockers. A plan, a green synthetic test or an indefinitely running worker alone does not complete the assignment.

## 1. Resolve the exact branch safely

Use the existing canonical checkout and OMP Bash GitGuard. Verify both settings return `true` before branch, commit, push or PR operations. Respect any refusal. Keep the current checkout, user changes, worktrees and active sessions intact. Inspect first.

```sh
NO_COLOR=1 omp config get bash.enabled
NO_COLOR=1 omp config get bash.gitGuard
git remote get-url origin
git status --short --branch
git worktree list --porcelain
```

Confirm the origin is Geeboh/TADA-Labs. Inspect the existing agents, work, open reviews and CI. Fetch only the requested branch without forcing any update.

```sh
git fetch origin refs/heads/research/fra-01:refs/remotes/origin/research/fra-01
git rev-parse refs/remotes/origin/research/fra-01
git show origin/research/fra-01:prompts/fra-01.md
```

If supplied an expected starting commit, verify it matches or is an ancestor. Inspect later work before resuming. On divergence preserve both histories and identify the exact conflict. Use the existing clean branch worktree or an approved bounded temporary linked worktree at the fetched revision. Keep one integration writer. Never switch a busy checkout, force-push, reset, suppress a check, change global settings or bypass GitGuard. If the branch is already under development coordinate with its writer. Continue independent read-only verification.

Read [AGENTS](../AGENTS.md), [README](../README.md), [Lab Charter](../CHARTER.md), [registry](../docs/PROJECT-REGISTRY.md), the active project's charter and roadmap, and the [FRA-01 guide](../projects/FRA-01/README.md), [charter](../projects/FRA-01/CHARTER.md), [roadmap](../projects/FRA-01/ROADMAP.md), specifications and evidence. Preserve the LAB-001 and LAB-002 queue, original IDEA IDs and frozen TADA release scope. Do not modify the parent repository, shared sources or other projects. Put private data, environments, logs, checkpoints and machine paths under the ignored Labs runtime. No production deployment, external publication, system install or permanent background service.

## 2. Establish the control before editing

From the branch root run the following commands. Record the revision, runtime versions, resources, outcomes and any source changes. Use a compatible isolated Python 3.12 environment. Keep optional zstandard 0.25.0 in a private environment if needed. Never retrofit another lab's dependencies.

```sh
cd projects/FRA-01
python3 -B -S -m unittest discover -s tests -v
python3 -B -m fra01 start
python3 -B -m fra01 fetch canterbury
python3 -B -m fra01 fetch calgary
python3 -B -m fra01 bench --known canterbury --trace
python3 -B -m fra01 bench --known calgary --trace
```

Use cached, pinned members if offline. Never execute corpus files. If unavailable, keep those comparisons explicitly outstanding, reproduce portable evidence checks and continue independent work. Never substitute newly generated data for a named corpus. An unexpected source change invalidates that run. Preserve the source and stop using it.

Verify 256 values, 241 programs, 197 distinct permutations, the entire 32,768-subset search, frozen ID 166 and the seven rejected proposals. Confirm byte-exact decoding, packet hashes, all cost components, trials, overlap and expansion cases. The published reports are historical controls. Avoid changing them to match a new algorithm. Investigate any mismatch.

## 3. Complete one evidence-driven improvement

Use the first [findings](../projects/FRA-01/data/findings.json) to test this specific question. Can encoding the prediction errors more cheaply reduce whole-file bytes after paying for all signalling and independent block access? The shared fax member must be reported separately. None of these now-inspected files is a blind holdout.

1. Freeze the comparison, independent fresh family, limits, randomness, method for reporting failures and stopping criteria in a short lab record before examining outcomes. Separate discovery, repeated validation and final evaluation by source family. With no authorised external family available, predeclare independently generated controls and leave external generalisation open.
2. Add failing tests and build a separate experimental candidate. Compare one additional bounded residual coding method with the existing FRA1 selector on identical blocks. Include direct compression of originals, equal-reset controls, raw fallback, initial and learned banks. Preserve FRA1 decoding and all old fixtures. Never overload an existing wire ID. Charge every selector, length, residual, checksum, index, table and decoder dependency. Verify malformed and truncated inputs, resource limits, independent reads, fallback, old-packet recovery and byte-for-byte restoration.
3. Keep raw per-case results and a portable summary. Record expansions, gains without the dominant file, ties and near misses, candidate co-occurrence, wall/CPU distributions, memory, trace overhead, and observed or explicitly unavailable energy and physical reads. Identify one simplification, matrix or factorisation experiment that the data supports. Execute it deterministically if it fits the current bounded comparison. Queue unrelated research under the existing A–Z register.
4. Decide retain, defer or reject against the frozen controls. Negative results complete a valid experiment. Update the evidence, decision log, status and STD-KTR-01 handoff for applicable recipients, including unsuccessful methods. Preserve previous versions. Keep proposed transfers in Labs until a separate target change is authorised.

## 4. Exercise unattended operation and recovery

Execute a new finite, isolated demonstration using an unused campaign name. The example below uses `demo-omp-01`. On resume inspect existing status first. A software or pin change requires a fresh name.

```sh
python3 -B -m fra01 cycle --campaign demo-omp-01 --generate --limit 2
python3 -B -m fra01 status --campaign demo-omp-01
python3 -B -m fra01 cycle --campaign demo-omp-01 --generate --limit 1
python3 -B -m fra01 bench --campaign demo-omp-01 --bank current --split test
python3 -B -m unittest discover -s tests -v
```

Exercise the [continuous worker](../projects/FRA-01/CYCLE.md) in a controlled foreground test with a finite stop and a verified restart. Confirm it sleeps while idle, fails closed on bad state, logs rejected jobs, resumes unfinished work, preserves old packets, prevents duplicate writers and never edits source or the frozen policy. Generated jobs are matched controls only. Do not train on test, public benchmark files or derivatives. Stop the test process before reporting completion. Leave an explicit opt-in continuous command and a rollback path.

## 5. Verification and definition of done

Use up to four workers where useful with one integration writer. Apply STD-ADE-01 including ADE-19–26. Record each blocker, its affected tasks, evidence, safe alternatives, resume condition and remaining work. Proceed with unaffected tasks. Do not repeatedly attempt an unchanged failure. Keep recoverable progress under the Lab runtime. Distinguish a missing optional measurement from a failed correctness check.

Run offline suites with and without optional dependencies, the baseline replay, fresh comparison, affected Labs regressions, and guarded diff and source checks. Inspect tracked paths for secrets, corpora, private traces, caches and unrelated changes. Obtain independent review of the exact candidate revision. Resolve material issues, recheck GitGuard, publish scoped commits on the requested branch only if the expected remote head is unchanged, and verify the remote tree and applicable CI. Keep a reviewable branch. Do not merge, deploy or expand release scope on this mandate.

Return the branch and exact head, review and CI state, test counts, replay commands, trial ledger, complete bytes and compute costs, failed and missing cases, decision, operating commands and next bounded research question. If genuinely blocked after all independent work, give the precise remaining dependency and the command to resume. Do not claim the full open-ended A–Z research programme is finished.
