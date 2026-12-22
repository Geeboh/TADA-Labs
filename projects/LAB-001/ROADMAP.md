# LAB-001 — Approved IDEA-034 roadmap

**Programme:** Universal Numerical Data Storage & Adaptive Terrain Compression  
**Status:** Formally approved by owner, all sixteen items A–P. Implementation qualification pending.  
**Authoritative evidence:** Owner supplied complete IDEA-034 proposal and approval text in TADA Labs conversation, 22 December 2026.

## Exact approved capability register

| ID | Capability | Priority | Status |
| --- | --- | --- | --- |
| IDEA-034A | Existing terrain format and precision audit | Critical | In progress |
| IDEA-034B | Numerical compression benchmark suite | Critical | In progress |
| IDEA-034C | Optimized GeoTIFF baseline | Critical | In progress |
| IDEA-034D | Specialized numerical codec evaluation | High | Approved |
| IDEA-034E | Lossless predictive residual encoding | High | Approved |
| IDEA-034F | Scaled integer and bit-packed representations | High | Approved |
| IDEA-034G | Adaptive per-block encoding | High | Approved |
| IDEA-034H | Shared numerical terrain access API | High | Approved |
| IDEA-034I | Independent block retrieval and decoding | High | Approved |
| IDEA-034J | Multiresolution residual storage | Research | Approved |
| IDEA-034K | Analytical fidelity qualification | Critical | In progress |
| IDEA-034L | Numerical content-addressed storage | High | Approved |
| IDEA-034M | Recovery-aware numerical compression | High | Approved |
| IDEA-034N | Standard format import and export | High | Approved |
| IDEA-034O | Universal Numerical Data Store | High | Approved |
| IDEA-034P | SENTINEL and CURRENT integration | High | Approved |


## Current checkpoint — IDEA-034A
**Verified:** Read-only remote DEM probe of existing TADA code reference `https://data.source.coop/alexgleith/tasmania-dem-2m/Tasmania_Statewide_2m_DEM_14-08-2021.tif` (2021 source; no download or writes). GDAL 3.13.3; GTiff/COG, LZW; 457618×284791; EPSG:28355; 2 m; Float32; 512×512 blocks; 10 overviews; nodata -3.4028230607370965e+38; no scale, offset or unit. Earlier 64×64 Currie `[130718,56262,64,64]` range 20.0481–38.6696 and Whitemark `[308596,64680,64,64]` range 2.8810–4.8386; neither had nodata or special values.
**Source identity:** HEAD matched ETag `"5a34ece2ace7a74a7f0bf4c8a868acc3-5672"`, Last-Modified `Wed, 29 Nov 2023 03:50:05 GMT`, Content-Length 95158170064. No full-object hash or full-source scan.
**Provider version (TADA ADR-0023, not official metadata):** `Tz0TsEXsJ9Sf3lnP0F_eIN9mens6Zk4Q`. Official metadata [record](https://www.thelist.tas.gov.au/app/content/data/geo-meta-data-record?detailRecordUID=71619d6d-bb60-490c-a461-504e2b37e2f3): *Tasmania 2 metre Digital Elevation Model*; created/published/revised 24-11-2021; dataset created/completed 14-08-2021; Tasmania incl. King and Flinders, excludes Macquarie; EPSG:28355, AHD, 2 m grid. AHD is provider's stated vertical datum; vertical transformation accuracy has not been independently verified. Provider reports 65% LiDAR; rest 10 m contours, spot heights and water levels; outside LiDAR, source resolution 10 m. Provider reports 94% 3,288 suitable control-point comparisons within 0.5 m vertical; remaining 6% includes up 11.8 m differences and partly unsuitable marks; not per-pixel qualification. Float32/2 m grid does not imply uniform source detail. Raster unit tag empty; TADA manifest labels metres. Licence: CC BY 3.0 AU; attribution: &#84;he LIST ©State &#111;&#102; Tasmania.
**Five-window trial status:** `completed_unqualified` (exit 2); 20 encoding-verified exact, 15 exact-config-unverified, 0 unsupported. 12 derived checks exact, none unverified. All outputs byte exact; one trial per candidate/window; HEAD stable. CPU 7.749427703 s measured during `main` benchmark interval (excludes Python imports and JSON serialization); peak RSS 211,280 KiB is process-lifetime high-water. Both aggregate, not per-codec. Per-codec memory, cold/warm cache and energy unmeasured; remote cache unknown. Source block bytes not measured. No winner. IDEA-034K remains partial: no contours, hydrology, drainage or routing tests.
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
## Proposed execution phases (sequencing does not amend approval)

### Phase 0 — Inventory and integrity (IDEA-034A, K)

Read-only inventory of existing TADA elevation sources, CRS, vertical datum, grid, types, precision, nodata, provenance and licences. Prepare representative Tasmanian coastal plains, mountains, forests, urban/DSM and nodata-boundary fixtures. Define bitwise and numerical fidelity, plus analytical comparison for slopes, hydrology and routing terrain costs. Record hashes and metadata.

**Exit gate:** Reproducible source inventory and fidelity/analytical test protocol.

### Phase 1 — Honest baselines (IDEA-034B, C)

Establish reproducible tests against source BigTIFF and tiled GeoTIFF with DEFLATE, ZSTD, predictor+ZSTD, LERC and LERC_ZSTD when supported. Verify actual lossless modes, supported predictors and driver capabilities. Measure bytes/sample, cold and warm window latency, read amplification, transfer volume, encode/decode throughput, peak RSS, update costs, CPU/energy when measurable, recovery and interoperability.

**Exit gate:** Raw results, environment profile, reproducible scripts and baseline interpretation.

### Phase 2 — Numerical codecs and representations (IDEA-034D–G)

Evaluate LERC, ZFP, SZ3, SPERR, Blosc2+Bitshuffle, FPZIP, FPC, ndzip, ALP, residual predictors + ZSTD, and other compatible techniques. Investigate horizontal, vertical, Lorenzo, MED, Paeth, plane/polynomial and adaptive prediction. Assess exact scaled-integer and bit-packed encoding; any not-exact conversion must be labelled lossy and separately qualified. Compare per-block adaptation against its metadata and decoding costs. Consider Zarr and TileDB as stores, not codecs.

**Exit gate:** Measured trade-offs and justified shortlist; no premature proprietary format.

### Phase 3 — Numerical access and identity (IDEA-034H, I, L, N)

Prototype shared window access, independent decoding, block indices, persistent dataset handles, content-addressed identities, caches, range coalescing, source-aligned processing and interoperable import/export. Cover sparse/no-data and incremental update cases.

**Exit gate:** Bounded-memory, independently verifiable window queries on real sources.

### Phase 4 — Multiresolution and recovery (IDEA-034J, M, O)

Explore coarse plus finer residual layers with bounded reconstruction dependencies. Test corruption, recovery groups, missing metadata, interrupted ingestion, restart/resume, checksums, incremental synchronization and graceful degradation. Evolve the Universal Numerical Data Store for spatial, temporal and multidimensional numerical datasets with units, semantics and precision contracts.

**Exit gate:** Proven bounded failure domain and documented recovery costs.

### Phase 5 — Integration readiness (IDEA-034K, H, O, P)

Prepare compatibility contracts for NEXUS and RESILIENCE; explicitly include the approved SENTINEL and CURRENT integration scope. Evaluate routing, hillshade, hydrology and additional numerical consumers. Provide an adoption dossier only after independent review and benchmarking.

**Exit gate:** Evidence-backed adopt/defer/reject recommendation; TADA admission is a separate decision and **RC1 scope stays unchanged**.

## Non-negotiable qualification criteria

- Lossless authoritative analytical data by default; define bitwise exactness versus numerical equality, especially for floating-point special values, signed zero and nodata masks.
- Lossy representations require explicit purpose-specific opt-in, numerical error bound and analytical qualification. Elevation error alone cannot establish hydrological or slope equivalence.
- Benchmark on identical samples, blocks, caches, resolution, precision and hardware; include index/metadata overhead, random windows and corruption handling.
- Store numerical information according to its intrinsic characteristics, not merely the arrival format.
- Existing approved STD-51–66 govern the research; no new foundational standards are needed.
- No change to TADA RC1 scope or deployment.

## Initial priority

IDEA-034A/B/C/K first: format and precision audit, numerical benchmark suite, optimized GeoTIFF baseline, and analytical fidelity. Next benchmark candidates: LERC_ZSTD, predictor+ZSTD, Blosc2+Bitshuffle and lossless predictive residuals. Follow evidence, not presumed compression improvements.
