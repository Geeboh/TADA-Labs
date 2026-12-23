# LAB-001 — Adaptive terrain predictor reference experiment

Owner-approved research reference from the TADA Idea Lab discussion on 23 December 2026. This directory contains the original standalone Python prototype and its exploratory benchmark results. The implementation and qualification plan is in the [OMP execution prompt](../../../../prompts/lab-001-adaptive-terrain-predictors.md).

## Reproduction

From the repository root with Python 3, NumPy, Matplotlib and zstandard available:

```sh
python3 -B projects/LAB-001/research/adaptive-terrain-predictors/tada_predictor_probe.py --full
```

The recorded environment was Python 3.12.16, NumPy 2.3.5, python-zstandard 0.25.0 (Zstandard 1.5.7). Matplotlib provides the bundled `jacksboro_fault_dem.npz` sample. The script uses the central 256 × 256 grid from that local sample and two deterministic synthetic 256 × 256 terrain controls. It also runs a separate 3 × 4 raw Float32 special-bit fixture. No source terrain file is included or downloaded. The optional `--gdal` cross-check additionally needs compatible GDAL Python bindings.

The CSV records all 280 combinations of fixture, transform and level, each reconstructed exactly. It records source-array SHA-256, compressed payload sizes including the BWT index, the matched P3 baseline, and the bit-exact result. The same 280 round trips and every recorded byte count were reproduced during repository preparation. The earlier local GDAL 3.10.3 check found explicit level 9 and the default produced identical payloads, and the direct P3 streaming frames matched the actual stored tile payloads for the three terrain controls.


## Separate local full-run verification

A later local `--full` rerun used CPython 3.12.3, Matplotlib 3.11.2, NumPy 2.5.4, python-zstandard 0.26.0 and libzstd 1.6.0. It reported 280 exact round trips. Against the CSV recorded with libzstd 1.5.7, 276/280 payload sizes matched. Four level-22 values differed: Jacksboro P3 65,336→65,321 B (-15); Jacksboro P3+vertical 58,457→58,455 B (-2); synthetic hills noise SD 0.0 P3 102,115→102,118 B (+3); same fixture 2D-words 54,878→54,913 B (+35). Full output is preserved under ignored `.runtime/diagnostics/pr7-full/attempt-02/`. This was an exactness smoke, not the Tasmanian benchmark; the original CSV and recorded environment remain unchanged.
## Limitations

- Jacksboro uses integer elevations cast exactly to Float32. The other hills are synthetic. These are separate from the five established Tasmanian DEM windows.
- Sizes are compressed sample payloads, excluding masks, container metadata, seek indexes, checksums and selection overhead other than the BWT primary index. No timing, memory, random-access or recovery qualification is claimed.
- All transforms are experimental. No codec, representation, production format or TADA integration has been selected.
- The prototype is a standalone reference. Extend the existing LAB-001 harness for the approved five-window benchmark rather than building a parallel production implementation.

## Original artefact integrity

- `tada_predictor_probe.py` SHA-256: `d953c05c779f9fe07de6dbb1dca9f5ff69eb64da00158b119895971b2c714372`
- `tada_predictor_results.csv` SHA-256: `91cc5e7edf0af64fdbe377a1df5bb1799958610d2b81e10c0171997216e3b8c0`
