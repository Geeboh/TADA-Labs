# Universal Representational Optimisation · Research register

[Experiments and replay](ATHENA-URO.md) · [Laboratories](PROJECT-REGISTRY.md) · [Research programmes](ATHENA-NEXT-PHASE.md) · [Earlier representation studies](ATHENA-REPRESENTATION.md)

**Owner approved on 28 December 2026.** Each URO key preserves one of the 140 questions in the original proposal. The seven groups share existing laboratories, controls and evidence. A reference identifies where to reuse work or send a result. The last column describes an experiment that could change a decision. It does not report a finding.

- **Pilot** identifies a runnable, bounded ATHENA-RESEARCH comparison under this key. Only the installation’s queue and evidence records establish whether it ran there. Some pilots isolate just one mechanism. For example, URO-61 prices local bit widths before adding an entropy coder, and URO-124 tests fixed layouts before adding adaptive selection.
- **Related** indicates an earlier experiment or another pilot tests part of the question. Reuse its evidence before designing a separate comparison.
- **Open** identifies a research gap. The proposed comparison still needs an implementation and a verified control.

The reference keys resolve to the [FRA-01 atlas](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/FRA-01/ROADMAP.md), [LAB-F01 mathematical research](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/LAB-F01/ROADMAP.md), [IDEA-034 terrain](../projects/LAB-001/ROADMAP.md), [IDEA-042 imagery](../projects/LAB-002/ROADMAP.md), [LAB-003](../projects/LAB-003/ROADMAP.md), [LAB-004](../projects/LAB-004/ROADMAP.md) and [LAB-005](../projects/LAB-005/ROADMAP.md). Existing IDEA, FRA, F01, BIT, RAD, NUM, CON, CE, ASI and ER identifiers retain their meanings. TESSERA still opens with N and O together after the LAB-001 handoff. Media, device and distribution questions begin with simulations. No device access or production adoption follows from registration.

## 01–20 · Signals, media and shared representations

Preserve the same byte sequence across representations. Record which gains come from prediction, from changing traversal or from a dependency the receiver already holds.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-01 | Reversible audio representation | Pilot | LAB-F01, IDEA-034E | Compare signed PCM prediction in both byte orders. Shift the pairing by one byte and preserve odd tails. |
| URO-02 | Arbitrary data through lossless audio codecs | Open | LAB-F01, URO-01 | Compare FLAC and WavPack with byte compression on identical ramps, shuffled words and noise. Count headers and verify the original bytes. |
| URO-03 | Image and spatial representations | Pilot | IDEA-042-AI, LAB-003 | Vary row width by one pixel. Compare filters with a one-dimensional predictor and charge the width and filter tags. |
| URO-04 | Arbitrary data as video | Pilot | LAB-003, IDEA-042H | Replace circular motion with exposed edges and scene cuts. Compare keyframes and fully priced motion vectors with ordinary deltas. |
| URO-05 | Harmonic and spectral deduplication | Pilot | F01-C, CON-05 | Compare phase-aligned templates with exact integer spectral coefficients. Vary period drift and count every correction. |
| URO-06 | Complex and hypercomplex representations | Related | NUM-01, NUM-05, NUM-07 | Compare paired integer coordinates with split-complex channels. Check parity and retain the sign of each rotation. |
| URO-07 | Alternative traversal and dimensional folding | Related | RAD-09, URO-41 | Hold the predictor fixed while changing axis order. Test non-square inputs with a partial final row. |
| URO-08 | Cross-domain mathematical equivalence | Related | FRA-01D, F01-AR, CE-01 | Compare two different expressions on every input in a fixed byte domain. Preserve a witness for each false match. |
| URO-09 | Universal transform dictionary | Related | FRA-01B, F01-O, BIT-07 | Freeze an operator dictionary, decode on a fresh installation and charge the first installation and version references. |
| URO-10 | Hardware-specific representation selection | Open | LAB-004, BIT-10, RA | Compare scalar and vector paths with conversion, transfer, short tails and a device-unavailable fallback. |
| URO-11 | Computation without canonical reconstruction | Related | CE-07, IDEA-042W | Query encoded runs against a full scan and an answer index. Include boundary reads and invalid entries. |
| URO-12 | Physical and unconventional storage media | Open | LAB-005, ER-06 | Simulate printed grids, light pulses and acoustic symbols. Vary dropouts, skew and synchronisation loss at fixed payload. |
| URO-13 | Cross-domain error correction | Pilot | LAB-003, ER-06 | Sweep burst length and alignment at equal redundancy. Score identified erasures separately from unlocated corruption. |
| URO-14 | Automatic representation discovery | Related | FRA-01K, BIT-13, ATHENA-META | Freeze search rules before an unseen family. Count rejected trials, false gains on shuffled controls and selection time. |
| URO-15 | Multi-objective representation optimisation | Related | F01-T, BIT-12, RA | Compare the smallest frame with the cheapest exact query and the lowest damage radius. Retain ties and unknown costs. |
| URO-16 | Recursive and mixed-domain representations | Related | FRA-01L, BIT-06 | Compare both orders of two transforms with either alone. Include composition tags, peak expansion and inverse workspace. |
| URO-17 | Representation-independent addressing | Open | IDEA-034L, FRA-01M | Resolve one content identity through two encodings. Reject substitutions with changed shape, units, mask or hidden values. |
| URO-18 | Exhaustive bounded-domain representation atlas | Related | FRA-01A, FRA-01C, FRA-01I | Cross-check every map in a fixed grammar after adding one primitive. Report new maps separately from shorter aliases. |
| URO-19 | Analogue versus digital representation efficiency | Open | LAB-004, RA | Hold simulated bandwidth, duration and noise fixed. Count recovered source bits after calibration, quantisation and error protection. |
| URO-20 | Emergent resilience through representation diversity | Pilot | LAB-004, ER-08 | Remove a shared decoder and then a common index. Compare diversity with independent replicas at matched total cost. |

## 21–40 · Geometry, topology and symmetry

A shape descriptor can locate a candidate. Exact reuse still requires a verified match and enough information to recover orientation, labels, coordinates and exceptions.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-21 | Universal geometric primitive atlas | Open | F01-O, IDEA-042L | Fit rectangles, discs and line segments on small masks. Charge the rasterisation rule and errors along the perimeter. |
| URO-22 | Exhaustive 8-bit hypercube analysis | Open | FRA-01F, BIT-04 | Enumerate 256 vertices and 1,024 undirected bit-flip edges. Compare shortest paths with the atlas operator graph. |
| URO-23 | Alternative byte-space geometries | Related | NUM-02, RAD-09 | Compare nearest neighbours under cyclic, Hamming and numerical distance. Measure held-out transition cost and ties. |
| URO-24 | Topological data analysis for compression | Open | F01-P, IDEA-042N | Compare component and hole counts with run length as selectors. Vary diagonal connectivity and count selector work. |
| URO-25 | Persistent homology as a deduplication fingerprint | Open | F01-AN, FRA-01G | Generate different shapes with matching persistence summaries. Count false candidates and the cost of exact verification. |
| URO-26 | Geometric equivalence and canonicalisation | Pilot | FRA-01D, FRA-01E | Test reflections, symmetric tiles with tied orientations and one-pixel changes. Compare with exact dictionary copies. |
| URO-27 | Boundary versus volume representation | Pilot | IDEA-042N, F01-P | Sweep perimeter at fixed area from rectangles to checkerboards. Measure where row spans lose to occupancy maps. |
| URO-28 | Higher-dimensional folding and unfolding | Related | LAB-003, URO-41 | Compare 2D and 4D layouts of the same samples with matched predictors. Charge padding, shape and inverse order. |
| URO-29 | Symmetry discovery and group-based compression | Related | FRA-01E, BIT-04 | Compare an orbit representative plus member rank with direct coding. Include objects invariant under several actions. |
| URO-30 | Fractal and recursive shape grammars | Open | F01-E, IDEA-042O | Replace repeated subtiles with bounded grammar rules. Add one changed leaf per level and price the edits. |
| URO-31 | Knot and braid representations | Open | LAB-F01, F01-P | Encode small crossing sequences as braid words. Compare literal crossings and charge every move needed to restore their order. |
| URO-32 | Manifold representation with exact residuals | Open | F01-D, F01-H | Fit coordinates on a curved strip. Add folds with overlapping projections and price the branch labels and corrections. |
| URO-33 | Spectral geometry and shape fingerprints | Open | F01-P, FRA-01G | Compare graph spectra with degree histograms for retrieval. Challenge them with distinct graphs sharing a spectrum. |
| URO-34 | Topological resilience and recovery | Related | F01-AN, ER-05 | Break a bridge between tiles. Score path survival, threshold answers and exact sample recovery separately. |
| URO-35 | Computational origami and geometric folding | Open | F01-D, IDEA-042-AH | Compare finite grid folds with mirror copies. Preserve crease position, layer order and every overlapped sample. |
| URO-36 | Tessellation and shared boundary deduplication | Open | IDEA-042-AA, ASI-04 | Share polygon arcs across adjacent tiles. Reverse one edge and price independent retrieval after losing a neighbour. |
| URO-37 | Topology-aware distributed information placement | Related | ER-01, ER-06 | Compare replica count with independent route placement. Simulate a common upstream outage and count recoverable objects. |
| URO-38 | Computation directly on geometric representations | Related | F01-AN, CE-07 | Compare area and connectivity on spans with flood fill. Include nested holes and diagonal contacts. |
| URO-39 | Automatic discovery of optimal information geometry | Open | F01-R, BIT-12 | Choose a metric on development blocks. Score missed neighbours and coding costs on a shifted query distribution. |
| URO-40 | Hybrid algebraic, geometric and topological representation | Open | F01-A, F01-P | Add geometry and connectivity separately to a surface predictor. Remove each term and check which exact answers change. |

## 41–60 · Dimensions, traversal and locality

Keep the values fixed when changing shape. When comparing models, charge the coordinate system, its inverse and any corrections needed to recover every source sample.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-41 | Exhaustive dimensional folding and unfolding | Pilot | LAB-003, RAD-10 | Enumerate all factor pairs for short blocks and check inverse traversal. Compare the bounded menu with a one-dimensional control. |
| URO-42 | Automatic optimal dimensionality discovery | Open | FRA-01K, LAB-003 | Predict the best rank from a prefix. Compare against exhaustive small layouts and record selection regret. |
| URO-43 | Hidden dimension and periodicity detection | Related | CON-08, URO-05 | Compare lag matching and period scans with direct prediction. Inject missing samples and equally strong harmonic peaks. |
| URO-44 | Reversible dimensional reduction | Related | LAB-003, F01-H | Compare low-rank factors with integer lifting. Preserve null-space components and test a single off-model sample. |
| URO-45 | Dimensional expansion for computational simplification | Open | F01-F, CE-06 | Lift a repeated polynomial query into extra coordinates. Count the number of calls needed to recover construction cost. |
| URO-46 | Adaptive regional dimensionality | Open | IDEA-034G, LAB-003 | Mix constant, sloping and irregular tiles. Compare local rank choices with one global rank after pricing the map. |
| URO-47 | Fractional and fractal dimensionality | Open | F01-E, F01-R | Compare box-count slopes with edge density for selecting a coder. Perturb grid origin and scale range. |
| URO-48 | Multiscale intrinsic dimension estimation | Open | LAB-003, F01-D | Estimate local dimension across scales on curves and sheets with known noise. Test stability at intersections. |
| URO-49 | Tensor network information representation | Open | LAB-003, F01-H | Compare tensor trains with dense and low-rank matrices. Reverse axis order and include core sizes and exact corrections. |
| URO-50 | Non-Euclidean information geometry | Open | F01-D, F01-P | Embed branching paths using hyperbolic and Euclidean coordinates. Charge precision, inverse labels and distance errors. |
| URO-51 | p-adic and ultrametric representation | Related | NUM-02, F01-AH | Repeat low-bit grouping at several residue-query shares. Include the cost of a second index for ordinary ranges. |
| URO-52 | Toroidal and cyclic information spaces | Related | CON-08, URO-04 | Move the wrap point in a cyclic signal. Contrast true periodic boundaries with unrelated endpoints. |
| URO-53 | Quotient-space deduplication | Related | FRA-01D, BIT-04 | Compare a class identifier plus a minimal witness with direct samples. Test aliases of unequal class sizes. |
| URO-54 | Subspace and manifold equivalence | Open | LAB-003, F01-Y | Rotate the basis of one exact subspace and perturb a second. Verify membership and recover original coordinates. |
| URO-55 | Automated space-filling curve selection | Related | RAD-09, ASI-08 | Compare raster, Morton and Hilbert traversal on strips, holes and squares. Vary page size and price the chosen layout. |
| URO-56 | Physical storage aligned with mathematical locality | Related | LAB-004, ASI-04 | Replay logical reads on virtual extents with 512- and 4,096-byte alignment. Report padding and read amplification separately. |
| URO-57 | Independent multidimensional recovery channels | Related | ER-02, ER-06 | Lose rows, columns and their shared metadata. Compare line summaries with independent parity under each fault. |
| URO-58 | Cross-dimensional computation and arbitrage | Open | CE-06, RA | Compare direct filtering with separable passes. Include layout conversion and verify boundaries and rounding after each pass. |
| URO-59 | Recursive and hierarchical dimensional representations | Open | FRA-01L, LAB-003 | Factor axis groups recursively. Bound depth and measure the dependency path for a single requested sample. |
| URO-60 | Universal dimensional transformation atlas | Open | FRA-01C, LAB-003 | Enumerate bounded reshape, transpose and reflection sequences. Collapse equal index maps only after full inverse checks. |

## 61–80 · Partitioning and deconvolution

Compare the complete description of a partition or a generating model with the unsplit input. An exact reconstruction proves that a description works. Several different sources can explain the same observation.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-61 | Entropy-aware adaptive partitioning | Pilot | IDEA-034G, IDEA-042-AH | Move a change point across fixed block boundaries. Include the split description and a stationary control with spurious splits. |
| URO-62 | Geometry and topology-aware partitioning | Open | F01-P, IDEA-042-AH | Compare connected components with rectangular splits on islands joined by a single pixel. Price the boundary labels. |
| URO-63 | Recursive mathematical partitioning | Open | FRA-01L, IDEA-042O | Compare bounded quadtree and binary splits with a flat partition. Charge internal nodes, leaf tags and empty branches. |
| URO-64 | Overlapping partitions and shared boundaries | Open | ASI-04, IDEA-042T | Vary the width of shared prediction margins. Compare duplication with references on isolated reads and missing neighbours. |
| URO-65 | Non-contiguous constituent-based partitioning | Open | F01-C, BIT-07 | Group distant blocks by motif. Compare local grouping after including the permutation and single-block retrieval cost. |
| URO-66 | Partition optimisation across transformed domains | Open | IDEA-042-AG, URO-61 | Compare splitting before and after differencing. Charge restart samples where a transform crosses the split. |
| URO-67 | Exact integer deconvolution | Pilot | LAB-F01, F01-H | Compare causal recovery with a plain predictor. Test altered boundary conditions and require exact forward recomposition. |
| URO-68 | Blind deconvolution for generative representation | Open | F01-A, URO-67 | Enumerate a small fixed bank of pulse shapes. Retain all tied explanations and price their seeds, offsets and residuals. |
| URO-69 | Sparse convolutional dictionaries | Open | IDEA-042L, IDEA-042M | Train a finite kernel bank on distinct traces. Compare impulse positions and amplitudes with literal copies on overlapping events. |
| URO-70 | Polynomial factorisation of arbitrary information | Open | LAB-F01, F01-B | On short integer sequences compare a declared menu of polynomial products with literals. Count sparse exponents, sign, length and unmatched tails. |
| URO-71 | Finite-field and modular deconvolution | Open | NUM-04, LAB-003 | Compare short causal filters over byte symbols with ordinary integer predictors. Separate field and wraparound semantics and reject ambiguous inverses. |
| URO-72 | Multidimensional kernel decomposition | Open | LAB-003, CE-06 | Compare a full 2D filter with two 1D passes. Change one coefficient and charge the exact correction and extra pass. |
| URO-73 | Graph and hypergraph deconvolution | Open | F01-P, F01-AO | Mix labelled vertex signals across neighbours and hyperedges. Exhibit distinct inputs with identical averages before claiming recovery. |
| URO-74 | Recursive convolutional representation | Open | FRA-01L, URO-67 | Compare two short filters with their combined filter. Bound intermediate widths and include stage-specific boundary samples. |
| URO-75 | Shared kernel discovery across datasets | Open | F01-C, IDEA-042S | Freeze a kernel on one domain and apply it to another. Charge the library once and measure when repeated references repay it. |
| URO-76 | Generalised information demixing | Related | LAB-003, URO-123 | Compare channel subtraction with a reversible two-step mix. Verify both inputs and measure any independent side channel. |
| URO-77 | Möbius inversion and constituent recovery | Open | F01-J, ER-02 | Recover counts from all subset totals on a tiny set. Remove one total and enumerate ambiguous completions. |
| URO-78 | Tomographic and projection-based representations | Related | ER-02, F01-AL | Find different grids with equal line sums. Add diagonal projections and compare remaining ambiguity with explicit corrections. |
| URO-79 | Joint partition, transform and codec optimisation | Open | IDEA-034G, IDEA-042R | Exhaustively score short segments, transforms and codecs against a greedy cascade. Measure search effort and encode all choices. |
| URO-80 | Recovery-aware overlapping mathematical structures | Open | IDEA-034M, ER-01 | Lose a shared boundary and then a complete partition. Compare reconstruction with independent checkpoints at equal overhead. |

## 81–100 · Absence, inversion and masks

Every complement needs an explicit universe and default. Keep known zero, invalid, unknown, deferred, erased and hidden samples distinct. A query may safely ignore a value that an archive still has to retain.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-81 | Absence as an information representation | Related | IDEA-042N, URO-82 | Encode occupancy on identical domains with different defaults. Reject decoding without the domain and default identity. |
| URO-82 | Adaptive positive/negative encoding | Pilot | IDEA-042O, RAD-08 | Sweep occupancy across half-full and compare explicit positions, runs and a bitmap. Include polarity and count fields. |
| URO-83 | Independent bit-plane inversion | Open | BIT-03, IDEA-034F | Compare one inversion flag per plane with a global flag. Test balanced random planes where the flags only add cost. |
| URO-84 | Semantic classification of missing information | Open | IDEA-034K, IDEA-042N | Round-trip valid zero, transparent colour, unknown, deferred and erased records. Check that counts and acquisition actions differ as specified. |
| URO-85 | Universal shared mask dictionary | Open | IDEA-042L, BIT-07 | Train masks on one scene set. Measure cold dictionary costs and false matches on translated coastlines and unrelated masks. |
| URO-86 | Procedural and mathematical mask generation | Open | F01-A, IDEA-042N | Compare exact grid predicates with run coding. Include edge ties, orientation, pixel-centre convention and exception coordinates. |
| URO-87 | Recursive and hierarchical masking | Open | FRA-01L, IDEA-042O | Compare a base mask and two exception levels with a single bitmap. Lose one exception layer and quantify uncertain cells. |
| URO-88 | Negative-space geometric compression | Related | IDEA-042N, URO-27 | Encode holes instead of occupied outlines. Include islands inside holes, bounding rectangles and a fully occupied case. |
| URO-89 | Complementary topology and graph encoding | Pilot | F01-P, RAD-08 | Compare missing and present edges across densities. Preserve isolated vertices and explicitly distinguish directed edges and loops. |
| URO-90 | Constructive/destructive information grammars | Open | F01-B, BIT-05 | Compare union, subtraction and intersection programs with literal masks. Reverse operand order to challenge invalid simplifications. |
| URO-91 | Constraint-based information representation | Related | F01-K, ER-07 | Enumerate tiny constrained grids. Require distinct outcomes for one solution, several solutions and contradiction. Count the work to decide. |
| URO-92 | Combinatorial encoding of exclusions | Related | RAD-08, F01-AH | Rank omitted positions at shared and variable weights. Compare with gap coding including counts, padding and reset points. |
| URO-93 | Deliberate omission and exact recovery | Related | IDEA-034M, ER-02 | Delete one identified row and its index in separate trials. Test independent recovery and preserve a failure witness. |
| URO-94 | Collective completeness across distributed devices | Related | ER-01, ER-06 | Enumerate surviving node subsets. Check source reconstruction from available fragments even when every object ID remains listed. |
| URO-95 | Mask propagation and computational elimination | Pilot | CE-03, F01-AP | Propagate a requested region through two neighbourhood operations. Include unselected inputs required at the boundary and compare with full evaluation. |
| URO-96 | Selective reconstruction without full decoding | Related | CE-07, IDEA-034I | Request disjoint windows and a boundary cell. Verify against full decode and include all prerequisite blocks and index reads. |
| URO-97 | Missing-information acquisition and synchronisation | Open | ASI-01, IDEA-042I | Reconcile expected and verified tile sets with gaps, duplicates and stale editions. Compare transmitted bytes against complete inventories. |
| URO-98 | Cross-dataset mask deduplication | Open | IDEA-042N, F01-C | Compare exact mask sharing with versioned differences. Change only the coordinate origin to test invalid reuse. |
| URO-99 | Inverse generative representations | Related | F01-H, CON-12 | Compare additions to an empty model with removals from a full model. Hold the correction code and generator costs fixed. |
| URO-100 | Joint optimisation of presence, absence and reconstruction | Open | F01-T, ER-04 | Vary the balance of explicit samples, exceptions and recovery equations. Compare first certain answers, full recovery and bytes. |

## 101–120 · Recursive residuals

The stopping decision depends on the full cost of describing and recovering the source. Retain the [negative FRX comparison](https://github.com/Geeboh/TADA-Labs/blob/adac688e469a72392f74f6f3a670677bfd282dd0/projects/FRA-01/evidence/residual-code-comparison-v1.md) as a control when considering further residual coding.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-101 | Recursive residual decomposition | Pilot | FRA-01L, IDEA-034E | Compare successive differences on polynomials, jumps and noise. Count seeds and depth even when the terminal residual vanishes. |
| URO-102 | Cross-domain residual transformation | Open | BIT-06, LAB-003 | Apply a spatial predictor then a spectral transform and reverse their order. Compare with each alone at identical precision. |
| URO-103 | Higher-order residual analysis | Related | BIT-13, URO-101 | Sweep difference order on unseen non-polynomial blocks. Compare falling residual magnitude with actual frame sizes. |
| URO-104 | Recursive model-parameter compression | Open | FRA-01L, F01-E | Code slowly drifting coefficients against prior parameters. Charge anchors and test random coefficients and isolated reads. |
| URO-105 | Residual representation trees | Open | IDEA-034J, FRA-01L | Split coarse and detail residuals independently. Compare a flat chain with a tree after charging all branch descriptors. |
| URO-106 | Shared residual dependency graphs | Open | F01-B, CE-05 | Merge identical residual branches across roots. Lose the most reused branch and compare damage with local copies. |
| URO-107 | Universal residual dictionaries | Open | BIT-07, IDEA-042M | Train on disjoint predictors and retain a raw fallback. Report first-use cost, lookup failures and size by source family. |
| URO-108 | Cross-project residual correlation | Open | FRA-01U, F01-AC | Compare identical predictors on unrelated generated sources. Shuffle timestamps and switch predictors to isolate algorithm-induced correlations. |
| URO-109 | Adaptive residual operator selection | Related | FRA-01O, RAD-02 | Compare XOR, signed subtraction and modular differences across carries. Include selector ties, per-block tags and raw escape. |
| URO-110 | Positive and negative residual separation | Open | RAD-02, IDEA-034E | Compare separate sign streams with ZigZag packing. Price the merge mask and test alternating signs and zeros. |
| URO-111 | Multidimensional residual cascades | Open | LAB-003, RAD-10 | Vary the order of spatial, spectral and temporal passes. Interrupt a pass and bound the affected tile group. |
| URO-112 | Precision-layer residual representation | Related | IDEA-034J, ER-04 | Compare partial bit planes with exact threshold bounds. Check uncertain prefixes and full restoration of exceptional values. |
| URO-113 | Masked and inverted residuals | Related | BIT-03, URO-82 | Test sparse positive and dense negative exception planes. Preserve hidden samples and price each plane’s polarity. |
| URO-114 | Residual-driven mathematical discovery | Related | FRA-01S, BIT-13 | Mine repeated misses on development data only. Freeze the new predictor, then score a fresh family and an unstructured control. |
| URO-115 | Residual archaeology and historical reanalysis | Open | FRA-01T, F01-AF | Replay a recorded failure under the original rule and a new rule. Preserve rejected cases and label reused fixtures as regression tests. |
| URO-116 | Automatic recursion stopping criteria | Pilot | RAD-15, FRA-01K | Compare greedy stopping with bounded exhaustive depth. Plant a costly intermediate layer leading to a smaller final description. |
| URO-117 | Recovery-aware residual dependency structures | Open | IDEA-034M, ER-05 | Erase a coarse anchor and a detail leaf separately. Measure recoverable queries, exact cells and restart overhead. |
| URO-118 | Computation directly on residual layers | Related | CE-07, URO-134 | Compute sums and thresholds on partial layers. Use uncertainty bounds for thresholds and compare each answer with full reconstruction. |
| URO-119 | Retroactive representation improvement | Related | FRA-01V, CE-08 | Separate evaluator replacement on unchanged bytes from re-encoding. Verify old readers and price migration, temporary space and rollback. |
| URO-120 | Universal recursive representation engine | Open | FRA-01L, F01-W | Compare a typed bounded evaluator with separate decoders. Reject cycles, unsupported versions, excess depth and excessive expansion. |

## 121–140 · Decomposition, blending, interleaving and operations on data

Specify the operands, arithmetic and independent inputs required to reconstruct each object. Compare the total cost with storing outputs directly. Reuse a verified operation only where its semantics match.

| Key | Approved study | Stage | Existing work | Next test or counterexample |
| --- | --- | --- | --- | --- |
| URO-121 | Operational representation of arbitrary information | Pilot | F01-C, IDEA-042I | Repeat the comparison with a missing, changed and independently available reference. Count the reference once per recovery group. |
| URO-122 | Recursive information decomposition | Related | FRA-01L, URO-101 | Separate shared terms and exceptions in successive stages. Compare the complete reconstruction path with direct block coding. |
| URO-123 | Reversible information blending | Pilot | LAB-003, IDEA-042G | Extend both channels to 16-bit boundary pairs. Exercise extreme differences, rounding ties, odd tails and intermediate overflow. |
| URO-124 | Adaptive multidimensional interleaving | Pilot | LAB-003, ASI-04 | Compare contiguous, alternating and blocked layouts before coding. Change stream lengths and price the inverse permutation. |
| URO-125 | Complementary dataset discovery | Related | BIT-04, URO-121 | Search a bounded set of offsets and complements. Check candidate matches on held-out pairs and charge reference selection. |
| URO-126 | Cross-dataset cancellation and factorisation | Related | F01-C, CE-03 | Cancel shared gradients on aligned tiles. Shift one tile and test seam differences and absolute values independently. |
| URO-127 | Universal operational information graph | Open | F01-B, CE-05 | Compare shared expression graphs with isolated trees. Account for fan-out, lost roots and the cost of updating one source. |
| URO-128 | Data representation through executable expressions | Related | CE-08, F01-W | Decode a fixed, versioned set of arithmetic instructions with a second evaluator. Reject unknown operations and out-of-range operands. |
| URO-129 | Automatic generative program synthesis | Related | FRA-01C, FRA-01S | Enumerate a fixed-depth grammar on development inputs. Challenge tied programs with cases where their outputs diverge. |
| URO-130 | Recursive optimisation of operations | Related | FRA-01H, CE-06 | Simplify nested operations until a fixed point or budget limit. Measure optimiser work and reject rewrite cycles. |
| URO-131 | Operational equivalence discovery | Related | FRA-01D, CE-01 | Compare full-domain maps with sampled agreement. Keep a distinguishing input for every rejected alias. |
| URO-132 | Equality saturation and mathematical rewriting | Related | F01-M, CE-02 | Bound the expression graph and compare greedy rewriting with saturation. Exercise clipping and rounded arithmetic as adverse controls. |
| URO-133 | Hardware-aware operational superoptimisation | Open | FRA-01J, BIT-10 | Rank equivalent sequences by instruction count, then measure on a named target. Include register pressure, conversion and cold startup. |
| URO-134 | Fused reconstruction and computation | Pilot | CE-06, F01-J | Compare fused aggregates with a materialised pass. Include masks, accumulator width and a query requiring repeated access. |
| URO-135 | Intermediate representation elimination | Related | CE-06, URO-134 | Compare streaming with caching for one and several consumers. Count recomputation and peak live bytes. |
| URO-136 | Operational blending for resilience | Related | ER-06, URO-13 | Compare parity placement under isolated and correlated losses. Require exact verified recovery or identify the unresolved fragments. |
| URO-137 | Joint compression, computation and recovery operators | Related | ER-02, F01-AL | Compare a shared aggregate with distinct query and parity records. Charge coverage gaps under multiple erasures. |
| URO-138 | Universal composable mathematical primitives | Related | FRA-01B, F01-O | Remove one primitive at a time and replay compatibility vectors. Measure loss of coverage, longer expressions and decoder footprint. |
| URO-139 | Lazy and selective information materialisation | Related | CE-04, ASI-01 | Trace repeated and cancelled requests through a dependency graph. Compare eager work with demand evaluation and cache invalidation. |
| URO-140 | Continuous optimisation of the universal information graph | Open | ATHENA-META, FRA-01V | Replay a sequence of edits and workload shifts. Compare a frozen graph with bounded revisions after migration, verification and rollback costs. |
