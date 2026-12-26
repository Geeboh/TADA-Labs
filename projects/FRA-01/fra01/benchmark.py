"""Measure complete standalone packets with an exact reference decode."""

import bz2
import hashlib
import platform
import resource
import sys
import time
import zlib
from collections import Counter
from statistics import median

from . import codec, corpus

try:
    import zstandard
except ModuleNotFoundError as exc:
    if exc.name != "zstandard":
        raise
    zstandard = None


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _timed(samples, operation, *args, **kwargs):
    wall = time.perf_counter_ns()
    cpu = time.process_time_ns()
    value = operation(*args, **kwargs)
    cpu = time.process_time_ns() - cpu
    wall = time.perf_counter_ns() - wall
    samples.setdefault("wall_ns", []).append(wall)
    samples.setdefault("cpu_ns", []).append(cpu)
    return value


def _measure(source, encoder, decoder, repeats):
    packet = encoder(source)
    if decoder(packet) != source:
        raise ValueError("round trip failed during warm-up")
    enc, dec = {}, {}
    for _ in range(repeats):
        item = _timed(enc, encoder, source)
        if item != packet:
            raise ValueError("non-deterministic encoding")
        if _timed(dec, decoder, item) != source:
            raise ValueError("round trip failed")
    return packet, {"bytes": len(packet), "sha256": _sha(packet), "exact": True,
                    "encode": enc, "decode": dec}


def _profile(name, source, ids, packet, metrics, repeats, trace):
    modes, winners = Counter(), Counter()
    components = Counter(header=codec.HEADER_SIZE)
    total, count, last = 0, 0, None

    def observe(event):
        nonlocal last, total, count
        total += event["total_bytes"]
        count += 1
        modes[event["mode"]] += 1
        components.update(event["components"])
        components["records"] += event["record_bytes"]
        if event["id"] is not None:
            winners[str(event["id"])] += 1
        last = event
        if trace is not None:
            trace({"case": name, **event})

    # Stream details once, separately from the timing pass.
    if codec.encode(source, ids=ids, trace=observe) != packet:
        raise ValueError("tracing changed encoding")
    if ((total if count else codec.HEADER_SIZE) != len(packet)
            or sum(components.values()) != len(packet)):
        raise ValueError("inconsistent packet accounting")
    metrics.update(blocks=count, modes=dict(modes), winner_ids=dict(winners),
                   byte_components=dict(components))
    measured = {}
    for _ in range(repeats):
        item = _timed(measured, codec.encode, source, ids=ids, trace=lambda event: None)
        if item != packet:
            raise ValueError("tracing changed encoding")
    measured["median_delta_wall_ns"] = (
        median(measured["wall_ns"]) - median(metrics["encode"]["wall_ns"])
    )
    metrics["traced_encode_no_io"] = measured
    metrics["last_block"] = None
    if last is not None:
        probe = {"index": last["block"], "offset": last["packet_offset"],
                 "decoded_bytes": last["input_bytes"],
                 "logical_bytes": codec.HEADER_SIZE + codec.RECORD_SIZE + last["payload_bytes"]}
        for _ in range(repeats):
            fragment = _timed(probe, codec.decode_block, packet, probe["index"], probe["offset"])
            if fragment != source[last["offset"]:]:
                raise ValueError("isolated last-block decode failed")
        metrics["last_block"] = probe


def run(cases: dict[str, bytes], ids: tuple[int, ...], *, repeats=3, trace=None) -> dict:
    """Reject the entire run on an invalid case, mismatch or incomplete measurement."""
    if type(repeats) is not int or not 1 <= repeats <= 100:
        raise ValueError("repeats must be an integer from 1 through 100")
    if not cases or any(
        not isinstance(name, str) or not corpus.NAME.fullmatch(name) or not isinstance(data, bytes)
        for name, data in cases.items()
    ):
        raise ValueError("expected named byte strings with portable case IDs")
    methods = {
        "fra01": (lambda data: codec.encode(data, ids=ids), codec.decode),
        "zlib9": (lambda data: zlib.compress(data, 9), zlib.decompress),
        "bz2_9": (lambda data: bz2.compress(data, compresslevel=9), bz2.decompress),
    }
    if zstandard is not None:
        # Match the integrity-bearing controls and leave content size in each frame.
        methods["zstd3"] = (
            zstandard.ZstdCompressor(level=3, write_checksum=True).compress,
            zstandard.ZstdDecompressor().decompress,
        )
    totals = dict.fromkeys(("raw", *methods), 0)
    results = {}
    for name, source in sorted(cases.items()):
        result = {"raw": {"bytes": len(source), "sha256": _sha(source)}}
        for method, (encoder, decoder) in methods.items():
            packet, record = _measure(source, encoder, decoder, repeats)
            if method == "fra01":
                _profile(name, source, ids, packet, record, repeats, trace)
            result[method] = record
        for method, record in result.items():
            totals[method] += record["bytes"]
        results[name] = result
    environment = {
        "system": platform.system(), "machine": platform.machine(),
        "interpreter": platform.python_implementation(), "python": platform.python_version(),
        "zlib": zlib.ZLIB_RUNTIME_VERSION, "bz2_version": None,
        "zstandard": zstandard.__version__ if zstandard is not None else None,
        "zstd": list(zstandard.ZSTD_VERSION) if zstandard is not None else None,
        "process_peak_rss_bytes": (
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
            if sys.platform.startswith("linux") else None
        ),
        "energy_joules": None, "physical_io_bytes": None, "cold_access_ns": None,
    }
    return {
        "schema": "fra01-benchmark-v1", "environment": environment,
        "ids": list(ids), "repeats": repeats, "totals": totals, "cases": results,
    }
