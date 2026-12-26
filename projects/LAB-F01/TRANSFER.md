# STD-KTR-01 · Universal knowledge transfer and research reuse

This is the Labs implementation of the owner's standing cross-project directive, including failed experiments. It applies when work occurs on any project. Carry evidence across project boundaries without importing a mandatory shared runtime, moving private data, changing another repository or widening a frozen release.

| Rule | Practice |
| --- | --- |
| KTR-01 | Make reusable discoveries available to the whole project ecosystem. |
| KTR-02 | Preserve failures, evidence, counterexamples and limitations. |
| KTR-03 | Evaluate material discoveries for other projects and name relevant recipients. |
| KTR-04 | Separate reusable algorithms from project-specific adapters where practical. |
| KTR-05 | Preserve provenance, replay instructions, numerical contracts and confidence. |
| KTR-06 | Search previous experiments and reuse applicable knowledge before repeating work. |
| KTR-07 | Log and test unexpected secondary properties. |
| KTR-08 | Consider external discoveries alongside internal findings and check applicability. |
| KTR-09 | Reopen rejected approaches when their assumptions change. |
| KTR-10 | Design upgradeable evaluators to avoid unnecessary source migration. |
| KTR-11 | Distinguish a fundamental limit, a sample result and an implementation failure. |
| KTR-12 | Preserve project isolation, scope freezes and implementation authority. |

## Share a result someone else can test

Use [STD-BDL-01](../../docs/STD-BDL-01.md) for every bounded finding across projects. Offer a [playable page](../FRA-01/discoveries/index.html) and evidence with each transfer. Keep the operation, costs, domain and counterexample visible. A recipient reruns the case with its own controls. A rejected idea retains its page and a condition for reconsideration.

## Apply invariance testing to each project

For every registered representation, algorithm and project, enumerate its operations, input contracts, authorised fixtures and perturbations. Use [sweep](../FRA-01/fra01/invariants.py) or a portable implementation of the same record. The runner expects labelled, immutable, JSON-compatible fixtures with string keys and deterministic, pure functions. Represent source bits as hex. Do not import or execute submitted code. Work on generated or lab-owned copies only. Run unaffected pairs while reporting unsupported entries and the denominator. Sampling can falsify a claim. Only a complete declared domain or a proof can establish it on that domain.

1. Compute baseline observations. Perturb values, masks, order, scales, coordinates, layout, representation or unavailable components. Distinguish permitted equivalences from changes expected to be visible. Include at least one observable change.
2. Recompute observations against an independent oracle. Compare the declared semantics, including rounding and error states. For UNKNOWN check both possible completions or state the conservatism of the certificate. Fresh counterexamples invalidate an unsafe shortcut.
3. Record operation × change, source, target, versions and input identity, expected relation, evidence scope, equal and different counts, first witness, limitations, costs, disposition, transfer status and a rerun trigger. Store sensitive details privately. Summarise the reusable rule in the recipient's authorised backlog and request independent replay before adoption.
4. Repeat after semantic changes and new evidence. On a new project, start with its own reference implementation and include its negative controls. A success under one adapter never certifies another.

## First handoffs · 26 December 2026

Run `python3 -B -S -m fra01 fringe --check` from `projects/FRA-01`. Use [pinned evidence](../FRA-01/data/fringe-v1.json) and [interpretation](../FRA-01/FRINGE.md). Status is offered in Labs unless otherwise indicated. No recipient deployment is implied.

| Recipient | Evidence or hypothesis to replay | Counterexample or revisit condition |
| --- | --- | --- |
| LAB-001, LAB-002 and LAB-003 | The actual LAB-001 scalar query ignored hidden changes on the generated fixture. Price masking, shared baselines and integer lifting on permitted samples. | A changed valid cell must be visible. Preserve signed zero, special values and only cancel a genuinely shared baseline. |
| LAB-004, TADA and routing | Query ordering and topological views can save useful work. Compare actual bitplane reads, seams and direct indexes. | Independent tiles can cost more than a complete grid. A path may leave the tile. |
| SISYPHUS, PHOENIX, ARGUS | Compare independent samples, sums, equivalent instructions and surviving questions under missing packets or devices. | Canonicalisation destroys the recovery channel. Protect its identity independently. |
| PRISM, VIGIL and SPECTRE | Replay old bytes after evaluator replacement. Probe whether trace settings, replay order and irrelevant UI attributes change observable behaviour. | Telemetry equivalence says nothing about wall time or accessibility unless tested separately. |
| PolyStrataLXC and LIMEN | Candidate tests for integer model views and equivalent rendering or content transformations. | Verify precision, compute budget, accessible output and source identity in each actual consumer. |
| All future projects | Register transformations, independent operations and failure fixtures at normal project entry. | Mark unsupported operations explicitly. A missing test is not a pass. |
