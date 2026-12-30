# ATHENA Intelligence

Open **ATHENA Intelligence** from the dashboard or append `/athena` to the address printed by `athena url`. The continuous director starts the monitor and ATHENA-META automatically. Use `athena launch` to start an installed service. It remembers the existing dashboard address preference. See [Operating ATHENA](ATHENA.md) for installation, LAN access and updates.

Use `athena intelligence` for the same JSON report. The page reads `GET /api/athena` every 15 seconds while visible. Its selectors change the display only. Use the main dashboard for flags, lab limits, pause and resume. On a LAN, anyone with dashboard access can see this information and operate the director. The public Pages edition excludes this monitoring report.

## Explore the results

| View | What to try |
| --- | --- |
| Research | Choose a lab, time window and counts or ratios. Toggle lines, hover or drag the time slider. Compare negative results with transfers and new finding families. |
| Cross-lab flow | Choose an origin and a link weight. Select a connection in the flow diagram, circular graph or matrix to inspect the sender, recipient and example trials. |
| Lineage | Follow recent trials back to their parents. Compare topics, leaves, dead ends and revivals. |
| Lab profiles | Compare two labs against the largest count on each axis. Inspect median duration versus finding families. Workloads and sample sizes differ. |
| System health | Check slot occupancy, throughput, CPU, memory, storage, lock conflicts, retries, latency, heartbeat, repair priorities and update status. |
| ATHENA-META | Inspect what followed each outcome, trends, follow-up ideas, forecasts, validation results and scheduling studies. |
| A/B study | Compare live assignments, reversals, failures and reserved slot time. Inspect earlier decisions and recent trial outcomes. |
| FRA-01 | Open `/athena#representations` to see the 20 original representation comparisons and 20 URO pilots on this build. The question table retains the latest costs even when a study has left the recent detail picker. |
| ATHENA-RESEARCH | Inspect programme evidence for database recovery, memory, representation, storage and resilience studies. |

For live progress, use [Research activity](ATHENA.md#research-activity) on the main dashboard. Filter **Topics** by `FRA-01` for the original studies or `URO` for the newer pilots. **Running**, **Queue** and **Results** also include follow-ups to the original studies. A lower, equal or higher cost counts as a result once all four runs pass verification.

Under **Laboratory controls**, working labs come first, followed by runnable and held queues. Expand **Idle labs** for the remaining controls. Labs in the same group keep their register order. Moving focus out of the list allows it to reorder on the next refresh. Sorting changes the display only.

### Reading the history

Each scan reads a consistent snapshot of this installation’s ledger, including research completed before monitoring began. **Ideas** use completed trials without a parent as a proxy. **Topics** and **hypotheses** count distinct question and hypothesis text. Labs, finding families and rule IDs enter the timeline at their first recorded completion. Reviews reflect current decisions at the original trial time. Outcome counts include rejected trials. Highlight and rule counts exclude rejected evidence.

UTC intervals use finish times. Undated trials contribute only to totals. Time windows end at the latest recorded bucket or telemetry sample. Cumulative charts start at the selected window. A missing denominator leaves a gap. Ratios can exceed 100% because these counts describe different populations. A repeated fingerprint can represent an intentional replication. Duration charts use final attempts for finished and failed trials. Slot time multiplies elapsed time by the recorded reservation.

A transfer is a completed child in another lab. Assignment counts also include unfinished work. Matching case numbers alone cannot establish equivalent protocols. A **leaf** has no assigned child. A **salvaged negative** has a highlighted child and remains unrejected. Recent genealogy and topic lists show examples from the full history.

**Dead ends** count observed lab closures since tracking began. An enabled, unpaused, unblocked research lab with evidence must have no queued, running or failed work across checks at least a minute apart. New work or completions can record a revival. In the outcomes table, transition rows count only later children of the last trial observed at that event. A lab may also resume along an unrelated path. A new detector generation prompts reconsideration. After a detector finishes its historical pass, a counterexample can reopen an idle predictor or row investigation with an untried neighbouring condition. The director checks eligibility again and limits this to one proposal per scan and one revival per lab and detector.

## How research changes the queue

ATHENA-META compares two recent windows of 8–32 definitive outcomes per lab and protocol. A shift in the negative share or disagreement between predictors can suggest a follow-up. ATHENA looks for moves such as changing the step, tile width or predictor. The forecast asks whether a compatible child will reverse its parent’s positive or negative verdict. A reversal can reveal a boundary. It cannot establish scientific value or causality.

1. **Test history.** Check identities, digests, review state and chronology. Within a recipient and protocol, keep pairs with disjoint input coordinates. Select a move on the earlier two thirds and validate it on the later third. Require at least 24 training and 12 validation pairs. The preferred move needs a ten percentage point advantage over the overall held-out reversal rate and at least 0.01 improvement in mean squared probability error (Brier score) over a constant forecast.
2. **Test live.** Historical qualification permits a comparison on at most one turn in five per lab. Arm A follows the default queue. Arm B selects an existing candidate with the same lab, protocol, workload weight and interest bonus. The director randomises only after checking both choices. It records the assignment and supporting evidence in the claim transaction. The other trial stays queued. Oldest-first turns, retries and capacity limits remain protected.
3. **Decide.** Wait for 128 settled assignments, including failures, with at least 32 per arm. Adoption requires valid evidence and timing, at least five percentage points more reversals, no higher failure rate, at most 10% more slot time per assignment and lower slot cost per reversal when both arms have hits. The one-sided Fisher threshold for block *r* is `0.05 / (r × (r + 1))`. Queue interactions make this comparison exploratory. It measures the pooled ranking policy across labs and moves. Individual moves may perform differently.
4. **Recheck.** Adoption permits one monitored block before random comparison resumes. Only moves represented in both randomised arms that still qualify historically can enter this block. Withdrawn support, invalid observations, failure or deteriorating yield or cost can end deployment early. Plans expire within 15 minutes. Changes to completed evidence invalidate them. Ordinary scheduling continues without an eligible comparison. Sparse queues may never fill a block.

## Independent trial review

ATHENA-META's autonomous review lane uses digest-pinned evidence, independent
deterministic packet reconstruction and full recorded-protocol replay. The
historic backlog is enrolled automatically without changing the evidence or
manual review decisions. New completions enter the same durable queue.
The review panel reports machine verification, escalation, active claims, the shared pool ceiling, and borrowed capacity. The same pool lends spare slots to review only after eligible science has had its turn. Borrowed work drains when research demand returns.
It never grants publication or proposed-research approval; unsupported or
significant findings require separate scientific judgement. See the
[review protocol and operator escalation workflow](ATHENA.md#throughput-starvation-and-independent-review).

## Operations and self-improvement

The guarded setup thread provisions `improvement/athena-meta` or a private branch at the same revision if occupied. The dashboard shows the assignment. A low-priority worker runs installed analysis code with a 512 MiB address-space limit and a 120-second timeout. Only a pinned scan can supply a live plan. Analysis normally waits at least a minute between scans and backs off with CPU cost and contention. The director can continue ordinary work when analysis is deferred.

Health reads live director state. The queue and completed counts in the header can be ahead of the timestamped research charts and forecasts. Sampling targets ten seconds, slows under contention and also runs after scans. CPU includes finished child processes, with 100% equal to one core. Monitor CPU measures the sampling thread before storage. Scan CPU is separate. Telemetry covers instrumented operations since monitoring began. Missing readings and dropped observations limit comparisons.

The director ranks incidents by impact, recurrence and unresolved duration. It groups repeated symptoms in a lab within 60 seconds and considers the past week plus older open issues. A symptom returning after a successful recovery carries extra weight. A continuous outage with at least three occurrences and five minutes unresolved also gains priority. Two episodes or a score of 55 can trigger the [improvement lab](ATHENA-IMPROVEMENT.md). That lab can adjust validated slot reservations and roll them back. Executable changes still follow the reviewed update process.

If a snapshot goes stale, check **System health**, `athena status`, `athena updates` and `.runtime/athena/dashboard.log`. Pauses, stopped or bounded runs and the 512 MiB free-space reserve can suspend observation. Preserve the runtime directory, including `director.db` with research and live assignments, `meta.revision`, `intelligence.json` with tracked transitions, and `instrument.db`. Telemetry retains up to 8,640 samples, 2,048 scans, 2,048 notices and 3,660 daily rows. The page requests a recent subset.

## Offline stress rehearsal

Run from the repository root with ample free space for a disposable ledger and its write-ahead log.

```sh
mkdir -p .runtime
TMPDIR="$PWD/.runtime" PYTHONPATH=. python3 -B -S tests/stress_intelligence.py
```

The rehearsal retains and rechecks 25,000 synthetic historical results while real workers, extraction, documentation, the HTTP dashboard and local Pages generation compete with a SQLite writer. Git checkout and publication transport use fixtures. It checks pins, evidence digests and database integrity, then reports scan time, CPU, bytes and request latency. The paired no-op benchmark isolates producer overhead. Timing depends on the machine and workload. Synthetic repetitions support load testing only.

### Adaptive throughput supervision

META's in-process duty budget is applied by the existing director, not by a
second scheduler. The observer's occupied-slot telemetry now combines ordinary
trial reservations and technical claims. The private current-revision admission
sample tracks the cause of holds, measured timing debt, known resource ceiling,
and free-slot duration with queue-eligible technical work. This is a
diagnostic, not a license to override the configured caps, update or
qualification locks, or independent-review authority. An unexplained
30-second low-occupancy episode can generate one operational incident for the
existing Engineering path. Explicit timing and resource holds remain visible
without being treated as software failures.

## Scientific learning and knowledge synthesis

The META screen distinguishes actual measured learning from the volume of
experiments. The existing director's history maintenance task advances a
bounded, restartable rolling census of trials, managed studies, and transfer
links, even when the research queue is full. Its budget scales with unused
slots and retreats under durable receipt or scientific derivation debt; timing isolation and pause
remain authoritative. It adds no independent worker pool or slot entitlement.

| Department | Initial executable learning mechanism |
| --- | --- |
| Retrospective intelligence | Keyset reconciliation across retained ledger rows, including failures, missing evidence and changed historical review states. |
| Counterfactual analysis | Independently replay matched synthetic arms, including secondary objectives rather than assuming that one cost improvement improves another. |
| Negative knowledge | Count authenticated non-rejected negative outcomes and expose adverse structural directions and tradeoffs. |
| Mathematical synthesis | Verify the exact lost-frame/block-size relationship under the declared single-frame erasure model; existing extraction lab continues its independent relationship search. |
| Cross-domain intelligence | Compare the same canonical structural pair and objective across synthetic workload families. |
| Contradiction resolution | Record both measured directions, ties and representative source IDs; nominate bounded stress challenges. |
| Emergent discovery | Screen repeated substantial effects and test another condition or family via the existing deduplicated discovery frontier. |
| Knowledge compression | Retain bounded summaries and traceable examples; do not replace raw evidence. |
| Predictive intelligence | Freeze forecasts on unstarted queued comparisons using a completed earlier census; replay future outcomes and compare Brier loss against chance. |
| Research economics | Measure maintenance time separately from experiment volume; compute saved/energy saved are not inferred. |
| Knowledge transfer | Reconcile existing cross-lab transfer links and completion/acceptance; nominate cross-family hypothesis tests, not automatic external deployments. |
| Meta-learning | Report coverage and prospective forecast skill; the existing independently qualified META A/B policy remains the authority for scheduler changes. |

Counts are from the last completed rolling pass (or explicitly partial first
pass). This is not a database-wide instantaneous snapshot. Retrospective
digests are not independent acceptance. Non-discovery study receipts are
inventoried by report reference, not re-executed by this census. Structural
groups use previously deduplicated condition IDs and remeasure each selected
pair, with a bounded 512-group rotating hash-priority sample; omitted metric/group observations are counted. Canonical positive direction means the second displayed arm costs less.
Forecasts with late starts, changed recipes or missing evidence are excluded,
ties reported separately. The 32-observation and better-than-chance threshold
is only an advisory screen, not a causal efficiency or production claim.
Longer-term independent prospective testing and comparison against stronger
baselines are still necessary. The cache is rebuildable and not a source of
approval, historical decisions, or public findings. No cross-repository
deployment is authorised by STD-KTR-01 transfer suggestions.

The public reviewed edition counts accepted trial records, not discoveries.
The separate preliminary structural studies edition contains bounded replayed
examples, while the live library also shows local, not-yet-accepted structural
findings. Interpret distinct objective and block-size comparisons separately.

## Operations telemetry and adaptive offline maintenance

Scientific execution and its surrounding infrastructure must be observable.
The process-local stage timings now use a separate bounded buffer so high
frequency projection stages cannot evict core completion and transaction
observations. Department timings include connection, admission, status,
independent review/receipt, study collection, historical learning, relationship
extraction, approved deep dives and engineering operations. Observer-only
subprocesses retain their existing stage reporting. Instrumentation is not
exhaustive function-level tracing; missing observations and dropped stage
samples are explicit.

The same META diagnostic approach runs during exclusive native Parquet
preparation, activation, reclamation and restore, even with the dashboard
stopped. A background observer samples bounded, schema-scoped PostgreSQL
waits, table counters, database/WAL/checkpoint counters and local host pressure. It
does not acquire a competing authority lock or write SQL; it cannot change
the evidence, approval decisions or server settings. At most 24 local
sanitised samples are retained in `meta-operation.json`. The latest
samples and accumulated stage timings are available under **System health →
Offline operations** and in `athena diagnose --seconds 0` under
`operations`. No sample or failed telemetry read can qualify a migration
or persuade the installer watchdog that evidence is advancing.

Doctor displays recent interval rates separately from the cumulative average;
ETA uses the latest interval and is not a completion promise. Offline
stages separate metadata, source COPY, validation, deduplication lookup,
compression, durable file/directory sync, exact readback, registry COPY,
transaction commit, activation/restore and relation rewrite. Rates count
committed preparation batches; activation/restore counts scanned rows within
the still-uncommitted transaction, not durable replacements. Samples contain
numeric observations and fixed labels only.

Preparation and qualification select a bounded indexed source window before
joining mutation and archive registries; keyed lateral lookups avoid repeatedly
materialising a growing registry. Native evidence COPY uses binary transport
without altering text bytes or the validation contract. Deduplicated evidence
is read in segment order within each bounded batch; offline readers reuse one
bounded DuckDB connection, while live sessions retain the previous cache
and connection policy. When an already-validated receipt shares an archived body, its exact canonical object bytes are compared directly instead of reconstructing the same receipt again. Restore and activation still reconstruct and verify exact logical bytes. No source evidence is removed during preparation.

Batch tuning compares full row- or byte-capped batches with similar bytes per row, tests smaller
batches after repeated slow intervals, reverts when they do not improve
throughput, and probes larger batches after recovery. Memory pressure takes
precedence. The range is 64–512 rows (or the smaller fixture limit); the
2–16 MiB adaptive ordinary logical-byte window (16 MiB hard cap), single-object safety limits, exact
verification, fsync/readback, authenticated registry, transaction boundaries,
backup confirmation, and source retention remain unchanged. Telemetry
cannot change PostgreSQL global settings. This is a local bounded controller,
not a claim that the observed host's storage bottlenecks have all been proven
or that every operation has been instrumented.

### Receipt-path qualification (December 2026)

A disposable PostgreSQL 16.2 fixture with 1,034,520 source/acknowledgement
rows, about 931,000 prepared references and mixed version stamps returned
exactly identical 512-row metadata pages at the start, middle, 90% and tail.
The old and new plans both used bounded index reads on this fixture (roughly
6–14 ms server execution per page); this does not establish that the old
query caused the live slowdown. The new query makes the source-page boundary
explicit regardless of registry growth.

A separate on-disk 20,000-receipt fixture with 1,024 shared synthetic payloads
(24 KiB each, 473.1 MiB logical input) retained all receipts and returned
20,000 reusable proofs. A paired run against PR #78 took 8.17 s for the old
converter and 6.56 s for the revised converter (2,449 vs 3,050 receipts/s,
approximately 24.5% better throughput). Stage timings identified canonical
validation as the largest remaining CPU-side cost; repeated deduplicated
reconstruction was eliminated without changing validation. Actual disk,
receipt sizes, reuse patterns and pressure differ on the research host,
and reclamation, restore and full audits require additional time.

## Permanent performance cycle

[STD-POC-01](STD-POC-01.md) requires repeated whole-system profiling and
matched qualification across projects. The META telemetry response and
diagnostic export expose advisory performance_cycle observations of the
dominant measured stage per operation. These are not proof of a root
cause or approval to alter production. Use repeated exact-output workload
comparisons and the existing independent Engineering/CI gates before
adopting changes.
