import unittest
from dataclasses import replace

from range_replay import MAX_RANGE_BYTES, Identity, SyntheticReader, TRACE_IDENTITY, TRACE_SHAPE_QUERIES, replay, validate_range


class RangeReplayTests(unittest.TestCase):
    def setUp(self):
        self.identity = Identity("synthetic", "v1", "etag-v1", 65536)

    def test_synthetic_request_limit_accepts_exact_cap_without_reading(self):
        identity = Identity("synthetic", "v", "etag", MAX_RANGE_BYTES + 1)
        self.assertEqual(validate_range(identity, 0, MAX_RANGE_BYTES), None)
        with self.assertRaisesRegex(ValueError, "maximum request"):
            validate_range(identity, 0, MAX_RANGE_BYTES + 1)
        response = SyntheticReader(identity).read(0, MAX_RANGE_BYTES + 1)
        self.assertEqual((response.status, response.body), (416, b""))
    def test_overlap_accounting_and_version_partition(self):
        a = replay(((0, 8), (4, 12), (0, 8), (16, 20)), self.identity)
        self.assertEqual((a["successful_body_bytes"], a["unique_fetched_bytes"],
                          a["overlapping_body_bytes"]), (28, 16, 12))
        newer = Identity("synthetic", "v2", "etag-v2", 65536)
        seed = replay(((0, 8),), self.identity, "reuse")
        b = replay(((0, 8),), newer, "reuse", cache=seed["cache"], query_ids=("window-B",))
        self.assertEqual((b["successful_body_bytes"], b["unique_fetched_bytes"],
                          b["overlapping_body_bytes"]), (8, 8, 0))
        self.assertEqual((a["successful_body_bytes"] + b["successful_body_bytes"],
                          a["unique_fetched_bytes"] + b["unique_fetched_bytes"],
                          a["overlapping_body_bytes"] + b["overlapping_body_bytes"]), (36, 24, 12))
        self.assertEqual(len(b["cache"]), 2)
        self.assertEqual(b["queries"][0]["identity"], newer)
    def test_reuse_fetches_only_uncovered_gaps_and_reports_delivery(self):
        queries = ((0, 8), (4, 12))
        cold = replay(queries, self.identity, "reuse")
        baseline = replay(queries, self.identity, "unchanged")
        self.assertEqual(cold["results"], baseline["results"])
        self.assertEqual((cold["successful_body_bytes"], cold["unique_fetched_bytes"],
                          cold["overlapping_body_bytes"], cold["cache_hit_bytes"]),
                         (12, 12, 0, 4))
        warm = replay(((0, 8),), self.identity, "reuse", cache=cold["cache"])
        self.assertEqual((warm["requests"], warm["successful_body_bytes"],
                          warm["cache_hit_bytes"], warm["newly_fetched_useful_bytes"],
                          warm["delivered_unique_bytes"]), (0, 0, 8, 0, 8))
        self.assertEqual(warm["cache_payload_bytes"], 12)
    def test_partial_gap_failure_keeps_verified_cache_not_delivered(self):
        cache = replay(((2, 4), (6, 8)), self.identity, "reuse")["cache"]
        invalid = replace(SyntheticReader(self.identity).read(4, 6), status=200)
        result = replay(((0, 8),), self.identity, "reuse", cache=cache,
                        response_overrides={(0, 1): invalid})
        self.assertEqual(result["results"], [None])
        self.assertEqual(result["cache_payload_bytes"], 6)
        self.assertEqual(result["unique_fetched_bytes"], 2)
        self.assertEqual(result["useful_unique_fetched_bytes"], 0)
        self.assertEqual(result["delivered_unique_bytes"], 0)
        self.assertEqual(result["cache_hit_bytes"], 0)

    def test_single_query_obeys_configured_range_and_memory_cap(self):
        with self.assertRaisesRegex(ValueError, "configured limit of 16 bytes"):
            replay(((0, 20),), self.identity, max_range_bytes=16, max_memory_bytes=32)

    def test_invalid_status_range_length_digest_never_become_coverage(self):
        identity = self.identity
        valid = SyntheticReader(identity).read(0, 8)
        responses = (replace(valid, status=200),
                     replace(valid, content_range="bytes 1-8/65536"),
                     replace(valid, body=valid.body[:-1]),
                     replace(valid, digest="0" * 64),
                     replace(valid, content_encoding="gzip"))
        for response in responses:
            result = replay(((0, 8),), identity, "reuse", response_overrides={0: response})
            self.assertEqual(result["results"], [None])
            self.assertEqual(result["unique_fetched_bytes"], 0)
            self.assertEqual(result["useful_unique_fetched_bytes"], 0)
            self.assertEqual(result["failed_transfer_bytes"], len(response.body))
            self.assertEqual(result["failed_attempted_range_bytes"], 8)
            self.assertEqual(result["physical_io_bytes"], None)
            self.assertEqual(result["cache"][identity], [])

    def test_named_query_shapes_preserve_order_and_bytes_across_policies(self):
        shapes = {
            "isolated point": ((17, 18),),
            "aligned windows": ((0, 8), (8, 16)),
            "cross-boundary windows": ((7, 10), (10, 13)),
            "adjacent and overlapping": ((0, 8), (8, 16), (4, 12)),
            "strided/disjoint": ((0, 4), (12, 16), (24, 28)),
            "route corridor": ((100, 104), (108, 112), (116, 120)),
            "empty": (),
            "full": ((0, self.identity.object_bytes),),
        }
        for label, queries in shapes.items():
            baseline = replay(queries, self.identity, "unchanged")
            for strategy in ("reuse", "coalesce", "block"):
                result = replay(queries, self.identity, strategy, block_size=8,
                                assumed_request_latency_seconds=0.1,
                                assumed_transfer_bytes_per_second=100,
                                max_range_bytes=65536, max_memory_bytes=65536)
                self.assertEqual(result["results"], baseline["results"], (label, strategy))
                self.assertEqual(len(result["results"]), len(queries))
                self.assertEqual(result["physical_io_bytes"], None)
                self.assertGreaterEqual(result["synthetic_elapsed_wall_seconds"], 0)
                self.assertGreaterEqual(result["synthetic_process_cpu_seconds"], 0)
                self.assertGreaterEqual(result["cache_payload_bytes"], 0)
                self.assertEqual(result["cache_payload_bytes"],
                                 result["unique_fetched_bytes"] if strategy == "reuse" else 0)
                self.assertEqual(result["retries"], 0)
                self.assertIsNone(result["decoder_input_bytes"])
                self.assertIsNone(result["blocks_touched"])
                self.assertIsNone(result["materialized_samples_and_masks"])
                if not queries:
                    self.assertIsNone(result["first_verified_answer_seconds"])
                else:
                    self.assertGreaterEqual(result["first_verified_answer_seconds"], 0)

    def test_coalescing_cost_and_bounds_are_explicit_assumptions(self):
        queries = ((0, 8), (16, 24))
        separate = replay(queries, self.identity, "coalesce",
                          assumed_request_latency_seconds=0.01,
                          assumed_transfer_bytes_per_second=100,
                          max_range_bytes=64, max_memory_bytes=64)
        merged = replay(queries, self.identity, "coalesce",
                        assumed_request_latency_seconds=0.1,
                        assumed_transfer_bytes_per_second=100,
                        max_range_bytes=64, max_memory_bytes=64)
        bounded = replay(queries, self.identity, "coalesce",
                         assumed_request_latency_seconds=1,
                         assumed_transfer_bytes_per_second=100,
                         max_range_bytes=16, max_memory_bytes=16)
        self.assertEqual(separate["requests"], 2)
        self.assertEqual(merged["requests"], 1)
        self.assertEqual(merged["gap_overfetch_bytes"], 8)
        self.assertEqual(bounded["requests"], 2)
        self.assertIn("request_latency_seconds", merged["coalescing_assumptions"])

    def test_trace_shape_fixture_is_synthetic(self):
        result = replay(TRACE_SHAPE_QUERIES, TRACE_IDENTITY, "unchanged")
        self.assertEqual(len(result["results"]), 18)
        self.assertEqual(result["successful_body_bytes"], 22688076)
        self.assertEqual(result["unique_fetched_bytes"], 11368614)
        self.assertEqual(result["physical_io_bytes"], None)
        self.assertEqual(result["cache_hit_bytes"], 0)
        reuse = replay(TRACE_SHAPE_QUERIES, TRACE_IDENTITY, "reuse")
        self.assertEqual(reuse["cache_hit_bytes"], 11319462)
        self.assertEqual(reuse["newly_fetched_useful_bytes"], 11368614)

if __name__ == "__main__":
    unittest.main()
