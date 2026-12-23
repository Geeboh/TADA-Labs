# LAB-002 · IDEA-042A–Z and IDEA-042-AA–AP roadmap

**TESSERA — Contextual & Predictive Imagery Compression**

Approved for research on 23 December 2026 in the TADA Idea Dump Roadmap and TADA Idea Lab discussions. [LAB-001](../LAB-001/ROADMAP.md) remains first. At handoff, start **IDEA-042N and IDEA-042O together**, then D, R, E and P in that order. This is the execution order for the initial work. The alphabetical register preserves the original capability IDs. The experiment descriptions below are implementation guidance.

[Charter](CHARTER.md) · [Evidence](BENCHMARK-EVIDENCE.md) · [OMP execution prompt](../../prompts/lab-002-tessera.md)

## Approved research register

All 42 items are approved for research. None has completed qualification. O has an exploratory constant-block result. N needs a real validity-mask trial.

| ID | Capability | Experiment and evidence to collect |
| --- | --- | --- |
| IDEA-042A | Conditional imagery prior registry | Version reference fields by source, band, zoom and context. Measure the complete bytes and lookup cost for each prior, including cold starts and missing entries. |
| IDEA-042B | Geographic and biome conditioning | Compare global and regional or land-cover means on geographically held-out tiles. Account for classification, boundaries and fallback where context is unavailable. |
| IDEA-042C | Seasonal reference composites | Predict aligned scenes from a pinned seasonal reference. Check cloud and validity masks, date separation, reference refresh cost and exact residuals. |
| IDEA-042D | Adaptive mean/residual encoding | Compare direct coding, fixed and global means, local means and conditional means. Specify reversible integer rounding and residual width. Include mean and selector bytes. |
| IDEA-042E | Cross-zoom parent prediction | Resample a parent with a deterministic integer rule and code child residuals. Verify seams, child coordinates, parent misses, dependency depth and cold retrieval bytes. |
| IDEA-042F | Reversible multiresolution imagery | Store a base plus refinement levels. Test exact reconstruction of each declared resolution and independent access to a requested region. |
| IDEA-042G | Wavelet/lifting research | Compare reversible integer lifting with spatial predictors. Cover odd dimensions, overflow, block boundaries, random access and memory. |
| IDEA-042H | Temporal predictive compression | Encode aligned dates against bounded references. Measure reference costs, registration error, date gaps and restoration after a missing acquisition. |
| IDEA-042I | Change-aware storage | Reuse verified unchanged content and encode exact differences. Compare update bytes, false reuse and reconstruction after geometry or mask changes. |
| IDEA-042J | Cross-spectral prediction | Predict a band from other aligned bands using deterministic transforms. Preserve sensor precision, calibration metadata, independent masks and per-band access. |
| IDEA-042K | CCSDS benchmarking | Compare applicable CCSDS reference implementations on compatible multispectral or hyperspectral inputs. Pin profiles, channel order, precision, lossless settings and resource use. |
| IDEA-042L | Learned motif dictionaries | Learn reusable patches from disjoint training geography. Record training cost, dictionary bytes, versioning and performance on unseen regions. |
| IDEA-042M | Exact dictionary residuals | Encode motif IDs and exact residuals. Verify deterministic recovery, literal fallback and damage isolation when a dictionary is unavailable. |
| IDEA-042N | Mask-aware compression | Separate validity from sample values. Compare packed masks, runs and spatial coding across real and controlled shapes. Preserve partial alpha and hidden samples. |
| IDEA-042O | Sparse and constant-block representation | Compare constant fills, sparse exceptions, palettes and quadtree splits against exact deduplication and dense blocks. Charge maps, tags and exceptions. |
| IDEA-042P | JPEG coefficient prediction | Compare reversible JPEG reconstruction with coefficient predictors. Preserve scan syntax, tables, markers, metadata and original file bytes or store the original. |
| IDEA-042Q | Context mixing/entropy modelling | Compare entropy models on identical residual streams. Charge model state, resets and setup time. Verify deterministic decoding at independent boundaries. |
| IDEA-042R | Adaptive predictor competition | Compare the smallest measured encoding with a practical selection rule and fixed controls. Include the search time, selector bytes and losses on held-out data. |
| IDEA-042S | Shared predictor library | Reuse proven kernels behind explicit sample, mask, rounding and state contracts. Require portable test vectors before sharing across terrain and imagery. |
| IDEA-042T | Recovery-aware dependencies | Keep references within bounded recovery groups. Inject lost parents, corrupt masks, bad indexes and missing dictionaries. Measure damage extent and salvage cost. |
| IDEA-042U | Independent keyframes/key-tiles | Vary anchor spacing and placement. Measure restore latency, read amplification and recovery under partial loss against the extra anchor bytes. |
| IDEA-042V | Update-stable predictive imagery | Measure changed bytes and unaffected content identities after local edits, new imagery, model revisions and interrupted updates. Test rollback. |
| IDEA-042W | Compressed-domain analysis | Test useful queries such as valid-pixel counts and uniform-region detection without complete decoding. Compare answers and bytes read against a full decode. |
| IDEA-042X | SYNAPSE predictor optimisation | Evaluate offline predictor selection under explicit storage, energy, memory and latency budgets. Compare with simple rules and retain deterministic fallback. |
| IDEA-042Y | TESSERA efficiency dashboard | Present verified per-source bytes, overheads, latency, resources, recovery and fidelity. Show missing measurements and regressions alongside improvements. |
| IDEA-042Z | Comprehensive imagery qualification | Reproduce on representative held-out sources and hardware. Audit fidelity, licensing, random reads, resource ceilings, update, rollback, recovery and standard export. |

### IDEA-042-AA–AP · Seam-aware transform and block coding

The 16 additions extend the same programme. They have no measured results yet. Structural energy can guide coding without changing the source geometry. Its usefulness depends on the task, and a low score never establishes that data is missing.

| ID | Capability | Experiment and evidence to collect |
| --- | --- | --- |
| IDEA-042-AA | Seam-aware transform and block coding | Keep the original grid. Use seam costs to choose coding blocks or transforms. Test seams that cross tile edges and verify that no pixel is removed, shifted or duplicated. |
| IDEA-042-AB | Multi-dimensional structural energy maps | Compute aligned fields for gradients, texture, spectral contrast, scale and change where available. Measure each component’s cost and effect, including discontinuities at tile edges. |
| IDEA-042-AC | Energy-guided adaptive quantisation | On derived display copies, bias the quantisation parameter (QP) or trellis decisions using seam energy. Compare with uniform quantisation and the codec’s own adaptive control at equal total bytes. |
| IDEA-042-AD | Semantic importance fields | Combine structural evidence with feature classes, confidence, provenance and task weights. Test low-contrast critical features and conflicts between sources. |
| IDEA-042-AE | OSM-assisted imagery compression | Use versioned, aligned OpenStreetMap (OSM) features as optional guidance. Test missing, stale and offset vectors. Retain an imagery-only fallback and never treat unmapped areas as unimportant. |
| IDEA-042-AF | Importance-weighted rate-distortion optimisation | Compare uniform and importance-weighted distortion at matched rates. Include map, selector and signalling costs. Report regional errors and task outcomes alongside whole-image scores. |
| IDEA-042-AG | Lossless energy-guided transform selection | Use energy only to choose reversible transforms and predictors. Verify sample, mask and metadata equality and charge every choice needed for decoding. |
| IDEA-042-AH | Structure-aware adaptive partitioning | Compare fixed blocks, quadtree splits and seam-aligned partitions. Count boundary descriptions and test edge fragments, isolated reads and bounded damage. |
| IDEA-042-AI | Directional predictive coding | Predict along local structure and compare with fixed spatial predictors. Include orientation bits, exact residuals and a deterministic fallback in flat or ambiguous regions. |
| IDEA-042-AJ | Cross-scale importance propagation | Propagate importance across zooms. Test thin features that disappear in a parent, independently detected child detail and the cost of missing references. |
| IDEA-042-AK | Temporal change-aware precision allocation | Compare stable and changed regions across registered dates. Separate real change from cloud, mask and alignment effects. Limit precision changes to declared derivatives. |
| IDEA-042-AL | Task-aware fidelity qualification | Use independent reference features and held-out geography to test detection, continuity and localisation of roads, bridges, waterways and other critical features. Report worst cases. |
| IDEA-042-AM | Importance-aware progressive retrieval | Prioritise useful regions and refinement layers within a fixed transfer budget. Measure time to a usable view, missing coverage and time to full reconstruction. |
| IDEA-042-AN | Importance-aware error protection | Compare selective redundancy with uniform protection at equal total bytes. Inject losses in high- and low-scoring regions and measure recovery, including loss of the importance field. |
| IDEA-042-AO | Universal NEXUS importance-field contract | Specify a Lab-only interface for grid, units, score range, task, scale, time, confidence, provenance, version and fallback. Test interchange and mismatched inputs without changing NEXUS. |
| IDEA-042-AP | TESSERA importance and bit-allocation dashboard | Extend the efficiency measurements from IDEA-042Y with aligned views of importance, allocated bits, error and task failures. Distinguish measured results from predictions and unavailable data. |

## Execution and decisions

### 1. N and O · establish the baseline

Inventory verified sources without changing them. Measure repeated source bytes, spatial uniformity and genuine masks separately. Start with the [existing pilot](research/constant-block-pilot/README.md) and the [N/O protocol](../../prompts/lab-002-tessera.md). Include ordinary dense imagery, islands, coast, valid water, masked boundaries and fully valid controls. Count both objects and bytes. Reconcile the earlier Labs research priority on exact payload deduplication here.

**Decision.** Identify where each candidate wins after all costs, quantify where it loses, and measure bounded retrieval and recovery. If genuine masks are absent, leave N unqualified and document the missing evidence. Synthetic cases can validate correctness and explore break-even points.

### 2. D then R · prediction and selection

Compare uncentred samples, a fixed midpoint, a global mean and conditional means over identical held-out data. Use simple, recorded context before building a registry. Then allow competitors to include the dense and sparse choices from phase 1. Compare a realistic selector to exhaustive search. Select on complete cost. Training geography and dates must stay separate from evaluation.

**Decision.** Advance predictors only with deterministic decoding, measured improvement for a stated workload and known overhead. A result favouring the dense baseline is actionable.

### 3. E then P · dependencies and original JPEG recovery

Start with single-hop parent prediction, independent anchors and isolated damage tests. Separately reproduce the previously reported 20-JPEG comparison with exact original bytes, then test coefficient prediction against raw fallback and reversible JPEG XL on eligible inputs. Measure repeated payload savings before recompression. Never add percentage savings with different denominators.

**Decision.** Publish separate pixel and source-byte comparisons. Verify every served address, including repeated objects. Report unsupported streams, fallback frequency, recovery closure and the cost of an isolated tile.

### 4. Expand where the evidence warrants it

A–C develop reusable priors. F–G extend multiresolution prediction. H–I cover time and updates. J–K require real spectral data. L–M and Q explore dictionaries and entropy models. S and X follow reusable predictors and measured selection costs. T, U and V inform early tests and later systematic recovery and update trials. W and Y build on validated query and measurement records.

**Decision.** Retain independent baselines, locked test sets and per-method adoption, deferral or rejection records. Do not expand a trial to unsupported sources just to complete a table.

### Seam-aware experiments within phase 4

Keep N and O first, followed by D, R, E and P. When the extension is reached, start with the energy-guided quantisation question (AA–AC). Pin an unmodified raster, task references and an ordinary encoder baseline. Review relevant prior work before claiming novelty. Compare uniform, native adaptive and seam-guided coding over several matched byte budgets. Preserve geometry and report full costs, including any side information needed by the decoder.

- **Display derivatives.** Use labelled copies only. Test semantic and OSM guidance (AD–AF) against imagery-only controls. Vary scale and date (AJ–AK). Define task tolerances before encoding and use independent evidence (AL) to detect missing or displaced features, including in areas with low energy or sparse mapping.
- **Reversible coding.** Evaluate transform selection, partitioning and directional prediction (AG–AI) independently. Require exact restoration under the selected contract. Track decoder dependencies, random access and worst-case recovery without an external live service.
- **Access and protection.** Evaluate AM–AN at equal transfer and storage budgets. Exercise the AO interface and AP reporting in the Lab using actual measurements. Preserve access to every region, including those assigned low importance.

**Decision.** Report the trade-off per task and source. Reject a candidate that violates the declared fidelity contract even if its average image score improves. Keep null results and failure cases. Quantised display trials cannot qualify a source archive.

### 5. Z · independent qualification

Repeat the shortlist against the best measured compatible alternatives. Verify restoration of an independent copy, local dependency closure, resource limits, corruption containment, restart, interoperability, migration and rollback. Supply a reproducible dossier and a disposition. Any TADA adoption requires its own decision.

## Related owner-approved principles

The Idea Dump discussion associates STD-149 Context-Aware Representation, STD-150 Predictor Cost Accountability, STD-151 Deterministic Predictive Reconstruction, STD-152 Bounded Prediction Dependencies, STD-153 Mask and Value Separation, STD-154 Cross-Dimensional Redundancy Exploitation, STD-155 Adaptive Predictor Selection and STD-156 Scientific Representation Fidelity with this work. The seam-aware discussion also links STD-157 Structural Awareness by Design, STD-158 Importance-Aware Representation, STD-159 Task-Aware Fidelity, STD-160 Adaptive Precision Allocation, STD-161 Semantic Preservation and STD-162 Independent Importance Qualification.

Check the authoritative parent register before asserting conformance. This roadmap does not change that register.
