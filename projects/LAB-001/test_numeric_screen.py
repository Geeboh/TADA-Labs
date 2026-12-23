import struct
import unittest
import zlib

from numeric_screen import characterize, decode, screen, screen_candidate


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
        bad_predictor[4] = 3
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


if __name__ == "__main__":
    unittest.main()
