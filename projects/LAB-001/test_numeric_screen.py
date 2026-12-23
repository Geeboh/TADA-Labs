import struct
import unittest
import zlib

import numeric_exact
from numeric_screen import (
    _HEADER, _PCO_PAYLOAD_HEADER, build_container, candidate_configs, characterize,
    decode, decode_container_block, screen, screen_candidate,
)


class NumericScreenTests(unittest.TestCase):
    def setUp(self):
        self.raw = struct.pack("<IIIIII", 0x00000000, 0x80000000, 0x7FC12345,
                               0x7F800000, 0xFF800000, 0x41200000)

    def test_characterization_keeps_special_value_classes_distinct(self):
        result = characterize(self.raw)
        self.assertEqual(result["count"], 6)
        self.assertEqual(result["nan_valid_count"], 1)
        self.assertEqual(result["positive_infinity_valid_count"], 1)
        self.assertEqual(result["negative_infinity_valid_count"], 1)
        self.assertEqual((result["positive_zero_valid_count"], result["negative_zero_valid_count"]), (1, 1))
        self.assertEqual(result["unique_valid_bit_patterns"], 6)

    def test_all_screened_representations_restore_exact_block(self):
        mask = bytes((255, 0, 255, 255, 0, 255))
        for frame in screen(self.raw, 3, 2, mask).values():
            decoded = decode(frame)
            self.assertEqual((decoded["width"], decoded["height"]), (3, 2))
            self.assertEqual(decoded["sample"], self.raw)
            self.assertEqual(decoded["mask"], mask)

    def test_complete_frame_size_includes_dims_mask_and_crc(self):
        mask = bytes((255, 0, 255, 255, 0, 255))
        frame = screen(self.raw, 3, 2, mask)["zlib"]
        payload_size = struct.unpack_from("<I", frame, 21)[0]
        self.assertEqual(len(frame), 25 + payload_size + len(mask) + 4)

    def test_mask_corruption_and_truncation_are_rejected(self):
        frame = screen(self.raw, 3, 2, bytes((255, 0, 255, 255, 0, 255)))["byte-shuffle+zlib"]
        damaged = bytearray(frame)
        damaged[-5] ^= 1
        with self.assertRaisesRegex(ValueError, "checksum"):
            decode(damaged)
        with self.assertRaisesRegex(ValueError, "length"):
            decode(frame[:-1])

    def test_corrupt_block_does_not_affect_other_frames(self):
        frames = [screen(struct.pack("<I", word))["byte-shuffle+zlib"]
                  for word in (0x80000000, 0x7FC12345, 0x41200000)]
        damaged = bytearray(frames[1])
        damaged[-5] ^= 1
        self.assertEqual(decode(frames[0])["sample"], struct.pack("<I", 0x80000000))
        self.assertEqual(decode(frames[2])["sample"], struct.pack("<I", 0x41200000))
        with self.assertRaisesRegex(ValueError, "checksum"):
            decode(damaged)

    def test_bad_predictor_and_dimensions_are_rejected_even_with_valid_crc(self):
        frame = screen(self.raw)["zlib"]
        bad_predictor = bytearray(frame)
        bad_predictor[4] = 255
        struct.pack_into("<I", bad_predictor, len(bad_predictor) - 4, zlib.crc32(bad_predictor[:-4]))
        with self.assertRaisesRegex(ValueError, "metadata"):
            decode(bad_predictor)
        bad_dimensions = bytearray(frame)
        struct.pack_into("<I", bad_dimensions, 5, 3)
        struct.pack_into("<I", bad_dimensions, len(bad_dimensions) - 4, zlib.crc32(bad_dimensions[:-4]))
        with self.assertRaisesRegex(ValueError, "metadata"):
            decode(bad_dimensions)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            screen_candidate(self.raw, "zlib", 3, 1)

    def test_inconsistent_mask_metadata_is_rejected(self):
        frame = bytearray(screen(self.raw)["zlib"])
        struct.pack_into("<I", frame, 17, len(self.raw) // 4 - 1)
        struct.pack_into("<I", frame, len(frame) - 4, zlib.crc32(frame[:-4]))
        with self.assertRaisesRegex(ValueError, "metadata"):
            decode(frame)

    def test_masked_anatomy_differences_and_exact_scaling(self):
        raw = struct.pack("<ffff", 1.0, 2.0, 4.0, -9999.0)
        result = characterize(raw, bytes((255, 255, 255, 0)), 2, 2)
        self.assertEqual((result["valid_count"], result["nodata_count"]), (3, 1))
        self.assertEqual((result["valid_minimum"], result["valid_maximum"]), (1.0, 4.0))
        self.assertEqual(result["exponent_counts_valid"][127:130], [1, 1, 1])
        self.assertEqual(result["mantissa_trailing_zero_counts_valid"][23], 3)
        self.assertEqual(result["exact_integer_scaling_valid_finite"], {
            "exact_scale": "2^0", "minimum_integer": 1, "maximum_integer": 4,
            "signed_bit_width": 4,
        })
        self.assertEqual(result["differences"]["horizontal"]["count"], 1)
        self.assertEqual(result["differences"]["vertical"]["count"], 1)
        self.assertEqual(result["xor_residuals"]["horizontal"]["entropy_bits_per_symbol"], 0.0)

    def test_non_float32_byte_length_is_rejected(self):
        with self.assertRaises(ValueError):
            screen(b"bad")
        with self.assertRaises(ValueError):
            characterize(b"bad")


    def test_experimental_container_indexes_and_decodes_edge_blocks(self):
        config = candidate_configs()
        left_sample = struct.pack("<ffff", 1.0, 2.0, 4.0, 5.0)
        right_sample = struct.pack("<ff", 3.0, 6.0)
        left_mask = bytes((255, 255, 255, 0))
        right_mask = bytes((255, 0))
        left = screen_candidate(left_sample, "blosc2-bitshuffle+zstd", 2, 2, left_mask)
        right = screen_candidate(right_sample, "blosc2-bitshuffle+zstd", 1, 2, right_mask)
        container = build_container(
            3, 2, 2, {"candidate_configs": config, "dataset": "synthetic"},
            [(0, 0, left), (2, 0, right)],
        )
        decoded_left = decode_container_block(container, 0)
        decoded_right = decode_container_block(container, 1)
        self.assertEqual((decoded_left["x"], decoded_left["y"], decoded_left["width"],
                          decoded_left["height"], decoded_left["sample"], decoded_left["mask"]),
                         (0, 0, 2, 2, left_sample, left_mask))
        self.assertEqual((decoded_right["x"], decoded_right["y"], decoded_right["width"],
                          decoded_right["height"], decoded_right["sample"], decoded_right["mask"]),
                         (2, 0, 1, 2, right_sample, right_mask))

    def test_container_index_and_global_checksum_reject_corruption(self):
        config = candidate_configs()
        frame = screen_candidate(struct.pack("<ff", 1.0, 2.0), "zstd", 1, 2, bytes((255, 0)))
        container = build_container(1, 2, 2, {"candidate_configs": config}, [(0, 0, frame)])
        corrupt = bytearray(container)
        corrupt[-5] ^= 1
        with self.assertRaisesRegex(ValueError, "container checksum"):
            decode_container_block(corrupt, 0)
        corrupt = bytearray(container)
        index_offset = struct.unpack_from("<Q", corrupt, 38)[0]
        frame_offset = struct.unpack_from("<Q", corrupt, index_offset + 16)[0]
        struct.pack_into("<Q", corrupt, index_offset + 16, frame_offset + 1)
        struct.pack_into("<I", corrupt, len(corrupt) - 4, zlib.crc32(corrupt[:-4]))
        with self.assertRaisesRegex(ValueError, "block index"):
            decode_container_block(corrupt, 0)
    def test_numeric_exact_candidate_roundtrip_and_rejection_contract(self):
        raw = struct.pack("<6f", 1.0, 1.5, 2.0, 2.5, 3.0, 3.5)
        result = numeric_exact.encode(raw, 3, 2, bytes([255]) * 6, predictor="lorenzo", max_bits=64)
        self.assertTrue(result["accepted"], result["reason"])
        frame = screen_candidate(raw, "numeric-exact", 3, 2, bytes([255]) * 6,
                                 encoded_payload=result["frame"])
        self.assertEqual(decode(frame)["sample"], raw)
        rejected = numeric_exact.encode(struct.pack("<f", -0.0), 1, 1, bytes((255,)))
        self.assertFalse(rejected["accepted"])
    def test_pco_preserves_nan_payloads_signed_zero_subnormals_and_infinities(self):
        bits = (0, 0x80000000, 1, 0x80000001, 0x7F800000, 0xFF800000,
                0x7FC12345, 0x7FC54321, 0x7FA12345)
        raw = struct.pack("<" + "I" * len(bits), *bits)
        frame = screen_candidate(raw, "pco", 3, 3, bytes([255]) * len(bits))
        decoded = decode(frame)
        self.assertEqual(decoded["sample"], raw)
        self.assertEqual(decoded["mask"], bytes([255]) * len(bits))

    def test_pco_container_keeps_one_page_and_partial_edge_dimensions(self):
        config = candidate_configs()
        left_sample = struct.pack("<ffff", 1.0, -0.0, 2.0, 3.0)
        right_sample = struct.pack("<ff", float("inf"), 5.0)
        left_mask, right_mask = bytes((255, 255, 255, 0)), bytes((255, 0))
        left = screen_candidate(left_sample, "pco", 2, 2, left_mask)
        right = screen_candidate(right_sample, "pco", 1, 2, right_mask)
        container = build_container(
            3, 2, 2, {"candidate_configs": config},
            [(0, 0, left), (2, 0, right)],
        )
        decoded_left = decode_container_block(container, 0)
        decoded_right = decode_container_block(container, 1)
        self.assertEqual(
            (decoded_left["width"], decoded_left["height"], decoded_left["sample"], decoded_left["mask"]),
            (2, 2, left_sample, left_mask),
        )
        self.assertEqual(
            (decoded_right["width"], decoded_right["height"], decoded_right["sample"], decoded_right["mask"]),
            (1, 2, right_sample, right_mask),
        )

    def test_pco_frame_rejects_truncation_and_corrupt_payload(self):
        frame = screen_candidate(self.raw, "pco", 3, 2, bytes([255]) * 6)
        with self.assertRaisesRegex(ValueError, "length"):
            decode(frame[:-1])
        damaged = bytearray(frame)
        damaged[_HEADER.size + _PCO_PAYLOAD_HEADER.size] ^= 1
        with self.assertRaisesRegex(ValueError, "checksum"):
            decode(damaged)
if __name__ == "__main__":
    unittest.main()
