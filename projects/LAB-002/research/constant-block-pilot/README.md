# LAB-002 · IDEA-042 · TESSERA
## Is it worth separating constant blocks?

**Exploratory pilot · 23 December 2026 · IDEA-042O**

Start with a census of genuine masks and exact repeats. Keep constant-block coding as an optional candidate. In this small RGB sample, adding that choice saved 0.067–0.162% compared with choosing the smallest dense representation for each tile. The next test should use imagery with an explicit validity mask (IDEA-042N).

### What the sample contains

The TESSERA design pack v0.1 provides 20 primary EOX 2025 JPEG tiles at z13–14, 18 from the Hobart set and two other geographic probes. The z15 and z16 diagnostics are excluded. All 44 file checksums in the pack passed. Each selected JPEG matched its recorded size and SHA-256. The 20 original files total 240,397 bytes and have 20 distinct hashes. Each decodes to a 256 × 256 RGB image. None of the selected inputs supplies an explicit validity mask. No inference about missing data was made from colour, location or file size.

| Square block | Single-colour blocks | All blocks | Share |
| --- | ---: | ---: | ---: |
| 8 × 8 | 3,327 | 20,480 | 16.25% |
| 16 × 16 | 515 | 5,120 | 10.06% |
| 32 × 32 | 67 | 1,280 | 5.23% |
| 64 × 64 | 5 | 320 | 1.56% |
| Whole tile | 0 | 20 | 0% |

A block qualifies only if every channel of every pixel exactly matches its first pixel. Each block size partitions the same images. These counts overlap across sizes.

### What changed in storage

Each tile was encoded nine ways per level. The dense choices were a full raster and four block sizes. Each sparse choice used a one-bit-per-block map, one RGB triplet per single-colour block and dense rows for all remaining blocks. All methods used reversible horizontal differences modulo 256 within each row of each block. A full raster uses one 256 × 256 block. Every packet includes a one-byte mode tag and one checksummed Zstandard frame. The bitmap and colour data are inside the frame.

| Zstd level | Best dense per tile (B) | Best with sparse options (B) | Tiles improved | Saved (B) | Saved |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 2,037,265 | 2,033,965 | 5/20 | 3,300 | 0.162% |
| 9 | 1,958,049 | 1,956,444 | 4/20 | 1,605 | 0.082% |
| 19 | 1,768,115 | 1,766,930 | 5/20 | 1,185 | 0.067% |

These totals sum the smallest actual packets for each tile at each level. The search tried every candidate. Its CPU cost, memory, global indexing, provenance and recovery overhead are unmeasured. At a fixed 8 × 8 layout and level 9, the mask saved 3,941 of 2,077,550 bytes (0.190%). The plain row-wise raster used only 1,961,106 bytes at that same level, so fixed 8 × 8 sparse coding would have increased storage compared with that simpler option.

**Fidelity boundary.** All 540 packets restored every decoded RGB sample exactly. These packets cannot restore the original JPEG file bytes. They are also substantially larger than the supplied JPEGs. No archive savings, actual NoData-mask savings or statewide estimates follow from this test. The probe is a comparison of pixel layouts only. It processes a single pinned input. Its decoder is a test helper for packets it generated, with experimental framing and no protection for the external mode byte.

### Next experiment

1. **Measure valid coverage independently.** Inspect [Currie and Whitemark](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/main/modules/prepared-imagery/README.md) read-only. Record which source masks, NoData definitions and display alpha values actually occur. Measure uniformity, mask density, boundary shape and hidden RGB. Keep partial alpha and invalid-pixel bytes recoverable. Include fully valid controls.
2. **Measure reuse at scale.** Inventory the [retained EOX datasets](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/main/docs/adr/0020-retained-map-source-compatibility.md) separately by vintage and zoom. Count repeated payloads, distinct objects, constant blocks, bytes per category and any real masks. Preserve every address. The [blank_ocean status](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/main/modules/satellite-tiles/README.md#cache-verification) can come from a size heuristic. Water remains valid imagery.
3. **Compare like with like.** For exact pixels and masks, compare dense compression and exact deduplication against packed masks, runs, constant blocks and dense fallback. For exact source bytes, compare retained originals, deduplication, Zstandard and [JPEG XL reconstruction for eligible JPEGs](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/main/overhaul/docs/10-dot-research-handoff.md). Verify every object hash and coordinate. Account for the complete archive, including indexes, dictionaries, original-byte reconstruction data and recovery overhead. Measure single-tile latency, memory and damage isolation. Keep the simpler method when evidence shows no meaningful advantage.

### Reproduce

The original input remains separate. Use Python 3.12 and the unmodified TADA-Tessera-Design-Pack-v0.1.zip. The script verifies the archive digest, reads members in memory and writes JSON to standard output. Run the commands from the unpacked pilot directory with the original design pack beside the script.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v test_probe
.venv/bin/python probe.py TADA-Tessera-Design-Pack-v0.1.zip > replay.json
```

See results.json for the exact library versions, input hashes, pixel hashes, counts and every packet size. JPEG decoding can vary across library builds. Compare pixel hashes before comparing counts. Tests cover all nine layouts on five synthetic inputs, damaged checksums and an unknown tag. The archive contains no imagery.

Source credit from the original design pack: EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data 2025). The original sample notice identifies [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Preserve the source pack and its notices.
