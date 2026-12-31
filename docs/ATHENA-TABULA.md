# TABULA — Mathematically Derivable and Self-Reconstructing Storage

**Status: proposed; owner decision pending ([#104](https://github.com/Geeboh/TADA-Labs/issues/104)).** Coordination within LAB-004 and ATHENA-RESEARCH, not a new lab, IDEA number or scheduler root. This candidate authorises no research intake, installation, deployment, physical-device access, parent data writes, production storage replacement or TADA release-scope change.

## Decision in plain English

Can a known storage geometry replace a lookup table, while retaining enough information to verify, locate and recover blocks after damage? TABULA measures the minimum *total* information cost (including the recovery information and assumptions) rather than declaring metadata unnecessary. The inspiration is [ASCII Tweezers, Understanding FAT16](https://fat16.asciitweezers.com/): the author uses a tiny interactive volume to expose the relation between boot metadata, allocation tables and data clusters. This is an original synthetic model, not FAT16, a filesystem driver, or a copy of its interface. No upstream code or artifact was executed.

## Reconciliation (main audit fc0ab5e8ce46fe374966d1a9500016c49b4367e5)

| Existing owner | TABULA contribution / avoid duplication |
| --- | --- |
| LAB-004 ASI-04–07 ([register](ATHENA-NEXT-PHASE.md)) | Owns geometry, known-layout archives, virtual devices and recovery; TABULA adds explicit allocation-table ablation and equal-layout controls. |
| LAB-F01 / FRA-01 ([representation](ATHENA-REPRESENTATION.md)) | Reuse rank/address geometry, RAD-09, NUM-13 and BIT-08; do not duplicate mathematical atlas or general compressor. |
| STRATUM | Virtual/raw storage alternatives; TABULA evaluates a logical layout inside a disposable image before any device question. No STRATUM entry found in main or default-branch search; reconcile authoritative branch/issue before scheduler activation. |
| POLYMORPH IDEA-059D/E/G/L/M ([programme](IDEA-059-POLYMORPH.md)) | Reuse verified manifests, selective range and portable readers; distinguish address reconstruction from shared-payload multi-view reconstruction. |
| CE-04/06/08 | Test elimination of per-item address lookup under fixed geometry, not blanket computing savings. |
| ER-01–08 | Compare independent labels with central table, verified partial access, missing/unknown-corrupt blocks and equal-cost redundancy in later work. |
| LAB-003 / Adaptive Mathematical Geometry | Transfer independently addressable progressive blocks; keep fidelity and seam verification separate. |

## Proposed work packages

| ID | Question | Baseline / falsification |
| --- | --- | --- |
| TABULA-01 | Derivable allocation | Same physical permutation with explicit map vs fixed formula; collisions, geometry changes, sparse IDs, insert/delete churn. |
| TABULA-02 | Minimum metadata | Price manifests, hashes, table, tags, parity, code/profile, alignment and slack; compare extent/rank/bitmap representations and size sweeps. |
| TABULA-03 | Self-reconstructing layout | Local ID + trusted block digest against central map, swapped slots, unknown/missing metadata, duplicate IDs; refuse ambiguous or unauthenticated results. |
| TABULA-04 | Progressive recovery | First verified use and fraction recovered after partial availability; XOR single-erasure control, fixed-cost replication/RS and correlated burst loss next. |
| TABULA-05 | Interactive bounded discovery | Original offline browser model and independently replayed evidence; expose negative outcomes, assumptions, cost and failure radius. |
| TABULA-06 | Mutation and durable recovery | Future file-backed fixtures only; compare append, free-list, extent and copy-on-write; crash/torn writes, stale epochs, atomic commits, bounded scans and lifecycle. |
| TABULA-07 | Recipient qualification | Independently replay matched workload and fault model per project, including failure cases; no external adoption. |

## Initial runnable evidence (development fixtures)

`research/tabula/pilot.py` compares four modes with identical 16×64-byte payloads, a fixed permutation p=(5i+3) mod 16, 4 deterministic seeds, and an independently retained trusted profile/manifest (9-byte header + 32 bytes per logical block). All output is SHA-256 checked, including reconstructed bytes. The table mode has the same arrangement as formula, but is deliberately generic; it does not know the formula. Labels allow scanning slots and validating their claimed identities. XOR across all data slots handles exactly one missing or rejected block, not two. The manifest is external trusted input, not authenticated by this experiment, and its loss is outside the positive results. SHA-256 checks are not signatures. No raw devices, external data, writes beside shared sources, service locks or scheduler changes.

| Mode | Total bytes | Lost table | One data erasure | Two data erasures | Swap two data slots |
| --- | ---: | ---: | ---: | ---: | ---: |
| Explicit map | 1561 | 0/16 | 15/16 | 14/16 | 14/16 |
| Formula | 1545 | 16/16 | 15/16 | 14/16 | 14/16 |
| Local labels | 1561 | 16/16 | 15/16 | 14/16 | 16/16 |
| Local labels + XOR | 1625 | 16/16 | 16/16 | 14/16 | 16/16 |

Per mode: 64 single-data erasures, 480 double-data erasures, 64 single-data corruptions, 4 swaps, 4 lost-map cases and four complete streaming prefix traces. XOR recovers every tested single erasure/corruption; corrupt parity plus one data erasure retains only 15 verified blocks. The formula saves 16 bytes (1.0% of fully priced table-mode artifact) only because fixed geometry is a shared code contract. Labels do not reduce bytes versus the explicit map. Adding parity costs 64 bytes and cannot repair two arbitrary losses. The model neither compares equal redundancy budgets nor prices decoder deployment, allocator mutations, filesystem headers, physical I/O, energy or actual latency. These are retained adverse/unmeasured outcomes, not reasons to silently select the winner.

### Reproduce locally

```sh
cd research/tabula
python3 -B -m unittest -v
python3 -B pilot.py | cmp - evidence.json
```

The separate test oracle uses the inverse permutation and enumerates expected survivor sets for a fresh seed, checks malformed manifests/maps, bad labels and corrupted parity. It is independently expressed code, not independent reviewer approval. The evidence is deterministic; no timing/throughput claim. [Interactive model](athena-library/TABULA.html) is illustrative, not a browser implementation of SHA-256 recovery. The visual-model DOM-stub test exercises eight interactive state assertions (run `node research/tabula/test_visual.cjs` from the repository root); actual Chromium launch failed because the binary was unavailable. Browser layout and independent exact-head review remain gates.

## Proposed next-stage execution and safeguarding

Only after owner approval: reconcile STRATUM with the authoritative register; integrate bounded topics via existing ATHENA-RESEARCH next-phase mechanism, existing slot budget, priority, ABBA arms, resource limits and claim/replay authority. Freeze workload, geometry, source hashes, fault distributions and evaluation metrics before comparisons. Use fresh held-out families (variable lengths, sparse and dense geometry, shuffle, insert/delete, sizes), matched total-capacity redundancy and measured logical reads, first verified time, CPU/wall/RSS, plus actual physical I/O/energy only if independently measured. Record all trials, negative results, rejected models, uncertainty, counterexamples, source identities and costs. No new queue, storage backend, destructive command or production change. Existing GitGuard, STD-KTR-01, STD-BDL-01, STD-MFE-01, STD-CSE-01, STD-POC-01, STD-ORS-01 and lifecycle gates remain mandatory. No auto-execution of proposed research. Independent review of exact head and reproducible CI must precede merge/admission.

## STD-KTR-01 — transfer across every project

| Recipient | Candidate transfer / independent falsification |
| --- | --- |
| PHOENIX | Vault adapter block-level identity; manifest loss, version mismatch, corrupted labels, reordering, incomplete dependency DAG; preserve representation independence and qualified install/recovery. |
| TADA | Frozen offline tiles/chunks logical geometry; sparse, edge and variable-size inputs; no release scope expansion. |
| LAB-001/002/003, FRA-01/LAB-F01, URO | Verify mask and numerical identity, offsets and progressive fidelity; cost rank/select and residuals. |
| LAB-004, STRATUM, POLYMORPH | Compare existing range indexes, actual access amplification, paid redundancy, durability and mutation. |
| ARGUS, SISYPHUS, MAKARA | Read-only synthetic recovery; device geometry changes, correlated loss and unavailable decoder. |
| ATHENA, WEAVE, SCRIBE, VIGIL, SPECTRE and all other projects | Screen fit against source/receiver semantics, known-geometry assumptions, exact identity and resource/fault contract; preserve both positive and adverse transfer records or document no match. |

Record per recipient source commit, fixture/evidence digest, conditional domain, baseline, faults and negatives, independent local replay, reviewer and admission decision. No cross-repository edits or claims of recipient qualification are authorised. Follow-up gates: owner acceptance of programme, independent review of experiment and evidence, separate scheduler admission, then recipient-specific qualification.
