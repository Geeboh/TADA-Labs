# TADA Labs — Charter

**Identity:** TADA Labs / The TADA Idea Lab (TADA-IL)  
**Role:** Independent research and technology incubation adjacent to TADA.  
**Motto:** Experiment. Validate. Adapt.

## Mission

Research, prototype, evaluate and mature novel capabilities for potential use in TADA or as standalone reusable technologies. Preserve TADA reliability and release momentum by developing uncertain technology outside the core product.

## Separation

1. TADA Labs owns its experiments, proofs, benchmarks and qualification evidence.
2. TADA production, release scope, deployments, data and critical paths are **not** altered by Lab work.
3. A Lab project may be retired, suspended, continued independently or proposed to TADA through a separate admission decision.
4. Shared standards can guide work without asserting that the lab is production-compliant.
5. Cross-repository integration requires explicit traceability, qualification evidence, and appropriate TADA governance.

## Project records

Every project has: a stable LAB ID, source idea ID(s), charter, problem statement, assumptions, acceptance measures, dependencies, experiment records, failure/recovery results, disposition, and decision log. Preserve original source IDs; do not renumber the parent Idea Dump.

## Work governance

- One canonical persistent checkout per project; bounded temporary operational worktrees are allowed. Keep GitGuard enabled.
- Prefer scoped commits, independently reviewable PRs, automated checks and post-merge verification.
- Preserve provenance of external data, codecs, licences, fixtures and test results. Recording restrictions must not silently misrepresent permission for redistribution.
- No destructive operations, production deployments or TADA release-scope changes without the appropriate owner authorisation.
- Treat exploratory hypotheses as hypotheses until tested.

## Lifecycle

Discovery → Experiments → Reproducible benchmark → Qualification → Candidate handoff → TADA admission (separate decision). Non-graduation is a valid outcome.


## STD-LCM-01 — cross-project lifecycle planning

STD-LCM-01, Universal Installation and Lifecycle Management, applies retrospectively and prospectively to all TADA Labs development. Owners of LAB-001 and LAB-002 assess existing installation, upgrade, removal and recovery mechanisms, document gaps, and plan remediation through scoped maintenance. Project-level assessment and progress must be recorded before any release or integration. This planning grants no authority to install to, upgrade, uninstall from or deploy into parent TADA or production, or to change release scope. Lifecycle coverage remains unverified until each project records its assessment.
## Graduation evidence

A proposed graduate must document functionality, fidelity, performance against fair baselines, memory/storage/compute budgets, random-access behaviour, failure modes, recoverability, licensing/provenance, standard interfaces, migration/rollback, and tests. A proposal to integrate is not itself approval to integrate.

## Directorate mandate

ATHENA coordinates concurrent, recoverable research within each approved charter. The director can open bounded investigations, allocate resources, preserve negative results, generate documentation, route follow-ups and adjust verified scheduling policies. Interest flags affect priority. They grant no new authority. The [operations guide](docs/ATHENA.md) defines the current capabilities. Reviewed interpretations, proposals and operational failures remain distinct. Additional project scope, protected Git transitions, external publication and production actions retain their existing governance.

## STD-MFE-01 — Adaptive Memory-First Execution

The owner-approved [STD-MFE-01](docs/STD-MFE-01.md) applies to all projects, including retrospective assessment. Optimise useful verified work across available resources; preserve durable evidence, resource headroom, independence and frozen release scopes. Under STD-KTR-01, supported findings may inform receiving projects, but each project retains its qualification and admission authority.

## STD-POC-01 — Profile, Optimise, Confirm

The owner-approved [STD-POC-01](docs/STD-POC-01.md) is the standing performance
improvement cycle for all projects under ATHENA-META. Iteratively profile,
remove demonstrable costs, independently qualify and reprofile; retain
negative results and disclose measurement gaps. Preserve all existing
evidence, resource, governance and release boundaries.

## STD-CSE-01 — Concurrency Safety Engineering

The owner-approved [STD-CSE-01](docs/STD-CSE-01.md) governs all projects and
future designs: authoritative atomic transitions, explicit ownership and lock
order, adversarial concurrency qualification, independent exact-head review
and retrospective risk-based audits. Preserve all evidence and governance;
transfer verified lessons under STD-KTR-01 without expanding deployment
authority. A material unresolved concurrency defect blocks admission.

## STD-ORS-01 — Operational Responsiveness and Service Isolation

The owner-approved [STD-ORS-01](docs/STD-ORS-01.md) applies across the Labs.
Separate control-plane availability from scientific readiness, bound observational
work and qualify operational latency while retaining evidence and lifecycle gates.

## STD-KSE-01 — Knowledge Synthesis and Evolution

The owner-approved [STD-KSE-01](docs/STD-KSE-01.md) extends ATHENA-META with
ATHENA-SYNTHESIS: continuously extract and correlate evidence, revisit
historical knowledge, communicate useful relationships and route testable
hypotheses through existing qualification. All receiving projects retain
their own admission and approval authority under STD-KTR-01.
