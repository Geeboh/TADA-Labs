# What ATHENA learns

## First measured cycle · 27 December 2026

Six isolated lab branches returned **584 synthetic trials** during development and restart exercises. All 584 completed, including 317 negative outcomes and three mixed outcomes. The observed peak was seven simultaneous worker intervals. Of 163 history-driven assignments, 136 were complete at this checkpoint. These counts describe one run history. Concurrent completion order and machine timings change which cases run first.

The [seven reviewed trials](athena-library/index.html) cover four questions. See [the register](athena-library/register.json) and [the independent packet writer and reader](../tests/test_oracle.py). The other 577 had automatic checks only. These local observations use synthetic data, independent of the existing FRA1 codec, real terrain and imagery.

For a 4 × 4 tile, change bit 7 on the last *k* target samples. Test whether completing an edited row causes a strict reduction back to the original size. All lengths below are complete packet bytes.

| Predictor | Step | k=0 | k=3 | k=4 | k=16 | Strict restorations |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Left neighbour | 1 | 14 | 23 | 14 | 14 | 4/4 |
| Rotate left | 1 | 14 | 23 | 23 | 23 | 0/4 |
| First band | 1 | 27 | 39 | 39 | 39 | 0/4 |
| Left neighbour | 64 | 23 | 23 | 23 | 23 | 0/4 |
| Rotate left | 64 | 23 | 23 | 23 | 23 | 0/4 |
| First band | 64 | 39 | 39 | 39 | 37 | 0/4 |

Completing a row adds the same offset modulo 256 to both neighbours. Their horizontal differences survive. At step 1 the strip returns from eight bits per residual to two. Across twelve residuals that saves nine bytes. Equal length alone cannot prove restoration. At step 64 the second band gets *smaller* than its original size after all edits. The signed differences change from +64 to −64 and the folded codes from 128 to 127. A smaller result still falsifies a claim of exact return to the original length.

Reproduce the six series, 102 suffix cases and 24 boundary decisions with `python3 -B -S -m unittest discover -s tests -p test_oracle.py`. The initial engine fingerprint is `d7bf89db4241b82b96bf53fbc099968c29b2eb22962d05d987dde856573c365e`. The committed edition is replayable without the original local database.

## How history changes research

Every outcome can nominate neighbours and recipient tests. An investigation opens once at least two suffix sweeps exist and their count (up to five), number of drops observed across different sweeps (up to three), and strongest relevant interest (up to three) sum to five. A persistent absence can justify a falsification attempt. The new branch studies row boundaries. The subject, admissible parameters and executable methods are bounded by the registered adapters.

The director compares matching cases across predictors. A disagreement can fund paired trials at a new step. Every eight completions it compares two windows of eight usable observations. If slot-seconds per distinct question/outcome pair increase by more than a quarter it can try a smaller tile. That is a diagnostic hypothesis. Concurrency, cache state and timing can all affect the apparent cost.

## Operational lessons

The first bounded run could spend its budget before a newly opened branch was ready. The scheduler now waits for the enabled worktrees in finite batches. Continuous runs admit new investigations as they become available. A [regression check](../tests/test_director.py) delays provisioning and requires six concurrent workers.

A timeout gives the same trial one automatic retry in a drained lab with unchanged time and resource ceilings. The incident remains visible until the same claim succeeds. An interrupted claim recovers on startup. A branch or evidence mismatch holds the affected lab. A failed process cannot produce a discovery. The dashboard and the next OMP briefing carry unresolved incidents. These local responses never disable a guard or grant new authority.

## The improvement lab

The director considers opening `improvement/athena` for a new consequential incident or a queue of at least 64 after at least 96 further completions. A single Git writer prepares this worktree. The study uses a separate thread and the latest 384 eligible measurements. Other workers keep their reservations. Training uses the earliest two thirds. Each changed workload needs at least four earlier and two held-out observations. The [calibration rule](../athena/calibration.py) penalises under-reservation three times as heavily as excess capacity. Its latency classes are a scheduling heuristic, with no claim about physical CPU utilisation.

A proposal must reduce held-out loss without regressing any workload or latency class. A transaction then activates versioned reservation data for future claims. The original ceilings and one-slot jobs stay fixed. A new unresolved timeout can return reservations to the original policy. A failed study records the reason and retains the previous policy. Executable changes continue through tested branches and independent review.

**First study** · With 532 trials queued, the improvement lab used 256 training and 128 held-out observations. Proposed loss fell from 89 to 27, but loss for the eight medium-duration cases rose from 6 to 24. The lab retained version 0. The activation and rollback paths also ran against controlled fixtures. Timing evidence in this report is a historical snapshot.

## Performance during self-reflection

ATHENA compares the last two sets of eight timed attempts separately for every lab and workload weight. A low-volume lab keeps its own history. Each comparison shows completion rate, median and 95th-percentile elapsed time, failed attempts and reserved slot-seconds per completion. An unsuccessful attempt consumes time and slots. A negative scientific finding still counts as a successful run.

A busy minute counts the time when at least one sampled attempt was active. Overlaps count once and gaps between jobs are excluded. The cost metric counts each reservation independently. The nearest-rank 95th percentile of eight attempts is the slowest attempt. The comparison includes timed terminal trials and draws earlier failures from the most recent 48 retry records per lab. Interrupted attempts without a measured end are excluded.

The director checks for a new performance signal after at least eight additional completions or incidents, even with a small queue. A mismatch between typical latency and the current reservation can trigger a study. So can two additional failures per eight attempts, or a fall of more than 20% in completions per busy minute accompanied by a rise of more than 25% in median duration. A tail latency spike alone warrants observation. After a study retains the current settings, routine opportunities wait a minute to leave the shared setup thread available for publications. Regressions and urgent incidents can proceed sooner. These are diagnostic thresholds. A changing mix of trials, contention and host load can also explain them.

After the calibration checks, the side lab replays held-out jobs in recorded start order with their measured durations. It respects both global and individual lab limits. A candidate must save elapsed time or reserved slot time, delay no lab’s last completion, and have no failures in the compared recent window of a changed class. Replay estimates scheduling effects under fixed durations. It cannot prove a real hardware speedup.

Every changed workload needs both windows before activation. The lab tracks each workload separately and keeps its pre-change measurements across unrelated policy changes. It compares them with eight attempts started under the new policy. A regression restores that workload’s previous reservation for future work. Only observations started after rollback can train the next candidate. The current version, recent reasons and performance signals appear in `athena history`. Recorded policy evidence includes each comparison, the replay inputs, limits and both simulated schedules’ completion times. Run `python3 -B -S -m unittest discover -s tests -p test_performance.py` for isolated regression fixtures.
