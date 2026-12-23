"""Synthetic range replay; trace-shaped queries contain no historical payload or timing."""

from dataclasses import dataclass
import hashlib
import json
import resource
import time
MAX_RANGE_BYTES = 4 * 1024 * 1024


def validate_range(identity, start, end, max_range_bytes=MAX_RANGE_BYTES):
    if not 0 <= start < end <= identity.object_bytes:
        raise ValueError("range outside source identity")
    if end - start > max_range_bytes:
        raise ValueError("range exceeds maximum request bytes")


@dataclass(frozen=True)
class Identity:
    provider: str
    version: str
    etag: str
    object_bytes: int


@dataclass(frozen=True)
class Response:
    status: int
    content_range: str
    etag: str
    version: str
    body: bytes
    digest: str
    content_encoding: str = "identity"


class SyntheticReader:
    physical_io = None

    def __init__(self, identity):
        self.identity, self.requests = identity, 0

    def read(self, start, end):
        self.requests += 1
        if not 0 <= start < end <= self.identity.object_bytes or end - start > MAX_RANGE_BYTES:
            return Response(416, "", self.identity.etag, self.identity.version, b"", "")
        body = bytes((offset * 31 + 17) & 255 for offset in range(start, end))
        i = self.identity
        return Response(206, f"bytes {start}-{end - 1}/{i.object_bytes}", i.etag, i.version,
                        body, hashlib.sha256(body).hexdigest())


def validate(response, identity, start, end, digest_metrics=None):
    if response.status != 206:
        raise ValueError("range status must be 206")
    if response.etag != identity.etag or response.version != identity.version:
        raise ValueError("source identity mismatch")
    if response.content_encoding != "identity":
        raise ValueError("Content-Encoding must be identity")
    if response.content_range != f"bytes {start}-{end - 1}/{identity.object_bytes}":
        raise ValueError("Content-Range mismatch")
    if len(response.body) != end - start:
        raise ValueError("range body length mismatch")
    computed_digest = hashlib.sha256(response.body).hexdigest()
    if digest_metrics is not None:
        digest_metrics["digest_checks"] += 1
        digest_metrics["digest_input_bytes"] += len(response.body)
        digest_metrics["computed_digest"] = computed_digest
    if computed_digest != response.digest:
        raise ValueError("range body digest mismatch")
    return response.body
def _returned_range(content_range):
    try:
        unit, value = content_range.split(" ", 1)
        bounds, total = value.split("/", 1)
        start, inclusive_end = (int(part) for part in bounds.split("-", 1))
        int(total)
    except (AttributeError, ValueError):
        return None
    if unit != "bytes" or start < 0 or inclusive_end < start:
        return None
    return [start, inclusive_end + 1]
def _identity_record(identity):
    return {
        "provider": identity.provider, "version": identity.version,
        "etag": identity.etag, "object_bytes": identity.object_bytes,
    }



def _merge(spans):
    merged = []
    for start, end, body in sorted(spans):
        if not merged or start > merged[-1][1]:
            merged.append((start, end, body))
            continue
        left, right, previous = merged[-1]
        overlap = min(right, end) - start
        if overlap > 0 and previous[start-left:start-left+overlap] != body[:overlap]:
            raise ValueError("conflicting cached overlap")
        merged[-1] = left, max(right, end), previous + body[max(0, overlap):]
    return merged


def _coverage(spans, start, end):
    chunks, cursor = [], start
    for left, right, body in spans:
        if right <= cursor or left >= end:
            continue
        if left > cursor:
            return None
        stop = min(right, end)
        chunks.append(body[cursor-left:stop-left])
        cursor = stop
        if cursor == end:
            return b"".join(chunks)
    return None


def _merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def _union_size(intervals):
    return sum(end - start for start, end in _merge_intervals(intervals))


def _intersection_size(left, right):
    left, right = _merge_intervals(left), _merge_intervals(right)
    i = j = total = 0
    while i < len(left) and j < len(right):
        total += max(0, min(left[i][1], right[j][1]) - max(left[i][0], right[j][0]))
        if left[i][1] <= right[j][1]:
            i += 1
        else:
            j += 1
    return total


def _coalesced_groups(queries, latency, throughput, max_range, max_memory):
    ordered = sorted((s, e, i) for i, (s, e) in enumerate(queries))
    groups = []
    for start, end, index in ordered:
        if groups:
            left, right, members = groups[-1]
            gap, span = max(0, start - right), max(right, end) - left
            if gap / throughput <= latency and span <= max_range and span <= max_memory:
                groups[-1] = left, max(right, end), members + [index]
                continue
        groups.append((start, end, [index]))
    return groups


def _uncovered(spans, start, end):
    gaps, cursor = [], start
    for left, right, _ in spans:
        if right <= cursor or left >= end:
            continue
        if left > cursor:
            gaps.append((cursor, min(left, end)))
        cursor = max(cursor, min(right, end))
        if cursor == end:
            break
    if cursor < end:
        gaps.append((cursor, end))
    return gaps
def replay(queries, identity, strategy="unchanged", block_size=8, cache=None,
           query_ids=None, response_overrides=None, assumed_request_latency_seconds=0.1,
           assumed_transfer_bytes_per_second=1_000_000, max_range_bytes=4_194_304,
           max_memory_bytes=4_194_304):
    """Replay queries with unchanged, reuse, coalesce or block ordering policy.

    Coalescing assumptions are caller-provided estimates, never measurements.
    response_overrides maps query index to an injected Response for validation tests.
    """
    if strategy not in {"unchanged", "reuse", "coalesce", "block"}:
        raise ValueError("unknown strategy")
    if block_size <= 0 or assumed_request_latency_seconds < 0:
        raise ValueError("invalid block or latency parameter")
    if assumed_transfer_bytes_per_second <= 0 or max_range_bytes <= 0 or max_memory_bytes <= 0:
        raise ValueError("throughput and byte bounds must be positive")
    ids = tuple(range(len(queries))) if query_ids is None else tuple(query_ids)
    request_limit = min(MAX_RANGE_BYTES, max_range_bytes, max_memory_bytes)
    for start, end in queries:
        if end - start > request_limit:
            raise ValueError(f"query range exceeds configured limit of {request_limit} bytes")
        validate_range(identity, start, end)
    if len(ids) != len(queries) or len(set(ids)) != len(ids):
        raise ValueError("query IDs must be unique and match queries")
    cache = {} if cache is None else cache
    spans = cache.setdefault(identity, []) if strategy == "reuse" else []
    newly_fetched_answer_bytes = 0
    reader, successful, failed_body, failed_attempt, results = SyntheticReader(identity), 0, 0, 0, {}
    wall_started, cpu_started, first_answer_seconds = time.perf_counter(), time.process_time(), None
    fetched, overrides = [], {} if response_overrides is None else response_overrides
    request_records, digest_checks, digest_input_bytes = [], 0, 0
    per_query = [
        {
            "id": ids[index], "identity": _identity_record(identity),
            "requested_range": [start, end], "request_count": 0, "body_bytes": 0,
            "shared_digest_checks": 0, "shared_digest_input_bytes": 0,
            "cache_hit_bytes": 0,
            "delivered_bytes": 0, "delivered": False,
        }
        for index, (start, end) in enumerate(queries)
    ]

    def request(start, end, members, response):
        nonlocal digest_checks, digest_input_bytes
        if response is None:
            response = reader.read(start, end)
        else:
            reader.requests += 1
        digest_metrics = {"digest_checks": 0, "digest_input_bytes": 0}
        try:
            body = validate(response, identity, start, end, digest_metrics)
            validation_result = "verified"
        except ValueError as error:
            body = None
            validation_result = f"rejected: {error}"
        digest_checks += digest_metrics["digest_checks"]
        digest_input_bytes += digest_metrics["digest_input_bytes"]
        request_records.append({
            "request_index": len(request_records),
            "source_identity": _identity_record(identity),
            "requested_range": [start, end],
            "returned_range": _returned_range(response.content_range),
            "status": response.status, "digest": response.digest,
            "computed_digest": digest_metrics.get("computed_digest"),
            "retry_count": 0, "consuming_query_ids": [ids[index] for index in members],
            "validation_result": validation_result,
            "digest_checks": digest_metrics["digest_checks"],
            "digest_input_bytes": digest_metrics["digest_input_bytes"],
            "response_body_bytes": len(response.body),
            "validated_body_bytes": len(body) if body is not None else 0,
        })
        for index in members:
            counter = per_query[index]
            counter["request_count"] += 1
            counter["shared_digest_checks"] += digest_metrics["digest_checks"]
            counter["shared_digest_input_bytes"] += digest_metrics["digest_input_bytes"]
            if body is not None:
                query_start, query_end = queries[index]
                counter["body_bytes"] += max(
                    0, min(end, query_end) - max(start, query_start)
                )
        return body, response
    if strategy == "coalesce":
        ordered = _coalesced_groups(queries, assumed_request_latency_seconds,
                                    assumed_transfer_bytes_per_second,
                                    min(max_range_bytes, MAX_RANGE_BYTES), max_memory_bytes)
    else:
        items = list(enumerate(queries))
        if strategy == "block":
            items.sort(key=lambda item: (item[1][0] // block_size, item[1][0], item[0]))
        ordered = [(s, e, [i]) for i, (s, e) in items]
    delivered = []
    for start, end, members in ordered:
        if strategy == "reuse":
            for index in members:
                failed = False
                gaps = _uncovered(spans, *queries[index])
                fetched_for_query = 0
                for gap_index, (gap_start, gap_end) in enumerate(gaps):
                    response = overrides.get((index, gap_index),
                                             overrides.get(index) if gap_index == 0 else None)
                    body, response = request(gap_start, gap_end, [index], response)
                    if body is None:
                        failed_body += len(response.body)
                        failed_attempt += gap_end - gap_start
                        failed = True
                        break
                    successful += len(body)
                    fetched.append((gap_start, gap_end))
                    spans[:] = _merge(spans + [(gap_start, gap_end, body)])
                    fetched_for_query += gap_end - gap_start
                results[index] = None if failed else _coverage(spans, *queries[index])
                if not failed:
                    results[index] = _coverage(spans, *queries[index])
                    delivered.append(queries[index])
                    newly_fetched_answer_bytes += fetched_for_query
                    query_bytes = queries[index][1] - queries[index][0]
                    per_query[index]["cache_hit_bytes"] = query_bytes - fetched_for_query
                    per_query[index]["delivered_bytes"] = query_bytes
                    per_query[index]["delivered"] = True
                    if first_answer_seconds is None:
                        first_answer_seconds = time.perf_counter() - wall_started
            continue
        response = overrides.get(members[0])
        body, response = request(start, end, members, response)
        if body is None:
            failed_body += len(response.body)
            failed_attempt += end - start
            for index in members:
                results[index] = None
            continue
        if first_answer_seconds is None:
            first_answer_seconds = time.perf_counter() - wall_started
        successful += len(body)
        fetched.append((start, end))
        for index in members:
            qstart, qend = queries[index]
            results[index] = body[qstart-start:qend-start]
            newly_fetched_answer_bytes += qend - qstart
            delivered.append(queries[index])
            per_query[index]["delivered_bytes"] = qend - qstart
            per_query[index]["delivered"] = True
    requested = _merge_intervals(queries)
    fetched_union = _merge_intervals(fetched)
    useful = _intersection_size(fetched_union, delivered)
    delivered_bytes = sum(end - start for start, end in delivered)
    cache_hits = delivered_bytes - newly_fetched_answer_bytes
    delivered_unique = _union_size(delivered)
    return {
        "synthetic_elapsed_wall_seconds": time.perf_counter() - wall_started,
        "synthetic_process_cpu_seconds": time.process_time() - cpu_started,
        "first_verified_answer_seconds": first_answer_seconds,
        "cache_payload_bytes": sum(right - left for left, right, _ in spans),
        "cache_hit_bytes": cache_hits,
        "newly_fetched_useful_bytes": useful,
        "delivered_unique_bytes": delivered_unique,
        "results": [results.get(i) for i in range(len(queries))],
        "per_query_counters": per_query, "request_records": request_records,
        "per_query_digest_scope": "shared response costs; non-additive across consuming queries",
        "queries": tuple({"id": ids[i], "identity": identity, "start": s, "end": e}
                         for i, (s, e) in enumerate(queries)),
        "requests": reader.requests, "retries": 0, "successful_body_bytes": successful,
        "digest_checks": digest_checks, "digest_input_bytes": digest_input_bytes,
        "decoder_input_bytes": None, "blocks_touched": None,
        "materialized_samples_and_masks": None,
        "unique_requested_bytes": _union_size(requested),
        "unique_fetched_bytes": _union_size(fetched_union),
        "useful_unique_fetched_bytes": useful,
        "gap_overfetch_bytes": _union_size(fetched_union) - useful,
        "overlapping_body_bytes": successful - _union_size(fetched_union),
        "failed_transfer_bytes": failed_body, "failed_attempted_range_bytes": failed_attempt,
        "physical_io_bytes": None, "identity": identity, "cache": cache,
        "coalescing_assumptions": {"request_latency_seconds": assumed_request_latency_seconds,
            "transfer_bytes_per_second": assumed_transfer_bytes_per_second,
            "max_range_bytes": max_range_bytes, "max_memory_bytes": max_memory_bytes},
    }


TRACE_IDENTITY = Identity("data.source.coop", "Tz0TsEXsJ9Sf3lnP0F_eIN9mens6Zk4Q",
                          '"5a34ece2ace7a74a7f0bf4c8a868acc3-5672"', 95158170064)
TRACE_SHAPE_QUERIES = (
    (0, 16384), (770048, 786432), (26015919250, 26019167948),
    (26077478172, 26080289672), (786432, 819200), (26137788416, 26138836992),
    (26138836992, 26139885568), (26139885568, 26140934144), (786432, 802816),
    (26200784896, 26201833472), (26201833472, 26202882048),
    (26015919250, 26019167948), (26077478172, 26080289672),
    (26137788416, 26138836992), (26138836992, 26139885568),
    (26139885568, 26140934144), (26200784896, 26201833472),
    (26201833472, 26202882048),
)


def main():
    fixture = Identity("synthetic", "fixture-v1", "fixture-etag", 65536)
    families = {
        "retained_trace_shape": (TRACE_SHAPE_QUERIES, TRACE_IDENTITY),
        "isolated_point": (((128, 129),), fixture),
        "aligned_windows": (((0, 8), (8, 16)), fixture),
        "cross_boundary": (((7, 10), (10, 13)), fixture),
        "adjacent_overlapping": (((0, 8), (8, 16), (4, 12)), fixture),
        "strided_disjoint": (((0, 4), (12, 16), (24, 28)), fixture),
        "route_corridor": (((100, 104), (108, 112), (116, 120)), fixture),
        "empty_result": ((), fixture),
        "full_fixture_scan": (((0, fixture.object_bytes),), fixture),
    }
    policies = ("unchanged", "reuse", "coalesce", "block")
    reports = {}
    for family, (queries, identity) in families.items():
        ids = tuple(f"{family}:{i}" for i in range(len(queries)))
        runs, digests = {}, {}
        for policy in policies:
            result = replay(queries, identity, policy, query_ids=ids)
            digests[policy] = [None if data is None else hashlib.sha256(data).hexdigest()
                               for data in result["results"]]
            counters = (
                "requests", "retries", "digest_checks", "digest_input_bytes",
                "request_records", "per_query_counters", "decoder_input_bytes", "blocks_touched",
                "materialized_samples_and_masks", "successful_body_bytes", "unique_requested_bytes",
                "unique_fetched_bytes", "useful_unique_fetched_bytes",
                "cache_hit_bytes", "newly_fetched_useful_bytes", "delivered_unique_bytes",
                "overlapping_body_bytes", "gap_overfetch_bytes", "failed_transfer_bytes",
                "failed_attempted_range_bytes", "physical_io_bytes",
                "coalescing_assumptions", "synthetic_elapsed_wall_seconds",
                "synthetic_process_cpu_seconds", "first_verified_answer_seconds",
                "cache_payload_bytes",
            )
            runs[policy] = {key: result[key] for key in counters}
        shared_cache = {}
        cold = replay(queries, identity, "reuse", query_ids=ids, cache=shared_cache)
        warm = replay(queries, identity, "reuse", query_ids=ids, cache=shared_cache)
        warm_comparison = {
            "cold": {key: cold[key] for key in (
                "requests", "successful_body_bytes", "digest_checks", "digest_input_bytes",
                "cache_hit_bytes", "delivered_unique_bytes", "cache_payload_bytes",
            )},
            "warm": {key: warm[key] for key in (
                "requests", "successful_body_bytes", "digest_checks", "digest_input_bytes",
                "cache_hit_bytes", "delivered_unique_bytes", "cache_payload_bytes",
            )},
        }
        reports[family] = {
            "queries": [{"id": ids[i], "start": start, "end": end}
                        for i, (start, end) in enumerate(queries)],
            "identity": {"provider": identity.provider, "version": identity.version,
                         "etag": identity.etag, "object_bytes": identity.object_bytes},
            "exact_output_equality": all(value == digests[policies[0]] for value in digests.values()),
            "output_sha256_by_policy": digests,
            "policies": runs,
            "cold_warm_cache_comparison": warm_comparison,
        }
    rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    print(json.dumps({
        "status": "deterministic workload; one observed timing sample",
        "timing_samples": 1,
        "warmup": "none",
        "cache_state": "synthetic in-memory cache, initially empty per policy",
        "source_payload": "synthetic bytes; no historical payload",
        "source_timing": "synthetic/local replay only; no historical timing",
        "physical_io": "unknown/not measured",
        "retries": 0,
        "decoder_input_bytes": None,
        "blocks_touched": None,
        "materialized_samples_and_masks": None,
        "process_scope_peak_rss_bytes": rss_bytes,
        "process_scope_peak_rss_reason": "single process-wide OS high-water reading; not per policy",
        "families": reports,
    }, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
