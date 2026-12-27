# ATHENA-RESEARCH

ATHENA-RESEARCH coordinates scientific-method and technical research. Its first dedicated autonomous programme compares database and storage architectures. It preserves and links the existing independently supervised mathematical extraction, ATHENA-META and Engineering qualification programmes. Open **ATHENA Intelligence → ATHENA-RESEARCH** for the programme register, database research agenda, progress and interactive comparison results.

| Department | Responsibility |
| --- | --- |
| ATHENA | Assigns independent science and maintains the durable research queue. |
| ATHENA-RESEARCH | Investigates techniques, methods and architecture choices using controlled comparisons and records the outcomes, including negative or inconclusive results. |
| ATHENA-META | Studies the behaviour and allocation of the research institution. |
| ATHENA-ENGINEERING | Reproduces operational failures, develops bounded repairs and qualifies changes under independent review, CI and updater governance. |
| Documentation | Publishes reviewed significant scientific findings. Technical measurements stay private by default. |

## Scheduling and progress

The managed director assigns lab trials and technical studies from one durable queue in `director.db`. Each comparison holds one shared slot across four sequential runs in control, candidate, candidate, control order (ABBA). Independent structural comparisons can run concurrently without a five-minute wait. Ordinary trials get a turn before studies take the remaining slots. On a host configured for 48 slots, all 48 can run independent studies when the labs have no ready trials and resources permit.

Open [Research activity](ATHENA.md#research-activity) on the main dashboard for active workers, queued questions, recent measurements and hold reasons. Automatic updates must be enabled on the managed dashboard that owns the running director. A pause, shutdown, active update or insufficient known headroom can hold new studies. Check `athena version`, `athena updates` and the **Director log**. A missing LAB-004 or LAB-005 pin holds only the work that needs it.

The director admits initial questions before deeper ones and periodically makes room for timing-sensitive comparisons. DATA performance and MFE benchmarks run one at a time, separately from structural comparisons and installer qualification. Ordinary labs can continue. The two DATA restart checks test evidence integrity and can run alongside other structural studies.

Each build has its own study identities. The director can recover a finished report after an interruption and rechecks initial next-phase topics after a day. It retains earlier reports on disk. Parallel comparisons establish structural measurements such as bytes, logical visits or undetected errors. Timings collected under concurrent load need isolated confirmation.

## Database architecture and performance

The director currently uses SQLite WAL, with one permitted writer at any instant per database. The research programme examines both tuning and changes to how departments submit their writes.

- Batch equivalent durable commits and compare bounded transaction sizes.
- Compare concurrent writer contention with one coordinated writer.
- Measure checkpoint cadence, peak WAL size, writer delay and read latency.
- Test query plans, indexes and cache settings with evidence equivalence.
- Compare independent derived analytics snapshots and direct shared-ledger reads.
- Assess the capability to evaluate PostgreSQL for concurrent transactional writes and DuckDB for analytical workloads. An unavailable or unqualified adapter remains explicitly queued rather than yielding a fabricated comparison.

Database workers run private, disposable fixtures at low priority and retain matched results. Writer completion time is measured independently of combined wall time so that a faster reader cannot conceal slower science writes. Benchmark writes stay inside the fixtures. The director records job state and results without changing SQLite settings, durability, backends or research pins. A measurement on a synthetic workload is a hypothesis about the production host. Recent supported comparisons are included in Engineering’s database investigation evidence and increase the priority of matching observed operational issues. They need separate verification before any operational repair is eligible.


### Accelerated contention campaign

The first managed session with the contention campaign starts writer admission, transaction batching, WAL checkpoints, query/index plans, page caches and derived-read isolation in that order. Each topic uses four fresh ABBA arms with 25,000 synthetic historical trials, 256 durable inserts, four competing writer connections and a concurrent historical reader. The original daily comparisons use 4,096 historical rows and 128 inserts. The six sprint studies can run consecutively as capacity becomes available, with no fixed delay between them. Actual duration depends on the host, updates, resource admission and independent science. Attempts (including failed and inconclusive measurements) are recorded durably across restarts and releases.

After the initial six attempts, three affected telemetry samples within 15 minutes or two departmental contention episodes within an hour trigger a bounded follow-up study, prioritising the least recently examined of writer admission, batching and WAL. Only these contention-triggered follow-ups wait five minutes from the previous storage study. At most three can complete in a rolling six-hour window. Daily rotation has a separate clock and retains priority when due after the initial campaign, preventing starvation. Only bounded read-only telemetry is consulted. Unknown telemetry is shown separately from a zero count. No live configuration is changed.

Accelerated arms are independently guarded with a 40-second deadline, a 384 MiB address-space ceiling, visible host and cgroup memory headroom (1 GiB minimum including reserves), and at least 1 GiB + 128 MiB free disk-backed scratch. If headroom is unavailable the campaign defers rather than spending an attempt. The ordinary daily workload has its own smaller resource requirement. Unknown headroom holds admission. A session ending before the first arm or a child declining admission does not spend an attempt. Abandoned named sprint fixtures are reclaimed only after both shared research locks are acquired. Research results are evidence for Engineering, never permission to change a database or discard evidence. Thread-local admission models serialization but does not establish that a cross-process writer broker is safe; a production implementation needs independent crash/recovery, contention and evidence-equivalence qualification. The dashboard reports campaign attempts separately from successful comparisons.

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

Search **Research activity → Topics** for `FRA-01` to see the original 20 studies or `URO` for the 20 newer pilots. The original studies explore bits, radices, unconventional number systems and constants. The [original representation register](ATHENA-REPRESENTATION.md) covers the wider agenda. **ATHENA Intelligence → FRA-01** shows initial measurements for the current build. The [offline edition](representation/v1/index.html) preserves the original v1 evidence.

**How follow-ups work for the original 20 studies**

1. The director verifies all four runs, the input and output identities, exact checks and the repeated measurements. A lower, equal or higher cost is a valid outcome. Incomplete or inconsistent results cannot generate experiments.
2. Each verified initial study proposes five or six [synthetic conditions](../athena/investigations.py). For example, `BIT-02` varies the bit offset and number of shifted words. `NUM-02` varies the mix of prefix and residue lookups and the logical page size.
3. A saving prompts a larger step towards harder conditions and a smaller check in the other direction. A loss reverses those directions. A tie explores both sides. Each step narrows the remaining range. The director records the outcome and new jobs together, links each to its parent and suppresses duplicate settings within the build.
4. The current search ends within five follow-up generations. Search **Running**, **Queue** and **Results** for the topic to see parameters, parent, depth and measured costs. The initial-study counter stays separate from the number of follow-ups generated.

Each arm has a 20-second deadline and 256 MiB address-space ceiling. The configured task timeout also limits the whole comparison. These experiments run deterministic code without a paid model. They preserve FRA1 and the original comparison records. A saving on a synthetic condition requires independent qualification before wider use.

## Universal Representational Optimisation

The [URO register](URO-REGISTER.md) adds 140 coordinated directions. Twenty are [executable pilots](ATHENA-URO.md), bringing the combined representation queue to 40. URO-01 is fifth in the initial next-phase order after both DATA studies, BIT-02 and exact-reuse. Independent jobs can finish in a different order. Filter **Research activity → Topics** by `URO` or use **Research stage** on the FRA-01 tab after inventory capture. A recorded offline measurement never stands in for the running host's comparison.

## Autonomous scientific discovery

The unified director now replenishes its own research queue. When fewer than two waves of runnable structural work remain, ATHENA-RESEARCH generates new hypotheses and ATHENA-META sizes the reservoir from configured slots and recent completed-study throughput. The normal target is four to eight waves, with at most half of each refill reserved for evidence-directed leads and the rest for independent exploration. Older runnable work retains priority. Deferred leads, generated question counts, source IDs and reservoir state appear in Research activity. Search for `DISCOVERY`.

The first discovery grammar creates reversible byte-transform compositions and compares framed representation and block-access strategies. Its six synthetic families model terrain, imagery, multichannel, periodic, sparse and noisy information. Six invertible primitives can be composed, replaced or removed. Every arm prices the frame, directory and operation descriptors, verifies exact decoding, checks a fixed set of selective reads, and tests known erasure of one frame with an intact directory. It measures stored bytes, modeled logical bytes accessed/decoded and unrecovered bytes under that declared fault model. Timing is recorded but is not a decision input. These are bounded synthetic comparisons, not physical I/O, general reliability or production forecasts.

A durable semantic signature collapses reversed comparisons, objective relabeling, cancellation of known inverse operations and equal full-byte maps with equivalent paid description cost. It does not decide general mathematical equivalence. Verified comparisons yield changed-condition counterexamples, transfer to another family, composition of measured winners and investigation of conflicting resource costs. Historical atlas results and matched-case lab disagreements provide additional leads; rolling scans revisit older evidence. Convergent source links are retained separately. The cursor and pending hypotheses survive a compatible runtime update without replaying already measured discovery questions. New grammar semantics require a new profile. Every new comparison uses the existing guarded ABBA worker and independent structural replay at acceptance.

There is no fixed lifetime generation limit or per-topic descendant quota. The original parameter investigations still terminate at their natural grid resolution. The new search stops expanding an expression when its wire description or recipe cannot fit within the declared bounded contract, and skips known equivalent comparisons. The independent enumerator is finite within each admitted grammar, but has a much larger combinatorial domain than the initial register. Exhaustion of that grammar, or exhaustion of resource-admissible useful work, remains a legitimate reason to idle. This implementation does not invent arbitrary executable code, perform literature ingestion or establish arbitrary new scientific disciplines. Future grammar extensions can use the retained evidence and the same scheduler.

Resource limits, FRA-01 pause, managed session ownership, isolated timing comparisons, evidence integrity, GitGuard and receiving-project qualification remain mandatory. No model calls or public publication of raw local measurements are introduced. STD-KTR-01 transfer candidates remain hypotheses for a receiving project's own qualification; STD-BDL-01 and STD-MFE-01 remain unchanged.
