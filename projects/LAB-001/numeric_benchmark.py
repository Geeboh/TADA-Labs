"""Bounded five-window numerical screening using the LAB-001 source contract."""

import hashlib
import json
import statistics
import time
from pathlib import Path

from benchmark import CANDIDATES, SETTINGS, URL, WINDOWS, creation_options, head
from numeric_screen import characterize, decode, screen_candidate

BLOCK_SIZES = (32, 64, 128, 256, 512)
NUMERIC_CANDIDATES = ("zlib", "byte-shuffle+zlib", "xor-previous+zlib")
TRIALS = 3


def tile_samples(raw, width, left, top, block_width, block_height):
    return b"".join(raw[row * width * 4 + left * 4:row * width * 4 + (left + block_width) * 4]
                    for row in range(top, top + block_height))


def tile_mask(mask, width, left, top, block_width, block_height):
    return b"".join(mask[row * width + left:row * width + left + block_width]
                    for row in range(top, top + block_height))


def blocks(raw, mask, width, height, block_size):
    for top in range(0, height, block_size):
        block_height = min(block_size, height - top)
        for left in range(0, width, block_size):
            block_width = min(block_size, width - left)
            yield (tile_samples(raw, width, left, top, block_width, block_height),
                   tile_mask(mask, width, left, top, block_width, block_height),
                   block_width, block_height)


def main():
    from osgeo import gdal

    errors = []
    gdal.PushErrorHandler(lambda level, number, message: errors.append(message))
    for key, value in SETTINGS.items():
        gdal.SetConfigOption(key, value)
    before = head()
    source = gdal.Open("/vsicurl/" + URL, gdal.GA_ReadOnly)
    if source is None:
        raise RuntimeError("GDAL could not open bounded source")
    band = source.GetRasterBand(1)
    output = []
    run_started = time.perf_counter()
    for spec in WINDOWS:
        xoff, yoff, width, height = spec["window"]
        read_started = time.perf_counter()
        raw = band.ReadRaster(xoff, yoff, width, height, buf_type=band.DataType)
        mask = band.GetMaskBand().ReadRaster(xoff, yoff, width, height)
        read_seconds = time.perf_counter() - read_started
        if raw is None or mask is None:
            raise RuntimeError("source window read failed: " + spec["name"])
        sample_hash = hashlib.sha256(raw).hexdigest()
        mask_hash = hashlib.sha256(mask).hexdigest()
        if sample_hash != spec["expected_sample_sha256"] or mask_hash != spec["expected_mask_sha256"]:
            raise RuntimeError("source window hash mismatch: " + spec["name"])
        result = {
            "name": spec["name"], "window": list(spec["window"]),
            "sample_sha256": sample_hash, "mask_sha256": mask_hash,
            "expected_valid": spec["expected_valid"], "expected_nodata": spec["expected_nodata"],
            "window_read_seconds_includes_gdal_vsi_io": read_seconds,
            "characterization": characterize(raw, mask, width, height), "blocks": {},
        }
        for block_size in BLOCK_SIZES:
            totals = {name: 0 for name in NUMERIC_CANDIDATES}
            mask_bytes = constant_blocks = fully_nodata_blocks = partially_masked_blocks = 0
            adaptive_bytes = block_count = 0
            for tile, tile_validity, block_width, block_height in blocks(raw, mask, width, height, block_size):
                valid_count = sum(value != 0 for value in tile_validity)
                mask_bytes += len(tile_validity)
                fully_nodata_blocks += valid_count == 0
                partially_masked_blocks += 0 < valid_count < len(tile_validity)
                patterns = struct_unpack(tile)
                constant_blocks += bool(valid_count) and len({patterns[i] for i, v in enumerate(tile_validity) if v}) == 1
                frames = {name: screen_candidate(tile, name, block_width, block_height, tile_validity)
                          for name in NUMERIC_CANDIDATES}
                for name, frame in frames.items():
                    totals[name] += len(frame)
                adaptive_bytes += min(map(len, frames.values())) + 1
                block_count += 1
            timings = {name: {"encode_seconds": [], "decode_seconds": []} for name in NUMERIC_CANDIDATES}
            for _ in range(TRIALS):
                for name in NUMERIC_CANDIDATES:
                    encode_seconds = decode_seconds = 0.0
                    for tile, tile_validity, block_width, block_height in blocks(raw, mask, width, height, block_size):
                        started = time.perf_counter()
                        frame = screen_candidate(tile, name, block_width, block_height, tile_validity)
                        encode_seconds += time.perf_counter() - started
                        started = time.perf_counter()
                        decoded = decode(frame)
                        decode_seconds += time.perf_counter() - started
                        if (decoded["width"], decoded["height"], decoded["sample"], decoded["mask"]) != (
                                block_width, block_height, tile, tile_validity):
                            raise RuntimeError("screened block round-trip mismatch")
                    timings[name]["encode_seconds"].append(encode_seconds)
                    timings[name]["decode_seconds"].append(decode_seconds)
            performance = {
                name: {"trials": TRIALS,
                       "encode_seconds_median": statistics.median(values["encode_seconds"]),
                       "decode_seconds_median": statistics.median(values["decode_seconds"]),
                       "io_included": False}
                for name, values in timings.items()
            }
            result["blocks"][str(block_size)] = {
                "count": block_count, "mask_raw_bytes_separate": mask_bytes,
                "complete_frame_bytes_including_mask": totals,
                "adaptive_complete_frame_bytes_plus_choice_bytes": adaptive_bytes,
                "constant_valid_blocks": constant_blocks,
                "fully_nodata_blocks": fully_nodata_blocks,
                "partially_masked_blocks": partially_masked_blocks,
                "performance_in_memory_only_no_source_or_file_io": performance,
            }
        output.append(result)
    after = head()
    source = None
    gtiff_options = creation_options(gdal.GetDriverByName("GTiff"), gdal)
    available_compressions = sorted(gtiff_options.get("COMPRESS", set()))
    result = {
        "status": "completed" if before == after else "source_validator_changed",
        "source_url": URL, "head_before": before, "head_after": after,
        "gdal_version": gdal.VersionInfo("--version"),
        "block_sizes": list(BLOCK_SIZES), "trials_per_numeric_candidate": TRIALS,
        "elapsed_seconds_including_window_reads_analysis_and_trials": time.perf_counter() - run_started,
        "existing_gtiff_candidates": [name for name, _ in CANDIDATES],
        "gtiff_compress_options_reported": available_compressions,
        "numeric_candidates": list(NUMERIC_CANDIDATES), "windows": output, "gdal_errors": errors,
        "notes": [
            "The run reads each of five bounded windows once; no statewide download.",
            "Sample and mask hashes must match existing benchmark expectations before evidence is written.",
            "Window read time includes GDAL /vsicurl I/O and source decode; numeric candidate times are in-memory only and exclude I/O.",
            "Three encode/decode trials per candidate and block size; reported time is median whole-window pass time.",
            "Each frame declares width/height and stores raw mask bytes with checksummed sample payload.",
            "Adaptive chooses the smallest complete block frame and adds one choice byte; no global index/container cost.",
            "Numeric candidates use Python zlib. GTiff reports ZSTD; Blosc is absent from GTiff COMPRESS options and no Blosc API was installed or invoked.",
        ],
    }
    path = Path(__file__).resolve().parent / "increment3-numeric-evidence.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": result["status"], "evidence": str(path),
                      "elapsed_seconds": result["elapsed_seconds_including_window_reads_analysis_and_trials"],
                      "windows": len(output), "gdal_errors": errors}, sort_keys=True))
    return 0 if result["status"] == "completed" else 2


def struct_unpack(raw):
    import struct
    return struct.unpack("<" + "I" * (len(raw) // 4), raw)


if __name__ == "__main__":
    raise SystemExit(main())
