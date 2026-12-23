import math
import struct
import unittest

from terrain_query import (
    build_index, flat_block_query, flat_stats, indexed_query, point_in_geometry,
    scalar_query, synthetic_experiment_report, update_cell,
)


WIDTH, HEIGHT = 256, 192
NODATA = -9999.0
NODATA_BITS = struct.unpack("<I", struct.pack("<f", NODATA))[0]
SOURCE_VERSION = "synthetic-local-pixels-v1"


def fixture(width=WIDTH, height=HEIGHT):
    values = [(((x * 37 + y * 101 + (x * y) % 97) % 4093) - 2046) / 8.0
              for y in range(height) for x in range(width)]
    mask = bytearray([255]) * (width * height)
    for y in range(height):
        for x in range(8):
            mask[y * width + x] = 0  # synthetic ocean/no-data mask
    for x, y, value in (
        (20, 20, NODATA), (21, 20, math.nan), (22, 20, math.inf),
        (23, 20, -math.inf), (24, 20, 0.0), (25, 20, -0.0),
    ):
        values[y * width + x] = value
    raw = struct.pack("<" + "f" * len(values), *values)
    return raw, bytes(mask)


def fixture_geometry(width=WIDTH, height=HEIGHT):
    outer = ((0.5, 0.5), (width - 0.5, 0.5),
             (width - 0.5, height - 0.5), (0.5, height - 0.5))
    hole = ((64.5, 64.5), (100.5, 64.5), (100.5, 96.5), (64.5, 96.5))
    island = ((70.5, 70.5), (76.5, 70.5), (76.5, 76.5), (70.5, 76.5))
    return [{"outer": outer, "holes": [hole]}, {"outer": island, "holes": []}]


class TerrainQueryTests(unittest.TestCase):
    def setUp(self):
        self.raw, self.mask = fixture()
        self.geometry = fixture_geometry()

    def test_cell_center_boundaries_hole_boundary_and_island(self):
        geometry = self.geometry
        self.assertTrue(point_in_geometry(0.5, 0.5, geometry))  # outer boundary included
        self.assertFalse(point_in_geometry(64.5, 80.5, geometry))  # hole boundary excluded
        self.assertFalse(point_in_geometry(68.5, 68.5, geometry))  # hole interior
        self.assertTrue(point_in_geometry(72.5, 72.5, geometry))  # island in hole

    def test_flat_stats_preserve_nodata_nan_infinities_and_signed_zero(self):
        stats = flat_stats(self.raw, WIDTH, HEIGHT, self.mask, NODATA_BITS)
        self.assertEqual(stats["valid_count"], sum(value != 0 for value in self.mask) - 1)
        self.assertEqual(stats["comparable_count"], stats["valid_count"] - 1)
        self.assertEqual(stats["minimum"], -math.inf)
        self.assertEqual(stats["maximum"], math.inf)
        self.assertEqual(struct.unpack_from("<I", self.raw, (24 + 20 * WIDTH) * 4)[0], 0)
        self.assertEqual(struct.unpack_from("<I", self.raw, (25 + 20 * WIDTH) * 4)[0], 0x80000000)

    def test_hierarchy_matches_scalar_for_all_leaf_sizes_and_partial_edges(self):
        flat = flat_stats(self.raw, WIDTH, HEIGHT, self.mask, NODATA_BITS)
        expected_leaves = {64: 12, 128: 4, 256: 1, 512: 1}
        for leaf_size, leaves in expected_leaves.items():
            with self.subTest(leaf_size=leaf_size):
                index, built = build_index(self.raw, WIDTH, HEIGHT, self.mask,
                                           source_version=SOURCE_VERSION, leaf_size=leaf_size,
                                           nodata_bits=NODATA_BITS)
                self.assertEqual(built["root_stats"]["valid_count"], flat["valid_count"])
                self.assertEqual(built["leaf_count"], leaves)
                scalar = scalar_query(self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 0.0,
                                      nodata_bits=NODATA_BITS)
                indexed = indexed_query(index, self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 0.0,
                                        source_version=SOURCE_VERSION,
                                        expected_source_sha256=built["source_sha256"],
                                        nodata_bits=NODATA_BITS)
                flat_blocks = flat_block_query(
                    index, self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 0.0,
                    source_version=SOURCE_VERSION, expected_source_sha256=built["source_sha256"],
                    nodata_bits=NODATA_BITS,
                )
                self.assertEqual(indexed["status"], "indexed")
                self.assertEqual(flat_blocks["status"], "flat-block")
                self.assertEqual(indexed["count"], scalar["count"])
                self.assertEqual(flat_blocks["count"], scalar["count"])
                self.assertEqual(flat_blocks["metrics"]["blocks_touched"], leaves)
                self.assertEqual(sum(flat_blocks["metrics"][key] for key in
                                     ("blocks_pruned", "blocks_aggregated", "blocks_scanned")), leaves)
                self.assertGreater(indexed["metrics"]["index_bytes_read"], 0)
                self.assertGreater(flat_blocks["metrics"]["source_validation_bytes"], 0)

    def test_threshold_is_strict_and_finite(self):
        x, y = 10, 10
        value = struct.unpack_from("<f", self.raw, (y * WIDTH + x) * 4)[0]
        single_cell = {"outer": ((x + 0.5, y + 0.5), (x + 0.9, y + 0.5),
                                 (x + 0.5, y + 0.9)), "holes": []}
        self.assertEqual(scalar_query(self.raw, WIDTH, HEIGHT, self.mask, single_cell, value,
                                      nodata_bits=NODATA_BITS)["count"], 0)
        self.assertEqual(scalar_query(self.raw, WIDTH, HEIGHT, self.mask, single_cell, value - 0.125,
                                      nodata_bits=NODATA_BITS)["count"], 1)
        for threshold in (math.nan, math.inf, -math.inf):
            with self.subTest(threshold=threshold), self.assertRaisesRegex(ValueError, "finite"):
                scalar_query(self.raw, WIDTH, HEIGHT, self.mask, self.geometry, threshold,
                             nodata_bits=NODATA_BITS)

    def test_empty_polygon_and_masked_ocean_return_zero(self):
        self.assertEqual(scalar_query(self.raw, WIDTH, HEIGHT, self.mask, [], 0.0,
                                      nodata_bits=NODATA_BITS)["count"], 0)
        ocean = {"outer": ((0.5, 0.5), (7.5, 0.5), (7.5, 100.5), (0.5, 100.5)), "holes": []}
        self.assertEqual(scalar_query(self.raw, WIDTH, HEIGHT, self.mask, ocean, -10000,
                                      nodata_bits=NODATA_BITS)["count"], 0)

    def test_high_entropy_grid_has_exact_scalar_index_equality(self):
        width, height = 73, 69
        values = [(((i * 1103515245 + 12345) & 0x7FFFFFFF) % 100000) / 32.0 - 1500.0
                  for i in range(width * height)]
        raw = struct.pack("<" + "f" * len(values), *values)
        mask = bytes(0 if index % 19 == 0 else 255 for index in range(len(values)))
        geometry = [{"outer": ((0.5, 0.5), (72.5, 0.5), (72.5, 68.5), (0.5, 68.5)),
                     "holes": [((30.5, 22.5), (42.5, 22.5), (42.5, 44.5), (30.5, 44.5))]}]
        for leaf_size in (64, 128, 256, 512):
            index, metadata = build_index(raw, width, height, mask,
                                          source_version=f"high-entropy-{leaf_size}", leaf_size=leaf_size)
            for threshold in (-1e30, 1e30):  # high and low result selectivity
                oracle = scalar_query(raw, width, height, mask, geometry, threshold)["count"]
                result = indexed_query(index, raw, width, height, mask, geometry, threshold,
                                       source_version=f"high-entropy-{leaf_size}",
                                       expected_source_sha256=metadata["source_sha256"])
                flat_blocks = flat_block_query(
                    index, raw, width, height, mask, geometry, threshold,
                    source_version=f"high-entropy-{leaf_size}",
                    expected_source_sha256=metadata["source_sha256"],
                )
                self.assertEqual(result["count"], oracle)
                self.assertEqual(flat_blocks["count"], oracle)

    def test_missing_corrupt_and_stale_indices_fall_back_or_report_unavailable(self):
        index, metadata = build_index(self.raw, WIDTH, HEIGHT, self.mask,
                                      source_version=SOURCE_VERSION, leaf_size=64,
                                      nodata_bits=NODATA_BITS)
        oracle = scalar_query(self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 2.0,
                              nodata_bits=NODATA_BITS)["count"]
        for invalid, expected_reason in ((None, "missing"),
                                         (index[:-1] + bytes((index[-1] ^ 1,)), "checksum")):
            result = indexed_query(invalid, self.raw, WIDTH, HEIGHT, self.mask,
                                   self.geometry, 2.0, source_version=SOURCE_VERSION,
                                   expected_source_sha256=metadata["source_sha256"],
                                   nodata_bits=NODATA_BITS)
            self.assertEqual(result["status"], "scalar_fallback")
            self.assertIn(expected_reason, result["fallback_reason"])
            self.assertEqual(result["count"], oracle)
        stale = indexed_query(index, self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 2.0,
                              source_version="stale-v2", expected_source_sha256=metadata["source_sha256"],
                              nodata_bits=NODATA_BITS)
        self.assertEqual((stale["status"], stale["count"]), ("scalar_fallback", oracle))
        unavailable = indexed_query(None, self.raw, WIDTH, HEIGHT, self.mask, self.geometry, 2.0,
                                    source_version=SOURCE_VERSION, expected_source_sha256="0" * 64,
                                    nodata_bits=NODATA_BITS)
        self.assertEqual((unavailable["status"], unavailable["count"]), ("unavailable", None))

    def test_single_cell_update_recomputes_leaf_and_ancestors_only(self):
        index, metadata = build_index(self.raw, WIDTH, HEIGHT, self.mask,
                                      source_version=SOURCE_VERSION, leaf_size=64,
                                      nodata_bits=NODATA_BITS)
        x, y = 130, 90
        updated = update_cell(index, self.raw, WIDTH, HEIGHT, self.mask, x, y,
                              struct.pack("<f", 8192.5), 255, source_version=SOURCE_VERSION,
                              new_source_version="synthetic-local-pixels-v2",
                              expected_source_sha256=metadata["source_sha256"], nodata_bits=NODATA_BITS)
        metrics = updated["metrics"]
        self.assertEqual(metrics["single_cells_changed"], 1)
        self.assertEqual(metrics["recomputed_nodes"], 3)  # leaf, 2x2 parent, root
        self.assertEqual(metrics["recomputed_cells"], 64 * 64)
        self.assertEqual(metrics["cell_work_amplification"], 64 * 64)
        result = indexed_query(updated["index"], updated["raw"], WIDTH, HEIGHT, updated["mask"],
                               self.geometry, 8192.0, source_version="synthetic-local-pixels-v2",
                               expected_source_sha256=updated["source_sha256"], nodata_bits=NODATA_BITS)
        oracle = scalar_query(updated["raw"], WIDTH, HEIGHT, updated["mask"],
                              self.geometry, 8192.0, nodata_bits=NODATA_BITS)
        self.assertEqual(result["count"], oracle["count"])


    def test_synthetic_report_compares_scan_flat_and_hierarchy_with_update_costs(self):
        thresholds = {"high-match-fraction": -1000.0, "low-match-fraction": 10000.0}
        report = synthetic_experiment_report(
            self.raw, WIDTH, HEIGHT, self.mask, self.geometry, thresholds,
            source_version=SOURCE_VERSION, nodata_bits=NODATA_BITS,
            single_cell_update={
                "x": 12, "y": 11, "sample": struct.pack("<f", 3.0), "mask": 255,
                "source_version": "synthetic-local-pixels-v2",
            },
        )
        self.assertEqual(report["queries"]["high-match-fraction"]["result_count"], 46441)
        self.assertEqual(report["queries"]["low-match-fraction"]["result_count"], 1)
        self.assertAlmostEqual(
            report["queries"]["high-match-fraction"]["matched_cell_fraction"],
            46441 / 49152,
        )
        self.assertAlmostEqual(
            report["queries"]["low-match-fraction"]["matched_cell_fraction"],
            1 / 49152,
        )
        self.assertIn("did not reduce", report["decision"])
        self.assertEqual(set(report["methods_by_leaf_size"]), {"64", "128", "256", "512"})
        for method in report["methods_by_leaf_size"].values():
            self.assertEqual(set(method["queries"]), set(thresholds))
            for query in method["queries"].values():
                self.assertTrue(query["exact_equality"])
                self.assertEqual(query["flat_block_metrics"]["cells_tested"],
                                 query["hierarchy_metrics"]["cells_tested"])
                for strategy in ("scalar_metrics", "flat_block_metrics", "hierarchy_metrics"):
                    self.assertIn("query_wall_seconds", query[strategy])
                    self.assertIn("decoded_sample_bytes", query[strategy])
                    self.assertIn("decoded_mask_bytes", query[strategy])
            self.assertGreater(method["index_size_bytes"], 0)
            self.assertGreaterEqual(method["index_build"]["build_wall_seconds"], 0)
            self.assertIn("process_lifetime_peak_rss_bytes", method["index_build"])
            self.assertEqual(method["single_cell_update"]["single_cells_changed"], 1)
            self.assertGreaterEqual(method["single_cell_update"]["cell_work_amplification"], 1)
if __name__ == "__main__":
    unittest.main()
