"""Bounded, source-validated GeoTIFF codec trials for LAB-001."""

import hashlib
import math
import ctypes
import ctypes.util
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

def normalized_number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (TypeError, ValueError):
        return None


def read_libtiff_metadata(path):
    library_name = ctypes.util.find_library("tiff")
    if not library_name:
        return {"available": False, "libtiff_version": None, "libtiff_version_status": "unavailable", "reason": "libtiff unavailable"}
    try:
        lib = ctypes.CDLL(library_name)
        lib.TIFFOpen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        lib.TIFFOpen.restype = ctypes.c_void_p
        lib.TIFFGetField.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.TIFFGetField.restype = ctypes.c_int
        lib.TIFFClose.argtypes = [ctypes.c_void_p]
        lib.TIFFClose.restype = None
        version_function = getattr(lib, "TIFFGetVersion", None)
        libtiff_version = None
        if version_function is not None:
            version_function.restype = ctypes.c_char_p
            version_raw = version_function()
            libtiff_version = version_raw.decode("utf-8", "replace").strip() if version_raw else None
    except (AttributeError, OSError, TypeError, ctypes.ArgumentError) as error:
        return {"available": False, "libtiff_version": None, "libtiff_version_status": "unavailable", "reason": f"{type(error).__name__}: {error}"}
    handle = lib.TIFFOpen(os.fsencode(path), b"r")
    if not handle:
        return {"available": False, "libtiff_version": libtiff_version, "libtiff_version_status": "available" if libtiff_version else "unavailable", "reason": "libtiff could not open TIFF"}
    try:
        compression = ctypes.c_uint16()
        has_compression = bool(lib.TIFFGetField(handle, 259, ctypes.byref(compression)))
        metadata_ptr = ctypes.c_char_p()
        has_metadata = bool(lib.TIFFGetField(handle, 42112, ctypes.byref(metadata_ptr)))
        metadata = {}
        parse_error = None
        if has_metadata and metadata_ptr.value:
            try:
                root = ET.fromstring(metadata_ptr.value)
                for item in root.iter("Item"):
                    name = item.attrib.get("name")
                    if item.attrib.get("domain") == "IMAGE_STRUCTURE" and name in {"COMPRESSION_REVERSIBILITY", "MAX_Z_ERROR"}:
                        metadata[name] = (item.text or "").strip()
            except ET.ParseError as error:
                parse_error = f"{type(error).__name__}: {error}"
        return {
            "available": True,
            "libtiff_version": libtiff_version,
            "libtiff_version_status": "available" if libtiff_version else "unavailable",
            "compression_tag_259": int(compression.value) if has_compression else None,
            "gdal_metadata_tag_42112": metadata,
            "metadata_parse_error": parse_error,
        }
    finally:
        lib.TIFFClose(handle)

def codec_evidence(options, structure, tags=None, advertised=True, tiff=None):
    tags = tags or {}
    tiff = tiff or {"available": False}
    tiff_metadata = tiff.get("gdal_metadata_tag_42112") or {}
    requested = {key.upper(): str(value).strip() for key, value in options.items()}
    compression = requested.get("COMPRESS", "NONE").upper()
    advertised_options = advertised if isinstance(advertised, dict) else {}
    advertised_ok = advertised_option(options, advertised_options) if advertised_options else bool(advertised)
    advertised_report = {key: sorted(values) for key, values in advertised_options.items()}
    tagged_compression_raw = tags.get("COMPRESSION") or tags.get("TIFFTAG_COMPRESSION")
    if tagged_compression_raw is None and tiff.get("available"):
        tagged_compression_raw = tiff.get("compression_tag_259")
    tag_compression_unresolved = False
    if str(tagged_compression_raw).strip() == "1":
        tagged_compression = "NONE"
    elif tagged_compression_raw is not None and str(tagged_compression_raw).strip().isdigit():
        tagged_compression = None
        tag_compression_unresolved = True
    else:
        tagged_compression = str(tagged_compression_raw).strip().upper() if tagged_compression_raw is not None else None
    structure_compression = str(structure.get("COMPRESSION") or "").strip().upper() or None
    tag_compression_unresolved = tag_compression_unresolved and not structure_compression
    stored_compression = structure_compression or tagged_compression
    stored_compression_source = "IMAGE_STRUCTURE" if structure_compression else ("TIFF_TAG" if tagged_compression else None)
    structure_error = structure.get("MAX_Z_ERROR")
    tagged_error = tags.get("MAX_Z_ERROR")
    if tagged_error is None:
        tagged_error = tags.get("TIFFTAG_MAX_Z_ERROR")
    tiff_error = tiff_metadata.get("MAX_Z_ERROR")
    if tagged_error is None:
        tagged_error = tiff_error
    structure_predictor = structure.get("PREDICTOR")
    tagged_predictor = tags.get("PREDICTOR")
    if tagged_predictor is None:
        tagged_predictor = tags.get("TIFFTAG_PREDICTOR")
    stored_predictor = structure_predictor if structure_predictor is not None else tagged_predictor
    stored_predictor_source = "IMAGE_STRUCTURE" if structure_predictor is not None else ("TIFF_TAG" if tagged_predictor is not None else None)
    predictor_conflict = structure_predictor is not None and tagged_predictor is not None and (
        normalized_number(structure_predictor) is None or normalized_number(tagged_predictor) is None
        or normalized_number(structure_predictor) != normalized_number(tagged_predictor)
    )
    stored_error = structure_error if structure_error is not None else tagged_error
    stored_error_source = (
        "IMAGE_STRUCTURE" if structure_error is not None else
        "TIFF_TAG" if tags.get("MAX_Z_ERROR") is not None or tags.get("TIFFTAG_MAX_Z_ERROR") is not None else
        "TIFF_GDAL_METADATA" if tiff_error is not None else None
    )
    compression_conflict = bool(
        structure_compression and tagged_compression and structure_compression != tagged_compression
        and not (structure_compression.startswith("LERC") and tagged_compression.startswith("LERC"))
    )
    error_conflict = structure_error is not None and tagged_error is not None and (
        normalized_number(structure_error) is None or normalized_number(tagged_error) is None
        or normalized_number(structure_error) != normalized_number(tagged_error)
    )
    evidence = {
        "requested_options": requested,
        "advertised_options": advertised_report or {"supported": advertised_ok},
        "advertised": advertised_ok,
        "stored_image_structure": dict(structure),
        "stored_tags": dict(tags),
        "libtiff_metadata": tiff,
        "stored_compression": stored_compression or None,
        "stored_compression_source": stored_compression_source,
        "stored_compression_tag_raw": tagged_compression_raw,
        "stored_compression_tag_unresolved": tag_compression_unresolved,
        "stored_max_z_error": stored_error,
        "stored_max_z_error_source": stored_error_source,
        "stored_compression_reversibility": tiff_metadata.get("COMPRESSION_REVERSIBILITY"),
        "requested_predictor": requested.get("PREDICTOR"),
        "stored_predictor": stored_predictor,
        "stored_predictor_source": stored_predictor_source,
        "predictor_verification": "not_requested" if "PREDICTOR" not in requested else "unverified",
        "metadata_conflict": compression_conflict or error_conflict or predictor_conflict,
        "exact_reconstruction": None,
        "lerc_zero_note": "GDAL documents MAX_Z_ERROR default 0 as lossless; a reversibility tag is recorded but does not prove the requested numeric setting.",
    }
    if not advertised_ok:
        evidence["status"] = "unsupported"
        return evidence
    if compression_conflict or error_conflict or predictor_conflict:
        evidence["status"] = "contradictory"
        return evidence
    if tag_compression_unresolved:
        evidence["status"] = "unverified"
        return evidence
    if stored_compression and stored_compression != compression:
        supported_compressions = advertised_options.get("COMPRESS", set())
        evidence["status"] = "fallback" if stored_compression in supported_compressions else "contradictory"
        return evidence
    if not stored_compression:
        evidence["status"] = "missing"
        return evidence
    if compression in {"LERC", "LERC_ZSTD"}:
        if stored_error is None:
            evidence["status"] = "missing"
            return evidence
        actual_error, requested_error = normalized_number(stored_error), normalized_number(requested.get("MAX_Z_ERROR"))
        if actual_error is None or requested_error is None:
            evidence["status"] = "contradictory"
            return evidence
        if actual_error != requested_error:
            evidence["status"] = "fallback" if actual_error > requested_error else "contradictory"
            return evidence
    if "PREDICTOR" in requested:
        if stored_predictor is None:
            evidence["predictor_verification"] = "missing"
            evidence["status"] = "missing"
            return evidence
        actual_predictor = normalized_number(stored_predictor)
        requested_predictor = normalized_number(requested["PREDICTOR"])
        if actual_predictor is None or requested_predictor is None:
            evidence["predictor_verification"] = "contradictory"
            evidence["status"] = "contradictory"
            return evidence
        if actual_predictor != requested_predictor:
            supported = {normalized_number(value) for value in advertised_options.get("PREDICTOR", set())}
            evidence["predictor_verification"] = "fallback" if actual_predictor in supported else "contradictory"
            evidence["status"] = evidence["predictor_verification"]
            return evidence
        evidence["predictor_verification"] = "matched"
    evidence["status"] = "matched"
    return evidence


def candidate_status(evidence, byte_exact, analytical_status=None):
    evidence["exact_reconstruction"] = bool(byte_exact)
    if evidence["status"] == "unsupported":
        return "unsupported"
    if not byte_exact:
        return "mismatch"
    if evidence["status"] != "matched":
        return evidence["status"]
    if analytical_status == "incomplete":
        return "analytical_incomplete"
    if analytical_status == "mismatch":
        return "mismatch"
    return "ok"


def candidate_trial_status(evidence, checks):
    if not checks.get("raw_values", False):
        return "mismatch"
    if not all(checks.values()):
        return "candidate_failed"
    return candidate_status(evidence, True)


def analytical_status(products, expected):
    if any(product["status"] == "mismatch" for product in products):
        return "mismatch"
    if len(products) != expected:
        return "incomplete"
    return "exact" if all(product["status"] == "exact" for product in products) else "incomplete"


def benchmark_outcome(before, after, failed, codec_unverified, derived_unverified, has_candidate, unsupported_required=0):
    stable = all(before.get(key) == after.get(key) for key in ("etag", "last_modified", "content_length")) and bool(after["etag"] or after["last_modified"])
    if not stable or failed:
        return stable, "failed", 1
    if codec_unverified or derived_unverified or unsupported_required or not has_candidate:
        return stable, "completed_unqualified", 2
    return stable, "completed", 0



def advertised_option(options, advertised):
    return all(key.upper() in advertised and (not advertised[key.upper()] or str(value).upper() in advertised[key.upper()])
               for key, value in options.items())


TRIALS = 3


def prepare_window_dataset(gdal, item, data_type, source_gt, source_projection, nodata, scale, offset, unit):
    xoff, yoff, width, height = item["window"]
    dataset = gdal.GetDriverByName("MEM").Create("", width, height, 1, data_type)
    dataset.SetGeoTransform((source_gt[0] + xoff * source_gt[1] + yoff * source_gt[2], source_gt[1], source_gt[2],
                             source_gt[3] + xoff * source_gt[4] + yoff * source_gt[5], source_gt[4], source_gt[5]))
    dataset.SetProjection(source_projection)
    output_band = dataset.GetRasterBand(1)
    if output_band.WriteRaster(0, 0, width, height, item["sample_bytes"], buf_type=data_type) != 0:
        raise RuntimeError("prepared MEM sample write failed")
    if nodata is not None:
        output_band.SetNoDataValue(nodata)
    if scale is not None:
        output_band.SetScale(scale)
    if offset is not None:
        output_band.SetOffset(offset)
    if unit:
        output_band.SetUnitType(unit)
    if output_band.CreateMaskBand(gdal.GMF_PER_DATASET) != 0:
        raise RuntimeError("prepared MEM mask creation failed")
    if output_band.GetMaskBand().WriteRaster(0, 0, width, height, item["mask_bytes"], buf_type=gdal.GDT_Byte) != 0:
        raise RuntimeError("prepared MEM mask write failed")
    return dataset


def output_sizes(path):
    primary = path.stat().st_size
    sidecars = sum(sidecar.stat().st_size for sidecar in path.parent.glob(path.name + ".*") if sidecar.is_file())
    return {"tiff_bytes": primary, "sidecar_bytes": sidecars, "representation_bytes": primary + sidecars}


def encode_trials(gdal, source_window, temp_dir, window_index, candidate_index, creation):
    timings, sizes, paths = [], [], []
    for trial in range(TRIALS):
        path = Path(temp_dir) / f"{window_index}-{candidate_index}-{trial}.tif"
        started = time.perf_counter()
        output = gdal.Translate(str(path), source_window, format="GTiff", creationOptions=creation)
        if output is None:
            raise RuntimeError("GDAL Translate returned None")
        output.FlushCache()
        output = None
        timings.append(time.perf_counter() - started)
        sizes.append(output_sizes(path))
        paths.append(path)
    return paths, timings, sizes
def median_summary(values):
    if not values:
        return {"median": None, "min": None, "max": None}
    ordered = sorted(values)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    return {"median": median, "min": ordered[0], "max": ordered[-1]}
def decode_trial(gdal, path, options, advertised, errors, candidate_error_start, source_band, raw, mask, width, height, expected_gt, source_projection):
    error_start = candidate_error_start
    reopen_started = time.perf_counter()
    decoded = gdal.Open(str(path), gdal.GA_ReadOnly)
    reopen_seconds = time.perf_counter() - reopen_started
    if decoded is None:
        raise RuntimeError("encoded output reopen failed")
    try:
        output_band = decoded.GetRasterBand(1)
        started = time.perf_counter()
        actual = output_band.ReadRaster(0, 0, width, height, buf_type=source_band.DataType)
        output_mask = output_band.GetMaskBand().ReadRaster(0, 0, width, height, buf_type=gdal.GDT_Byte)
        decode_read_seconds = time.perf_counter() - started
        validation_started = time.perf_counter()
        output_structure = decoded.GetMetadata("IMAGE_STRUCTURE") or {}
        tiff_evidence = read_libtiff_metadata(path)
        evidence = codec_evidence(options, output_structure, decoded.GetMetadata("TIFF") or {}, advertised, tiff_evidence)
        byte_exact = actual == raw
        output_block_size = output_band.GetBlockSize()
        checks = {
            "datatype": output_band.DataType == source_band.DataType,
            "raw_values": byte_exact,
            "mask_values": output_mask == mask,
            "window_size": [decoded.RasterXSize, decoded.RasterYSize] == [width, height],
            "geotransform": decoded.GetGeoTransform() == expected_gt,
            "projection": decoded.GetProjection() == source_projection,
            "nodata": output_band.GetNoDataValue() == source_band.GetNoDataValue(),
            "scale": output_band.GetScale() == source_band.GetScale(),
            "offset": output_band.GetOffset() == source_band.GetOffset(),
            "unit": output_band.GetUnitType() == source_band.GetUnitType(),
            "block_size": output_block_size == [512, 512],
            "gdal_clean": not errors[error_start:],
        }
        status = candidate_trial_status(evidence, checks)
        validation_seconds = time.perf_counter() - validation_started
        return {
            "status": status,
            "checks": checks,
            "evidence": evidence,
            "byte_exact": byte_exact,
            "output_block_size": output_block_size,
            "output_datatype": gdal.GetDataTypeName(output_band.DataType),
            "output_image_structure": output_structure,
            "gdal_errors": errors[error_start:],
            "reopen_seconds": reopen_seconds,
            "decode_read_seconds": decode_read_seconds,
            "validation_seconds": validation_seconds,
        }
    finally:
        decoded = None





def derived_equivalence(source_window, encoded_window, product, gdal, errors):
    settings = {"format": "MEM", "scale": 1, "zFactor": 1, "computeEdges": False}
    if product in {"slope", "aspect"}:
        settings["alg"] = "Horn"
    else:
        settings.update({"azimuth": 315, "altitude": 45})
    error_start = len(errors)
    try:
        source_transform_started = time.perf_counter()
        source_result = gdal.DEMProcessing("", source_window, product, options=gdal.DEMProcessingOptions(**settings))
        source_transform_seconds = time.perf_counter() - source_transform_started
        if source_result is None:
            raise RuntimeError("source DEMProcessing returned None")
        encoded_transform_started = time.perf_counter()
        encoded_result = gdal.DEMProcessing("", encoded_window, product, options=gdal.DEMProcessingOptions(**settings))
        encoded_transform_seconds = time.perf_counter() - encoded_transform_started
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
        return {"status": status, "settings": settings, "checks": checks, "source_transform_seconds": source_transform_seconds, "encoded_transform_seconds": encoded_transform_seconds, "gdal_errors": gdal_errors}
    except Exception as error:
        return {"status": "unverified", "settings": settings, "error": f"{type(error).__name__}: {error}", "gdal_errors": errors[error_start:]}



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
    source_open_started = time.perf_counter()
    source = gdal.Open("/vsicurl/" + URL, gdal.GA_ReadOnly)
    source_open_seconds = time.perf_counter() - source_open_started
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
        acquisition_started = time.perf_counter()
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
            "source_window_read_acquisition_decode_seconds": time.perf_counter() - acquisition_started,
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
            prepare_started = time.perf_counter()
            window_source = prepare_window_dataset(gdal, item, band.DataType, source_gt, source_projection,
                                                   band.GetNoDataValue(), band.GetScale(), band.GetOffset(), band.GetUnitType())
            preparation_seconds = time.perf_counter() - prepare_started
            for candidate_index, (name, options) in enumerate(CANDIDATES):
                unsupported = not advertised_option(options, advertised)
                required = name in {"NONE", "LERC max error 0", "LERC_ZSTD max error 0"}
                if unsupported:
                    item["results"].append({"candidate": name, "status": "unsupported", "required": required, "options": options})
                    continue


                path = Path(temp_dir) / f"{window_index}-{candidate_index}.tif"
                creation = PROFILE + [f"{key}={value}" for key, value in options.items()]
                error_start = len(errors)
                try:
                    paths, encode_trial_seconds, encoded_sizes = encode_trials(
                        gdal, window_source, temp_dir, window_index, candidate_index, creation)
                    encode_seconds = median_summary(encode_trial_seconds)["median"]
                    representation_sizes = [size["representation_bytes"] for size in encoded_sizes]
                    output_bytes = median_summary(representation_sizes)["median"]
                    trial_results = []
                    for trial_path in paths:
                        try:
                            trial_results.append(decode_trial(
                                gdal, trial_path, options, advertised, errors, error_start, band, raw, mask,
                                width, height, expected_gt, source_projection))
                        except Exception as error:
                            trial_results.append({
                                "status": "candidate_failed",
                                "error": f"{type(error).__name__}: {error}",
                                "checks": {},
                                "gdal_errors": errors[error_start:],
                            })
                    trial_statuses = [trial["status"] for trial in trial_results]
                    if "mismatch" in trial_statuses:
                        status = "mismatch"
                    elif "candidate_failed" in trial_statuses:
                        status = "candidate_failed"
                    elif len(set(trial_statuses)) == 1:
                        status = trial_statuses[0]
                    else:
                        status = "contradictory"
                    check_names = set().union(*(trial.get("checks", {}) for trial in trial_results))
                    checks = {key: all(trial.get("checks", {}).get(key, False) for trial in trial_results)
                              for key in sorted(check_names)}
                    if not checks:
                        checks = {"trial_validation": False}
                    trial_evidence = [trial.get("evidence") for trial in trial_results]
                    evidence = next((entry for entry in reversed(trial_evidence) if entry is not None), None)
                    byte_exact = all(trial.get("byte_exact", False) for trial in trial_results)
                    output_block_size = next((trial.get("output_block_size") for trial in reversed(trial_results)
                                              if trial.get("output_block_size") is not None), None)
                    output_datatype_name = next((trial.get("output_datatype") for trial in reversed(trial_results)
                                                 if trial.get("output_datatype") is not None), None)
                    output_structure = next((trial.get("output_image_structure") for trial in reversed(trial_results)
                                             if trial.get("output_image_structure") is not None), {})
                    reopen_trial_seconds = [trial.get("reopen_seconds") for trial in trial_results]
                    decode_trial_seconds = [trial.get("decode_read_seconds") for trial in trial_results]
                    validation_trial_seconds = [trial.get("validation_seconds") for trial in trial_results]
                    reopen_stats = median_summary([value for value in reopen_trial_seconds if value is not None])
                    decode_stats = median_summary([value for value in decode_trial_seconds if value is not None])
                    validation_stats = median_summary([value for value in validation_trial_seconds if value is not None])
                    candidate_errors = errors[error_start:]
                    end_to_end_phases = (
                        source_open_seconds, item["source_window_read_acquisition_decode_seconds"],
                        preparation_seconds, encode_seconds, reopen_stats["median"],
                        decode_stats["median"], validation_stats["median"],
                    )
                    end_to_end_seconds = sum(end_to_end_phases) if all(value is not None for value in end_to_end_phases) else None
                    item["results"].append({
                        "candidate": name,
                        "status": status,
                        "required": name in {"NONE", "LERC max error 0", "LERC_ZSTD max error 0"},
                        "options": options,
                        "codec_evidence": evidence,
                        "trial_codec_evidence": trial_evidence,
                        "trial_validation_statuses": trial_statuses,
                        "trial_checks": [trial.get("checks", {}) for trial in trial_results],
                        "shared_creation_options": PROFILE,
                        "output_block_size": output_block_size,
                        "output_datatype": output_datatype_name,
                        "output_image_structure": output_structure,
                        "checks": checks,
                        "gdal_errors": candidate_errors,
                        "bytes": output_bytes,
                        "raw_sample_bytes": sample_bytes,
                        "bytes_per_sample": output_bytes / sample_count,
                        "compression_ratio": (sample_bytes + len(mask)) / output_bytes,
                        "raw_comparison_bytes": sample_bytes + len(mask),
                        "compression_ratio_scope": "source sample bytes plus one-byte-per-pixel mask divided by complete TIFF-and-sidecar representation bytes; includes metadata, masks, and padding",
                        "valid_sample_compression_ratio_scope": "valid raster sample bytes divided by complete TIFF-and-sidecar representation bytes",
                        "pure_codec_seconds": None,
                        "pure_codec_timing_status": "unavailable; GTiff Translate fuses codec work with TIFF writing and finalization",
                        "source_timing_scope": "source_open_seconds is separate; window timing fuses remote acquisition, RasterIO, and decode, which GDAL does not expose separately here",
                        "raw_valid_sample_bytes": sample_bytes * item["valid_count"] / sample_count,
                        "valid_sample_compression_ratio": sample_bytes * item["valid_count"] / sample_count / output_bytes,
                        "bytes_per_valid_sample": output_bytes / item["valid_count"] if item["valid_count"] else None,
                        "full_tiff_bytes_including_tags_masks_padding": median_summary([size["tiff_bytes"] for size in encoded_sizes])["median"],
                        "primary_tiff_bytes_trials": [size["tiff_bytes"] for size in encoded_sizes],
                        "sidecar_bytes_trials": [size["sidecar_bytes"] for size in encoded_sizes],
                        "complete_output_representation_bytes": output_bytes,
                        "payload_bytes": None,
                        "payload_bytes_status": "unavailable; TIFF tile payload offsets and byte counts are not measured",
                        "size_scope_note": "primary TIFF size includes tags, internally stored masks, tile data, and padding; sidecars are counted separately and in complete representation bytes",
                        "complete_output_bytes_trials": representation_sizes,
                        "encode_write_seconds_trials": encode_trial_seconds,
                        "encode_trial_count": len(paths),
                        "encode_write_seconds_min": min(encode_trial_seconds),
                        "encode_write_seconds_max": max(encode_trial_seconds),
                        "reopen_seconds_trials": reopen_trial_seconds,
                        "reopen_seconds_median": reopen_stats["median"],
                        "reopen_seconds_min": reopen_stats["min"],
                        "reopen_seconds_max": reopen_stats["max"],
                        "reopen_trial_count": sum(value is not None for value in reopen_trial_seconds),
                        "decode_read_seconds_trials": decode_trial_seconds,
                        "decode_trial_count": sum(value is not None for value in decode_trial_seconds),
                        "decode_read_seconds_median": decode_stats["median"],
                        "decode_read_seconds": decode_stats["median"],
                        "decode_read_seconds_min": decode_stats["min"],
                        "decode_read_seconds_max": decode_stats["max"],
                        "validation_seconds_trials": validation_trial_seconds,
                        "validation_trial_count": sum(value is not None for value in validation_trial_seconds),
                        "validation_seconds": validation_stats["median"],
                        "validation_seconds_min": validation_stats["min"],
                        "validation_seconds_max": validation_stats["max"],
                        "source_window_read_acquisition_decode_seconds": item["source_window_read_acquisition_decode_seconds"],
                        "source_open_seconds": source_open_seconds,
                        "input_preparation_seconds": preparation_seconds,
                        "timing_note": "Encode and finalized TIFF write cannot be separated by GTiff Translate; values include both.",
                        "codec_end_to_end_median_seconds": end_to_end_seconds,
                        "end_to_end_scope": "source open/window read plus MEM preparation and per-trial median of three encode/finalize, reopen, decode, and validation phases; analytical transforms timed separately",
                        "encode_write_seconds_median": encode_seconds,
                        "reopen_seconds": reopen_stats["median"],
                        "decode_samples_per_second": sample_count / decode_stats["median"] if decode_stats["median"] else None,
                        "encode_samples_per_second": sample_count / encode_seconds if encode_seconds else None,
                        "byte_exact": byte_exact,
                    })
                    if name == "PREDICTOR=3+ZSTD" and status == "ok":
                        predictor_path = paths[-1]
                except Exception as error:
                    item["results"].append({"candidate": name, "status": "candidate_failed", "options": options,
                                            "error": f"{type(error).__name__}: {error}", "gdal_errors": errors[error_start:]})
            if width == 1280:
                try:
                    if predictor_path is None:
                        raise RuntimeError("verified PREDICTOR=3+ZSTD output unavailable")
                    source_window = window_source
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

            item["analytical_status"] = analytical_status(item["derived_products"], 3) if width == 1280 else "not_measured"
    after = head()
    stable = all(before.get(key) == after.get(key) for key in ("etag", "last_modified", "content_length")) and bool(after["etag"] or after["last_modified"])
    failed = any(not all(item["precheck"].values()) or any(result["status"] in {"candidate_failed", "mismatch"} for result in item["results"]) or any(result["status"] == "mismatch" for result in item["derived_products"]) for item in windows)
    codec_unverified = sum(result["status"] in {"missing", "contradictory", "fallback", "unverified"} for item in windows for result in item["results"])
    unsupported_required = sum(result["status"] == "unsupported" and result.get("required", False) for item in windows for result in item["results"])
    derived_unverified = sum(item.get("analytical_status") == "incomplete" for item in windows)
    stable, status, exit_code = benchmark_outcome(
        before, after, failed, codec_unverified, derived_unverified,
        any(result["status"] == "ok" for item in windows for result in item["results"]),
        unsupported_required,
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
        "command_context": "five bounded windows; each candidate uses three GTiff encode/finalize trials from the same prepared in-memory window; every output is separately reopened, fully decoded, and validated; reopen/decode medians and spread reported; derived slope/hillshade/aspect checks on all 1280 windows; outputs under Lab root",
        "gdal_version": gdal.VersionInfo("--version"),
        "url": URL,
        "head_before": before,
        "head_after": after,
        "validators_stable": stable,
        "source": source_properties,
        "creation_profile": PROFILE,
        "windows": output_windows,
        "aggregate_resource_usage": result_resource,
        "not_measured": ["cache-cold/warm classification (state unknown)", "per-codec memory", "energy"],
        "resource_notes": ["five bounded windows; no full scan", "32 MiB GDAL cache; VSI_CACHE=FALSE; remote cache state unknown", "source windows read once then copied to MEM; codec inputs identical; TIFF encode and finalized write fused by GTiff Translate; derived products in memory; outputs auto-cleaned under Lab root"],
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
