"""Bounded, source-validated GeoTIFF codec trials for LAB-001."""

import hashlib
import json
import os
import sys
import tempfile
try:
    import resource
except ImportError:
    resource = None
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

URL = "https://data.source.coop/alexgleith/tasmania-dem-2m/Tasmania_Statewide_2m_DEM_14-08-2021.tif"
WINDOWS = (
    {"name": "Currie 512 block", "window": (130560, 55808, 512, 512), "expected_nodata": 0, "expected_valid": 262144, "expected_sample_sha256": "92c585fea18b1131786c37266496f710c8865b202d98dfed14d5f6b70b2fe084", "expected_mask_sha256": "3b874d3ba46c638fc3094f8e92fb744ca974893873f8885f54e23760f9b6311b"},
    {
        "name": "Currie no-data window",
        "window": (130110, 55654, 1280, 1280),
        "expected_nodata": 240496,
        "expected_valid": 1397904,
        "expected_sample_sha256": "05209bd9e5794a065537bdf78f9f15c5309a37f891c852fa376f3ee9e384e777",
        "expected_mask_sha256": "03bb5c476482d2f45b56d636f082664e92c205f68258c8bb55309f1f9fb96726",
    },
    {
        "name": "Whitemark pilot window",
        "center_lon_lat": [148.017, -40.12],
        "window": (307988, 64072, 1280, 1280),
        "expected_nodata": 597224,
        "expected_valid": 1041176,
        "expected_sample_sha256": "02d362e2c038cae00d79dfba45cedd788908584b2282864a1dc69d2a369db570",
        "expected_mask_sha256": "1da7e09c5b128a19e6229b18a5cfc630b959621416112ffa63a853e30eaed23d",
    },
    {
        "name": "Kunanyi/Mt Wellington",
        "center_lon_lat": [147.236, -42.897],
        "window": (274292, 217988, 1280, 1280),
        "expected_nodata": 0,
        "expected_valid": 1638400,
        "expected_sample_sha256": "22a33828d6cf4574e6d27cf1945026246b803e71720c1074843fe8ca84067b2c",
        "expected_mask_sha256": "914011145a10a3b03be5b0cebf18e3ffa39278c8fe36f730bb2e35dc3ad62ac6",
    },
    {
        "name": "Hobart urban-coordinate DEM (not DSM/routing evidence)",
        "center_lon_lat": [147.3272, -42.8821],
        "window": (278018, 217173, 1280, 1280),
        "expected_nodata": 0,
        "expected_valid": 1638400,
        "expected_sample_sha256": "42067d43b96157db56f0b28c16ec3881b21ef23057b9508f65806c96c132143a",
        "expected_mask_sha256": "914011145a10a3b03be5b0cebf18e3ffa39278c8fe36f730bb2e35dc3ad62ac6",
    },
)
SETTINGS = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_TIMEOUT": "30",
    "GDAL_HTTP_MAX_RETRY": "0",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
    "GDAL_PAM_ENABLED": "NO",
    "PROJ_NETWORK": "OFF",
    "GDAL_NUM_THREADS": "1",
    "VSI_CACHE": "FALSE",
}
PROFILE = ["TILED=YES", "BLOCKXSIZE=512", "BLOCKYSIZE=512"]
CANDIDATES = (
    ("NONE", {"COMPRESS": "NONE"}),
    ("LZW baseline", {"COMPRESS": "LZW"}),
    ("DEFLATE", {"COMPRESS": "DEFLATE"}),
    ("ZSTD", {"COMPRESS": "ZSTD"}),
    ("PREDICTOR=3+ZSTD", {"COMPRESS": "ZSTD", "PREDICTOR": "3"}),
    ("LERC max error 0", {"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}),
    ("LERC_ZSTD max error 0", {"COMPRESS": "LERC_ZSTD", "MAX_Z_ERROR": "0"}),
)


def head():
    request = urllib.request.Request(URL, method="HEAD")
    with urllib.request.urlopen(request, timeout=30) as response:
        return {
            "status": response.status,
            "url": response.geturl(),
            "etag": response.headers.get("ETag"),
            "last_modified": response.headers.get("Last-Modified"),
            "content_length": response.headers.get("Content-Length"),
        }


def creation_options(driver, gdal):
    root = ET.fromstring(driver.GetMetadataItem(gdal.DMD_CREATIONOPTIONLIST) or "")
    result = {}
    for option in root.iter("Option"):
        result[option.attrib.get("name", "").upper()] = {
            value.text.strip().upper() for value in option.findall("Value") if value.text
        }
    return result

def derived_equivalence(source_window, encoded_window, product, gdal, errors):
    settings = {"format": "MEM", "scale": 1, "zFactor": 1, "computeEdges": False}
    if product in {"slope", "aspect"}:
        settings["alg"] = "Horn"
    else:
        settings.update({"azimuth": 315, "altitude": 45})
    error_start = len(errors)
    try:
        source_result = gdal.DEMProcessing("", source_window, product, options=gdal.DEMProcessingOptions(**settings))
        if source_result is None:
            raise RuntimeError("source DEMProcessing returned None")
        encoded_result = gdal.DEMProcessing("", encoded_window, product, options=gdal.DEMProcessingOptions(**settings))
        if encoded_result is None:
            raise RuntimeError("encoded DEMProcessing returned None")
        source_band = source_result.GetRasterBand(1)
        encoded_band = encoded_result.GetRasterBand(1)
        source_raw = source_band.ReadRaster(0, 0, source_result.RasterXSize, source_result.RasterYSize, buf_type=source_band.DataType)
        encoded_raw = encoded_band.ReadRaster(0, 0, encoded_result.RasterXSize, encoded_result.RasterYSize, buf_type=encoded_band.DataType)
        source_mask = source_band.GetMaskBand().ReadRaster(0, 0, source_result.RasterXSize, source_result.RasterYSize, buf_type=gdal.GDT_Byte)
        encoded_mask = encoded_band.GetMaskBand().ReadRaster(0, 0, encoded_result.RasterXSize, encoded_result.RasterYSize, buf_type=gdal.GDT_Byte)
        if source_raw is None or encoded_raw is None or source_mask is None or encoded_mask is None:
            raise RuntimeError("DEMProcessing raw output read returned None")
        checks = {
            "raw_bytes": source_raw == encoded_raw,
            "datatype": source_band.DataType == encoded_band.DataType,
            "dimensions": [source_result.RasterXSize, source_result.RasterYSize] == [encoded_result.RasterXSize, encoded_result.RasterYSize],
            "geotransform": source_result.GetGeoTransform() == encoded_result.GetGeoTransform(),
            "projection": source_result.GetProjection() == encoded_result.GetProjection(),
            "nodata": source_band.GetNoDataValue() == encoded_band.GetNoDataValue(),
            "mask_flags": source_band.GetMaskFlags() == encoded_band.GetMaskFlags(),
            "mask_bytes": source_mask == encoded_mask,
        }
        gdal_errors = errors[error_start:]
        status = "unverified" if gdal_errors else ("exact" if all(checks.values()) else "mismatch")
        return {"status": status, "settings": settings, "checks": checks, "gdal_errors": gdal_errors}
    except Exception as error:
        return {"status": "unverified", "settings": settings, "error": f"{type(error).__name__}: {error}", "gdal_errors": errors[error_start:]}


def benchmark_outcome(before, after, failed, codec_unverified, derived_unverified, has_candidate):
    stable = all(before.get(key) == after.get(key) for key in ("etag", "last_modified", "content_length")) and bool(after["etag"] or after["last_modified"])
    if not stable or failed:
        return stable, "failed", 1
    if codec_unverified or derived_unverified or not has_candidate:
        return stable, "completed_unqualified", 2
    return stable, "completed", 0


def main():
    process_cpu_start = time.process_time()
    before = head()
    if not (before["etag"] or before["last_modified"]):
        print(json.dumps({"status": "stopped", "reason": "HEAD has no source validator", "head_before": before}, sort_keys=True))
        print("Summary: stopped; no source validator.", file=sys.stderr)
        return 2

    from osgeo import gdal

    for key, value in SETTINGS.items():
        gdal.SetConfigOption(key, value)
    gdal.SetCacheMax(32 * 1024 * 1024)
    errors = []
    gdal.PushErrorHandler(lambda level, code, message: errors.append({"level": level, "code": code, "message": message}))
    source = gdal.Open("/vsicurl/" + URL, gdal.GA_ReadOnly)
    if source is None:
        after = head()
        print(json.dumps({"status": "failed", "phase": "source open", "head_before": before, "head_after": after, "gdal_errors": errors}, sort_keys=True))
        print("Summary: source open failed.", file=sys.stderr)
        return 1

    band = source.GetRasterBand(1)
    source_gt = source.GetGeoTransform()
    source_projection = source.GetProjection()
    source_properties = {
        "size": [source.RasterXSize, source.RasterYSize],
        "image_structure": source.GetMetadata("IMAGE_STRUCTURE"),
        "block_size": band.GetBlockSize(),
        "type": gdal.GetDataTypeName(band.DataType),
        "nodata": band.GetNoDataValue(),
        "scale": band.GetScale(),
        "offset": band.GetOffset(),
        "unit": band.GetUnitType(),
        "mask_flags": band.GetMaskFlags(),
        "content_length": before["content_length"],
        "geotransform": list(source_gt),
        "projection": source_projection,
    }

    # Read and validate every bounded source window before making any output.
    windows = []
    for spec in WINDOWS:
        xoff, yoff, width, height = spec["window"]
        raw = band.ReadRaster(xoff, yoff, width, height, buf_type=band.DataType)
        mask = band.GetMaskBand().ReadRaster(xoff, yoff, width, height, buf_type=gdal.GDT_Byte)
        if raw is None or mask is None:
            after = head()
            print(json.dumps({"status": "failed", "phase": "bounded source read", "window": list(spec["window"]), "head_before": before, "head_after": after, "gdal_errors": errors}, sort_keys=True))
            print("Summary: bounded source read failed.", file=sys.stderr)
            return 1
        sample_hash = hashlib.sha256(raw).hexdigest()
        mask_hash = hashlib.sha256(mask).hexdigest()
        nodata_count = mask.count(b"\x00")
        valid_count = len(mask) - nodata_count
        checks = {
            "expected_nodata_count": nodata_count == spec["expected_nodata"],
            "expected_valid_count": "expected_valid" not in spec or valid_count == spec["expected_valid"],
            "sample_sha256": "expected_sample_sha256" not in spec or sample_hash == spec["expected_sample_sha256"],
            "mask_sha256": "expected_mask_sha256" not in spec or mask_hash == spec["expected_mask_sha256"],
        }
        windows.append({
            **spec,
            "sample_bytes": raw,
            "mask_bytes": mask,
            "sample_sha256": sample_hash,
            "mask_sha256": mask_hash,
            "valid_count": valid_count,
            "nodata_count": nodata_count,
            "precheck": checks,
            "results": [],
        })
    if any(not all(item["precheck"].values()) for item in windows):
        after = head()
        output = [{key: value for key, value in item.items() if key not in {"sample_bytes", "mask_bytes"}} for item in windows]
        result = {"status": "failed", "phase": "source evidence precheck", "source": source_properties, "head_before": before, "head_after": after, "windows": output, "gdal_errors": errors}
        print(json.dumps(result, sort_keys=True))
        print("Summary: source precheck failed; no codec outputs created.", file=sys.stderr)
        return 1

    driver = gdal.GetDriverByName("GTiff")
    advertised = creation_options(driver, gdal)
    root = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="lab001-geotiff-", dir=root) as temp_dir:
        for window_index, item in enumerate(windows):
            xoff, yoff, width, height = item["window"]
            raw, mask = item["sample_bytes"], item["mask_bytes"]
            sample_count, sample_bytes = width * height, len(raw)
            expected_gt = (source_gt[0] + xoff * source_gt[1] + yoff * source_gt[2], source_gt[1], source_gt[2],
                           source_gt[3] + xoff * source_gt[4] + yoff * source_gt[5], source_gt[4], source_gt[5])
            predictor_path = None
            item["derived_products"] = []
            for candidate_index, (name, options) in enumerate(CANDIDATES):
                compression = options["COMPRESS"].upper()
                unsupported = compression not in advertised.get("COMPRESS", set())
                unsupported |= "PREDICTOR" in options and "PREDICTOR" not in advertised
                unsupported |= "MAX_Z_ERROR" in options and "MAX_Z_ERROR" not in advertised
                if unsupported:
                    item["results"].append({"candidate": name, "status": "unsupported", "options": options})
                    continue

                path = Path(temp_dir) / f"{window_index}-{candidate_index}.tif"
                creation = PROFILE + [f"{key}={value}" for key, value in options.items()]
                error_start = len(errors)
                try:
                    started = time.perf_counter()
                    output = gdal.Translate(str(path), source, format="GTiff", srcWin=list(item["window"]), creationOptions=creation)
                    if output is None:
                        raise RuntimeError("GDAL Translate returned None")
                    output.FlushCache()
                    output = None
                    encode_seconds = time.perf_counter() - started
                    output_bytes = path.stat().st_size

                    decoded = gdal.Open(str(path), gdal.GA_ReadOnly)
                    if decoded is None:
                        raise RuntimeError("encoded output reopen failed")
                    output_band = decoded.GetRasterBand(1)
                    output_datatype = output_band.DataType
                    output_datatype_name = gdal.GetDataTypeName(output_datatype)
                    started = time.perf_counter()
                    actual = output_band.ReadRaster(0, 0, width, height, buf_type=band.DataType)
                    output_mask = output_band.GetMaskBand().ReadRaster(0, 0, width, height, buf_type=gdal.GDT_Byte)
                    decode_seconds = time.perf_counter() - started
                    output_block_size = output_band.GetBlockSize()
                    output_structure = decoded.GetMetadata("IMAGE_STRUCTURE") or {}
                    reported_compression = output_structure.get("COMPRESSION")
                    reported_predictor = output_structure.get("PREDICTOR")
                    reported_max_error = output_structure.get("MAX_Z_ERROR")
                    compression_verification = "not_exposed" if not reported_compression else ("matched" if reported_compression.upper() == compression else "mismatch")
                    predictor_verification = "not_requested" if "PREDICTOR" not in options else ("not_exposed" if not reported_predictor else ("matched" if reported_predictor == options["PREDICTOR"] else "mismatch"))
                    max_error_verification = "not_requested" if "MAX_Z_ERROR" not in options else ("not_exposed" if reported_max_error is None else ("matched" if reported_max_error == options["MAX_Z_ERROR"] else "mismatch"))
                    candidate_errors = errors[error_start:]
                    config_verified = all(value in {"matched", "not_requested"} for value in (compression_verification, predictor_verification, max_error_verification))
                    checks = {
                        "datatype": output_datatype == band.DataType,
                        "raw_values": actual == raw,
                        "window_size": [decoded.RasterXSize, decoded.RasterYSize] == [width, height],
                        "geotransform": decoded.GetGeoTransform() == expected_gt,
                        "projection": decoded.GetProjection() == source_projection,
                        "nodata": output_band.GetNoDataValue() == band.GetNoDataValue(),
                        "scale": output_band.GetScale() == band.GetScale(),
                        "offset": output_band.GetOffset() == band.GetOffset(),
                        "unit": output_band.GetUnitType() == band.GetUnitType(),
                        "mask_values": output_mask == mask,
                        "block_size": output_block_size == [512, 512],
                        "compression": compression_verification != "mismatch",
                        "predictor": predictor_verification != "mismatch",
                        "max_error": max_error_verification != "mismatch",
                        "gdal_clean": not candidate_errors,
                    }
                    decoded = None
                    item["results"].append({
                        "candidate": name,
                        "status": "candidate_failed" if not all(checks.values()) else ("ok" if config_verified else "exact_config_unverified"),
                        "options": options,
                        "shared_creation_options": PROFILE,
                        "output_block_size": output_block_size,
                        "output_datatype": output_datatype_name,
                        "output_image_structure": output_structure,
                        "compression_verification": compression_verification,
                        "predictor_verification": predictor_verification,
                        "max_error_verification": max_error_verification,
                        "checks": checks,
                        "gdal_errors": candidate_errors,
                        "bytes": output_bytes,
                        "raw_sample_bytes": sample_bytes,
                        "bytes_per_sample": output_bytes / sample_count,
                        "compression_ratio": sample_bytes / output_bytes,
                        "encode_seconds": encode_seconds,
                        "decode_seconds": decode_seconds,
                        "encode_samples_per_second": sample_count / encode_seconds if encode_seconds else None,
                        "decode_samples_per_second": sample_count / decode_seconds if decode_seconds else None,
                        "byte_exact": actual == raw,
                    })
                    if name == "PREDICTOR=3+ZSTD" and item["results"][-1]["status"] == "ok":
                        predictor_path = path
                except Exception as error:
                    item["results"].append({"candidate": name, "status": "candidate_failed", "options": options,
                                            "error": f"{type(error).__name__}: {error}", "gdal_errors": errors[error_start:]})
            if width == 1280:
                try:
                    if predictor_path is None:
                        raise RuntimeError("verified PREDICTOR=3+ZSTD output unavailable")
                    source_window = gdal.Translate("", source, format="MEM", srcWin=list(item["window"]))
                    if source_window is None:
                        raise RuntimeError("Translate-to-MEM returned None")
                    encoded_window = gdal.Open(str(predictor_path), gdal.GA_ReadOnly)
                    if encoded_window is None:
                        raise RuntimeError("compressed window reopen failed")
                    for product in ("slope", "hillshade", "aspect"):
                        derived_error_start = len(errors)
                        check = derived_equivalence(source_window, encoded_window, product, gdal, errors)
                        check["product"] = product
                        check["gdal_errors"] = errors[derived_error_start:]
                        item["derived_products"].append(check)
                except Exception as error:
                    for product in ("slope", "hillshade", "aspect"):
                        item["derived_products"].append({"product": product, "status": "unverified", "error": f"{type(error).__name__}: {error}"})

    after = head()
    stable = all(before.get(key) == after.get(key) for key in ("etag", "last_modified", "content_length")) and bool(after["etag"] or after["last_modified"])
    failed = any(not all(item["precheck"].values()) or any(result["status"] == "candidate_failed" for result in item["results"]) or any(result["status"] == "mismatch" for result in item["derived_products"]) for item in windows)
    codec_unverified = sum(result["status"] == "exact_config_unverified" for item in windows for result in item["results"])
    derived_unverified = sum(result["status"] == "unverified" for item in windows for result in item["derived_products"])
    stable, status, exit_code = benchmark_outcome(
        before, after, failed, codec_unverified, derived_unverified,
        any(result["status"] in {"ok", "exact_config_unverified"} for item in windows for result in item["results"]),
    )
    output_windows = []
    for item in windows:
        output_windows.append({key: value for key, value in item.items() if key not in {"sample_bytes", "mask_bytes"}})
    peak_rss = None
    if resource is not None and sys.platform.startswith("linux"):
        try:
            peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        except (AttributeError, OSError, ValueError):
            pass
    result_resource = {
        "scope": "CPU: benchmark main interval, excluding imports/JSON serialization; RSS: process-lifetime high-water; aggregate, not per-codec.",
        "process_cpu_seconds": time.process_time() - process_cpu_start,
        "process_peak_rss": peak_rss,
        "process_peak_rss_units": "KiB" if peak_rss is not None else None,
        "not_measured": [] if peak_rss is not None else ["process_peak_rss"],
    }
    result = {
        "status": status,
        "command_context": "python3 projects/LAB-001/benchmark.py; five bounded windows; one codec trial per candidate/window plus slope/hillshade/aspect checks on all 1280 windows; temp outputs under Lab root",
        "gdal_version": gdal.VersionInfo("--version"),
        "url": URL,
        "head_before": before,
        "head_after": after,
        "validators_stable": stable,
        "source": source_properties,
        "creation_profile": PROFILE,
        "windows": output_windows,
        "aggregate_resource_usage": result_resource,
        "not_measured": ["cold/warm cache", "per-codec memory", "energy"],
        "resource_notes": ["five bounded windows; no full scan", "32 MiB GDAL cache; VSI_CACHE=FALSE; remote cache state unknown", "derived products in memory; temporary codec outputs auto-cleaned; no persistent outputs"],
        "gdal_errors": errors,
    }
    verified = sum(candidate["status"] == "ok" for item in windows for candidate in item["results"])
    unsupported = sum(candidate["status"] == "unsupported" for item in windows for candidate in item["results"])
    derived_exact = sum(candidate["status"] == "exact" for item in windows for candidate in item["derived_products"])
    print(json.dumps(result, sort_keys=True))
    print(f"Summary: {status}; {verified} verified exact, {codec_unverified} codec config unverified, {unsupported} unsupported; {derived_exact} derived comparisons exact, {derived_unverified} derived unverified.", file=sys.stderr)
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"status": "failed", "error": f"{type(error).__name__}: {error}"}, sort_keys=True))
        print("Summary: benchmark failed.", file=sys.stderr)
        raise SystemExit(1)
