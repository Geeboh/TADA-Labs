# OMP execution mandate · FRA-01 and LAB-F01 · 26 December 2026

Work autonomously in **Geeboh/TADA-Labs** on **research/fra-01**. The owner approved FRA-01 and requested a working first complete bounded 8-bit atlas, an instrumented lossless compressor, real corpus experiments and an unattended improvement cycle. Reproduce the branch first. Finish the bounded development cycle below including the residual comparison, all eight fringe experiments, integer-first testing, purpose-specific compilation, invariance automation, measurements and verification. Continue through recoverable blockers. A plan, a green synthetic test or an indefinitely running worker alone does not complete the assignment.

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

## 4. Complete the approved LAB-F01 extension in FRA-01

The owner approved F01-U–AV in addition to A–T, every fringe hypothesis, deterministic discovery without AI, invariance automation for every project, and purpose-specific compilation. [LAB-F01](../projects/LAB-F01/CHARTER.md) owns the [research register](../projects/LAB-F01/ROADMAP.md). [FRA-01](../projects/FRA-01/FRINGE.md) owns executable tests and evidence. This mandate includes the existing residual comparison **and** the full bounded programme below. Carry on after the first result. Research on every possible formula is unbounded. Finish by completing the declared cases, resolving or explicitly isolating real blockers and preserving a reusable worker.

### Replay before changing candidates

Read the [cross-project protocol](../projects/LAB-F01/TRANSFER.md), experiment ledger, [half-byte demonstration](../projects/FRA-01/demos/FRA-01-Half-a-Byte.html), numerical/reference code and test oracles. From `projects/FRA-01` run:

```sh
python3 -B -S -m fra01 fringe --check
python3 -B -S -m fra01 fringe --known canterbury --check
python3 -B -S -m fra01 fringe --known calgary --check
```

Run public arms only with the corresponding pinned files. Verify source identity before and after every external read, including failed trials. Inspect each `complete.json`, audit and cost record. Diff exact results against [fringe-v1](../projects/FRA-01/data/fringe-v1.json). Never regenerate v1 to excuse drift. Version new candidates and results separately. Reproduce the 240/192/176 four-bit counts on 256 masks, the 280 accepted swaps, all 65,536 pairs and 8,704 prefix/threshold checks, 8,388,608 cyclic adjacent observations, the 765 unsafe alias repairs and the corpus regressions. Resolve any mismatch before depending on that result.

### Implement and evaluate all eight follow-ups

Freeze the experiment IDs, resource bounds, inputs, controls and evaluation roles before comparing. Each item needs a runnable implementation or reuse of a verified equivalent, an independent reference, a counterexample or negative control, actual results with costs and a decision. Keep the trials small enough to finish, then widen only when the evidence warrants it. Do not silently replace a failed trial with a proposal.

1. **Mountain passes before mountains.** Compare complete grids, precomputed threshold tables, pruned forests, tiled joins and progressive sample/bitplane transfer on flat, saddle, narrow gap, masked and exterior-bypass fixtures. Generate a working serialisation and charge real bytes. Use independent flood fills, bounds with missing seams and explicit UNKNOWN. Verify across tile edges. No geographic safety claim.
2. **Equation spellings as repair information.** Retain every equal map and test recovery of other records through ID choices. Compare equal-budget parity and a compact seed control. Damage the header, survivors, profile and canonicalisation path. Demonstrate that absent or invalid profile evidence prevents trusted repair. Never rely on a regenerated CRC to identify an erased original. Preserve the unsafe witness privately as a negative control. Keep experiments isolated from normal FRA1 decoding.
3. **Indexes as repair equations.** Test exact means, sums, damaged summaries, line losses, rectangle ambiguities and correlated packet losses against explicit parity plus a separate index. Charge independent placement and repair reads. Report missing positions, corruption and verification separately.
4. **Invisible information.** For each registered representation × algorithm × operation run bounded, typed mutations with independent sensitive controls. Include the real LAB-001 synthetic mask query, all FRA-01 programs, input vs output transforms, shared offsets, independently shifted seams, clipping, malformed data and rewrites. Track equivalence classes, false certainty, smallest witnesses and work demonstrably avoided. Fail closed on an invalid shortcut or unsupported semantics.
5. **Compressor as research instrument.** Use diagnostics from the residual trial, search and rejected candidates to extract at least one reusable rule and a disconfirming example. Test it independently. Replay swaps and record per-case gains AND regressions. Exercise non-AI simplification, factoring, finite matrix and alias search. Keep job state, evidence and old readers valid. No self-modifying production code.
6. **Discover hidden structure.** Benchmark the stride detector on generated interleaved, transposed, periodic, constant, shuffled and noise fixtures plus authorised corpus windows. Compare against lag one and a shuffled null. Charge every hint and any model used by a decoder. Distinguish structural evidence from semantic identification.
7. **Future mathematics on unchanged bytes.** Implement an alternative equivalent evaluator, such as precomposed verified byte tables. Replay archived FRA1 bytes with both readers. Include startup, table footprint, runtime, old-stream restoration and rollback. Compare re-encoding as a separate, explicitly costed arm. Verify query, precision and secondary recovery contracts alongside payload equality.
8. **Two observations versus 128.** Compare adjacent, even-only, random and adversarial placement on the odd-step family. Add broken-model exceptions, lost position metadata and missing primitive IDs. Count possible completions and identify what still follows exactly. Compare independent erasure protection at equal payload and transfer budgets.

### Unify the representations and measurements

- Give each source a stable identity and versioned semantics. Compile at least one common fixture into an exact reconstruction view, a query-first view and a resilience-oriented view. Include a portable integer-only reference, low-memory/ESP32-style logical budget, host CPU, slow-link and degraded-reader profiles. Label simulations. Compare available accelerator paths only on identified hardware. Preserve all distinguishing information for lossless views. A restricted view must advertise what it cannot restore. Include reference decoding without the optimiser.
- Investigate integer-first arithmetic with fixed widths, scaled dyadics, reversible lifts, widened intermediates and raw fallbacks. Test negative zero, NaN payloads, infinities, subnormals, extreme dynamic range, mask semantics, quotient/remainder rules, overflow, saturation, cancellation and tie rounding. Compare against both original bits and the required semantics of intermediate operations. Measure conversion, decode and memory. Use the Ozaki papers as a lead for appropriate dense products only. No silent quantisation or forced conversion.
- Compare byte order, raw probes, direct answer bitmaps, charged indexes, progressive rounds and the independent original-plus-residual controls. Account for tags, dictionaries, alias choices, side information, bootstrap, startup, proof and verification costs, alignment and framing. Distinguish hypothetical prefix reads from transferred bytes and physical reads. Report time to first useful answer and first certain answer, fractions correct/unknown/wrong, queries per byte and per measured joule, full restoration, work skipped, uncertainty, access amplification and latency, independently restorable regions, sensitivity and damage histograms, resource caps and deltas for each rewrite. Missing energy, media or hardware measurements stay explicitly unavailable. Record evidence on losses and null results as carefully as wins.
- Make the sweep reusable across projects. Produce a versioned, data-free operation/adapter inventory, enumerate applicable pairs and unsupported ones, and exercise a second unrelated local adapter. Use the STD-KTR-01 records for all eight families and the register, including recipients, counterexamples, conditions to reopen and replay commands. Route into target backlogs through normal authorised work. Do not execute submitted code, copy private inputs or make another repository a runtime dependency.
- Map all 48 F01 IDs to evidence, a specific open follow-up or an explicit reason they are inapplicable in this finite campaign. Keep the research register and FRA-01 A–Z intact. Do not add unrelated LAB-001/002 tasks, redesign TADA or wait on hypothetical future mathematics.

## 5. Exercise unattended operation and recovery

Execute a new finite, isolated demonstration using an unused campaign name. The example below uses `demo-omp-01`. On resume inspect existing status first. A software or pin change requires a fresh name.

```sh
python3 -B -m fra01 cycle --campaign demo-omp-01 --generate --limit 2
python3 -B -m fra01 status --campaign demo-omp-01
python3 -B -m fra01 cycle --campaign demo-omp-01 --generate --limit 1
python3 -B -m fra01 bench --campaign demo-omp-01 --bank current --split test
python3 -B -m unittest discover -s tests -v
```

Exercise the [continuous worker](../projects/FRA-01/CYCLE.md) in a controlled foreground test with a finite stop and a verified restart. Confirm it sleeps while idle, fails closed on bad state, logs rejected jobs, resumes unfinished work, preserves old packets, prevents duplicate writers and never edits source or the frozen policy. Generated jobs are matched controls only. Do not train on test, public benchmark files or derivatives. Stop the test process before reporting completion. Leave an explicit opt-in continuous command and a rollback path.

On every completed job verify the recorded invariance observations, witnesses and sensitive controls independently. An ordinary job can run without an AI service. Re-run the full fringe suite only on relevant changed inputs and versions. Preserve resume instructions after compaction. Reconcile the controlled test with the campaign fingerprint, 16-program bank limit and 128-checkpoint limit. Never weaken old fingerprints to reuse records.

## 6. Verification and definition of done

Use up to four workers where useful with one integration writer. Apply STD-ADE-01 including ADE-19–26. Record each blocker, its affected tasks, evidence, safe alternatives, resume condition and remaining work. Proceed with unaffected tasks. Do not repeatedly attempt an unchanged failure. Keep recoverable progress under the Lab runtime. Distinguish a missing optional measurement from a failed correctness check.

Run offline suites with and without optional dependencies, the baseline replay, fresh comparison, affected Labs regressions, and guarded diff and source checks. Inspect tracked paths for secrets, corpora, private traces, caches and unrelated changes. Obtain independent review of the exact candidate revision. Resolve material issues, recheck GitGuard, publish scoped commits on the requested branch only if the expected remote head is unchanged, and verify the remote tree and applicable CI. Keep a reviewable branch. Do not merge, deploy or expand release scope on this mandate.

Write one discoverable campaign index with exact revision, commands, pins, costs, negative results, unresolved cases, STD-KTR-01 records and reproducible decisions. Run an independent review at the final scoped candidate and verify applicable push checks after publishing to the same research branch. Record missing external comparisons explicitly. Report FRA01_CAMPAIGN_VERIFIED only after the residual comparison, all eight bounded extensions, integrated profiles, correctness checks, worker recovery, review and applicable CI have evidence. Report FRA01_CAMPAIGN_BLOCKED for a required unresolved dependency after all unaffected work finishes, including a minimal resume command. A justified rejection is a valid outcome.

Return the branch and exact head, review and CI state, test counts, replay commands, trial ledger, complete bytes and compute costs, failed and missing cases, decision, operating commands and next bounded research question. If genuinely blocked after all independent work, give the precise remaining dependency and the command to resume. Do not claim the full open-ended A–Z research programme is finished.
