# OMP execution prompt · LAB-002 / IDEA-042 · TESSERA

Work in the canonical **Geeboh/TADA-Labs** repository. The owner approved the full 42-item research programme covering IDEA-042A–Z and IDEA-042-AA–AP on 23 December 2026. Preserve LAB-001 as the first project. **After LAB-001, start IDEA-042N (Mask-aware compression) and IDEA-042O (Sparse and constant-block representation) together.** Deliver working Lab code, tests, raw measurements, evidence and a decision. Continue through the first bounded benchmark and review. A plan alone is insufficient.

## 1. Establish the handoff

1. Inspect the current owner instruction, repository identity, origin, branch, status, worktrees, open and merged PRs and active session. Read [AGENTS.md](../AGENTS.md), [README](../README.md), the [Lab Charter](../CHARTER.md) and [registry](../docs/PROJECT-REGISTRY.md). Check the [LAB-001 roadmap](../projects/LAB-001/ROADMAP.md), [evidence](../projects/LAB-001/BENCHMARK-EVIDENCE.md) and latest handoff. Preserve any outstanding terrain work, including the adaptive predictor, BWT/MTF and Zstandard comparisons where applicable.
2. If LAB-001 is still active, keep this prompt queued. Continue its existing authorised objective if you own that session. Otherwise report the exact active work and resume point without starting a competing writer. A blocked trial, old PR merge or clean tree does not establish completion. Use the recorded LAB-001 disposition or explicit owner handoff. Do not require production admission to finish a Lab project.
3. On handoff, read the [LAB-002 charter](../projects/LAB-002/CHARTER.md), [full roadmap](../projects/LAB-002/ROADMAP.md), [benchmark evidence](../projects/LAB-002/BENCHMARK-EVIDENCE.md) and [pilot](../projects/LAB-002/research/constant-block-pilot/README.md). Locate the corresponding files in the live tree or reviewed import PR before creating anything. Preserve all 42 IDs, existing status and earlier experiments. This is also the home of the previous exact payload deduplication and TESSERA research priority. Avoid duplicate projects or branches.
4. Before branch, commit, push or PR actions, verify both commands return `true` on this host.

   ```sh
   NO_COLOR=1 omp config get bash.enabled
   NO_COLOR=1 omp config get bash.gitGuard
   ```

   Keep GitGuard enabled and respect protected transitions. Use the existing canonical checkout and a bounded temporary worktree only if necessary. Preserve local changes and other sessions. No forced updates, resets, global config changes, parent launchers or guard workarounds. Keep one integration writer. Use up to four workers if useful, including an independent reviewer.
5. Stay inside TADA-Labs. Parent TADA, data stores and source archives are strictly read-only. Do not alter TADA, publish imagery, deploy, change release scope, acquire statewide data, or build a production service. Record licensing and provenance throughout. Use ignored Lab-owned storage for local paths, fixtures, caches, reports and temporary files. Do not commit source imagery, raw databases, credentials or machine paths.

## 2. Reproduce the control

From the Labs root, run the offline evidence checks before editing.

```sh
python3 -B -m unittest discover -s projects/LAB-002 -v
```

Follow the [replay instructions](../projects/LAB-002/BENCHMARK-EVIDENCE.md) for the separate dependency pins, synthetic tests and optional design pack. Use a compatible isolated interpreter. Never change LAB-001's environment to match a historical pilot. Keep all five imported pilot files immutable and put new work outside that directory.

- The control uses 20 EOX 2025 JPEGs, z13–14, 240,397 source bytes, 540 RGB comparisons. The 8 × 8 census found 3,327 of 20,480 blocks constant. With sparse choices the improvements over the best dense packets per tile were 3,300, 1,605 and 1,185 bytes at Zstandard levels 3, 9 and 19.
- If `LAB002_DESIGN_PACK` is available, verify the recorded hash and all manifest entries and compare the replay JSON. Explain differences in versions, input identities, RGB hashes, counts or packet sizes. Do not replace historical results. If the pack is absent, mark replay unavailable and continue independent work.
- This is an RGB constant-block control only. Real NoData, alpha fidelity, original-file recovery and whole-database recovery require separate tests. Reproduce the external mode-tag weakness in a new regression test. Protect mode and all lengths as well as the payload in new experiments.

## 3. Census before choosing an encoder

Create a bounded, resumable, local-only inventory under `projects/LAB-002/` with outputs under `.runtime/lab-002/`. Use explicit operator-supplied paths or existing read-only source discovery. Validate inputs before reading. Set and record safe limits on bytes, tiles, memory, elapsed time, concurrency and scratch space from observed resources. Record source identity, size and digest before and after access, including failure paths. Abort the affected run on unexpected changes and never repair or restore the source.

Use only stable read-only sources. Do not open a live writer's SQLite database in immutable mode. Require a verified frozen snapshot without pending WAL or journal state before immutable read-only access. Reject ambiguous inputs. Avoid source locks, checkpoints, metadata writes, caches, GDAL auxiliary files, overviews and sidecars. Never hold up a parent process. Keep paths private and use portable source IDs in committed evidence.

| Source if available | First measurements |
| --- | --- |
| [EOX 2016 JPEG and 2021 PNG stores](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/511413a231ad800cd39e77800f1f1ba9fe6dc62b/docs/adr/0020-retained-map-source-compatibility.md) | Inventory each vintage independently. The historical reference is 102,755 addresses per store at z0–14. Verify actual coverage, TMS/XYZ mapping, statuses, source format, transformations and counts. |
| [Currie and Whitemark imagery](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/511413a231ad800cd39e77800f1f1ba9fe6dc62b/modules/prepared-imagery/README.md) | Inspect source GeoTIFF validity, NoData, transform and band semantics. Measure generated display alpha separately, including partial coverage and hidden colours. |
| EOX 2025 design pack | Pinned, small historical replay only. Keep overzoom diagnostics outside the primary sample. |
| Deterministic synthetic fixtures | Exercise missing mask morphologies and edge cases. Keep results separate from observed source data. |

Start with representative, deterministic samples of urban Hobart, highlands, forest, coast, Bruny, King and Flinders Islands, valid offshore water and source boundaries across available zooms. Record keys, selection seed and coverage denominator. Respect source budgets. Expand only with bounded resource evidence. A sample cannot establish statewide savings.

Preserve mappings from source edition and coordinate to status, length and digest. Confirm bytes before sharing a digest match. Count exact object duplicates, repeated decoded rasters, constant blocks, valid pixels, invalid pixels, alpha levels, run lengths, boundary complexity, repeated colours and entropy separately, by count and bytes. Account for index, page and slack bytes independently. The [blank_ocean flag](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/511413a231ad800cd39e77800f1f1ba9fe6dc62b/modules/satellite-tiles/README.md#cache-verification), colour, file size or a coastline cannot establish equality or NoData. Preserve valid ocean, normalized fills and missing records distinctly.

## 4. Implement N and O together

Write failing tests first. Implement a small deterministic reference encoder and independent decoder with a common measurement harness. Reuse compatible LAB-001 machinery where it reduces duplication. Keep geometry, band order, data type, mask origin, alpha semantics, version, mode, counts, lengths, integrity and recovery boundaries explicit. Reject malformed or oversized records before allocation. Preserve every original sample, including values beneath an invalid mask or zero alpha. If invalid values are constant, demonstrate it before exploiting that property.

1. **Control.** Compare unchanged source objects and exact payload deduplication. For decoded images include ordinary dense row and blocked storage with and without a reversible predictor, tuned PNG where applicable and Zstandard with identical sample and mask semantics. Include the whole-tile raster even when testing smaller blocks.
2. **N.** Compare an explicit uncompressed validity plane, bit packing, run-length encoding, compressed bitmaps and spatial masks. Measure validity and alpha independently. Preserve multi-level alpha exactly. Include all-valid and all-invalid modes. Do not infer invalidity from uniformity.
3. **O.** Compare single-colour fills, default value plus sparse exceptions, shared palettes, runs and quadtree partitions. Include 8, 16, 32 and 64 pixel squares, a whole-tile control, partial edge blocks and a raw or dense fallback. Keep a complete address map when objects are shared.
4. **Interaction.** Benchmark matched dense, N-only, O-only and combined N+O variants using the same input, block order, hardware, compression settings and fidelity. Start with levels 3, 9 and 19 for continuity. Charge mode, bitmap, residuals, hidden values, palette, lengths, checksums, index, shared references and fallback. Compare the smallest packet found by exhaustive search with the result and CPU cost of a practical selection rule. Record where dense wins.
5. **Original bytes.** Use the unique JPEGs after exact deduplication for raw, grouped Zstandard and reversible JPEG XL reconstruction where supported. Reconcile the historical [12.9% versus 1.9% observation](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/511413a231ad800cd39e77800f1f1ba9fe6dc62b/overhaul/docs/10-dot-research-handoff.md) against the same objects and denominator before claiming a reproduction. Keep every unsupported or larger object raw. Do not substitute pixel re-encoding. Report unsupported codecs and continue the other comparisons.

Test all-valid, all-invalid, valid black and valid uniform water, one exception, gradients, random noise, clustered holes, thin coastlines, checkerboards, partial alpha, distinct hidden colours, disjoint per-band masks, odd extents, empty input, duplicate payloads under distinct keys and incorrect status or coordinate mappings. Generate masks of equal density but different geometry to expose where runs or trees help.

## 5. Measure and decide

- For pixel trials require exact samples, masks, alpha, dimensions, channels, grid and spatial metadata. For archive trials restore every original object byte for byte and verify length, hash, keys, status and provenance. Verify whole-file identity independently before claiming MBTiles reconstruction. Never rank incompatible contracts as substitutes.
- Record total stored bytes by component, bytes per tile and pixel, per-source distributions, wall and CPU time, encode/decode throughput, peak memory, cold and warm random-tile latency, read amplification, update bytes and recovery costs. Record trial counts, order, versions, resources, seeds, cache state and timing boundaries. Repeat timed measurements and include spread. Distinguish observed, modelled, unavailable and synthetic metrics. Include all overhead and failures in the denominator. Report absolute bytes and ratios against the best eligible baseline.
- Corrupt a valid mode into another valid mode, truncate payloads, damage masks, swap coordinates, remove a shared object and interrupt a Lab-only write. Check bounded failure, independent reads of unaffected tiles, loss reporting, safe restart, identical resumed outputs and rollback. Never inject damage into source data.
- Add reproducible offline tests, a runnable benchmark command and a portable machine-readable report with source identities and raw per-case results. Update [evidence](../projects/LAB-002/BENCHMARK-EVIDENCE.md), [roadmap](../projects/LAB-002/ROADMAP.md), charter decision log and registry to reflect measured progress. Keep unsupported claims pending. If no real masks exist, finish the synthetic and available source tests and leave real-mask qualification open. Record the exact missing fixture. Do not fabricate a substitute or claim completion.
- Decide separately for N and O which cases merit further work, dense fallback, deferral or rejection. Report break-even behaviour and negative findings. A small pilot saving is no adoption threshold. After this first review, the approved sequence is D, R, E, P. Keep the full A–Z and AA–AP register. Separate later work into reviewable increments.

### Later increments · IDEA-042-AA–AP

Keep this extension out of the initial N/O benchmark. Follow the [seam-aware roadmap](../projects/LAB-002/ROADMAP.md) after the initial N/O, D, R, E and P sequence. Preserve the N/O controls and historical RGB pilot. The pilot supplies no seam-aware measurements.

1. **AA–AC.** Start with energy-guided quantisation on labelled display copies only. Record the source grid, codec, settings and task tolerances before running. Compare uniform QP, the native adaptive encoder and seam-energy bias for QP or trellis selection at matched total bytes. Retain the originals. Never remove seams, move pixels or change geographic alignment.
2. **AD–AF, AJ–AL.** Compare structural guidance alone with semantic and optional OSM guidance. Include stale, absent and misaligned maps, different zooms and dates, and low-contrast critical features. Missing map data must never imply low importance. Measure task failures on independent references, including omitted road segments, broken crossings, position errors and false changes. Report worst regions along with rate, distortion and all guidance costs. Reject violations of declared task limits.
3. **AG–AI.** In a separate lossless experiment, steer only reversible transforms, partitions and predictors. Preserve all scientific samples, masks, metadata and source bytes required by the chosen contract. Test deterministic decoding and damaged or missing side information. Never count lossy display savings toward an archive result.
4. **AM–AP.** Test progressive retrieval and selective protection against equal-budget controls. Verify complete fallback coverage and bounded damage. Document the NEXUS importance field and TESSERA bit-allocation views as Lab work only. Show unknowns, regressions and measured costs separately. Record results and a disposition for each tested ID.

## 6. Verify and hand off

Run new tests, the historical tests and relevant existing regressions with their own compatible interpreters. Check source identities again, inspect the complete diff and ensure no datasets or local paths entered Git. Prepare a scoped, reviewable PR. Obtain independent review of the exact head, verify all required checks and resolve material defects. Merge only under verified Labs authority and guard settings. If merged, verify the resulting tree and repeat smoke tests. Never bypass a refusal or treat absent checks as a passing CI run.

Report the actual branch, head, PR, test counts, fidelity failures, missing inputs, complete-byte comparison, timing and recovery limits, N/O dispositions and next reproducible command. Distinguish work queued behind LAB-001, completed experiments with qualification outstanding, and verified results. Keep everything recoverable after interruption.
