# LAB-002 · Constant-block pilot evidence

**23 December 2026 · IDEA-042O · Exploratory, reproduced**

The [original pilot](research/constant-block-pilot/README.md) tested whether separating single-colour RGB blocks reduced storage. The [full JSON](research/constant-block-pilot/results.json) records each tile, source and pixel hashes, counts, versions, nine packet sizes per level and selected minima. The [prototype](research/constant-block-pilot/probe.py), [tests](research/constant-block-pilot/test_probe.py) and [dependency pins](research/constant-block-pilot/requirements.txt) are unchanged from the pilot package.

## Result

The 20 distinct EOX 2025 JPEG files totalled 240,397 bytes. Of the 20,480 decoded 8 × 8 blocks, 3,327 were exactly constant. No entire tile was constant. The sample contained 18 Hobart tiles and two other geographic probes at z13–14. The two overzoom probes were excluded.

| Zstandard level | Best dense per tile, summed (B) | Dense and sparse choices, summed (B) | Saved (B) | Relative saving | Tiles improved |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 3 | 2,037,265 | 2,033,965 | 3,300 | 0.162% | 5/20 |
| 9 | 1,958,049 | 1,956,444 | 1,605 | 0.082% | 4/20 |
| 19 | 1,768,115 | 1,766,930 | 1,185 | 0.067% | 5/20 |

The denominator is the sum of the smallest **dense RGB packets** per tile at each level. The comparison adds four sparse options to five dense options, including whole raster rows. Packet sizes include a mode byte and a checksummed Zstandard frame with the relevant mask and colours. No global index, recovery data or search cost is included. Trying every option yields a measured best case for these candidates. A practical selector remains to be tested.

All **540 decoded RGB comparisons** passed (20 tiles × 9 layouts × 3 levels). Even the smallest total above exceeds the original JPEG bytes. No original JPEG reconstruction, genuine validity-mask savings, statewide effect or full archive saving was established. Do not label this as completion of N or O.

The [historical JPEG XL observation](https://github.com/Geeboh/The-Adaptive-Disaster-Appliance/blob/511413a231ad800cd39e77800f1f1ba9fe6dc62b/overhaul/docs/10-dot-research-handoff.md) reported 12.9% for original JPEG reconstruction against 1.9% for Zstandard. It concerns a different preservation contract. Reconcile the recipe, actual source hashes, denominator and index before claiming a reproduction.

## Provenance

| Item | SHA-256 |
| --- | --- |
| LAB-002-TESSERA-Pilot.zip, the five imported files | `17da5fd79e65a1ae551bdb9c5f63dc662db99b85d6dce7146c9951f500cb4957` |
| TADA-Tessera-Design-Pack-v0.1.zip, external input, 1,427,788 bytes | `0d29c0e9d7133caa11497d23b31543ddaf15d92deec9de7bb9e821ab19abcf00` |
| results.json, original and reproduced | `76be9e4dd2f419c695d3ea065e5a176affed51ca9f6052760ae772285ee8e53f` |

The probe checked all 44 design-pack checksums and each selected JPEG's length and digest. The replay environment used Python 3.12.16, Pillow 13.0.0, libjpeg-turbo 3.2.0, NumPy 2.3.5, python-zstandard 0.25.0 and libzstd 1.5.7. A separate replay reproduced the JSON byte for byte. Decoder builds can change RGB output. Compare image hashes and library versions before interpreting any deltas.

Source credit from the design pack is EOxCloudless by [EOX IT Services GmbH](https://cloudless.eox.at), containing modified Copernicus Sentinel data 2025. Retain the pack's licence and attribution notices ([CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)). The imagery and source archive remain external.

## Verify from the repository root

The first command checks only the archived files, counts and arithmetic. It uses the Python standard library and needs no imagery.

```sh
python3 -B -m unittest discover -s projects/LAB-002 -v
```

For the synthetic tests and optional image replay, use an isolated Python environment with the recorded versions. Reuse a compatible Lab interpreter if available. Otherwise provision the following environment once under the ignored runtime directory. Leave LAB-001 dependencies alone.

```sh
pilot=projects/LAB-002/research/constant-block-pilot
out=.runtime/lab-002
python3.12 -m venv "$out/venv"
py="$out/venv/bin/python"
"$py" -m pip install -r "$pilot/requirements.txt"
"$py" -B -m unittest discover -s "$pilot" -v
```

For the original replay only, point `LAB002_DESIGN_PACK` at the existing unmodified ZIP using an absolute path. Do not place the pack in tracked source. Run in the same shell. The commands below assume a stable input and GNU tools. Keep the local source receipts private.

```sh
(
  set -eu
  : "${LAB002_DESIGN_PACK:?Set LAB002_DESIGN_PACK to the original design pack}"
  run=$(mktemp -d "$out/replay.XXXXXXXX")
  record_input() {
    stat -Lc '%n %s' "$LAB002_DESIGN_PACK"
    sha256sum "$LAB002_DESIGN_PACK"
  }
  record_input > "$run/input.before"
  status=0
  "$py" -B "$pilot/probe.py" "$LAB002_DESIGN_PACK" > "$run/replay.json" || status=$?
  record_input > "$run/input.after"
  cmp "$run/input.before" "$run/input.after"
  test "$status" -eq 0
  cmp "$pilot/results.json" "$run/replay.json"
  sha256sum "$run/replay.json"
)
```

An absent design pack leaves historical replay pending. A mismatched digest invalidates that input. Preserve existing evidence, investigate the mismatch and continue independent N/O work on verified sources or clearly labelled synthetic fixtures.

## Failure and recovery evidence

Both original test methods passed. Five synthetic patterns exercised nine layouts, including all-constant and fully dense cases. The tests rejected damaged frame checksums and an unknown mode. The external mode byte is outside the checksum. A change to another valid mode may cause silent misinterpretation. The next prototype must protect all decoding metadata, validate lengths and resource limits before allocation and isolate a bad tile. No archive-level recovery experiment has run.

[Return to the roadmap](ROADMAP.md) · [Continue with OMP](../../prompts/lab-002-tessera.md)
