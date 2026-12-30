# Scientific operations centre

The dashboard is a read-only observation of the unified director, not a second
scheduler. Its controls and approval authority are unchanged.

* **Execution:** the director's five-second supervision sample includes a
  bounded public roster of unfinished futures, their weighted slots, lane,
  work type and ABBA/receipt-intake stage. Every live display uses that roster.
  The time is captured before subsequent ledger reads. If the sample is missing,
  stale (20 seconds), inconsistent, or from a different managed session, live
  occupancy is unconfirmed rather than inferred from database claims. External
  directors can supply a recent persisted observation. An inactive director has
  no observed execution; its outstanding claims are reported as recovery work.
* **Evidence pipeline:** receipt handoffs, projection and deferred scientific
  derivation are separate. PostgreSQL inbox and journal fallback status come
  from the native writer. Outstanding claims are not workers. Rate counters
  cover observed director events over a rolling window up to 300 seconds, reset
  on director restart, and count acknowledged handoffs and receipt retirements
  (which can include idempotent replays), not unique experiments or accepted
  discoveries. A durable fallback retained during an unsuccessful handoff does
  not count as an acknowledged handoff. Unsupported pipeline stages show
  unavailable rates rather than fabricated throughput.
* **Scientific learning:** the twelve departments display existing census,
  reproducibility, prediction and transfer evidence from the slower history
  snapshot. Partial scans and their timestamps are visible. Machine verification
  is not scientific acceptance; escalations still require the existing
  judgement/approval process.
* **Transfer routes:** ledger running claims are identified as such; only
  recipients matching an observed executing worker are animated. Link counts
  are evidence links, not independent workers.

The telemetry adds no new authority, scheduler admission or projection path.
The existing supervision write and slower history read carry these observations.
No evidence migration or new database dependency is required. Live-host
performance and long-duration observation accuracy must still be qualified
against representative production workloads.

## Operational service isolation

The dashboard independently polls `/api/operations` each second. Its lifecycle
state, elapsed startup stage, current settings, and actual execution sample are
not drawn from the scientific history snapshot. Status/history/rules defer
during recovery. Authoritative mode/limits changes require fresh settings in
the UI and the existing durable control transaction; installation/shutdown
holds the lifecycle lock and the POST fails closed. Unavailable science is
explicitly marked, never fabricated as empty worker capacity. See
[STD-ORS-01](STD-ORS-01.md) for qualification and limitations.
