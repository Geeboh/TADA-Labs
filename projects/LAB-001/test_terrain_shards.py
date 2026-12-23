import hashlib
import random
import struct
import unittest
import zlib

from terrain_query import scalar_query
from terrain_shards import (
    _parse_container, build_representations, decode_block, modeled_update_cost, query_shards,
)
from test_terrain_query import HEIGHT, NODATA_BITS, SOURCE_VERSION, WIDTH, fixture, fixture_geometry


class TerrainShardTests(unittest.TestCase):
    def setUp(self):
        self.raw, self.mask = fixture()
        self.full_geometry = fixture_geometry()
        self.small_geometry = [{"outer": ((20.5, 20.5), (35.5, 20.5),
                                         (35.5, 35.5), (20.5, 35.5)), "holes": []}]

    def tile(self, x, y, width, height):
        samples = b"".join(
            self.raw[row * WIDTH * 4 + x * 4:row * WIDTH * 4 + (x + width) * 4]
            for row in range(y, y + height)
        )
        mask = b"".join(self.mask[row * WIDTH + x:row * WIDTH + x + width]
                        for row in range(y, y + height))
        return samples, mask

    def test_both_layouts_preserve_random_block_bits_masks_and_partial_edges(self):
        rng = random.Random(2026)
        for block_size in (64, 128, 256, 512):
            containers = build_representations(self.raw, WIDTH, HEIGHT, self.mask, block_size)
            for representation in ("independent", "packed"):
                data = containers[representation]
                layout = _parse_container(data, representation)
                chosen = rng.randrange(len(layout["blocks"]))
                for block_index in {chosen, 0, len(layout["blocks"]) - 1}:
                    block = decode_block(data, representation, layout, block_index)
                    expected_samples, expected_mask = self.tile(
                        block["x"], block["y"], block["width"], block["height"]
                    )
                    self.assertEqual(block["sample"], expected_samples)
                    self.assertEqual(block["mask"], expected_mask)
            last = _parse_container(containers["independent"], "independent")["blocks"][-1]
            self.assertEqual((last["width"], last["height"]),
                             (min(block_size, WIDTH), min(block_size, HEIGHT % block_size or block_size)))

    def test_complete_sizes_include_all_headers_indices_masks_and_checksums(self):
        for block_size in (64, 128, 256, 512):
            result = build_representations(self.raw, WIDTH, HEIGHT, self.mask, block_size)
            layout = result["layout"]
            blocks = layout["block_count"]
            payload = WIDTH * HEIGHT * 5
            metadata_bytes = (struct.calcsize("<4sHII32s32s") + len("synthetic-v1")
                              + blocks * struct.calcsize("<IIII32s") + 4)
            self.assertEqual(layout["raw_sample_mask_payload_bytes"], payload)
            self.assertEqual(len(result["independent"]), payload + 26 + blocks * 28 + metadata_bytes)
            self.assertEqual(len(result["packed"]), payload + 26 + 4 + 8 + blocks * 28 + 4 + metadata_bytes)
            self.assertEqual(layout["raw_sample_mask_payload_bytes"], payload)
            self.assertEqual(len(result["independent"]), payload + 26 + blocks * (24 + 4) + metadata_bytes)
            self.assertEqual(len(result["packed"]), payload + 26 + 4 + 8 + blocks * 28 + 4 + metadata_bytes)

    def test_block_corruption_isolated_in_both_layouts(self):
        result = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        for representation in ("independent", "packed"):
            data = bytearray(result[representation])
            layout = _parse_container(data, representation)
            selected = 1
            offset = layout["blocks"][selected]["payload_offset"]
            data[offset] ^= 1
            self.assertEqual(decode_block(data, representation, layout, 0)["sample"],
                             self.tile(0, 0, 64, 64)[0])
            with self.assertRaisesRegex(ValueError, "checksum"):
                decode_block(data, representation, layout, selected)

    def test_packed_index_corruption_rejected(self):
        data = bytearray(build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)["packed"])
        metadata_bytes = (struct.calcsize("<4sHII32s32s") + len("synthetic-v1")
                          + 12 * struct.calcsize("<IIII32s") + 4)
        data[metadata_bytes + 30] ^= 1
        with self.assertRaisesRegex(ValueError, "index checksum"):
            _parse_container(data, "packed")

    def test_low_and_high_polygon_queries_match_scalar_and_report_read_amplification(self):
        for block_size in (64, 128, 256, 512):
            containers = build_representations(self.raw, WIDTH, HEIGHT, self.mask, block_size)
            for name, geometry in (("low", self.small_geometry), ("high", self.full_geometry)):
                oracle = scalar_query(self.raw, WIDTH, HEIGHT, self.mask, geometry, 0.0,
                                      nodata_bits=NODATA_BITS, source_version=SOURCE_VERSION)
                for representation in ("independent", "packed"):
                    measured = query_shards(
                        containers[representation], representation, geometry, 0.0,
                        expected_source_version=containers["source_version"],
                        expected_source_sha256=containers["source_sha256"],
                        expected_manifest_sha256=containers["manifest_sha256"],
                        nodata_bits=NODATA_BITS,
                    )
                    self.assertEqual(measured["count"], oracle["count"])
                    self.assertEqual(measured["query_cells"], 256 if name == "low" else 47980)
                    self.assertEqual(
                        measured["total_bytes_read"],
                        measured["source_metadata_bytes"] + measured["header_bytes_read"]
                        + measured["index_bytes_read"] + measured["selected_block_bytes_read"],
                    )
                    self.assertGreaterEqual(measured["read_amplification"], 1.0)
                    self.assertEqual(measured["physical_io"], "not measured")
    def test_query_skips_disjoint_blocks_aggregates_contained_and_scans_uncertain(self):
        containers = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        data = containers["independent"]
        contained = [{"outer": ((0.0, 0.0), (64.0, 0.0),
                                (64.0, 64.0), (0.0, 64.0)), "holes": []}]
        result = query_shards(data, "independent", contained, 0.0,
                              expected_source_version="synthetic-v1",
                              expected_source_sha256=containers["source_sha256"],
                              expected_manifest_sha256=containers["manifest_sha256"],
                              nodata_bits=NODATA_BITS)
        self.assertEqual(result["query_cells"], 64 * 64)
        self.assertLess(result["count"], result["query_cells"])
        self.assertEqual(result["blocks_read"], 1)
        self.assertEqual(result["blocks_skipped"], 11)
        self.assertEqual(result["boundary_cells_tested"], 0)

        result = query_shards(data, "independent", self.small_geometry, 0.0,
                              expected_source_version="synthetic-v1",
                              expected_manifest_sha256=containers["manifest_sha256"],
                              expected_source_sha256=containers["source_sha256"],
                              nodata_bits=NODATA_BITS)
        self.assertEqual(result["blocks_read"], 1)
        self.assertEqual(result["blocks_skipped"], 11)
        self.assertEqual(result["boundary_cells_tested"], 64 * 64)
        self.assertEqual(result["query_cells"], 16 * 16)
        self.assertNotEqual(result["count"], result["query_cells"])
    def test_source_version_hash_and_manifest_binding_rejects_stale_query(self):
        result = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        data = result["packed"]
        layout = _parse_container(data, "packed")
        self.assertEqual(layout["source_version"], result["source_version"])
        self.assertEqual(layout["source_sha256"], result["source_sha256"])
        self.assertEqual(layout["manifest_sha256"], result["manifest_sha256"])
        args = dict(expected_source_version=result["source_version"],
                    expected_source_sha256=result["source_sha256"],
                    expected_manifest_sha256=result["manifest_sha256"])
        for overrides in (
            {"expected_source_version": "different-version"},
            {"expected_source_sha256": "0" * 64},
            {"expected_manifest_sha256": "0" * 64},
        ):
            with self.subTest(overrides=overrides), self.assertRaisesRegex(
                ValueError, "stale shard source identity"
            ):
                query_shards(data, "packed", self.small_geometry, 0.0, **(args | overrides))
    def test_empty_geometry_reports_no_read_amplification_denominator(self):
        containers = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        for representation in ("independent", "packed"):
            result = query_shards(
                containers[representation], representation, [], 0.0,
                expected_source_version=containers["source_version"],
                expected_source_sha256=containers["source_sha256"],
                expected_manifest_sha256=containers["manifest_sha256"],
                nodata_bits=NODATA_BITS,
            )
            self.assertEqual(result["count"], 0)
            self.assertEqual(result["query_cells"], 0)
            self.assertGreater(result["total_bytes_read"], 0)
            self.assertIsNone(result["read_amplification"])

    def test_invalid_mask_byte_rejected_even_with_valid_block_checksum(self):
        data = bytearray(build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)["independent"])
        layout = _parse_container(data, "independent")
        block = layout["blocks"][0]
        mask_offset = block["payload_offset"] + block["width"] * block["height"] * 4
        data[mask_offset] = 1
        checksum_offset = block["offset"] + block["length"] - 4
        struct.pack_into("<I", data, checksum_offset,
                         zlib.crc32(data[block["offset"]:checksum_offset]))
        with self.assertRaisesRegex(ValueError, "invalid block mask"):
            decode_block(data, "independent", layout, 0)

    def test_recomputed_block_crc_cannot_substitute_for_source_digest(self):
        result = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        data = bytearray(result["independent"])
        layout = _parse_container(data, "independent")
        block = layout["blocks"][0]
        data[block["payload_offset"]] ^= 1
        checksum_offset = block["offset"] + block["length"] - 4
        struct.pack_into("<I", data, checksum_offset,
                         zlib.crc32(data[block["offset"]:checksum_offset]))
        with self.assertRaisesRegex(ValueError, "block source digest mismatch"):
            query_shards(
                data, "independent", self.small_geometry, 0.0,
                expected_source_version=result["source_version"],
                expected_source_sha256=result["source_sha256"],
                expected_manifest_sha256=result["manifest_sha256"],
            )

    def test_catalog_tamper_fails_manifest_even_after_metadata_crc_recomputed(self):
        result = build_representations(self.raw, WIDTH, HEIGHT, self.mask, 64)
        data = bytearray(result["packed"])
        header_size = struct.calcsize("<4sHII32s32s")
        _, _, version_length, catalog_length, _, _ = struct.unpack_from("<4sHII32s32s", data)
        catalog_offset = header_size + version_length
        data[catalog_offset + 16] ^= 1
        metadata_end = catalog_offset + catalog_length
        struct.pack_into("<I", data, metadata_end, zlib.crc32(data[:metadata_end]))
        with self.assertRaisesRegex(ValueError, "source manifest checksum mismatch"):
            _parse_container(data, "packed")
    def test_modeled_copy_on_write_update_bytes_include_partial_block_and_container_overhead(self):
        x, y = 250, 190
        for block_size in (64, 128, 256, 512):
            representations = build_representations(
                self.raw, WIDTH, HEIGHT, self.mask, block_size,
                source_version=SOURCE_VERSION,
            )
            update = modeled_update_cost(representations, x, y)
            expected_width = min(block_size, WIDTH - (x // block_size) * block_size)
            expected_height = min(block_size, HEIGHT - (y // block_size) * block_size)
            independent_record = 24 + expected_width * expected_height * 5 + 4
            independent_metadata = representations["layout"]["independent_header_bytes"]
            independent_total = independent_record + independent_metadata
            packed = len(representations["packed"])
            self.assertEqual(update["block"]["width"], expected_width)
            self.assertEqual(update["block"]["height"], expected_height)
            self.assertEqual(update["changed_sample_mask_bytes"], 5)
            independent_full = len(representations["independent"])
            self.assertEqual(update["independent_record_cow_bytes"], independent_record)
            self.assertEqual(update["independent_shared_metadata_cow_bytes"], independent_metadata)
            self.assertEqual(update["independent_separate_object_cow_bytes"], independent_total)
            self.assertEqual(update["independent_full_container_cow_bytes"], independent_full)
            self.assertEqual(update["packed_full_container_cow_bytes"], packed)
            self.assertEqual(update["independent_record_amplification"], independent_record / 5)
            self.assertEqual(update["independent_separate_object_amplification"], independent_total / 5)
            self.assertEqual(update["independent_full_container_amplification"], independent_full / 5)
            self.assertEqual(update["packed_full_container_amplification"], packed / 5)
            self.assertEqual(update["physical_io"], "not measured")
            self.assertTrue(update["assumption"].startswith("modeled COW"))
            self.assertEqual(update["measurement"], "assumption, no update performed")
if __name__ == "__main__":
    unittest.main()
