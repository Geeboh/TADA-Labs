# OMP · FRA-01 interactive discovery library · 27 December 2026

Work autonomously until the bounded library handoff below is verified or genuinely blocked. Use **Geeboh/TADA-Labs** and **research/fra-01** only. Use up to four workers where useful, one integration writer and independent review. No advisor pass. Apply STD-ADE-01 including blocker-aware replanning. Keep going after recoverable errors. Persist checkpoints and a restart command under the ignored Labs runtime.

## 1. Protect the checkout and confirm the source

Use the canonical checkout. Inspect live work, worktrees, relevant PRs and CI before writing. Verify OMP Bash and GitGuard both return `true` before branch, commit, push or PR actions. Respect refusals. Never change global settings, discard changes, reset a checkout, force a ref or interrupt an active worker.

```sh
NO_COLOR=1 omp config get bash.enabled
NO_COLOR=1 omp config get bash.gitGuard
git remote get-url origin
git status --short --branch
git worktree list --porcelain
```

After verifying the origin is Geeboh/TADA-Labs, fetch only the requested branch.

```sh
git fetch origin refs/heads/research/fra-01:refs/remotes/origin/research/fra-01
git rev-parse origin/research/fra-01
git show origin/research/fra-01:prompts/fra-01.md
```

Require the supplied starting commit to match or be an ancestor of the fetched head. Inspect any intervening changes. Preserve divergent histories and resolve the handoff with the active writer before publishing. Use the existing clean branch worktree or a bounded temporary linked worktree at the fetched revision. Keep one persistent checkout.

Read [AGENTS](../AGENTS.md), [README](../README.md), [charter](../CHARTER.md), [registry](../docs/PROJECT-REGISTRY.md), active project charter and roadmap, [FRA-01 guide](../projects/FRA-01/README.md), [charter](../projects/FRA-01/CHARTER.md), [roadmap](../projects/FRA-01/ROADMAP.md), [LAB-F01 register](../projects/LAB-F01/ROADMAP.md), [STD-KTR-01](../projects/LAB-F01/TRANSFER.md), [STD-BDL-01](../docs/STD-BDL-01.md) and the [generator guide](../projects/FRA-01/library/README.md).

The [bounded campaign](../projects/FRA-01/evidence/fra01-campaign-v1.md) is already verified at its recorded revision. Preserve the [rejected FRX trial](../projects/FRA-01/evidence/residual-code-comparison-v1.md), all eight studies, raw evidence, original IDs and the [previous mandate](https://github.com/Geeboh/TADA-Labs/blob/4e06b3ade8b0e938c5e6004b1df494905fe21118/prompts/fra-01.md) as history. Do not repeat the whole campaign, replace its pins or reopen FRX adoption to satisfy this task. The new job is to verify and finish the interactive edition, including its automation and transferable example. No extra research programme is required.

## 2. Reproduce before editing

Use Linux and CPython 3.12. Keep private inputs, logs, tool environments and diagnostics in the ignored Labs runtime. Preserve one canonical checkout, parent TADA isolation, source identity before and after reads, the existing LAB-001/002 queue, frozen releases and other projects. No production integration, global install, new service, public hosting, merge, or cross-repository edits.

```sh
cd projects/FRA-01
python3 -B -S -m unittest discover -s tests -v
python3 -B -m unittest discover -s tests -v
python3 -B -S -m fra01 start
python3 -B -S -m library --check
python3 -B -S -m fra01 fringe --check
```

Inspect the emitted directory, audit, costs, completion ledger, fresh input list and private library. Use cached, verified Canterbury and Calgary members if available. If absent, try `python3 -B -S -m fra01 fetch canterbury` and `python3 -B -S -m fra01 fetch calgary` using the existing pins. Never execute corpus data. Run each available arm separately.

```sh
python3 -B -S -m fra01 fringe --check --known canterbury
python3 -B -S -m fra01 fringe --check --known calgary
```

Compare each generated folder byte-for-byte with the reviewed edition, including the catalogue. Record which arms actually reran. An unavailable corpus leaves its fresh rerun outstanding. Continue with its hash-checked archived evidence. Stop using any source that unexpectedly changes. Preserve prior campaign fingerprints. The CLI changed, so a new learning run would need an unused campaign name. Do not launch an unbounded worker.

## 3. Exercise the complete edition and transfer

- Start with [the original note](../projects/FRA-01/demos/FRA-01-Half-a-Byte.html). Keep its design and interactions. Inspect [the index](../projects/FRA-01/discoveries/index.html) from local files. Check every curated page against its referenced evidence. The first edition has sixteen questions including the eight fringe families, numerical precision, invariance, earlier answers, rejected compression and reader costs. Preserve all later valid additions. Keep each page short, playable and independently useful. Distinguish estimates, exact results, historical observations, private evidence and what-if projections.
- Verify prefix counts 240/192/176, seven individual regressions after 280 swaps, 765 unsafe repairs, the 16 identity IDs including 209, 27 changed packets with unchanged decoded payloads, the unknown seam, the −166 stride regression and the source-inclusive FRX reversal. Resolve contradictions against pinned inputs and independent checks. Preserve historical documents. Never change an oracle merely to make generation pass.
- Run `node tests/discovery-browser.mjs` with local Chromium and `playwright-core`. Use a private environment if needed. Verify small and wide viewports, keyboard operation, navigation, search, filters, a useful default and a contradictory or limiting state on every page. Block external requests. Check expanded evidence and failure states. If browser execution is unavailable, continue independent checks and record the missing coverage.
- Build the [portable record example](../projects/FRA-01/library/records/hidden-cell.json) using only `library/render.py` and `library/style.css` as documented. Check that a second reviewed record generates a linked page without template changes. Confirm unsupported data, unsafe paths, stale files, missing sources and broken relationships fail. Keep temporary fixtures outside tracked inputs.
- Apply STD-BDL-01 across all projects during normal authorised work. For each new or materially revised bounded discovery, preserve a stable ID, scope, evidence, controls, costs, failure or uncertainty, plain explanation, interactive comparison, transfer conditions and replay. Automate generation from reviewed facts. Retain negative results. Link recipients through STD-KTR-01. Keep unrelated backfills and changes to recipient repositories outside this branch.
- If a real defect or omitted deliverable remains, add a regression, fix the smallest relevant implementation, run `python3 -B -S -m library` and inspect the full generated diff. Rerun affected checks and the complete offline suite. Do not fabricate extra findings or create a no-op commit.

## 4. Verify delivery and stop

Record environment, exact revision, source identities, counts and decisions. Keep private traces out of Git. Get independent review of the final candidate. Inspect every tracked change for private material and unrelated work. If fixes were necessary, recheck GitGuard, require an unchanged expected remote tip and publish only a reviewed fast-forward on `research/fra-01`. Verify the remote tree and applicable CI on the precise commit. If already complete, verify the existing head without rewriting it.

Report `FRA01_LIBRARY_VERIFIED` with the exact commit, CI link, counts, evidence coverage, negative cases, optional gaps, working local index path and replay command when the bounded work is verified. If a required dependency remains unresolved after independent work, report `FRA01_LIBRARY_BLOCKED` with evidence, affected items, safe alternatives tried and the smallest resume command. Distinguish these outcomes from the historical `FRA01_CAMPAIGN_VERIFIED` and from any production decision.
