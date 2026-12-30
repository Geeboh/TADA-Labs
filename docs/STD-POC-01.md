# STD-POC-01 — Profile, Optimise, Confirm

**Owner approved:** 30 December 2026. Applies across all current and future
projects, including retrospective audits under STD-KTR-01. A standard is not
verification of a particular implementation, production-change permission or
permission to expand a release scope.

## Standing requirement

Do not stop at the first fix. Improve verified useful work, not utilisation or
the number of experiments alone. Every material engineering change follows
this cycle:

1. Inventory the complete affected system: execution, admission, persistence,
   retries, recovery, lifecycle, scientific derivation, retrospective learning,
   knowledge transfer, status, publication, resources and external dependencies.
   Maintain a coverage register including paths not yet measured.
2. Measure representative steady state, bursts, cold starts, incremental and
   historical workloads, saturation, faults and recovery. Use bounded, private
   fixtures and read-only live telemetry. Profile stages, CPU, memory, I/O,
   queue age, bytes per item, throughput, tail latency, and actual scientific
   learning or other useful outputs; label missing data instead of guessing.
3. Rank attributable costs by their contribution, not by apparent utilisation.
   Eliminate redundant work first; consider algorithmic complexity, query plans,
   indexes, copies, encoding, transaction count, locks, process startup,
   scheduling, and storage topology. Preserve exact validated outputs, source
   integrity, safety bounds, authority and durability. Never skip historical
   experiments, negative results, checks or acknowledgement obligations to
   make throughput look better.
4. Experiment against a pinned baseline and matched workload. Prefer ABBA or
   comparable repeated counterbalanced runs, with stable environment and
   provenance, identical output identities, byte and item counts, failures,
   declared resource ceilings and measured CPU/elapsed/peak memory. Include
   material setup, teardown, failures and recovery. Record physical writes,
   tail latency and energy where measured; qualify on the receiving platform.
5. Independently review, test and qualify each candidate, including
   compatibility, failure injection, replay, concurrent conflicts, evidence
   parity, pressure and rollback. No telemetry recommendation is deployment
   or approval authority. Existing stronger qualification thresholds apply.
6. Reprofile the new baseline, rank the remaining costs and iterate. Retain
   negative and inconclusive results. A 5% repeatable elapsed-time improvement
   in both matched pairs is the default materiality threshold for a local
   fixture; it is not a global SLA. Record resource tradeoffs, tail latency
   and scientific output before adoption. Stop a measured iteration when
   further gains fall below the justified threshold, a safety/resource bound
   is reached, or an unresolved measurement/authority dependency blocks it.
   Explicitly distinguish these dispositions; an unmeasured path is not an
   optimal path. Repeat after changes to workload, hardware or software.
7. Publish the evidence and lessons in the project record and transfer
   qualified candidates under STD-KTR-01. Receiving projects independently
   verify and admit them. No raw private evidence or host data in public
   telemetry. Keep STD-BDL-01, STD-MFE-01, GitGuard and owner controls intact.

## ATHENA-META integration

The existing bounded operation-history observer supplies phase/stage
observations to the intelligence response and athena diagnose.
The performance_cycle module identifies recorded dominant stages per
operation (cumulative across phases) without new database reads or producer I/O. It explicitly
labels those observations as candidates requiring comparison. The compare
function implements a strict local ABBA evidence gate for fixture work, and
the reproducible receipt benchmark exercises it. Existing
Engineering/qualification and resource supervision retain their separate,
stronger approval and adoption gates.

This standard also governs changes to ATHENA itself. A review is not a
substitute for a measured end-to-end benchmark. META cannot infer production
ZFS or PostgreSQL settings from an isolated fixture and may not change
global storage, durability or host configuration without separate qualification
and authority.
