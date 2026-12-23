"""One bounded source read; isolated, reproducible candidate/container trials."""

import hashlib
import importlib.metadata
import json
import os
import select
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from benchmark import SETTINGS, URL, WINDOWS, head
from numeric_screen import (
    _INDEX_ENTRY, _container_index, _decode_container_block, build_container,
    candidate_configs, decode, screen_candidate_timed,
)

BLOCK_SIZES = (32, 64, 128, 256, 512)
CODEC_CANDIDATES = (
    "zlib", "byte-shuffle+zlib", "xor-previous+zlib", "zstd", "byte-shuffle+zstd",
    "xor-previous+zstd", "xor-horizontal+zstd", "xor-vertical+zstd",
    "blosc2-zstd", "blosc2-shuffle+zstd", "blosc2-bitshuffle+zstd", "pco",
)
NUMERIC_EXACT_CANDIDATE = "numeric-exact+fallback"
PCO_CANDIDATE = "pco"
ADAPTIVE_CANDIDATE = "adaptive-best-per-block"
TRIALS = 3
WORKER_TIMEOUT = 300

EXPECTED_WINDOWS = {
    item["name"]: {
        "window": tuple(item["window"]),
        "expected_sample_sha256": item["expected_sample_sha256"],
        "expected_mask_sha256": item["expected_mask_sha256"],
        "expected_valid": item["expected_valid"],
        "expected_nodata": item["expected_nodata"],
    }
    for item in WINDOWS
}


class BenchmarkPrerequisiteError(RuntimeError):
    pass


class BenchmarkVerificationError(RuntimeError):
    pass


def validate_source_head(snapshot):
    if (not isinstance(snapshot, dict) or snapshot.get("status") != 200
            or snapshot.get("url") != URL):
        raise BenchmarkPrerequisiteError("source HEAD did not identify expected HTTP object")
    length = snapshot.get("content_length")
    if not isinstance(length, str) or not length.isdecimal() or int(length) <= 0:
        raise BenchmarkPrerequisiteError("source HEAD lacks usable content length")
    if not any(isinstance(snapshot.get(key), str) and snapshot[key].strip()
               for key in ("etag", "last_modified")):
        raise BenchmarkPrerequisiteError("source HEAD lacks ETag and Last-Modified validators")


def validate_source_identity(before, after):
    validate_source_head(before)
    validate_source_head(after)
    keys = ("status", "url", "etag", "last_modified", "content_length")
    if any(before.get(key) != after.get(key) for key in keys):
        raise BenchmarkVerificationError("source HEAD validators changed during bounded run")


def validate_window_payload(observed, expected, source_size, raw, mask):
    window = observed.get("window")
    if not isinstance(window, (tuple, list)) or tuple(window) != expected["window"]:
        raise BenchmarkVerificationError("window range differs from expected source range")
    if (len(window) != 4 or any(type(value) is not int for value in window)
            or window[0] < 0 or window[1] < 0 or window[2] <= 0 or window[3] <= 0
            or window[0] + window[2] > source_size[0]
            or window[1] + window[3] > source_size[1]):
        raise BenchmarkVerificationError("window range is outside source grid")
    count = window[2] * window[3]
    if len(raw) != count * 4 or len(mask) != count:
        raise BenchmarkVerificationError("window sample or mask byte length mismatch")
    if any(value not in (0, 255) for value in mask):
        raise BenchmarkVerificationError("window mask contains unsupported byte values")
    sample_hash = hashlib.sha256(raw).hexdigest()
    mask_hash = hashlib.sha256(mask).hexdigest()
    if sample_hash != expected["expected_sample_sha256"]:
        raise BenchmarkVerificationError("window sample hash mismatch")
    if mask_hash != expected["expected_mask_sha256"]:
        raise BenchmarkVerificationError("window mask hash mismatch")
    valid = sum(value != 0 for value in mask)
    nodata = count - valid
    if (valid, nodata) != (expected["expected_valid"], expected["expected_nodata"]):
        raise BenchmarkVerificationError("window valid/nodata mask counts mismatch")
    return {
        "valid": valid, "nodata": nodata, "sample_bytes": len(raw), "mask_bytes": len(mask),
        "sample_sha256": sample_hash, "mask_sha256": mask_hash,
    }


def classify_run(before, after, verified_windows, expected_windows, checks_passed=True):
    try:
        validate_source_head(before)
        validate_source_head(after)
    except BenchmarkPrerequisiteError as error:
        return {"status": "missing_prerequisite", "exit_code": 1, "reason": str(error)}
    try:
        validate_source_identity(before, after)
    except BenchmarkVerificationError as error:
        return {"status": "failed", "exit_code": 1, "reason": str(error)}
    if not checks_passed or verified_windows > expected_windows or verified_windows < 0:
        return {"status": "failed", "exit_code": 1, "reason": "required verification checks failed"}
    if verified_windows < expected_windows:
        return {"status": "incomplete", "exit_code": 2, "reason": "intentional bounded smoke scope"}
    return {"status": "completed", "exit_code": 0, "reason": None}


def attempt_paths(root, run_id=None):
    run_id = uuid.uuid4().hex if run_id is None else run_id
    attempts = Path(root) / ".runtime" / "numeric-benchmark-attempts"
    return run_id, attempts / f"{run_id}.json", Path(root) / ".runtime" / "verified-results" / "increment3-specialized-numeric-evidence.json"


def _atomic_json_write(path, value, staging_dir=None):
    path = Path(path)
    temporary_dir = path.parent if staging_dir is None else Path(staging_dir)
    temporary_dir.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.{uuid.uuid4().hex}.", suffix=".tmp",
                                     dir=temporary_dir)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def prepared_input_dir(root, run_id):
    return Path(root) / ".runtime" / "numeric-benchmark-attempts" / f"{run_id}.prepared"


def _atomic_bytes_write(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
def _atomic_compact_json_write(path, value):
    payload = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
    _atomic_bytes_write(path, payload)


def _persist_prepared_window(prepared_dir, index, spec, raw, mask, source_identity,
                             sample_hash, mask_hash):
    prepared_dir = Path(prepared_dir)
    prefix = f"window-{index:02d}"
    sample_file, mask_file = f"{prefix}.sample.f32", f"{prefix}.mask.u8"
    _atomic_bytes_write(prepared_dir / sample_file, raw)
    _atomic_bytes_write(prepared_dir / mask_file, mask)
    record = {
        "name": spec["name"], "window": list(spec["window"]),
        "dimensions": [spec["window"][2], spec["window"][3]],
        "sample_file": sample_file, "mask_file": mask_file,
        "sample_bytes": len(raw), "mask_bytes": len(mask),
        "sample_sha256": sample_hash, "mask_sha256": mask_hash,
        "expected_valid": spec["expected_valid"],
        "expected_nodata": spec["expected_nodata"],
        "source_version": {key: source_identity.get(key)
                           for key in ("url", "etag", "last_modified", "content_length")},
    }
    _atomic_json_write(prepared_dir / f"{prefix}.json", record, staging_dir=prepared_dir)
    return record
def _load_prepared_window(prepared_dir, record, spec, expected_window, source_size):
    if (record.get("name") != spec["name"] or record.get("window") != list(spec["window"])):
        raise BenchmarkVerificationError("prepared window identity does not match requested window")
    names = (record.get("sample_file"), record.get("mask_file"))
    if any(not isinstance(name, str) or Path(name).name != name for name in names):
        raise BenchmarkVerificationError("prepared input paths are invalid")
    raw = (Path(prepared_dir) / names[0]).read_bytes()
    mask = (Path(prepared_dir) / names[1]).read_bytes()
    checked = validate_window_payload(spec, expected_window, source_size, raw, mask)
    if (checked["sample_sha256"] != record.get("sample_sha256")
            or checked["mask_sha256"] != record.get("mask_sha256")):
        raise BenchmarkVerificationError("prepared input hash differs from manifest")
    return raw, mask, checked



def _persist_worker_result(prepared_dir, window_index, phase, candidate, result):
    directory = Path(prepared_dir) / "worker-results" / f"window-{window_index:02d}"
    path = directory / f"{phase}-{candidate}.json"
    _atomic_json_write(path, result, staging_dir=directory)
    return path

def compact_verified_result(result):
    if result.get("status") != "completed" or result.get("verified") is not True:
        raise ValueError("only a completed verified run can be promoted")

    def select(mapping, fields):
        return {field: mapping[field] for field in fields if field in mapping}

    layout_fields = (
        "header_bytes", "metadata_offset", "metadata_length", "index_offset", "index_length",
        "index_entry_bytes", "data_offset", "block_frame_bytes", "global_checksum_bytes",
    )
    warmup_fields = (
        "role", "input_state", "encode_wall_seconds", "encode_cpu_seconds",
        "pure_python_prefilter_wall_seconds", "compressor_call_wall_seconds",
        "frame_assembly_wall_seconds", "pco_roundtrip_validation_wall_seconds",
        "pco_header_bytes", "pco_meta_bytes", "pco_page_bytes", "pco_payload_prefix_bytes",
        "filter_timing_scope",
    )
    timing_fields = (
        "trials", "encode_wall_seconds_median", "decode_wall_seconds_median",
        "encode_cpu_seconds_median", "decode_cpu_seconds_median",
        "pure_python_prefilter_wall_seconds_median", "compressor_call_wall_seconds_median",
        "frame_assembly_wall_seconds_median", "pco_roundtrip_validation_wall_seconds_median",
        "filter_timing_scope", "source_io_included",
    )
    detail_fields = (
        "block_count", "complete_container_bytes", "container_build_wall_seconds",
        "container_build_cpu_seconds", "container_index_validation_wall_seconds",
        "indexed_block_roundtrip_validation_wall_seconds", "exact_accepted_blocks",
        "exact_rejected_blocks", "pco_bitwise_accepted_blocks", "pco_fallback_blocks",
        "fallback_reasons", "fallback_candidate_counts", "timing_sample_kind",
    )
    window_fields = (
        "name", "window", "sample_sha256", "mask_sha256", "expected_valid",
        "expected_nodata", "window_read_seconds_includes_gdal_vsi_io",
        "prepared_input_read_seconds", "input_origin", "dataset_metadata_bytes",
        "best_fixed_candidate_by_block_size", "per_block_adaptive_choice_counts",
    )
    windows = []
    for window in result["windows"]:
        candidates = {}
        for name, measurement in window["candidates"].items():
            blocks = {}
            for size, details in measurement["block_sizes"].items():
                compact = select(details, detail_fields)
                compact["container_layout"] = select(details.get("container_layout", {}), layout_fields)
                compact["warmup_verified_screen_pass"] = select(
                    details.get("warmup_verified_screen_pass", {}), warmup_fields
                )
                trial = details.get("three_trial_timing")
                compact["three_trial_timing"] = select(trial, timing_fields) if trial else None
                fixed = details.get("selected_best_fixed_timing")
                if fixed is not None:
                    compact["selected_best_fixed_timing"] = select(fixed, timing_fields)
                blocks[size] = compact
            candidates[name] = {
                "peak_rss_kib": measurement["peak_rss_kib"],
                "peak_rss_scope": measurement["peak_rss_scope"],
                "block_sizes": blocks,
            }
        windows.append(select(window, window_fields) | {"candidates": candidates})
    keep = (
        "status", "verified", "run_id", "source_url", "head_before", "head_after",
        "gdal_version", "environment_packages", "block_sizes", "trials_per_candidate_at_256",
        "trials_for_selected_fixed_and_adaptive_methods_at_all_sizes",
        "elapsed_seconds_including_window_reads_and_isolated_workers", "worker_processes_per_window",
        "candidate_configs", "gtiff_baseline_predictor3_zstd_complete_bytes_from_increment2",
    )
    return {key: result[key] for key in keep} | {
        "windows": windows, "notes": result["notes"], "attempt_id": result["run_id"]
    }
def promote_verified_result(result, destination, staging_dir):
    compact = compact_verified_result(result)
    _atomic_compact_json_write(destination, compact)
    return compact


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
            yield (left, top,
                   tile_samples(raw, width, left, top, block_width, block_height),
                   tile_mask(mask, width, left, top, block_width, block_height),
                   block_width, block_height)


def _encode_one(candidate, raw, mask, width, height, fallback=None, choice=None):
    if candidate == ADAPTIVE_CANDIDATE:
        selected = choice["candidate"]
        if selected == PCO_CANDIDATE:
            candidate = PCO_CANDIDATE
            fallback = choice.get("fallback")
        elif selected in ("numeric-exact", NUMERIC_EXACT_CANDIDATE):
            candidate = NUMERIC_EXACT_CANDIDATE
            fallback = choice["fallback"]
        else:
            return screen_candidate_timed(raw, selected, width, height, mask)[0], None, selected, None
    if candidate == PCO_CANDIDATE:
        frame, stages = screen_candidate_timed(raw, candidate, width, height, mask)
        validation_started = time.perf_counter()
        try:
            decoded = decode(frame)
            exact = decoded["sample"] == raw and decoded["mask"] == mask
            reason = None if exact else "Pco Float32/mask round-trip mismatch"
        except ValueError as error:
            exact = False
            reason = f"Pco decode rejected block: {error}"
        stages["roundtrip_validation_wall_seconds"] = time.perf_counter() - validation_started
        if exact:
            return frame, None, None, stages
        fallback = fallback or "byte-shuffle+zstd"
        if fallback not in CODEC_CANDIDATES or fallback == PCO_CANDIDATE:
            raise RuntimeError("Pco rejected block without a valid bit-preserving fallback")
        fallback_frame, fallback_stages = screen_candidate_timed(
            raw, fallback, width, height, mask
        )
        return fallback_frame, reason, fallback, {
            "prefilter_wall_seconds": fallback_stages["prefilter_wall_seconds"],
            "compressor_wall_seconds": stages["compressor_wall_seconds"]
                + fallback_stages["compressor_wall_seconds"],
            "frame_assembly_wall_seconds": stages["frame_assembly_wall_seconds"]
                + fallback_stages["frame_assembly_wall_seconds"],
            "filter_scope": "Pco encode/validation plus fallback codec stages",
            "roundtrip_validation_wall_seconds": stages["roundtrip_validation_wall_seconds"],
        }
    if candidate != NUMERIC_EXACT_CANDIDATE:
        frame, stages = screen_candidate_timed(raw, candidate, width, height, mask)
        return frame, None, None, stages
    import numeric_exact
    result = numeric_exact.encode(raw, width, height, mask, predictor="lorenzo", max_bits=64)
    if result["accepted"]:
        frame, stages = screen_candidate_timed(
            raw, "numeric-exact", width, height, mask, encoded_payload=result["frame"]
        )
        return frame, None, "numeric-exact", stages
    if fallback not in CODEC_CANDIDATES:
        raise RuntimeError("numeric_exact rejected block without a valid fallback candidate")
    if fallback == PCO_CANDIDATE:
        frame, pco_reason, selected, stages = _encode_one(
            PCO_CANDIDATE, raw, mask, width, height
        )
        return frame, pco_reason or result["reason"], selected or PCO_CANDIDATE, stages
    frame, stages = screen_candidate_timed(raw, fallback, width, height, mask)
    return frame, result["reason"], fallback, stages


def _event(**fields):
    print(json.dumps({"event": "progress", **fields}, separators=(",", ":")), flush=True)


def _timed_trials(candidate, rows, block_size, fallbacks, choices, trials=TRIALS):
    encode_wall, decode_wall, encode_cpu, decode_cpu = [], [], [], []
    prefilter_pass, compressor_pass, frame_pass, pco_validation_pass = [], [], [], []
    filter_scope = None
    for _ in range(trials):
        frames = []
        prefilter = compressor = frame_assembly = pco_validation = 0.0
        wall_started, cpu_started = time.perf_counter(), time.process_time()
        for index, (_, _, tile, tile_mask, bw, bh) in enumerate(rows):
            fallback = fallbacks.get(str(block_size), [None] * len(rows))[index]
            choice = choices.get(str(block_size), [None] * len(rows))[index]
            frame, _, _, stages = _encode_one(candidate, tile, tile_mask, bw, bh, fallback, choice)
            frames.append(frame)
            if stages and stages["prefilter_wall_seconds"] is not None:
                prefilter += stages["prefilter_wall_seconds"]
            if stages and stages["compressor_wall_seconds"] is not None:
                compressor += stages["compressor_wall_seconds"]
            if stages:
                frame_assembly += stages["frame_assembly_wall_seconds"]
                pco_validation += stages.get("roundtrip_validation_wall_seconds", 0.0)
                filter_scope = stages["filter_scope"]
        encode_wall.append(time.perf_counter() - wall_started)
        encode_cpu.append(time.process_time() - cpu_started)
        prefilter_pass.append(prefilter)
        compressor_pass.append(compressor)
        frame_pass.append(frame_assembly)
        pco_validation_pass.append(pco_validation)
        wall_started, cpu_started = time.perf_counter(), time.process_time()
        for index, frame in enumerate(frames):
            decoded = decode(frame)
            _, _, tile, tile_mask, bw, bh = rows[index]
            if (decoded["width"], decoded["height"], decoded["sample"], decoded["mask"]) != (
                    bw, bh, tile, tile_mask):
                raise RuntimeError("timed block round-trip mismatch")
        decode_wall.append(time.perf_counter() - wall_started)
        decode_cpu.append(time.process_time() - cpu_started)
    return {
        "trials": trials,
        "encode_wall_seconds_median": statistics.median(encode_wall),
        "decode_wall_seconds_median": statistics.median(decode_wall),
        "encode_cpu_seconds_median": statistics.median(encode_cpu),
        "decode_cpu_seconds_median": statistics.median(decode_cpu),
        "pure_python_prefilter_wall_seconds_median": statistics.median(prefilter_pass),
        "compressor_call_wall_seconds_median": statistics.median(compressor_pass),
        "frame_assembly_wall_seconds_median": statistics.median(frame_pass),
        "pco_roundtrip_validation_wall_seconds_median": statistics.median(pco_validation_pass),
        "filter_timing_scope": filter_scope or "numeric_exact encoder timing is combined",
        "source_io_included": False,
    }


def _worker():
    request = json.loads(sys.stdin.buffer.readline())
    width, height = request["width"], request["height"]
    raw = sys.stdin.buffer.read(width * height * 4)
    mask = sys.stdin.buffer.read(width * height)
    if len(raw) != width * height * 4 or len(mask) != width * height or sys.stdin.buffer.read(1):
        raise RuntimeError("worker input lengths do not match dimensions")
    candidate = request["candidate"]
    dataset_metadata = request["dataset_metadata"]
    fallbacks, choices = request.get("fallbacks", {}), request.get("choices", {})
    repeat_sizes = set(request.get("repeat_sizes", ()))
    mode = request.get("mode", "screen")
    output = {}
    sizes = sorted(repeat_sizes) if mode == "timing-only" else BLOCK_SIZES
    for block_size in sizes:
        rows = list(blocks(raw, mask, width, height, block_size))
        _event(window=request["window_name"], candidate=candidate,
               block_size=block_size, phase="start", blocks=len(rows), mode=mode)
        if mode == "timing-only":
            output[str(block_size)] = {"timing": _timed_trials(
                candidate, rows, block_size, fallbacks, choices
            )}
            _event(window=request["window_name"], candidate=candidate,
                   block_size=block_size, phase="done", mode=mode)
            continue

        frame_records = []
        fallback_reasons, fallback_counts = {}, {}
        selected_frames = []
        exact_accepted = pco_accepted = pco_rejected = 0
        single_encode_wall = single_encode_cpu = pure_prefilter = compressor_call = frame_assembly = 0.0
        pco_roundtrip_validation = pco_header_bytes = pco_meta_bytes = pco_page_bytes = 0
        pco_payload_prefix_bytes = 0
        filter_scope = None
        for index, (x, y, tile, tile_mask, bw, bh) in enumerate(rows):
            fallback = fallbacks.get(str(block_size), [None] * len(rows))[index]
            choice = choices.get(str(block_size), [None] * len(rows))[index]
            started, cpu_started = time.perf_counter(), time.process_time()
            frame, reason, selected, stages = _encode_one(
                candidate, tile, tile_mask, bw, bh, fallback, choice
            )
            single_encode_wall += time.perf_counter() - started
            single_encode_cpu += time.process_time() - cpu_started
            if stages:
                pure_prefilter += stages["prefilter_wall_seconds"] or 0.0
                compressor_call += stages["compressor_wall_seconds"] or 0.0
                frame_assembly += stages["frame_assembly_wall_seconds"]
                pco_roundtrip_validation += stages.get("roundtrip_validation_wall_seconds", 0.0)
                pco_header_bytes += stages.get("pco_header_bytes", 0)
                pco_meta_bytes += stages.get("pco_meta_bytes", 0)
                pco_page_bytes += stages.get("pco_page_bytes", 0)
                pco_payload_prefix_bytes += stages.get("pco_payload_prefix_bytes", 0)
                filter_scope = stages["filter_scope"]
            if candidate == NUMERIC_EXACT_CANDIDATE:
                if reason is None:
                    exact_accepted += 1
                else:
                    fallback_reasons[reason] = fallback_reasons.get(reason, 0) + 1
                    fallback_counts[selected] = fallback_counts.get(selected, 0) + 1
            if candidate == PCO_CANDIDATE:
                if reason is None:
                    pco_accepted += 1
                else:
                    pco_rejected += 1
                    fallback_reasons[reason] = fallback_reasons.get(reason, 0) + 1
                    fallback_counts[selected] = fallback_counts.get(selected, 0) + 1
            frame_records.append((x, y, frame))
            selected_frames.append(selected)
        build_wall_started, build_cpu_started = time.perf_counter(), time.process_time()
        container = build_container(width, height, block_size, dataset_metadata, frame_records)
        container_build_wall = time.perf_counter() - build_wall_started
        container_build_cpu = time.process_time() - build_cpu_started
        index_started = time.perf_counter()
        layout = _container_index(container)
        index_validation_wall = time.perf_counter() - index_started
        validation_started = time.perf_counter()
        for index, (x, y, tile, tile_mask, bw, bh) in enumerate(rows):
            decoded = _decode_container_block(container, layout, index)
            if (decoded["x"], decoded["y"], decoded["width"], decoded["height"],
                    decoded["sample"], decoded["mask"]) != (x, y, bw, bh, tile, tile_mask):
                raise RuntimeError("indexed container block round-trip mismatch")
        indexed_decode_validation_wall = time.perf_counter() - validation_started
        timing = (_timed_trials(candidate, rows, block_size, fallbacks, choices)
                  if block_size in repeat_sizes else None)
        frame_sizes = [len(frame) for _, _, frame in frame_records]
        output[str(block_size)] = {
            "block_count": len(frame_records), "complete_container_bytes": len(container),
            "container_layout": {
                "header_bytes": layout["header_bytes"],
                "metadata_offset": layout["metadata_offset"],
                "metadata_length": layout["metadata_length"],
                "index_offset": layout["index_offset"], "index_length": layout["index_length"],
                "index_entry_bytes": _INDEX_ENTRY.size, "data_offset": layout["data_offset"],
                "block_frame_bytes": sum(frame_sizes),
                "global_checksum_bytes": layout["global_checksum_bytes"],
            },
            "block_frame_bytes_by_index": frame_sizes,
            "selected_block_candidate_by_index": selected_frames,
            "warmup_verified_screen_pass": {
                "role": "unmeasured codec warm-up and exact container/index round-trip preflight; diagnostic timings only",
                "input_state": "sample and mask resident in worker memory; no disk/network cache in worker loops",
                "encode_wall_seconds": single_encode_wall, "encode_cpu_seconds": single_encode_cpu,
                "pure_python_prefilter_wall_seconds": pure_prefilter,
                "compressor_call_wall_seconds": compressor_call,
                "frame_assembly_wall_seconds": frame_assembly,
                "pco_roundtrip_validation_wall_seconds": pco_roundtrip_validation,
                "pco_header_bytes": pco_header_bytes, "pco_meta_bytes": pco_meta_bytes,
                "pco_page_bytes": pco_page_bytes,
                "pco_payload_prefix_bytes": pco_payload_prefix_bytes,
                "filter_timing_scope": filter_scope or "numeric_exact encoder timing is combined",
            },
            "timing_sample_kind": ("three-trial median" if timing is not None
                                   else "single screening sample; no median"),
            "three_trial_timing": timing,
            "container_build_wall_seconds": container_build_wall,
            "container_build_cpu_seconds": container_build_cpu,
            "container_index_validation_wall_seconds": index_validation_wall,
            "indexed_block_roundtrip_validation_wall_seconds": indexed_decode_validation_wall,
            "exact_accepted_blocks": exact_accepted if candidate == NUMERIC_EXACT_CANDIDATE else None,
            "exact_rejected_blocks": (len(frame_records) - exact_accepted)
                if candidate == NUMERIC_EXACT_CANDIDATE else None,
            "pco_bitwise_accepted_blocks": pco_accepted if candidate == PCO_CANDIDATE else None,
            "pco_fallback_blocks": pco_rejected if candidate == PCO_CANDIDATE else None,
            "fallback_reasons": fallback_reasons, "fallback_candidate_counts": fallback_counts,
        }
        _event(window=request["window_name"], candidate=candidate,
               block_size=block_size, phase="done", mode=mode,
               container_bytes=len(container), index_validation_seconds=index_validation_wall)
    try:
        import resource
        peak_rss_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except ImportError:
        peak_rss_kib = None
    print(json.dumps({"event": "result", "candidate": candidate,
                      "peak_rss_kib": peak_rss_kib,
                      "peak_rss_scope": "one child process, one window/candidate, selected block sizes; includes interpreter and buffers",
                      "block_sizes": output}, separators=(",", ":")), flush=True)
    return 0


def run_candidate_worker(candidate, window_name, width, height, dataset_metadata, raw, mask,
                         fallbacks=None, choices=None, repeat_sizes=(256,), mode="screen"):
    request = {"candidate": candidate, "window_name": window_name, "width": width, "height": height,
               "dataset_metadata": dataset_metadata, "fallbacks": fallbacks or {},
               "choices": choices or {}, "repeat_sizes": list(repeat_sizes), "mode": mode}
    body = json.dumps(request, separators=(",", ":")).encode() + b"\n" + raw + mask
    print(f"CANDIDATE_START window={window_name} candidate={candidate} mode={mode}", file=sys.stderr, flush=True)
    process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        process.stdin.write(body)
        process.stdin.close()
    except BrokenPipeError:
        process.wait()
        raise RuntimeError(f"candidate worker {candidate} exited while reading input")
    deadline = time.monotonic() + WORKER_TIMEOUT
    result = None
    errors = []
    streams = {process.stdout, process.stderr}
    while streams:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            process.kill()
            process.wait()
            print(f"WORKER_TIMEOUT window={window_name} candidate={candidate} seconds={WORKER_TIMEOUT}",
                  file=sys.stderr, flush=True)
            raise TimeoutError(f"candidate worker timed out: {window_name} / {candidate}")
        readable, _, _ = select.select(list(streams), [], [], remaining)
        if not readable:
            continue
        for stream in readable:
            line = stream.readline()
            if not line:
                streams.remove(stream)
                continue
            if stream is process.stderr:
                errors.append(line.decode(errors="replace"))
                continue
            event = json.loads(line)
            if event.get("event") == "progress":
                print("WORKER_PROGRESS " + json.dumps(event, separators=(",", ":")),
                      file=sys.stderr, flush=True)
            elif event.get("event") == "result":
                result = event
    status = process.wait()
    if status or result is None:
        print(f"WORKER_FAILED window={window_name} candidate={candidate} status={status}",
              file=sys.stderr, flush=True)
        raise RuntimeError(f"candidate worker {window_name}/{candidate} failed: {''.join(errors)}")
    print(f"CANDIDATE_DONE window={window_name} candidate={candidate} mode={mode}", file=sys.stderr, flush=True)
    return result


def package_record(name):
    distribution = importlib.metadata.distribution(name)
    metadata = distribution.metadata
    return {"version": distribution.version,
            "license": metadata.get("License-Expression") or metadata.get("License")}


def _run_matrix(window_specs, run_id, prepared_source_dir=None):
    try:
        configs = candidate_configs()
    except ImportError as error:
        missing = getattr(error, "name", None) or str(error)
        raise BenchmarkPrerequisiteError(f"missing codec dependency: {missing}") from error
    try:
        from osgeo import gdal
    except ImportError as error:
        raise BenchmarkPrerequisiteError("system GDAL Python bindings are unavailable") from error
    errors = []
    gdal.PushErrorHandler(lambda level, number, message: errors.append(message))
    for key, value in SETTINGS.items():
        gdal.SetConfigOption(key, value)
    root = Path(__file__).resolve().parent
    prepared_dir = prepared_input_dir(root, run_id)
    prepared_dir.mkdir(parents=True, exist_ok=False)
    prepared_manifest = {
        "format": "lab001-prepared-float32-mask-v1", "run_id": run_id,
        "status": "acquiring", "windows": [], "worker_results_dir": "worker-results",
    }
    _atomic_json_write(prepared_dir / "manifest.json", prepared_manifest, staging_dir=prepared_dir)
    source_prepared_dir = Path(prepared_source_dir) if prepared_source_dir is not None else None
    resume_manifest = None
    preloaded_windows = {}
    if source_prepared_dir is not None:
        try:
            resume_manifest = json.loads((source_prepared_dir / "manifest.json").read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise BenchmarkVerificationError(f"cannot read prepared-input manifest: {error}") from error
        if resume_manifest.get("format") != "lab001-prepared-float32-mask-v1":
            raise BenchmarkVerificationError("prepared-input format is unsupported")
        for record in resume_manifest.get("windows", ()):
            name = record.get("name")
            if not isinstance(name, str) or name in preloaded_windows:
                raise BenchmarkVerificationError("prepared-input manifest has duplicate or invalid window names")
            preloaded_windows[name] = record
        prepared_manifest["resumed_from_prepared_dir"] = str(source_prepared_dir)
    before = head()
    validate_source_head(before)
    if resume_manifest is not None:
        original_version = resume_manifest.get("source_version", {})
        if any(before.get(key) != original_version.get(key)
               for key in ("url", "etag", "last_modified", "content_length")):
            raise BenchmarkVerificationError("prepared inputs use different source validators")
    source = gdal.Open("/vsicurl/" + URL, gdal.GA_ReadOnly)
    if source is None:
        raise BenchmarkPrerequisiteError("GDAL could not open bounded source")
    band = source.GetRasterBand(1)
    configs[ADAPTIVE_CANDIDATE] = {"selection": "smallest indexed complete frame per block across candidates"}
    source_properties = {
        "source_size": [source.RasterXSize, source.RasterYSize],
        "type": gdal.GetDataTypeName(band.DataType), "nodata": band.GetNoDataValue(),
        "scale": band.GetScale(), "offset": band.GetOffset(), "unit": band.GetUnitType(),
        "geotransform": list(source.GetGeoTransform()), "projection": source.GetProjection(),
    }
    prepared_manifest["source_version"] = {
        key: before[key] for key in ("url", "etag", "last_modified", "content_length")
    }
    if (resume_manifest is not None
            and resume_manifest.get("source_properties") != source_properties):
        raise BenchmarkVerificationError("prepared inputs use different source properties")
    prepared_manifest["source_properties"] = source_properties
    _atomic_json_write(prepared_dir / "manifest.json", prepared_manifest, staging_dir=prepared_dir)
    output = []
    run_started = time.perf_counter()
    for window_index, spec in enumerate(window_specs):
        xoff, yoff, width, height = spec["window"]
        expected_window = EXPECTED_WINDOWS.get(spec.get("name"))
        if expected_window is None:
            raise BenchmarkVerificationError("window name is not in the expected source contract")
        source_record = preloaded_windows.get(spec["name"])
        prepared_read_seconds = 0.0
        if source_record is not None:
            prepared_started = time.perf_counter()
            raw, mask, payload_info = _load_prepared_window(
                source_prepared_dir, source_record, spec, expected_window,
                source_properties["source_size"],
            )
            prepared_read_seconds = time.perf_counter() - prepared_started
            read_seconds = 0.0
            input_origin = "prepared-reuse"
        else:
            read_started = time.perf_counter()
            raw = band.ReadRaster(xoff, yoff, width, height, buf_type=band.DataType)
            mask = band.GetMaskBand().ReadRaster(xoff, yoff, width, height)
            read_seconds = time.perf_counter() - read_started
            if raw is None or mask is None:
                raise BenchmarkVerificationError("source window read returned no sample or mask")
            payload_info = validate_window_payload(
                spec, expected_window, source_properties["source_size"], raw, mask
            )
            input_origin = "source-read"
        sample_hash, mask_hash = payload_info["sample_sha256"], payload_info["mask_sha256"]
        prepared_record = _persist_prepared_window(
            prepared_dir, window_index, spec, raw, mask, before, sample_hash, mask_hash
        )
        prepared_record["input_origin"] = input_origin
        if source_record is not None:
            prepared_record["resumed_from_run_id"] = resume_manifest["run_id"]
        _atomic_json_write(prepared_dir / f"window-{window_index:02d}.json", prepared_record,
                           staging_dir=prepared_dir)
        prepared_manifest["windows"].append(prepared_record)
        _atomic_json_write(prepared_dir / "manifest.json", prepared_manifest,
                           staging_dir=prepared_dir)
        dataset_metadata = {
            "source_identity": {key: before[key] for key in ("url", "etag", "last_modified", "content_length")},
            "source_properties": source_properties, "window": list(spec["window"]),
            "sample_sha256": sample_hash, "mask_sha256": mask_hash, "candidate_configs": configs,
        }
        candidate_results = {}
        for candidate in CODEC_CANDIDATES:
            candidate_results[candidate] = run_candidate_worker(
                candidate, spec["name"], width, height, dataset_metadata, raw, mask, repeat_sizes=(256,)
            )
            _persist_worker_result(prepared_dir, window_index, "screen", candidate, candidate_results[candidate])
        fallback_choices = {}
        for block_size in BLOCK_SIZES:
            sizes = [candidate_results[name]["block_sizes"][str(block_size)]["block_frame_bytes_by_index"]
                     for name in CODEC_CANDIDATES]
            fallback_choices[str(block_size)] = [
                min(CODEC_CANDIDATES, key=lambda name: candidate_results[name]["block_sizes"][str(block_size)]
                    ["block_frame_bytes_by_index"][index])
                for index in range(len(sizes[0]))
            ]
        candidate_results[NUMERIC_EXACT_CANDIDATE] = run_candidate_worker(
            NUMERIC_EXACT_CANDIDATE, spec["name"], width, height, dataset_metadata, raw, mask,
            fallback_choices, repeat_sizes=(256,),
        )
        _persist_worker_result(
            prepared_dir, window_index, "screen", NUMERIC_EXACT_CANDIDATE,
            candidate_results[NUMERIC_EXACT_CANDIDATE],
        )
        best_fixed = {}
        selected_sizes = {}
        for block_size in BLOCK_SIZES:
            best_fixed[str(block_size)] = min(
                (*CODEC_CANDIDATES, NUMERIC_EXACT_CANDIDATE),
                key=lambda name: candidate_results[name]["block_sizes"][str(block_size)]["complete_container_bytes"],
            )
            if block_size != 256:
                selected_sizes.setdefault(best_fixed[str(block_size)], []).append(block_size)
        fixed_selected_timing = {}
        for candidate, sizes in selected_sizes.items():
            timing_result = run_candidate_worker(
                candidate, spec["name"], width, height, dataset_metadata, raw, mask,
                fallback_choices if candidate == NUMERIC_EXACT_CANDIDATE else None,
                repeat_sizes=sizes, mode="timing-only",
            )
            fixed_selected_timing[candidate] = timing_result["block_sizes"]
            _persist_worker_result(prepared_dir, window_index, "timing", candidate, timing_result)
        adaptive_choices, adaptive_best_names = {}, {}
        for block_size in BLOCK_SIZES:
            candidates_by_index = {
                name: candidate_results[name]["block_sizes"][str(block_size)]["block_frame_bytes_by_index"]
                for name in (*CODEC_CANDIDATES, NUMERIC_EXACT_CANDIDATE)
            }
            exact_selected = candidate_results[NUMERIC_EXACT_CANDIDATE]["block_sizes"][str(block_size)][
                "selected_block_candidate_by_index"]
            choices, labels = [], []
            for index in range(len(candidates_by_index[CODEC_CANDIDATES[0]])):
                selected_name = min(candidates_by_index,
                                    key=lambda name: candidates_by_index[name][index])
                block_candidate = (exact_selected[index] if selected_name == NUMERIC_EXACT_CANDIDATE
                                   else selected_name)
                labels.append(selected_name)
                choices.append({"candidate": block_candidate, "fallback": fallback_choices[str(block_size)][index]})
            adaptive_choices[str(block_size)] = choices
            adaptive_best_names[str(block_size)] = labels
        candidate_results[ADAPTIVE_CANDIDATE] = run_candidate_worker(
            ADAPTIVE_CANDIDATE, spec["name"], width, height, dataset_metadata, raw, mask,
            choices=adaptive_choices, repeat_sizes=BLOCK_SIZES,
        )
        _persist_worker_result(
            prepared_dir, window_index, "screen", ADAPTIVE_CANDIDATE,
            candidate_results[ADAPTIVE_CANDIDATE],
        )
        for block_size, name in best_fixed.items():
            if block_size != "256":
                candidate_results[name]["block_sizes"][block_size]["selected_best_fixed_timing"] = (
                    fixed_selected_timing[name][block_size]["timing"]
                )
        output.append({
            "name": spec["name"], "window": list(spec["window"]),
            "sample_sha256": sample_hash, "mask_sha256": mask_hash,
            "expected_valid": spec["expected_valid"], "expected_nodata": spec["expected_nodata"],
            "window_read_seconds_includes_gdal_vsi_io": read_seconds,
            "input_origin": input_origin,
            "prepared_input_read_seconds": prepared_read_seconds,
            "dataset_metadata_bytes": candidate_results[CODEC_CANDIDATES[0]]["block_sizes"]["32"]
                ["container_layout"]["metadata_length"],
            "best_fixed_candidate_by_block_size": best_fixed,
            "per_block_adaptive_choice_counts": {
                str(size): {name: adaptive_best_names[str(size)].count(name)
                            for name in sorted(set(adaptive_best_names[str(size)]))}
                for size in BLOCK_SIZES
            },
            "candidates": candidate_results,
        })
    source = None
    after = head()
    validate_source_identity(before, after)
    prepared_manifest["status"] = "source identity verified"
    prepared_manifest["head_after"] = {
        key: after.get(key) for key in ("url", "etag", "last_modified", "content_length")
    }
    _atomic_json_write(prepared_dir / "manifest.json", prepared_manifest, staging_dir=prepared_dir)
    environment = {name: package_record(name) for name in
                   ("zstandard", "blosc2", "pcodec", "ndindex", "threadpoolctl", "msgpack", "numpy", "GDAL")}
    return {
        "status": "completed", "verified": True, "run_id": run_id,
        "prepared_inputs_dir": str(prepared_dir),
        "prepared_manifest_path": str(prepared_dir / "manifest.json"),
        "worker_results_dir": str(prepared_dir / "worker-results"),
        "source_url": URL, "head_before": before, "head_after": after,
        "gdal_version": gdal.VersionInfo("--version"), "environment_packages": environment,
        "block_sizes": list(BLOCK_SIZES), "trials_per_candidate_at_256": TRIALS,
        "trials_for_selected_fixed_and_adaptive_methods_at_all_sizes": TRIALS,
        "elapsed_seconds_including_window_reads_and_isolated_workers": time.perf_counter() - run_started,
        "worker_processes_per_window": len(CODEC_CANDIDATES) + 1,
        "candidate_configs": configs,
        "gtiff_baseline_predictor3_zstd_complete_bytes_from_increment2": 13457900,
        "windows": output, "gdal_errors": errors,
        "notes": [
            "Each source window is read once, validated, then saved as exact raw sample+mask bytes under a unique ignored run-prepared directory with source validators, window, counts, and hashes.",
            "Every candidate/block-size first performs one unmeasured encode/decode/index-validation warm-up pass; its diagnostic timings are not a timing median.",
            "Workers receive resident sample/mask bytes through stdin; no disk or network cache is used in worker loops.",
            "Three timed trials run at block 256 for every candidate. Other block sizes are single screening samples, not medians; selected best fixed and adaptive finalists repeat at other sizes.",
            "Container index/global checksum validation runs once per candidate container and is timed separately from block decode.",
            "Worker peak RSS is child-process ru_maxrss in KiB, including interpreter, input buffers, and block/container buffers; parent GDAL RSS excluded.",
            "Candidate encode/decode timing is wall and process CPU; pure Python prefilter and compressor call are timed separately where separable.",
            "Blosc2 filter timing is included in its compressor call and is not reported as a separate prefilter. numeric_exact encoder timing is combined.",
            "Every candidate is assembled and verified as a complete experimental container with metadata, header offsets/lengths, per-block index entries, frame config/dimensions/masks/CRC, and global CRC.",
            "numeric_exact rejects masked/non-finite/negative-zero blocks; rejected blocks fall back to the smallest measured bit-preserving frame, with reason and selected-candidate counts recorded.",
            "No statewide download. No package installation outside the project-local virtual environment.",
        ],
    }


def main():
    args = sys.argv[1:]
    if args == ["--worker"]:
        return _worker()
    prepared_source_dir = None
    if args == ["--limit-windows=1"]:
        window_specs = WINDOWS[:1]
    elif len(args) == 1 and args[0].startswith("--resume-prepared="):
        prepared_source_dir = args[0].split("=", 1)[1]
        if not prepared_source_dir:
            raise SystemExit("usage: numeric_benchmark.py [--limit-windows=1|--resume-prepared=DIR]")
        window_specs = WINDOWS
    elif args:
        raise SystemExit("usage: numeric_benchmark.py [--limit-windows=1|--resume-prepared=DIR]")
    else:
        window_specs = WINDOWS
    root = Path(__file__).resolve().parent
    run_id, attempt_path, evidence_path = attempt_paths(root)
    attempt_record = {
        "run_id": run_id, "status": "running",
        "requested_windows": len(window_specs), "expected_windows": len(WINDOWS),
    }
    _atomic_json_write(attempt_path, attempt_record)
    try:
        result = _run_matrix(window_specs, run_id, prepared_source_dir=prepared_source_dir)
        decision = classify_run(result["head_before"], result["head_after"],
                                len(result["windows"]), len(WINDOWS), checks_passed=True)
        result.update(decision)
        result["verified"] = decision["status"] == "completed"
        result["requested_windows"] = len(window_specs)
        result["expected_windows"] = len(WINDOWS)
        result["attempt_path"] = str(attempt_path)
        _atomic_json_write(attempt_path, result)
        if result["status"] == "completed":
            full_result_dir = attempt_path.parent.parent / "verified-results"
            full_result_path = full_result_dir / f"{run_id}.full.json"
            if full_result_path.exists():
                raise FileExistsError(f"full verified result already exists for {run_id}")
            _atomic_json_write(full_result_path, result, staging_dir=full_result_dir)
            promote_verified_result(result, evidence_path, attempt_path.parent)
        print(json.dumps({"status": result["status"], "exit_code": result["exit_code"],
                          "run_id": run_id, "attempt_path": str(attempt_path),
                          "evidence_path": (str(evidence_path)
                                            if result["status"] == "completed" else None),
                          "windows": len(result["windows"])}))
        return result["exit_code"]
    except KeyboardInterrupt:
        attempt_record.update(status="stopped", verified=False,
                              failure_kind="interrupted", reason="KeyboardInterrupt")
        _atomic_json_write(attempt_path, attempt_record)
        print(json.dumps({"status": "stopped", "exit_code": 2, "run_id": run_id,
                          "attempt_path": str(attempt_path), "failure_kind": "interrupted",
                          "reason": "KeyboardInterrupt"}))
        return 2
    except BenchmarkPrerequisiteError as error:
        attempt_record.update(status="missing_prerequisite", verified=False,
                              failure_kind="missing_prerequisite", reason=str(error))
    except Exception as error:
        attempt_record.update(status="failed", verified=False,
                              failure_kind=type(error).__name__, reason=str(error))
    _atomic_json_write(attempt_path, attempt_record)
    print(json.dumps({"status": attempt_record["status"], "exit_code": 1,
                      "run_id": run_id, "attempt_path": str(attempt_path),
                      "failure_kind": attempt_record["failure_kind"],
                      "reason": attempt_record["reason"]}))
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
