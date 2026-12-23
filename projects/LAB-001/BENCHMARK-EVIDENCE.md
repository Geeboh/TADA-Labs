# LAB-001 benchmark evidence

## Current checkpoint — IDEA-034A
**Verified:** Read-only remote DEM probe of existing TADA code reference `https://data.source.coop/alexgleith/tasmania-dem-2m/Tasmania_Statewide_2m_DEM_14-08-2021.tif` (2021 source; no download or writes). GDAL 3.13.3; GTiff/COG, LZW; 457618×284791; EPSG:28355; 2 m; Float32; 512×512 blocks; 10 overviews; nodata -3.4028230607370965e+38; no scale, offset or unit. Earlier 64×64 Currie `[130718,56262,64,64]` range 20.0481–38.6696 and Whitemark `[308596,64680,64,64]` range 2.8810–4.8386; neither had nodata or special values.
**Source identity:** HEAD matched ETag `"5a34ece2ace7a74a7f0bf4c8a868acc3-5672"`, Last-Modified `Wed, 29 Nov 2023 03:50:05 GMT`, Content-Length 95158170064. No full-object hash or full-source scan.
**Provider version (TADA ADR-0023, not official metadata):** `Tz0TsEXsJ9Sf3lnP0F_eIN9mens6Zk4Q`. Official metadata [record](https://www.thelist.tas.gov.au/app/content/data/geo-meta-data-record?detailRecordUID=71619d6d-bb60-490c-a461-504e2b37e2f3): *Tasmania 2 metre Digital Elevation Model*; created/published/revised 24-11-2021; dataset created/completed 14-08-2021; Tasmania incl. King and Flinders, excludes Macquarie; EPSG:28355, AHD, 2 m grid. AHD is provider's stated vertical datum; vertical transformation accuracy has not been independently verified. Provider reports 65% LiDAR; rest 10 m contours, spot heights and water levels; outside LiDAR, source resolution 10 m. Provider reports 94% 3,288 suitable control-point comparisons within 0.5 m vertical; remaining 6% includes up 11.8 m differences and partly unsuitable marks; not per-pixel qualification. Float32/2 m grid does not imply uniform source detail. Raster unit tag empty; TADA manifest labels metres. Licence: CC BY 3.0 AU; attribution: &#84;he LIST ©State &#111;&#102; Tasmania.
**Historical PR #2 baseline (merged commit `e8a32cd828f2fdfe645942207b51b0697eb5e497`) — five-window trial status:** `completed_unqualified` (exit 2); 20 encoding-verified exact, 15 exact-config-unverified, 0 unsupported. 12 derived checks exact, none unverified. All outputs byte exact; one trial per candidate/window; HEAD stable. Increment 2 uses three trials per candidate/window; measurements are method-distinct from this historical baseline. CPU 7.749427703 s measured during `main` benchmark interval (excludes Python imports and JSON serialization); peak RSS 211,280 KiB is process-lifetime high-water. Both aggregate, not per-codec. Per-codec memory, cold/warm cache and energy unmeasured; remote cache unknown. Source block bytes not measured. No winner. IDEA-034K remains partial: no contours, hydrology, drainage or routing tests.
**Synthetic codec edge tests:** `cd projects/LAB-001 && python3 -m unittest -v` — 3 tests passed. Covered Float32 special bits (+/-0, NaN/Inf, subnormal/extremes), Int32 limits, nodata mask, scale/offset/unit, grid/CRS, output codec/predictor metadata, and no-sidecar assertions. Synthetic coverage only; separate from real-data qualification.
**Window inventory:** Core `[130560,55808,512,512]`, nodata=0; Currie boundary `[130110,55654,1280,1280]`, valid=1,397,904/nodata=240,496; Whitemark `[307988,64072,1280,1280]`, valid=1,041,176/nodata=597,224; Kunanyi `[274292,217988,1280,1280]`, center `[147.236,-42.897]`, Float32, valid=1,638,400/nodata=0, range 518.6543–1270.0449 m (751.3906 m relief), no NaN/Inf; Hobart `[278018,217173,1280,1280]`, selected from TADA routing point `[147.3272,-42.8821]` solely to sample the statewide DEM (not route evidence or DSM), Float32, valid=1,638,400/nodata=0, numeric range -27.4619–133.3359, no NaN/Inf. Observed transform: EPSG:28355 `[526720.478479885,5252225.743666746]`; pixel center `[278658.9383740426,217813.5781666278]`; window starts 640 px from center.
Hobart probe transform (traditional GIS axis order): EPSG:28355 [526720.478479885,5252225.743666746]; pixel center [278658.9383740426,217813.5781666278]; 1280 window starts 640 px from center.
| Input window | Valid / nodata | Sample SHA-256 | Mask SHA-256 |
| --- | ---: | --- | --- |
| Currie 512 `[130560,55808,512,512]` | 262144 / 0 | `92c585fea18b1131786c37266496f710c8865b202d98dfed14d5f6b70b2fe084` | `3b874d3ba46c638fc3094f8e92fb744ca974893873f8885f54e23760f9b6311b` |
| Currie 1280 `[130110,55654,1280,1280]` | 1397904 / 240496 | `05209bd9e5794a065537bdf78f9f15c5309a37f891c852fa376f3ee9e384e777` | `03bb5c476482d2f45b56d636f082664e92c205f68258c8bb55309f1f9fb96726` |
| Whitemark 1280 `[307988,64072,1280,1280]` | 1041176 / 597224 | `02d362e2c038cae00d79dfba45cedd788908584b2282864a1dc69d2a369db570` | `1da7e09c5b128a19e6229b18a5cfc630b959621416112ffa63a853e30eaed23d` |
| Kunanyi 1280 `[274292,217988,1280,1280]` | 1638400 / 0 | `22a33828d6cf4574e6d27cf1945026246b803e71720c1074843fe8ca84067b2c` | `914011145a10a3b03be5b0cebf18e3ffa39278c8fe36f730bb2e35dc3ad62ac6` |
| Hobart 1280 `[278018,217173,1280,1280]` | 1638400 / 0 | `42067d43b96157db56f0b28c16ec3881b21ef23057b9508f65806c96c132143a` | `914011145a10a3b03be5b0cebf18e3ffa39278c8fe36f730bb2e35dc3ad62ac6` |
Slope/Horn, aspect, and hillshade exact checks passed on all four 1280 windows. No contour, hydrology, drainage or routing tests; no forest/urban/DSM-labelled local source identified.
1280 numeric ranges (band unit unset): Currie -0.5788361430168152–62.5855712890625; Whitemark -1.4572780132293701–20.544395446777344.
Both manifest-listed local TIF paths were absent; no local sample opened.
**Source gap:** Tracked TADA contains a Hobart routing point, not a preexisting terrain fixture; this Lab run separately sampled the statewide DEM at that coordinate (not route evidence, not DSM). No local DSM/landcover source identified.
**Retained TADA source-access evidence (ADR-0024; not a Lab benchmark; `.dev` artifacts not opened):** Same verified Currie 1280 window; 18 version-pinned GETs, 0 retries; HTTP body 22,688,076 B (11,368,614 B unique, 11,319,462 B repeated); sample+mask payload 8,192,000 B; total/read amplification 2.76954×. TADA reported 24.4039 s, 1.095068 CPU s, peak RSS 147,216 KiB; energy unavailable.
Host snapshot: 16 CPUs; 384 GiB RAM total, 261 GiB available; `/code` ZFS 1.9 TiB total, 1.5 TiB free; Python 3.12; GDAL 3.13.3.
| Window | Candidate | Config status | Bytes | B/sample | Raw ratio | Encode ms | Decode ms |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Core | NONE | exact; unverified | 1049127 | 4.0021 | .9995 | 6.845 | 0.891 |
| Core | LZW | exact; verified | 1128595 | 4.3052 | .9291 | 17.260 | 4.616 |
| Core | DEFLATE | exact; verified | 906969 | 3.4598 | 1.1561 | 21.401 | 3.663 |
| Core | ZSTD | exact; verified | 908036 | 3.4639 | 1.1548 | 15.534 | 2.051 |
| Core | Predictor3+ZSTD | exact; verified | 626504 | 2.3899 | 1.6737 | 27.087 | 6.569 |
| Core | LERC0 requested | exact; unverified | 1049308 | 4.0028 | .9993 | 16.051 | 4.209 |
| Core | LERC_ZSTD0 requested | exact; unverified | 908204 | 3.4645 | 1.1546 | 21.108 | 7.189 |
| Currie boundary | NONE | exact; unverified | 9437807 | 5.7604 | .6944 | 2941.194 | 7.109 |
| Currie boundary | LZW | exact; verified | 6127906 | 3.7402 | 1.0695 | 920.063 | 25.411 |
| Currie boundary | DEFLATE | exact; verified | 4856508 | 2.9642 | 1.3494 | 1990.775 | 36.917 |
| Currie boundary | ZSTD | exact; verified | 4841001 | 2.9547 | 1.3538 | 1904.651 | 11.631 |
| Currie boundary | Predictor3+ZSTD | exact; verified | 3423328 | 2.0894 | 1.9144 | 1929.664 | 31.198 |
| Currie boundary | LERC0 requested | exact; unverified | 5687482 | 3.4714 | 1.1523 | 1819.713 | 18.126 |
| Currie boundary | LERC_ZSTD0 requested | exact; unverified | 4851590 | 2.9612 | 1.3508 | 1967.204 | 23.919 |
| Whitemark | NONE | exact; unverified | 9437807 | 5.7604 | .6944 | 2623.337 | 5.713 |
| Whitemark | LZW | exact; verified | 4636789 | 2.8301 | 1.4134 | 2117.642 | 21.882 |
| Whitemark | DEFLATE | exact; verified | 3631299 | 2.2164 | 1.8048 | 2117.244 | 19.819 |
| Whitemark | ZSTD | exact; verified | 3605378 | 2.2005 | 1.8177 | 1927.052 | 10.491 |
| Whitemark | Predictor3+ZSTD | exact; verified | 2345923 | 1.4318 | 2.7936 | 903.501 | 32.415 |
| Whitemark | LERC0 requested | exact; unverified | 4241433 | 2.5888 | 1.5451 | 829.631 | 16.508 |
| Whitemark | LERC_ZSTD0 requested | exact; unverified | 3612808 | 2.2051 | 1.8140 | 1895.616 | 20.050 |
| Kunanyi | NONE | exact; unverified | 9437807 | 5.7604 | .6944 | 4053.216 | 6.115 |
| Kunanyi | LZW | exact; verified | 6601837 | 4.0294 | .9927 | 1163.684 | 28.262 |
| Kunanyi | DEFLATE | exact; verified | 5211289 | 3.1807 | 1.2576 | 2316.395 | 26.980 |
| Kunanyi | ZSTD | exact; verified | 5236149 | 3.1959 | 1.2516 | 1092.973 | 14.795 |
| Kunanyi | Predictor3+ZSTD | exact; verified | 3142850 | 1.9182 | 2.0852 | 1126.588 | 33.917 |
| Kunanyi | LERC0 requested | exact; unverified | 6562738 | 4.0056 | .9986 | 1982.255 | 21.834 |
| Kunanyi | LERC_ZSTD0 requested | exact; unverified | 5241654 | 3.1993 | 1.2503 | 2095.451 | 26.771 |
| Hobart | NONE | exact; unverified | 9437807 | 5.7604 | .6944 | 2561.023 | 13.260 |
| Hobart | LZW | exact; verified | 7228751 | 4.4121 | .9066 | 2088.051 | 27.922 |
| Hobart | DEFLATE | exact; verified | 5748553 | 3.5086 | 1.1400 | 2188.929 | 27.141 |
| Hobart | ZSTD | exact; verified | 5739084 | 3.5029 | 1.1419 | 1910.291 | 13.117 |
| Hobart | Predictor3+ZSTD | exact; verified | 3912378 | 2.3879 | 1.6751 | 1001.810 | 31.651 |
| Hobart | LERC0 requested | exact; unverified | 6562738 | 4.0056 | .9986 | 900.069 | 21.027 |
| Hobart | LERC_ZSTD0 requested | exact; unverified | 5742458 | 3.5049 | 1.1413 | 2143.124 | 26.837 |
**Bounded IDEA-034K finding:** Across Currie boundary, Whitemark, Kunanyi and the Hobart DEM sample, slope, aspect and hillshade had exact raw bytes, mask, grid and nodata (12 derived checks; none unverified). IDEA-034K remains partial; no contours, hydrology, drainage or routing tests. Read-only TADA source review found no tracked contour, flow-accumulation or hydrology implementation; Valhalla M1 rejects elevation-enabled plans, so terrain-routing comparison needs separate contract/admission.
**Probe notes:** Initial coordinate-axis attempt failed; corrected to traditional GIS axis order. GDAL array bindings failed on NumPy 1.x vs 2.5.4 incompatibility, so raw `ReadRaster` was used. `CPL_VSIL_CURL_CACHE_SIZE=0` was rejected (minimum 16 KiB); reran without it and with `VSI_CACHE=FALSE`. Metadata probes wrote none; benchmark outputs were Lab-owned temporary files, auto-removed.

## Increment 2 — verification

GDAL 3.13.3; libtiff 4.5.1. Source validators stable. Five windows; 35 candidate-window results; three encode/write trials per candidate/window (105 TIFFs). Each of the three outputs was separately reopened, fully decoded, and validated for sample bytes, mask bytes, 512×512 block size, dimensions, georeferencing and band metadata. 25 verified exact, 10 configuration-unverified exact, 0 unsupported, failed or mismatched. 12 exact derived checks across four 1280×1280 windows; the 512×512 window was not measured. 22 tests passed. Status: `completed_unqualified` (exit 2).

The `NONE` candidate is independently verified by libtiff tag 259=1. Predictor=3 was stored and matched. LERC and LERC_ZSTD have tag 259=34887 and `COMPRESSION_REVERSIBILITY=LOSSLESS`, but no numeric `MAX_Z_ERROR`; configuration remains unverified. LERC 0.25 controls recorded explicit `MAX_Z_ERROR=0.25` and were non-exact.

The local libtiff probe reads only standard compression tag 259. GDAL custom tag 42112 is no longer read through the unsafe variadic ctypes probe. Numeric `MAX_Z_ERROR` remains independently unverified; no undocumented offsets are used, and LERC qualification remains open.

| Candidate | Status (5 windows) | Total complete bytes | B/total sample | B/valid sample | Encode/write median (s) | Reopen median (s) | Decode/read median (s) | Exact samples |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| DEFLATE | ok 5 | 20,361,535 | 2.9874 | 3.4061 | .10534 | .000168 | .02289 | yes |
| LERC0 | missing 5 | 24,110,836 | 3.5375 | 4.0332 | .03366 | .000181 | .01682 | yes |
| LERC_ZSTD0 | missing 5 | 20,363,851 | 2.9878 | 3.4065 | .05189 | .000182 | .02218 | yes |
| LZW | ok 5 | 25,730,795 | 3.7752 | 4.3042 | .08430 | .000163 | .02757 | yes |
| NONE | ok 5 | 38,807,272 | 5.6938 | 6.4917 | .01038 | .000160 | .00450 | yes |
| Predictor3+ZSTD | ok 5 | 13,457,900 | 1.9745 | 2.2512 | .12350 | .000172 | .02941 | yes |
| ZSTD | ok 5 | 20,336,565 | 2.9838 | 3.4019 | .05484 | .000169 | .01030 | yes |

Byte counts are complete-representation sizes. Sample rates are weighted across all five windows. Encode/write, reopen and decode/read values are medians of five window medians; all three output trials were separately reopened, decoded and validated for samples, masks, 512×512 blocks and metadata. Per-window trial ranges are in ignored JSON evidence. Payload and pure-codec timings are unavailable. Source-open is separate; source acquisition plus window read/decode is fused; GTiff encode plus write/finalize is fused. Cache cold/warm state unknown. Aggregate CPU 10.155 s and peak RSS 705,640 KiB are not per-codec.

## Increment 3 — bounded numerical screening

Final run covered all five predefined windows with bounded reads only; no statewide read. Sample and mask SHA-256 values matched expected benchmark hashes. HEAD ETag, Last-Modified, and Content-Length stayed unchanged. GDAL 3.13.3; analysis and trial elapsed time: 262.50 s.

Measured complete sizes include each Float32 block frame's width/height, compressed sample payload, raw mask payload, and CRC. Adaptive adds one codec-choice byte per complete block frame and chooses the smallest frame per block.

| Block | Raw + zlib | Byte shuffle + zlib | Previous-word XOR + zlib | Adaptive |
| ---: | ---: | ---: | ---: | ---: |
| 32 | 26,426,360 | 21,961,412 | 24,990,165 | 21,961,638 |
| 64 | 26,287,576 | 21,367,604 | 24,505,340 | 21,367,326 |
| 128 | 26,471,140 | 20,893,166 | 24,421,221 | 20,892,854 |
| 256 | 26,773,472 | 20,831,122 | 24,422,836 | 20,831,226 |
| 512 | 27,049,157 | 20,856,463 | 24,477,579 | 20,856,499 |

Byte shuffle reached its smallest total at 256 blocks; adaptive was effectively tied and showed no meaningful gain. Smaller blocks paid more framing overhead. All sizes include block dimensions, raw mask bytes, and checksum.

Final follow-up captures valid-only min/max, valid/nodata counts, Float32 exponent histogram, mantissa popcount and trailing-zero histograms, horizontal/vertical and second-order differences, XOR residual summaries and exact symbol entropy, plus exact power-of-two integer scaling and minimum signed width. Details by window are in `increment3-numeric-evidence.json`. Difference formulas are forward adjacent H/V, then `a - 2b + c` across triples; XOR entropy is over exact adjacent 32-bit word-XOR symbols. Nodata samples are excluded from numeric anatomy; raw masks are retained separately and encoded into every block frame.

These remain zlib screens, not Zstandard or Blosc measurements. Byte shuffle and previous-word XOR are reversible preprocessing transforms followed by zlib. GTiff reports ZSTD in local `COMPRESS` options; Blosc is absent. No Zstd/Blosc numeric screen, timing comparison, random-window index, global container metadata, or per-codec GeoTIFF parity was measured. Increment 3 remains incomplete; these results support no codec recommendation.

### Final bounded follow-up

The final run read each of the same five bounded windows once. Expected sample/mask hashes matched; HEAD validators stayed unchanged. It emitted block size 32 results, valid-only anatomy, and three repeated in-memory encode/decode trials per numeric candidate and block size. No statewide fetch occurred.

Raw masks total 6,815,744 bytes and are reported separately, but each complete frame also contains its own mask payload. Across sizes 32/64/128/256/512, fully nodata blocks: 731/167/34/7/1; partly masked: 164/75/34/15/7; constant-valid blocks: 1/0/0/0/0. “Sparse mask block” means fully or partly masked.

| Window | Valid / nodata | Valid min..max | Exact scale | Signed bits |
| --- | ---: | ---: | ---: | ---: |
| Currie 512 block | 262,144 / 0 | 4.05637..56.35696 | $2^{21}$ | 28 |
| Currie no-data window | 1,397,904 / 240,496 | -0.57884..62.58557 | $2^{39}$ | 46 |
| Whitemark pilot window | 1,041,176 / 597,224 | -1.45728..20.54440 | $2^{38}$ | 44 |
| Kunanyi/Mt Wellington | 1,638,400 / 0 | 518.65430..1270.04492 | $2^{14}$ | 26 |
| Hobart urban-coordinate DEM | 1,638,400 / 0 | -27.46193..133.33588 | $2^{37}$ | 46 |

Exact scale means multiply each valid finite Float32 by $2^k$ to obtain integers. Full 256-bin exponent and 24-bin mantissa/trailing-zero histograms, per-window H/V/second-order summaries and XOR entropy are retained in JSON.

At 32-block size, sums of per-window median whole-window times across three trials were: zlib encode 0.771 s/decode 0.200 s; byte-shuffle+zlib 3.326/0.204 s; XOR+zlib 2.471/1.844 s. Timings include transform, dimensions/mask framing, CRC, compression or decode, but exclude source and file I/O. Separate per-window read times include GDAL `/vsicurl` I/O and source decode. Total analysis/trial elapsed time was 262.50 s.

Codec pins are `zstandard==0.26.0`, `blosc2==4.18.0`, and `pcodec==1.1.0`, installed inside ignored `.venv`. The initial modern five-window attempt failed in adaptive exact dispatch; the resumed final run completed and is recorded below. GTiff `COMPRESS` options still omit Blosc; the Blosc2 Python API is available. LERC/LERC_ZSTD configurations remain unverified because stored metadata lacks numeric `MAX_Z_ERROR`.

## Priority-1 offline range/receipt replay

Replay covered 9 query families × 4 policies using synthetic bytes/output. All outputs matched exactly; all 18 intervals preserved original order and pinned source identity. This models trace behavior, not historical transfer savings or production behavior.

| Policy | Requests | Body B | Unique useful B | Overlap B | Gap B | Cache payload B | Cache hits B | Failed body B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Unchanged | 18 | 22,688,076 | 11,368,614 | 11,319,462 | 0 | 0 | 0 | 0 |
| Reuse | 10 | 11,368,614 | 11,368,614 | 0 | 0 | 11,368,614 | 11,319,462 | 0 |
| Coalesce | 6 | 11,368,614 | 11,368,614 | 0 | 0 | 0 | 0 | 0 |
| Block order | 18 | 22,688,076 | 11,368,614 | 11,319,462 | 0 | 0 | 0 | 0 |
Synthetic regression logs four ordered requests with identities, half-open ranges, status, digest validation, zero retries, and consumers. Source A: unchanged body/digest input 28 B; reuse 16 B and 12 cache-hit B. Reuse saves 12 body B, 12 digest-input B, and one digest check. Outputs match. Source B separately fetches and verifies `[0,8)`. Per-query shared digest values are non-additive references; request records list consumers. Counters are synthetic; physical I/O and real timing remain unknown.
CLI `/usr/bin/python3 -B range_replay.py`: exit 0; output saved at ignored `.runtime/diagnostics/p1-shared-digest-replay.json`. Tests verify the ordered-fixture values above and independent source-B fetch. CLI retained-trace outputs matched exactly.

Single synthetic sample, no warmup:

| Policy | Wall s | CPU s | First answer s |
| --- | ---: | ---: | ---: |
| Unchanged | 3.422766 | 3.416647 | 0.001801 |
| Reuse | 1.683726 | 1.682988 | 0.001505 |
| Coalesce | 1.685613 | 1.684816 | 0.001552 |
| Block order | 3.345164 | 3.343165 | 0.001436 |

Cold run: 10 requests, 11,368,614 B body/cache payload, 11,319,462 cache-hit B. Warm run: 0 requests, 0 body B, 11,368,614 cached B, 22,688,076 cache-hit B. Whole CLI process high-water RSS was 801,955,840 B, not per policy. Decoder metrics were unavailable. Physical I/O and historical timing remain unknown.

Prior receipt-size targets reproduced under parent-contract-shaped synthetic JSON, consecutive 4 KiB offsets, and the user's assumed 798 B empty-array envelope: 879,434,274 B cumulative, 1,762,650 B last, and 2,097,180 B for 11,890 entries. Full-object digest is explicitly `null`. Separate `compare_strategies()` output reports synthetic values: batches 1,762,853 B; generated 37,603,486 B; retained 4,075,048 B; 2,002 objects; 10,000 records revalidated; 3,001 writes; 2,002 recovery reads. Reported 21.331038946525887× write amplification is calculated from this synthetic model. Physical I/O remains unknown; no production receipt history is claimed.

Decision: adopt this offline replay/accounting harness for further testing; defer cache/coalescing and durable-receipt architecture choices because physical I/O and historical payload timings are unmeasured; reject production-savings claims from synthetic output. No IDEA is complete.

## Priority-2 synthetic query and raw-shard experiment — unqualified

This is an offline synthetic 256×192 Float32 grid in local pixel coordinates. It is not a real TADA sample. Physical I/O was not measured.

| Workload | Threshold | Matches / cells | Match fraction | Scalar sample + mask decoded |
| --- | ---: | ---: | ---: | ---: |
| High-match-fraction | -1000 | 46,441 / 49,152 | 94.5% | 245,760 B |
| Low-match-fraction | 10,000 | 1 / 49,152 | 0.002% | 245,760 B |

Scalar scanned 49,152 cells for each threshold. Flat-block and hierarchy results matched scalar exactly. Each indexed query hashed the full source in process, validating 245,760 B; physical I/O is unknown. Flat-block and hierarchy decoded the same number of sample/mask cells at every size; hierarchy gave no additional cell reduction.

| Leaf/block size | Index B | Build wall/CPU s | High-match flat/hierarchy cells (sample+mask B) | Low-match flat/hierarchy cells (sample+mask B) | Flat blocks touched/pruned, high/low | Hierarchy nodes touched/pruned, high/low |
| ---: | ---: | ---: | ---: | ---: | --- | --- |
| 64 | 2,791 | 0.045550 / 0.045471 | 45,056 (225,280 B) | 4,096 (20,480 B) | 12/0; 12/11 | 17/0; 9/6 |
| 128 | 989 | 0.045872 / 0.045806 | 49,152 (245,760 B) | 16,384 (81,920 B) | 4/0; 4/3 | 5/0; 5/3 |
| 256 | 390 | 0.044476 / 0.044407 | 49,152 (245,760 B) | 49,152 (245,760 B) | 1/0; 1/0 | 1/0; 1/0 |
| 512 | 390 | 0.043754 / 0.043753 | 49,152 (245,760 B) | 49,152 (245,760 B) | 1/0; 1/0 | 1/0; 1/0 |

These are local single-run build timings; there was no warmup or median. Query-process lifetime high-water RSS was 818,003,968 B, not operation-local.

Raw shard layouts below are uncompressed. `Independent` stores checksummed records; `Packed` stores a contiguous payload plus an index. Sizes include source version/hash, per-block SHA-256 catalog, manifest, headers, offsets, masks and checksums.

| Block size | Independent / packed complete bytes | Source metadata B | Header B, independent/packed | Index B, independent/packed |
| ---: | ---: | ---: | ---: | ---: |
| 64 | 246,805 / 246,821 | 683 | 26 / 30 | 0 / 348 |
| 128 | 246,197 / 246,213 | 299 | 26 / 30 | 0 / 124 |
| 256 | 245,969 / 245,985 | 155 | 26 / 30 | 0 / 40 |
| 512 | 245,969 / 245,985 | 155 | 26 / 30 | 0 / 40 |

| Polygon | Query cells / matches | Block size | Selected block bytes, independent/packed | Total read bytes, independent/packed | Read amplification, independent/packed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Small | 256 / 160 | 64 | 20,508 / 20,480 | 21,217 / 21,541 | 16.576× / 16.829× |
| Small | 256 / 160 | 128 | 81,948 / 81,920 | 82,273 / 82,373 | 64.276× / 64.354× |
| Small | 256 / 160 | 256 | 245,788 / 245,760 | 245,969 / 245,985 | 192.163× / 192.176× |
| Small | 256 / 160 | 512 | 245,788 / 245,760 | 245,969 / 245,985 | 192.163× / 192.176× |
| Full with hole/island | 47,980 / 23,174 | 64 | 246,096 / 245,760 | 246,805 / 246,821 | 1.0288× / 1.0288× |
| Full with hole/island | 47,980 / 23,174 | 128 | 245,872 / 245,760 | 246,197 / 246,213 | 1.0262× / 1.0263× |
| Full with hole/island | 47,980 / 23,174 | 256 | 245,788 / 245,760 | 245,969 / 245,985 | 1.0253× / 1.0254× |
| Full with hole/island | 47,980 / 23,174 | 512 | 245,788 / 245,760 | 245,969 / 245,985 | 1.0253× / 1.0254× |

For empty geometry, metadata/header/index are still read; read amplification is `None` because useful-byte denominator is zero. Whole-process high-water RSS for this one-sample shard comparison was 866,635,776 B, not per-query.

Query wall/CPU timings below are one local run per case, with no warmup or median:

| Polygon | Block | Wall s, independent/packed | CPU s, independent/packed |
| --- | ---: | ---: | ---: |
| Small | 64 | 0.007714 / 0.007713 | 0.007713 / 0.007713 |
| Small | 128 | 0.028791 / 0.028737 | 0.028790 / 0.028736 |
| Small | 256 | 0.084749 / 0.085526 | 0.084726 / 0.085524 |
| Small | 512 | 0.086345 / 0.084749 | 0.086253 / 0.084694 |
| Full with hole/island | 64 | 0.195779 / 0.195570 | 0.195617 / 0.195375 |
| Full with hole/island | 128 | 0.211305 / 0.209831 | 0.211236 / 0.209805 |
| Full with hole/island | 256 | 0.206205 / 0.205812 | 0.206177 / 0.205674 |
| Full with hole/island | 512 | 0.209991 / 0.209556 | 0.209599 / 0.209355 |

One-cell update bytes are modeled, not measured. Cell `(250, 190)` changes 5 sample+mask bytes. Separate-object estimate assumes an independent record object plus a shared metadata object; full-container estimates assume each in-memory container is rewritten as one object. No filesystem object or physical write was used.

| Block size | Independent record COW B | Shared metadata COW B | Independent separate-object total B | Independent full-container COW B | Packed full-container COW B |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 20,508 | 709 | 21,217 | 246,805 | 246,821 |
| 128 | 40,988 | 325 | 41,313 | 246,197 | 246,213 |
| 256 | 245,788 | 181 | 245,969 | 245,969 | 245,985 |
| 512 | 245,788 | 181 | 245,969 | 245,969 | 245,985 |

Decision: keep flat summaries for further tests; defer the k² hierarchy because it showed no synthetic cell-decoding advantage; retain both shard layouts only as synthetic candidates. Proposed grouping name: Intelligent Slicing & Data Pruning. No P2 qualification or format selection; no LAB ID or IDEA added, and no existing IDEA is marked complete.

## Increment 3 — final resumed five-window numerical screen

Final result is status `completed`, `verified=true`, run ID `a46a5dd2cd6f489786e0a13908b60550`. HEAD validators matched before/after, and all five expected sample/mask hashes validated. The earlier failed attempt `7c237ecc412b4c13bebd2d474e51f843` had already fetched Currie block, Currie no-data, and Whitemark. The final run reused their validated prepared bytes and fetched only Kunanyi and Hobart once each; no window was fetched twice and no statewide read occurred.

The final attempt promoted only to `increment3-specialized-numeric-evidence.json`; the preliminary `increment3-numeric-evidence.json` remains separate. Prepared raw Float32 and mask bytes, per-window hash/version manifest, and successful per-candidate results are under the ignored run-specific prepared directory.

Initial candidate screening is labeled as a warm-up/round-trip preflight; its diagnostic timings are not timing medians. Raw/mask inputs remain resident in each worker; no disk/network cache is used inside worker loops. Every candidate has three timed repeats at block size 256. Other sizes are single screening samples, not medians; selected best-fixed and adaptive finalists also received repeats at other sizes.

Complete container bytes summed across the five windows:

| Candidate | 32 | 64 | 128 | 256 | 512 |
| --- | ---: | ---: | ---: | ---: | ---: |
| zlib | 26,630,663 | 26,352,103 | 26,500,723 | 26,794,319 | 27,068,128 |
| byte-shuffle+zlib | 22,165,715 | 21,432,131 | 20,922,749 | 20,851,969 | 20,875,434 |
| xor-previous+zlib | 25,194,468 | 24,569,867 | 24,450,804 | 24,443,683 | 24,496,550 |
| zstd | 26,723,185 | 26,553,195 | 26,816,022 | 27,000,438 | 27,172,715 |
| byte-shuffle+zstd | 22,348,637 | 21,801,535 | 21,775,635 | 21,142,181 | 21,144,570 |
| xor-previous+zstd | 24,584,150 | 23,990,041 | 23,801,398 | 23,952,416 | 23,807,435 |
| xor-horizontal+zstd | 24,722,419 | 24,054,247 | 23,827,041 | 23,959,643 | 23,807,564 |
| xor-vertical+zstd | 24,566,177 | 23,887,750 | 23,645,372 | 23,776,625 | 23,607,773 |
| blosc2-zstd | 26,986,920 | 26,614,974 | 26,819,946 | 26,997,744 | 27,199,361 |
| blosc2-shuffle+zstd | 21,999,663 | 21,231,535 | 20,975,841 | 20,848,167 | 20,916,752 |
| blosc2-bitshuffle+zstd | 22,672,875 | 21,854,004 | 21,986,561 | 21,400,771 | 21,424,961 |
| pco | 19,328,404 | 18,660,297 | 18,375,847 | 18,385,947 | 18,478,640 |
| numeric-exact+fallback | 23,085,465 | 23,499,294 | 24,353,959 | 25,485,468 | 26,582,772 |
| adaptive-best-per-block | 19,323,267 | 18,657,473 | 18,367,763 | 18,377,055 | 18,472,278 |

Pco used version 1.1.0, `f32`, compression level 8, auto mode/delta, exactly one page per block, and byte-shuffle+zstd fallback only on bitwise mismatch. It accepted every block exactly and used no fallback. Across all five windows, accepted block counts at 32/64/128/256/512 were 6,656/1,664/416/104/37. Complete frame/container sizes include Pco header/meta/page, masks, dimensions, indexes, and checksums. Pco at size 256 totaled 18,385,947 B, above the existing five-window Predictor3+ZSTD GeoTIFF baseline of 13,457,900 B. This is benchmark evidence only, not a format selection or qualification.

The matrix took 708.16 s including source reads and workers. Full worker logs, attempt/candidate outputs, and prepared inputs remain in ignored run-scoped diagnostics storage.

Source ETag remained `"5a34ece2ace7a74a7f0bf4c8a868acc3-5672"`; Last-Modified remained `Wed, 29 Nov 2023 03:50:05 GMT`; Content-Length remained 95,158,170,064 B. All five expected sample/mask window hashes matched. Prepared reuse was Currie 512 block, Currie no-data window, and Whitemark pilot window. Kunanyi/Mt Wellington and Hobart urban-coordinate DEM were fetched once in the resumed run; the first three were not fetched again.

All 14 candidate categories completed across five windows without worker failures. The initial warm-up/preflight was one pass for each candidate × window × block size (350 passes), including exact container/index round-trip validation. At block size 256, every candidate/window had three timing trials; selected fixed finalists repeated at other sizes and adaptive repeated at all sizes. Other candidate/block-size results are single screening samples, not medians. Sample/mask inputs were resident in worker memory; worker loops used no disk/network cache.

The numeric-exact+fallback candidate accepted 5,761 blocks and rejected 1,235 across all windows and block sizes. Every rejection was due to masked, non-finite, or negative-zero samples. Fallback counts by block size 32/64/128/256/512 were: ZSTD 746/170/36/0/0; Pco 133/51/18/18/7; Blosc2 shuffle 1/5/11/4/1; byte-shuffle+ZSTD 11/10/1/0/0; XOR horizontal+ZSTD 3/2/2/0/0; XOR vertical+ZSTD 0/3/0/0/0; byte-shuffle+zlib 1/1/0/0/0. Pco itself was bitwise exact for every tested block and had zero fallbacks.

At block size 256, table reports median per-window 3-trial encode wall/CPU and decode wall seconds; RSS is maximum child-process high-water RSS across the five windows (KiB). It includes worker interpreter/input/container buffers, not parent GDAL RSS.

| Candidate | Complete bytes | Encode wall / CPU s | Decode wall s | Worker peak RSS KiB |
| --- | ---: | ---: | ---: | ---: |
| zlib | 26,794,319 | 0.246046 / 0.245949 | 0.031137 | 173,556 |
| byte-shuffle+zlib | 20,851,969 | 0.784046 / 0.783050 | 0.021404 | 173,812 |
| xor-previous+zlib | 24,443,683 | 0.965625 / 0.921069 | 0.434689 | 174,068 |
| zstd | 27,000,438 | 0.013539 / 0.013469 | 0.008637 | 174,068 |
| byte-shuffle+zstd | 21,142,181 | 0.689848 / 0.689457 | 0.009328 | 174,068 |
| xor-previous+zstd | 23,952,416 | 0.418955 / 0.418569 | 0.412155 | 174,068 |
| xor-horizontal+zstd | 23,959,643 | 0.522070 / 0.521550 | 0.689267 | 174,068 |
| xor-vertical+zstd | 23,776,625 | 0.486326 / 0.486003 | 0.690731 | 174,324 |
| blosc2-zstd | 26,997,744 | 0.023011 / 0.023009 | 0.008735 | 174,324 |
| blosc2-shuffle+zstd | 20,848,167 | 0.046972 / 0.046942 | 0.004709 | 174,324 |
| blosc2-bitshuffle+zstd | 21,400,771 | 0.040196 / 0.040196 | 0.006821 | 174,324 |
| pco | 18,385,947 | 0.073763 / 0.073621 | 0.007297 | 174,580 |
| numeric-exact+fallback | 25,485,468 | 3.078568 / 3.061928 | 3.002230 | 216,948 |
| adaptive-best-per-block | 18,377,055 | 0.074364 / 0.074284 | 0.007220 | 175,092 |

Evidence promotion succeeded only to `increment3-specialized-numeric-evidence.json`; the preliminary `increment3-numeric-evidence.json` was not overwritten. No format was selected or qualified; Pco and other codecs remain experimental.

## External FPcompress CPU experiment — separate, unqualified

Source was pinned to commit `97f037249bd28682bfd83462ea1129e14df36d81` (BSD-3-Clause). The experiment used the five already prepared and hash-verified windows; no network access. One unmeasured warm-up ran per codec/window, followed by three measured compression/decompression trials per codec/window. All 30 measured Float32 decodes were bitwise exact; masks remained separate and unchanged.

All four local CPU binaries compiled successfully and were used by the measured trials. The retained command record has exact invocations; its local absolute output prefix is omitted here:

```sh
OMP_NUM_THREADS=1 g++ -O3 -march=native -fopenmp -I. -std=c++17 -o <run-local>/bin/ratio-cpu-compress.exe ratio-compressor-single.cpp
OMP_NUM_THREADS=1 g++ -O3 -march=native -fopenmp -I. -std=c++17 -o <run-local>/bin/ratio-cpu-decompress.exe ratio-decompressor-single.cpp
OMP_NUM_THREADS=1 g++ -O3 -march=native -fopenmp -I. -std=c++17 -o <run-local>/bin/speed-cpu-compress.exe speed-compressor-single.cpp
OMP_NUM_THREADS=1 g++ -O3 -march=native -fopenmp -I. -std=c++17 -o <run-local>/bin/speed-cpu-decompress.exe speed-decompressor-single.cpp
```

Observed build requirements were `g++`, C++17, OpenMP, and the recorded `-O3 -march=native` flags. The compiler version and compile duration were not retained. Only this Linux x86_64 CPU build was tested; portable-build, maintenance, and cross-platform claims remain unassessed.

FPcompress streams include their header: a uint32 raw byte count plus one uint16 size entry per 16 KiB chunk. Header bytes below include the size table (4 + 2×chunk count); there were no checksum/trailer or outer Lab-container bytes. Raw masks and per-window JSON were counted separately. The 6,799 B prepared manifest was counted once in aggregate totals.

| Window | Chunks | Header B | Raw mask B | Window JSON B | SPratio stream B | SPratio window complete B | SPspeed stream B | SPspeed window complete B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Currie 512 block | 64 | 132 | 262,144 | 862 | 604,975 | 867,981 | 692,820 | 955,826 |
| Currie no-data window | 400 | 804 | 1,638,400 | 878 | 3,448,175 | 5,087,453 | 4,400,740 | 6,040,018 |
| Whitemark pilot window | 400 | 804 | 1,638,400 | 879 | 2,537,263 | 4,176,542 | 3,653,332 | 5,292,611 |
| Kunanyi/Mt Wellington | 400 | 804 | 1,638,400 | 810 | 3,007,091 | 4,646,301 | 3,433,828 | 5,073,038 |
| Hobart urban-coordinate DEM | 400 | 804 | 1,638,400 | 843 | 3,931,508 | 5,570,751 | 4,418,500 | 6,057,743 |

Window-complete size is stream + raw mask + window JSON. Including the shared manifest once, SPratio totaled 20,355,827 B and SPspeed 23,426,035 B. The raw sample + mask + per-window JSON + shared-manifest baseline was 34,089,791 B.

| Mode | Window | Codec encode/decode median s | External user CPU median s | Compress/decompress RSS median KiB |
| --- | --- | ---: | ---: | ---: |
| SPratio | Currie 512 block | 0.001848 / 0.002232 | 0.00 / 0.00 | 5,872 / 4,432 |
| SPratio | Currie no-data window | 0.012053 / 0.014797 | 0.01 / 0.02 | 21,940 / 12,532 |
| SPratio | Whitemark pilot window | 0.011409 / 0.014091 | 0.01 / 0.02 | 21,944 / 11,668 |
| SPratio | Kunanyi/Mt Wellington | 0.010528 / 0.013366 | 0.00 / 0.02 | 21,992 / 12,120 |
| SPratio | Hobart urban-coordinate DEM | 0.013039 / 0.014567 | 0.01 / 0.02 | 21,932 / 13,016 |
| SPspeed | Currie 512 block | 0.001159 / 0.001252 | 0.00 / 0.00 | 5,832 / 4,452 |
| SPspeed | Currie no-data window | 0.007781 / 0.007873 | 0.00 / 0.00 | 21,996 / 13,472 |
| SPspeed | Whitemark pilot window | 0.007390 / 0.007938 | 0.00 / 0.01 | 21,936 / 12,748 |
| SPspeed | Kunanyi/Mt Wellington | 0.007053 / 0.007792 | 0.00 / 0.01 | 21,972 / 12,540 |
| SPspeed | Hobart urban-coordinate DEM | 0.007881 / 0.008020 | 0.00 / 0.01 | 21,892 / 13,500 |
External OS wall time, taken from per-trial `elapsed_s` values and separate from codec-internal times:

| Mode | Stage | Samples | Median s | Min s | Max s |
| --- | --- | ---: | ---: | ---: | ---: |
| SPratio | Compress | 15 | 0.02 | 0.00 | 0.03 |
| SPratio | Decompress | 15 | 0.03 | 0.00 | 0.04 |
| SPspeed | Compress | 15 | 0.02 | 0.00 | 0.02 |
| SPspeed | Decompress | 15 | 0.02 | 0.00 | 0.02 |

The external OS timer is quantized to 0.01 s; 0.00 means below reported resolution, not zero work.

Only this Linux x86_64 CPU run was tested. External user CPU values are rounded to 0.01 s by the runner; codec encode/decode medians are separate. The stream was decoded as a whole window; chunk random access was not verified. Build/compile, maintenance, portable-build, cross-platform performance, and platform-support claims remain unassessed. This external CPU experiment is separate from the indexed Lab container sizes above; it does not select or qualify a format.

### Prepared-window random-read comparison — preliminary

Prepared Currie no-data window: 1,280×1,280; grid `[130110,55654,1280,1280]`. Verified sample SHA-256 `05209bd9e5794a065537bdf78f9f15c5309a37f891c852fa376f3ee9e384e777` and mask SHA-256 `03bb5c476482d2f45b56d636f082664e92c205f68258c8bb55309f1f9fb96726`. Compared 512×512 Pco indexed frames with tiled 512×512 GTiff Predictor 3 + ZSTD in `/vsimem`. Read all nine blocks: four full, four side-edge partial, one corner partial. One warm-up, then three randomized trials with seed 3407.

| Representation | Complete bytes | Build wall / CPU s | Index/open wall s | Query latency min / median-of-block-medians / max ms | Median trial throughput B/s | Derived sample-mask equivalents/s | Full restore wall s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Pco indexed container | 4,750,769 | 0.281578 / 1.475137 | 0.002686 index validation | 0.328 / 0.601 / 2.287 | 1,025,637,174 | 205,127,434.7311511 | 0.020566 |
| GTiff Predictor 3 + ZSTD | 3,427,727 | 0.173635 / 0.172395 | 0.000161 open | 0.032 / 0.074 / 0.133 | 12,196,665,014 | 2,439,333,002.8948402 | 0.010270 |

Pco container: 62 B header, 1,698 B metadata, 252 B index, 4 B global checksum. Result JSON contains each block's latency min/median/max and exactness hashes. Both full restores were sample-bitwise exact and mask-exact. Sample-mask equivalents/s equal median trial bytes/s divided by 5 B per equivalent (4 B Float32 sample + 1 B mask); derived, not an independent timing. Queries used warm in-memory data (`/vsimem`); physical I/O and cold-cache behavior are unknown. RSS was not measured. Keep harness for further testing; defer format choice; reject production-I/O claims.

Command from `projects/LAB-001`: `timeout --signal=TERM 180s .venv/bin/python -B .runtime/diagnostics/p3-random-access/experiment.py > .runtime/diagnostics/p3-random-access/stdout.log 2> .runtime/diagnostics/p3-random-access/stderr.log` (exit 0; status in `.runtime/diagnostics/p3-random-access/terminal-status.txt`). Script: `.runtime/diagnostics/p3-random-access/experiment.py`; JSON: `.runtime/diagnostics/p3-random-access/result.json`. No network or new dependency. P3 remains exploratory and unqualified; no IDEA complete, no format selected.

## P6 synthetic telemetry pilot — preliminary, unqualified

Attempts 01–04 failed on harness defects. Attempt 05 query metrics were invalidated because missing finite values, including masked record 46 (11.28), were counted. Attempt 06 added a mask guard but stopped on an unsupported hard-coded expected count. Attempt 07 used an independent scalar reference and asserted that changing every masked sample to 1,000,000 leaves threshold counts and window summaries unchanged. Both checks passed; all candidate and fused query paths matched the independent answers.

| Representation | Complete B | Retained last 25% B | Encode wall/CPU median ms | Decode wall/CPU median ms | Query wall/CPU median ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Compressed JSONL | 144,819 | 37,159 | 56.433 / 56.411 | 52.290 / 52.290 | 8.851 / 8.850 |
| CLP-style template/variable prototype | 129,618 | 34,535 | 47.826 / 47.825 | 41.923 / 41.902 | 8.266 / 8.265 |
| Separate Float32 + mask stream | 121,314 | 33,337 | 57.177 / 57.177 | 46.325 / 46.326 | 7.972 / 7.970 |

Attempt 07 used one warm-up and three measured trials. Encode/decode/query throughput medians (records/s): JSONL 106,320 / 114,745 / 677,914; template 125,455 / 143,119 / 725,850; numeric 104,937 / 129,519 / 752,676. Min/median/max wall and CPU values are in the attempt-07 result JSON. The corrected independent answers: threshold 3.5 returned 2,345 samples / 2,345,000,000,000 ns; incident search found one record; twelve window summaries were emitted. All candidate index sizes are zero; every query scans records.

The prototype uses 64 templates, a 602 B compressed dictionary, a 129,000 B variable stream, 6,000 unique IDs (54,000 raw ID bytes), and 11,060 B of template-code tokens. Metadata-only incident search skipped 32 template IDs, 3,000 rows, and 484,490 variable bytes; its one-match result was unchanged. Late/fused query wall/CPU medians (ms): JSONL 43.752 / 43.751; template 41.744 / 41.721; numeric 50.664 / 43.855. Each matched the scalar reference without materializing full records. The self-reported 1,010,651,136 B whole-process RSS remains unverified and excluded from conclusions.

Attempt-05 artifacts remain under `projects/LAB-001/.runtime/diagnostics/p6-telemetry/attempt-05/`; attempt 06 failure logs and attempt-07 command/stdout/stderr/status/result are preserved in their respective directories. P6 remains open and unqualified; retain these as synthetic controls, defer architecture/CLP decisions, and make no operational or AI inference.

### Actual CLP `clp-s` candidate — synthetic-only, not CLP qualification

CLP v0.14.1 (Apache-2.0) was extracted project-locally and used with local OpenSSL 1.1 via `LD_LIBRARY_PATH`; no system install occurred. Security coverage was not assessed. For the original 6,000-record, 1,795,478 B fixture, three complete archive+metadata sizes were 84,206/84,208/84,210 B. Compress wall/CPU trials: 0.13/0.14/0.31 s and 0.03/0.03/0.03 s; search: 0.02/0.02/0.02 s and 0.01/0.01/0.01 s; decompress: 0.02/0.02/0.03 s and 0.01/0.02/0.02 s. Search returned 3,000 CURRENT matches. CLP event order was not preserved, but record_id restored all 6,000 records exactly, including Float32 bits and masks.

The separate numeric-value variant used 6,000 records and 1,949,898 B of input; three archives were 102,138/102,138/102,139 B. Query `value > 3.5 AND value_present: true` matched exactly 2,345 IDs from the scalar reference. CLP itself provides no index or ordered storage in this experiment. Physical I/O and energy were not measured. P6 remains open and unqualified; no format or IDEA was selected.

## P7 exact-reuse/delta pilot — blocked

The required two-version base/target pair was absent from the Lab-only inventory already recorded for P4. No exact reuse, delta, Preflate, or VCDIFF experiment ran. P7 remains open; no parent data was accessed.

## P8 scalar embedded pilot — synthetic, unqualified

Four deterministic channels, each with 2,048 signed Int32 samples (8,192 total; seed 8807), include missing-value masks, resets, `INT32_MIN`/`INT32_MAX`, and a full-range signed delta. One warm-up and three measured trials covered each encode/decode path. Both representations round-tripped exactly; simulated interruption/resume after seven 128-sample chunks reconstructed the original bytes.

| Representation | Complete bytes | Encode wall / CPU median s | Decode wall / CPU median s | Encode / decode samples/s median | First chunk readiness median ms | Resume suffix bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Raw Int32 + mask/reset | 50,064 | 0.001861 / 0.001861 | 0.004753 / 0.004753 | 4,403,016 / 1,723,389 | 0.0300 | 44,574 |
| Block-local delta + signed varint | 35,389 | 0.005045 / 0.005045 | 0.007993 / 0.007993 | 1,623,772 / 1,024,898 | 0.0945 | 30,854 |

The delta encoding saved 14,675 B (29.3%) on fixture. Complete sizes include 16 B global header, 64 × 14 B chunk headers, and 16,384 B mask/reset metadata; sample payloads 32,768 B raw and 18,093 B delta-varint. Complete bytes only simulated radio-byte proxy. Peak RSS is unknown; the script self-reported 1,087,868,928 B for the whole process, but this value is unverified and excluded from conclusions. First-chunk readiness local encode time, not radio readiness.

Command from `projects/LAB-001`: `timeout --signal=TERM 180s .venv/bin/python -B .runtime/diagnostics/p8-embedded/experiment.py > .runtime/diagnostics/p8-embedded/stdout.log 2> .runtime/diagnostics/p8-embedded/stderr.log` (exit 0). Scalar raw/delta results above remain unchanged. Sprintz source at pinned upstream commit `a056cdb67d049669875ab5487359aca99ae873ea` is Apache-2.0 and was manually compiled with g++ 13.3.0 on x86_64; upstream does not document/support Linux. The first ASan-instrumented scalar 8-bit probe found an 8-byte heap write past a 1-byte allocation in `sprintz_decompress_delta_8b` at `cpp/Compress/sprintz_delta_lowdim.cpp:510`, allocated at line 477. Reject this decoder path for memory safety; no further executions. Artifacts are under `.runtime/diagnostics/p8-sprintz/`; no source or generated binary was committed. P8 qualification, S3 behavior, flash footprint, actual radio latency, and hardware energy remain open/unknown. No hardware or flashing was used; no architecture selected.

## P9 seasonal detector pilot — synthetic, unqualified

The deterministic 90-day hourly trace has 2,160 samples; its 24-hour profile was fit only on the first 60 days. The held-out 30 days include drift, 53 missing samples, four resets, two unusual-day events, and eight known anomaly hours. All four representations restored the complete Int32 values, masks, and reset flags exactly before detector scoring. Their held-out decision hashes matched.

| Representation | Complete B | Encode wall/CPU median ms | Decode wall/CPU median ms | Query wall/CPU median ms | Encode/decode samples/s | TP/FP/FN; event delay h |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Raw + Zstandard | 3,414 | 0.295 / 0.296 | 0.218 / 0.219 | 0.185 / 0.185 | 7,312,466 / 9,894,731 | 8/0/0; 0,0 |
| Delta + Zstandard | 2,625 | 1.128 / 1.128 | 1.327 / 1.327 | 0.189 / 0.190 | 1,914,705 / 1,627,717 | 8/0/0; 0,0 |
| XOR + Zstandard | 3,611 | 0.635 / 0.635 | 1.064 / 1.064 | 0.192 / 0.192 | 3,403,633 / 2,030,787 | 8/0/0; 0,0 |
| Seasonal residual + Zstandard | 2,708 | 0.479 / 0.479 | 0.613 / 0.614 | 0.184 / 0.184 | 4,511,212 / 3,520,868 | 8/0/0; 0,0 |

Each candidate used one warm-up and three measured trials. Min/median/max wall and CPU values are in the result JSON. A late/fused seasonal-residual path computed the same detector decisions without restoring the full trace: setup wall/CPU median 0.003305/0.003356 ms; query wall/CPU median 0.169/0.169 ms. GNU `time -v` reported 16,004 KiB peak RSS for the whole timed command, not per representation.

This is synthetic warm in-process evidence, not CURRENT/SYNAPSE data, an operational control or AI claim. No real-data or anomaly-performance inference is supported. Keep P9 open and unqualified; retain candidates as controls and defer architecture selection. The run used existing Zstandard 0.26.0 only; no new dependency.

Command from `projects/LAB-001`: `/usr/bin/time -v timeout --signal=TERM 180s sh -c '.venv/bin/python -B .runtime/diagnostics/p9-seasonal/experiment.py > .runtime/diagnostics/p9-seasonal/stdout.log 2> .runtime/diagnostics/p9-seasonal/stderr.log'` (exit 0). Script, command, stdout/stderr, result JSON, status, and RSS output are preserved in `.runtime/diagnostics/p9-seasonal/`.

## P10 numeric-exact profile — one accepted prepared block

The prepared Currie 512×512 input passed sample/mask SHA-256 validation. One accepted 256×256 block at `(0,0)` (65,536 valid samples; block SHA-256 `ebf463a99b786f092806f0916104c29a1613c20f46460de76966dd580157fab9`) was encoded and decoded with `numeric_exact` and Pco on identical bytes/mask. Both round-tripped bitwise exactly. One warm-up and three timed trials were separate from one cProfile encode and decode.

| Candidate | Complete block bytes | Encode wall / CPU median ms | Decode wall / CPU median ms | Encode / decode samples/s |
| --- | ---: | ---: | ---: | ---: |
| numeric_exact + external raw mask | 286,751 | 201.732 / 201.235 | 201.203 / 201.069 | 324,867 / 325,721 |
| Pco frame (mask included) | 211,918 | 2.863 / 2.863 | 0.285 / 0.285 | 22,893,473 / 230,139,840 |

The exact frame alone was 221,215 B plus 65,536 B external mask; Pco included its mask in the frame. cProfile cumulative hotspots were `_pack_unsigned` (0.221 s encode), `_unpack_unsigned` (0.238 s decode), and `_predict`/`_inverse` (0.037/0.036 s); profile-instrumented times are not the timed medians. Min/max trial values and full top-function tables are in `.runtime/diagnostics/p10-profile/result.json` and `numeric_exact_cprofile.txt`.

Context: existing five-window 256-block screening reported Pco at 18,385,947 B, 0.073763 s encode, 0.007297 s decode; `numeric-exact+fallback` at 25,485,468 B, 3.078568 s encode, 3.002230 s decode. That fallback candidate was not selected. The one-block slow path is unselected and uncompetitive; no end-to-end deployed hotspot justifies native optimization. P10 is profiling evidence only; no native build, format selection, or IDEA completion.

Command from `projects/LAB-001`: `timeout --signal=TERM 120s .venv/bin/python -B .runtime/diagnostics/p10-profile/experiment.py` (exit 0). Script, command, stdout/stderr, binary profiles, text profile, JSON, and status are under `.runtime/diagnostics/p10-profile/`. No network or new dependency.
