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

The register is available locally even before the first result. Pausing/stopping the managed session or disabling automatic updates suspends new studies. An unavailable capability is retained for future research. No external model, database server or package installation is required by the current built-in SQLite experiments.

## Science deep dives

A separate approval-only track identifies hypotheses from the consistent institutional history: contrasting outcomes, finding families, divergent cross-lab outcome ratios and new methods for exhausted sweeps. This shortlist is a heuristic, not a claim of importance or validity. ATHENA refreshes it from fresh observations every minute and archives candidates that have fallen out of the shortlist for a day. Denials, expired approvals, completed reports and interrupted attempts remain in the private history. Existing normal science is never gated on these approvals.

Open **ATHENA Intelligence → ATHENA-RESEARCH → Science deep-dive opportunities**. Each candidate has its own suggested model, maximum model, USD spend threshold and wall-time limit. Routine proposals default to Luna / USD 0.35 / five minutes; contrasting results suggest Astra / USD 1 / ten minutes. These names are exact OMP catalogue identifiers, not guaranteed to be installed. A local launch environment can specify an ascending allowlist of two to eight exact provider/model IDs using `ATHENA_DEEP_DIVE_MODELS`. The automatic defaults use the first two tiers; the dashboard may choose any installed configured tier subject to the chosen ceiling. Editing one setting makes that opportunity manual without changing its other values; save, reset to auto, approve or deny independently.

Only a same-origin dashboard approval authorizes a single request session for its frozen science scope and settings. The local worker checks the exact installed model identifier before execution; unavailable models defer rather than substitute another model. No private host diagnostics, source tree, tools, memory, auxiliary extensions or code execution are supplied. The deep dive uses bounded topic counts and up to four accepted evidence summaries. It develops mathematical explanations, conjectures, controls and falsifiable next experiments; its report is conspicuously unverified, and cannot itself admit evidence or make arbitrary code changes to the science executor. There are no automatic retries after interruption or failure.

The time budget includes model preflight; an independent guardian holds the single-session lock and reaps the OMP process group at the deadline even if the worker dies. A private per-session OMP configuration disables advisor, retries, model fallback, compaction and memory; it does not alter normal OMP settings. The cost setting is OMP's **request-admission threshold**; an in-flight request can finish above it. It is not a strict provider billing cap. Approve only when that limitation is acceptable. The dashboard is deliberately unauthenticated on a configured LAN, so any visitor able to reach it can approve or deny these sessions as well as change ordinary controls. Same-origin request and instance-token checks remain mandatory.

Full reports are loaded on demand rather than included in every dashboard poll. Reports and resource policies are retained in the private local `.runtime/athena/deep-dives` directory, not in public Pages, scientific evidence or branch pins.

## Adaptive memory-first execution

[STD-MFE-01](STD-MFE-01.md) applies across existing and future projects. The permanent MFE programme runs one bounded matched comparison daily, rotating RAM-backed scratch, copy avoidance, shared immutable fixtures and adaptive placement. It uses synthetic inputs only, measures resource cost alongside elapsed time and retains both supported and unsupported results. The research tab shows progress, measured comparisons and evidence-qualified STD-KTR-01 candidates; Engineering can use the results as advisory evidence. No production data, installer policy, branch pin or other project is changed by the synthetic programme. Supported current-revision evidence may prioritise a complete installer storage comparison only after an observed slow successful disk installation; existing full test-outcome and policy adoption gates still apply. See the [read-only project audit](STD-MFE-01-AUDIT.md) for potential receiving projects.
