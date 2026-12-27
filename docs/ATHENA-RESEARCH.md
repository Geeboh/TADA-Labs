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
