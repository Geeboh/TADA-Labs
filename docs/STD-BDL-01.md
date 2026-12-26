# STD-BDL-01 · Interactive bounded discoveries

**Approved 27 December 2026 · All projects · First implementation in FRA-01**

A reader should be able to understand a result, try it and find its limit in one short visit. Use [What survives half a byte?](../projects/FRA-01/demos/FRA-01-Half-a-Byte.html) as the editorial and interaction reference. One question gets one portable, interactive HTML page. Start with the question and put the evidence within reach of the controls.

## When to publish a discovery

Apply this standard in every project when a bounded finding is recorded, revised or transferred. A finding needs a specific question, declared domain and operation, evidence, and a conclusion that holds within that boundary. A counterexample, measured regression, failed hypothesis or useful null result qualifies. A proposal is still a proposal. A failed runner alone provides no evidence for a scientific conclusion.

Group repeated trials of one question into a single page. Keep private or restricted inputs private. Use a labelled synthetic illustration or reviewed aggregates when the underlying material cannot travel. If neither is defensible, record the limitation in the project register. Do not invent an example and present it as a measurement.

Apply this during normal work. Bring earlier discoveries forward when revisiting their evidence. Preserve prior versions, citations, dissenting results and decisions. This standard does not authorise cross-repository edits, release changes or publication outside the project's existing audience. It adds no unrelated release gate.

## What a reader should see

| Reader's question | Page behaviour |
| --- | --- |
| What did we learn? | A plain-language question, one direct answer and its bounded scope. |
| Can I try it? | Useful defaults, immediate feedback, units and at least two meaningful states. Change an input or compare recorded cases. Give the reader a way back. |
| Can I break it? | Show a boundary, counterexample, adverse trade-off or uncertainty. Distinguish unknown from incorrect. Include a control that can expose a failure. |
| What did we actually measure? | Separate recorded measurements, live calculations, hypothetical projections and missing quantities. Include the relevant denominator, reference, full costs and limitations. |
| Why does it work? | Explain the mechanism, with maths and technical detail available on demand. Distinguish exhaustive checks within a finite space, proofs, and sampled observations. |
| Can I reproduce it? | Give stable project and discovery IDs, version, source identities, evidence digest, procedure, prerequisites and unavailable inputs. State when only a report calculation can be replayed. |
| Where else might it matter? | Link related findings and carry conditions for reuse, rejection and reopening through [STD-KTR-01](../projects/LAB-F01/TRANSFER.md). A transfer is a candidate until independently checked in its new setting. |

Keep a searchable local index with links between questions, readable captions and a machine-readable catalogue. Use colour together with words or numbers. Support keyboard controls, readable small screens and a useful static summary. Opening a page locally must require no server, AI model, package installation, connection, analytics or remote assets. Optional citations may lead outside the library.

## Automation and review

1. The experiment owns the facts. Give the adapter reviewed, versioned evidence and an explicit interpretation. Never turn an unchecked log, a hypothesis or an unverified assistant suggestion into an accepted result automatically.
2. Generate the page, catalogue and index deterministically. Keep user data inert. Use the [data-only record](../projects/FRA-01/library/records/hidden-cell.json) for a measured comparison, or review a specialised local calculator where manipulating an input explains more.
3. Compare displayed values to the source, test the control and the failure state, verify identities and links, and check for stale output. Preserve the previous evidence when a result changes. A digest establishes identity, not the truth of the conclusion.
4. Attach the result and its limitations to the existing experiment and transfer records. Keep negatives as searchable as wins. Revisit a result when its assumptions, evidence, algorithms or costs change.

The [reference implementation and adoption guide](../projects/FRA-01/library/README.md) includes an offline builder and a reusable example. Projects may implement the same behaviour in their own toolchain. No dependency on TADA Labs at runtime is required.
