# LAB-002 · TESSERA

**IDEA-042 — Contextual & Predictive Imagery Compression**

The owner approved the [42-item research roadmap covering IDEA-042A–Z and IDEA-042-AA–AP](ROADMAP.md) on 23 December 2026. LAB-002 is queued after LAB-001. The [OMP handoff](../../prompts/lab-002-tessera.md) begins with IDEA-042N and IDEA-042O together. A [small RGB pilot](BENCHMARK-EVIDENCE.md) is available now. No representation has qualified for adoption.

## Research question

Which imagery can TADA store more compactly while preserving the required information, fast local access and the ability to recover from damage? First measure how much repetition comes from equal source objects, uniform imagery and declared invalid regions. Then test whether modelling those structures costs less than an ordinary lossless encoder already spends on them.

The pilot illustrates the risk. At 8 × 8, 16.25% of blocks were a single colour, yet at Zstandard level 9 the extra sparse choices saved only 0.082% over the best dense choice per tile. Real validity masks could behave differently.

## What must survive

| Claim | Required evidence |
| --- | --- |
| Source object recovery | Original payload length, SHA-256 and byte comparison for every object. Restore every key, coordinate, status, source edition, metadata and attribution. Keep the raw fallback. |
| Decoded raster recovery | Exact dimensions, bands, types, channel order, samples including hidden values, masks, partial alpha, NoData rules and spatial metadata. State the decoder and versions. |
| Container recovery | Demonstrate complete file equality independently if claiming recovery of an entire MBTiles database or other source container. |
| Analysis on encoded data | Compare each supported operation to the reference on fully decoded data, including missing-data and boundary behaviour. |

Keep measurements for different claims separate. A valid ocean pixel, a missing tile, an explicit invalid pixel, a transparent pixel and a constant RGB value have different meanings. Preserve those distinctions. A colour or size heuristic never authorises deleting information.

## Seam-aware coding and precision

IDEA-042-AA–AP asks whether structural information can guide reversible coding, retrieval and protection, and where a derived display image can spend fewer bits without losing details needed for a specific task. Seam energy describes image structure. A faint bridge or an unmapped track can still matter.

Preserve the pixel grid, geographic footprint and alignment. Never carve, warp or discard pixels. Keep authoritative archives and scientific samples exact under their existing contracts. Test lossy quantisation only on explicitly labelled display derivatives with retained originals, declared error limits and independent task checks. Keep the evidence for those derivatives separate from lossless results.

## Operating boundaries

- Work in TADA-Labs under [AGENTS.md](../../AGENTS.md) and the [Lab Charter](../../CHARTER.md). Keep one persistent checkout, guarded operations and independent review. LAB-001 retains its scope and queue position. Reuse its measurements or code only where the contracts match.
- Parent TADA and shared data stay strictly read-only. Use stable, verified sources. Record identity, size and digest before and after access. Stop the affected run on change. Never repair, checkpoint, acquire locks on, or generate sidecars beside shared sources.
- Put machine paths, source copies, fixtures, caches, logs and transient results under ignored Lab-owned storage such as `.runtime/lab-002/`. Commit only reviewed code, documentation and portable evidence. Record provider, licence, attribution and redistribution constraints. No imagery is bundled here.
- Keep dependencies local to each recovery group. Measure isolated reads and worst-case loss after damage. Keep the simplest reversible representation when added complexity does not pay for itself.
- TADA integration, publication, deployments and release decisions remain separate. Neither a new format nor a runtime service is a prerequisite for this research.

## Decision log

| Date | Decision | Evidence or next review |
| --- | --- | --- |
| 2026-12-23 | Record IDEA-042A–Z as LAB-002. Queue it after LAB-001, opening with N and O. | Owner approval in TADA Idea Lab, following the TADA Idea Dump Roadmap. The [register](ROADMAP.md) preserves the parent IDs. |
| 2026-12-23 | Retain the decoded RGB pilot as an experimental control. | [Results and limitations](BENCHMARK-EVIDENCE.md). Revisit after the first real-mask comparison against dense storage and exact deduplication. |
| 2026-12-23 | Extend LAB-002 with IDEA-042-AA–AP. Keep the initial sequence unchanged. | The owner approved the seam-aware research in the Idea Dump and requested its inclusion in LAB-002. The RGB pilot establishes no result for these 16 items. |

Each subsequent decision should identify the source set, comparison contract, evidence, failure and recovery findings, unresolved dependencies and disposition. A documented decision to defer or retire a method is a valid outcome.
