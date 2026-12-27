# ATHENA-RESEARCH

ATHENA-RESEARCH coordinates scientific-method and technical research. Its first dedicated autonomous programme compares database and storage architectures. It preserves and links the existing independently supervised mathematical extraction, ATHENA-META and Engineering qualification programmes. Open **ATHENA Intelligence → ATHENA-RESEARCH** for the programme register, database research agenda, progress and interactive comparison results.

| Department | Responsibility |
| --- | --- |
| ATHENA | Assigns independent science and maintains the durable research queue. |
| ATHENA-RESEARCH | Investigates techniques, methods and architecture choices using controlled comparisons and records the outcomes, including negative or inconclusive results. |
| ATHENA-META | Studies the behaviour and allocation of the research institution. |
| ATHENA-ENGINEERING | Reproduces operational failures, develops bounded repairs and qualifies changes under independent review, CI and updater governance. |
| Documentation | Publishes reviewed significant scientific findings. Technical measurements stay private by default. |

## Database architecture and performance

The director currently uses SQLite WAL, with one permitted writer at any instant per database. The research programme examines both tuning and changes to how departments submit their writes.

- Batch equivalent durable commits and compare bounded transaction sizes.
- Compare concurrent writer contention with one coordinated writer.
- Measure checkpoint cadence, peak WAL size, writer delay and read latency.
- Test query plans, indexes and cache settings with evidence equivalence.
- Compare independent derived analytics snapshots and direct shared-ledger reads.
- Assess the capability to evaluate PostgreSQL for concurrent transactional writes and DuckDB for analytical workloads. An unavailable or unqualified adapter remains explicitly queued rather than yielding a fabricated comparison.

The technical studies run in a separate low-priority process under the managed session. Qualification benchmarking and database experiments do not overlap each other; independent science continues throughout. The studies create private disposable fixtures, run matched comparisons and retain the results. Writer completion time is measured independently of combined wall time so that a faster reader cannot conceal slower science writes. They do not change production SQLite settings, switch a backend, weaken durability, write to the scientific ledger or modify research pins. A measurement on a synthetic workload is a hypothesis about the production host. Recent supported comparisons are included in Engineering’s database investigation evidence and increase the priority of matching observed operational issues. They need separate verification before any operational repair is eligible.


### Accelerated contention campaign

The first managed session with the contention campaign starts writer admission, transaction batching, WAL checkpoints, query/index plans, page caches and derived-read isolation in that order. Each topic uses four fresh ABBA arms with 25,000 synthetic historical trials, 256 durable inserts, four competing writer connections and a concurrent historical reader. The original daily comparisons use 4,096 historical rows and 128 inserts. A five-minute completion-to-start cooldown limits the campaign; the research scheduler checks once per minute, and installer qualification and other technical probes retain their shared exclusion lock. Actual duration depends on the host, updates, resource admission and independent science. Attempts (including failed and inconclusive measurements) are recorded durably across restarts and releases.

After the initial six attempts, three affected telemetry samples within 15 minutes or two departmental contention episodes within an hour trigger a bounded follow-up study, prioritising the least recently examined of writer admission, batching and WAL. At most three such follow-ups may complete per rolling six hours, with the same cooldown; otherwise ordinary daily rotation continues. Daily rotation has a separate clock and retains priority when due after the initial campaign, preventing starvation. Only bounded read-only telemetry is consulted. Unknown telemetry is shown separately from a zero count. No live configuration is changed.

Accelerated arms are independently guarded with a 40-second deadline, a 384 MiB address-space ceiling, visible host and cgroup memory headroom (1 GiB minimum including reserves), and at least 1 GiB + 128 MiB free disk-backed scratch. If headroom is unavailable the campaign defers rather than spending an attempt. Where a smaller known resource envelope permits it, the ordinary daily workload can proceed; unknown headroom is not treated as available. A session ending before the first arm or a child declining admission does not spend an attempt. Abandoned named sprint fixtures are reclaimed only after both shared research locks are acquired. Research results are evidence for Engineering, never permission to change a database or discard evidence. Thread-local admission models serialization but does not establish that a cross-process writer broker is safe; a production implementation needs independent crash/recovery, contention and evidence-equivalence qualification. The dashboard reports campaign attempts separately from successful comparisons.

**Initial development rehearsal (synthetic, not the installed host):** Six 25,000-row ABBA comparisons produced the same final digest in all 24 arms. Batching met the repeatability and concurrent-writer gates (worst matched elapsed-time reduction 73.2%; baseline retries 53/53, candidate 4/3). The covering index met the gates (worst matched reader p95 reduction 97.0%; baseline mean 3.87 ms, candidate mean 0.10 ms). Serialized admission removed retries in both candidate arms but did not meet the wall-time gate. WAL, cache and separate historical snapshots did not meet the repeatability gate. These are development-machine observations, not automatic recommendations or evidence that the live schema should use this index. This rehearsal invoked the synthetic fixture directly; it did not attest the installed host's resource headroom. Installed research reruns all six comparisons under its own resource gate.

The register is available locally even before the first result. Pausing/stopping the managed session or disabling automatic updates suspends new studies. An unavailable capability is retained for future research. No external model, database server or package installation is required by the current built-in SQLite experiments.

## Science deep dives

A separate approval-only track identifies hypotheses from the consistent institutional history: contrasting outcomes, finding families, divergent cross-lab outcome ratios and new methods for exhausted sweeps. This shortlist is a heuristic, not a claim of importance or validity. ATHENA refreshes it from fresh observations every minute and archives candidates that have fallen out of the shortlist for a day. Denials, expired approvals, completed reports and interrupted attempts remain in the private history. Existing normal science is never gated on these approvals.

Open **ATHENA Intelligence → ATHENA-RESEARCH → Science deep-dive opportunities**. Each candidate has its own suggested model, maximum model, USD spend threshold and wall-time limit. Routine proposals default to Luna / USD 0.35 / five minutes; contrasting results suggest Astra / USD 1 / ten minutes. These names are exact OMP catalogue identifiers, not guaranteed to be installed. A local launch environment can specify an ascending allowlist of two to eight exact provider/model IDs using `ATHENA_DEEP_DIVE_MODELS`. The automatic defaults use the first two tiers; the dashboard may choose any installed configured tier subject to the chosen ceiling. Editing one setting makes that opportunity manual without changing its other values; save, reset to auto, approve or deny independently.

Only a same-origin dashboard approval authorizes a single request session for its frozen science scope and settings. The local worker checks the exact installed model identifier before execution; unavailable models defer rather than substitute another model. No private host diagnostics, source tree, tools, memory, auxiliary extensions or code execution are supplied. The deep dive uses bounded topic counts and up to four accepted evidence summaries. It develops mathematical explanations, conjectures, controls and falsifiable next experiments; its report is conspicuously unverified, and cannot itself admit evidence or make arbitrary code changes to the science executor. There are no automatic retries after interruption or failure.

The time budget includes model preflight; an independent guardian holds the single-session lock and reaps the OMP process group at the deadline even if the worker dies. A private per-session OMP configuration disables advisor, retries, model fallback, compaction and memory; it does not alter normal OMP settings. The cost setting is OMP's **request-admission threshold**; an in-flight request can finish above it. It is not a strict provider billing cap. Approve only when that limitation is acceptable. The dashboard is deliberately unauthenticated on a configured LAN, so any visitor able to reach it can approve or deny these sessions as well as change ordinary controls. Same-origin request and instance-token checks remain mandatory.

Full reports are loaded on demand rather than included in every dashboard poll. Reports and resource policies are retained in the private local `.runtime/athena/deep-dives` directory, not in public Pages, scientific evidence or branch pins.

## Adaptive memory-first execution

[STD-MFE-01](STD-MFE-01.md) applies across existing and future projects. The permanent MFE programme runs one bounded matched comparison daily, rotating RAM-backed scratch, copy avoidance, shared immutable fixtures and adaptive placement. It uses synthetic inputs only, measures resource cost alongside elapsed time and retains both supported and unsupported results. The research tab shows progress, measured comparisons and evidence-qualified STD-KTR-01 candidates; Engineering can use the results as advisory evidence. No production data, installer policy, branch pin or other project is changed by the synthetic programme. Supported current-revision evidence may prioritise a complete installer storage comparison only after an observed slow successful disk installation; existing full test-outcome and policy adoption gates still apply. See the [read-only project audit](STD-MFE-01-AUDIT.md) for potential receiving projects.

See [next-phase research programmes](ATHENA-NEXT-PHASE.md) for computational elimination, adaptive storage, knowledge reuse, resilience and resource tradeoffs.

## FRA-01 representation experiments

**Where to look.** Open **Representation studies** on the main dashboard or **ATHENA Intelligence → FRA-01**. The director's slot, worker and trial totals cover laboratory assignments. A technical study can run while every lab slot is free. The separate **Technical queue** line shows which topic the scheduler would pick after the minimum wait. **Next representation study** identifies the first unattempted representation question. On a new build the two DATA studies precede BIT-02. The scheduler checks about once a minute, and the displayed wait is a lower bound rather than a promised start time.

The dashboard reads `GET /api/studies` every five seconds while visible. This read-only summary reports the build, latest technical attempt, recent progress and current eligibility conditions. A short study can finish between polls. Check its recorded outcome. A new build begins a fresh comparison count, with earlier evidence retained on disk. Check `athena version` and `athena updates` if the panel is missing. A service attached to another director cannot launch technical comparisons.

The [original representation register](ATHENA-REPRESENTATION.md) separates twenty executable matched studies from the wider research agenda. ATHENA Intelligence → ATHENA-RESEARCH → FRA-01 shows control and candidate costs on the running version. Use the study picker for recent fixture details and the local negative results. A lower cost alone does not establish generality. [Open the synthetic discovery edition offline](representation/v1/index.html).

These comparisons run in managed mode with research running, updates enabled, a matching session, no active update, sufficient known headroom and the existing shared exclusion. The two DATA restart studies retain precedence. New topics alternate with the existing agenda, beginning with BIT-02. A five-minute cooldown follows each technical comparison. Missing LAB-004 or LAB-005 pins do not block coordinator-owned atlas probes. Each arm retains its 20-second deadline and 256 MiB address-space ceiling. These studies do not use a paid model or alter FRA1. A newly installed release starts its own comparison history without discarding past evidence.

## Universal Representational Optimisation

The [URO register](URO-REGISTER.md) adds 140 coordinated directions. Twenty are [executable pilots](ATHENA-URO.md), bringing the combined representation queue to 40. URO-01 is fifth in the initial next-phase order after both DATA studies, BIT-02 and exact-reuse. Inspect the URO progress bar or use the **Research stage** filter on the FRA-01 tab after inventory capture. A recorded offline measurement never stands in for the running host's comparison.
