# How FRA-01 improves a predictor set

The worker searches an existing, versioned set of mathematical rules. It can choose new combinations of those rules for encoding without changing code, executing submitted instructions, contacting a model or changing old packet semantics. It does not invent arbitrary new operators or publish anything. Each selection has a finite end. The ongoing worker waits for additional experiments.

## First decision

1. Start with identity, increment, decrement, complement and both one-bit rotations. Evaluate the 197 distinct maps on each discovery block. Compile each map once. Collapsing 44 aliases avoids repeated work. A raw payload remains available for every block.
2. Rank each absent map by the sum of positive decreases from the best available payload in each block. Costs include seeds, literals, exception positions, padding and bitmaps. Framing is common across maps. Break ties by numeric ID. Only discovery inputs contribute to the ranking.
3. Encode and independently decode every file with the proposed bank. Compare the actual complete packet savings against the predicted gain. Abort on a mismatch, a byte error or any per-file size regression. Require strict aggregate improvement on both discovery and validation. Record rejected choices, rerank using the new best sizes and try at most eight proposals per job.
4. Freeze the result before scoring on the separate test families. Every trial and all eight rankings are in [search.json](data/search.json). In each ranking the pairs are `[program ID, possible discovery bytes saved]`. The first run retained program 166. A discovery saving of 2,046 bytes for program 15 yielded zero validation benefit. It stayed out.

This policy optimises stored bytes at a fixed decoder contract. An additional candidate can increase encoder time, CPU, memory activity and energy. A bank expansion is a local research result. There is no automatic change to the reference policy. Compare `--bank current`, `--bank frozen` and `--bank initial` under identical conditions before proposing adoption.

## Operate from projects/FRA-01

```sh
# Finite campaign. The second invocation resumes the first.
python3 -B -m fra01 cycle --campaign demo --generate --limit 2
python3 -B -m fra01 cycle --campaign demo --generate --limit 1
python3 -B -m fra01 status --campaign demo

# Optional foreground watcher for permitted local discovery/validation jobs.
python3 -B -m fra01 cycle --campaign local --continuous --poll 10
```

Use Ctrl-C or SIGTERM for an orderly stop at a job boundary. A persistent `STOP` file under the campaign directory also prevents new work. Move that marker aside to resume when intended. Run the identical command after interruption. A continuous worker sleeps between jobs, polls when idle, and exits at capacity. The default single invocation processes at most one job and returns immediately when idle. No cron, model subscription or GitHub Actions timer is needed.

For unattended synthetic checks, use `cycle --campaign demo-new --continuous --generate --poll 2`. Generated work is restricted to names equal to `demo` or starting with `demo-`. It exercises successive atlas maps using two different deterministic starts and reset periods. In a fresh campaign the first nine probes fill the bank. That is a capability check on deliberately matched data. It gives no estimate of external performance. Keep those campaigns separate from scientific training.

## Queue an experiment

Use an immutable Lab-owned pair of discovery and validation manifests. Each follows the [corpus schema](BENCHMARK.md). Run `python3 -B -m fra01 cycle --campaign local` once to create the inbox. From the project directory the path is `../../.runtime/fra-01/cycle/local/inbox/`.

1. Prepare an inbox subdirectory with a temporary name that does not end in `.ready`. Give it `discovery.json`, `validation.json` and the relative files they identify. Copy only permitted development data. Never submit a live archive or the test sets.
2. Check both manifests, their provenance and the split by source family. Rename the completed directory atomically on the same filesystem to an unused name such as `batch-001.ready`. The stem uses 1–49 letters, digits, hyphens or underscores, beginning with a letter or digit. The worker reads ready directories in lexical order. Never edit a ready job.
3. Check the printed outcome and `python3 -B -m fra01 status --campaign local`. Each completed job, including an invalid one, consumes its name. Correct a rejected submission in a new directory with a new name. A bad input leaves the prior bank intact and the worker continues to independent jobs. Exit 2 indicates a completed run with failed submissions. An integrity or storage failure can stop the writer with exit 1.

Each split is bounded to 32 nonempty files, 256 KiB total and 16 KiB of manifest JSON. The worker rejects exact file reuse across roles within a campaign, repeated development pairs, role changes against the seed experiment, and exact matches to reserved test or historical benchmark files. It cannot recognise a crop, transcoding, fragment or related edition by digest alone. Keep related data together when partitioning. Use a new independent holdout after inspecting previous results.

## Recovery and resource controls

- Campaigns live in the ignored `.runtime/fra-01/cycle/<name>/`. A file lock permits one writer per campaign. Each successful or rejected job produces a numbered, synced, no-replace JSON checkpoint. The chain covers previous checkpoint identity, implementation, pins and initial search. Each record stores the bank, ranking and decisions or the error, source checks for submitted inputs, wall time and CPU time. Keep them private.
- The worker reads regular, bounded checkpoints and refuses sequence gaps, mismatched digests or changed implementation context. A crash before publication replays the pending job. A crash after publication leaves its name consumed. The chain detects accidental drift. To detect loss of the newest suffix, preserve the latest `status` count and tip independently. It has no external trust anchor.
- Each campaign stops at 16 selected predictors or 128 checkpoints, with at most 256 ready entries and 32 MiB of checkpoint payloads. Limits bound research effort. They do not cap total CPU seconds or include source files, run logs and traces. Use a new campaign name after review, a code change or exhaustion. The prior history stays available for replay at its original revision.
- To roll back selection immediately, choose `--bank frozen` or `--bank initial`. Neither reads campaign state. Preserve the campaign for diagnosis. Previously emitted packets remain decodable. A new grammar or incompatible packet requires separate versioning and old-reader fixtures.

## Invariance observations

Successful jobs now include an `invariance` checkpoint from [campaign_probes](fra01/invariants.py). For each selected program the worker generates a complete mapped-byte fixture, reverses bank order and input order separately, and compares packet bytes, exact decoded bytes and size. It records counterexamples and requires an input-sensitive control. These observations cannot select predictors or train on evaluation files. A failed control stops the run before publishing that checkpoint. Preserve the job for investigation. Resume with the original context or start a fresh campaign for changed code. Full [fringe replays](FRINGE.md) remain explicit, with no indefinite service installed.
