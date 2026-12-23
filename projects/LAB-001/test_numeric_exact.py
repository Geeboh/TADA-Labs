import struct
import unittest
import zlib

from numeric_exact import _pack_unsigned, _unpack_unsigned, decode, encode


class ExactNumericTests(unittest.TestCase):
    def test_roundtrip_all_predictors_non_square_and_partial_patterns(self):
        for width, height in ((1, 1), (3, 2), (5, 3)):
            values = [float((i * 7) % 13 - 6) / 8 for i in range(width * height)]
            raw = struct.pack("<" + "f" * len(values), *values)
            for predictor in ("none", "horizontal", "vertical", "lorenzo"):
                result = encode(raw, width, height, predictor=predictor)
                self.assertTrue(result["accepted"], result)
                restored = decode(result["frame"])
                self.assertEqual((restored["width"], restored["height"]), (width, height))
                self.assertEqual(restored["sample"], raw)

    def test_fallback_preserves_special_and_masked_blocks(self):
        cases = [struct.pack("<I", 0x80000000), struct.pack("<I", 0x7FC12345),
                 struct.pack("<I", 0x7F800000)]
        for raw in cases:
            self.assertFalse(encode(raw, 1, 1)["accepted"])
        self.assertFalse(encode(struct.pack("<f", 1.0), 1, 1, bytes((0,)))["accepted"])

    def test_exact_scaling_and_width_limits(self):
        raw = struct.pack("<fff", 0.5, 1.0, 1.5)
        result = encode(raw, 3, 1, predictor="none")
        self.assertTrue(result["accepted"])
        self.assertEqual(result["scale_power"], 1)
        self.assertEqual(result["offset"], 1)
        self.assertEqual(result["bit_width"], 2)
        self.assertEqual(decode(result["frame"])["sample"], raw)
        self.assertIn("exceeds practical limit", encode(raw, 3, 1, max_bits=1)["reason"])

    def test_pack_range_and_width_validation(self):
        packed = _pack_unsigned([0, 7, 3, 1], 3)
        self.assertEqual(_unpack_unsigned(packed, 4, 3), [0, 7, 3, 1])
        with self.assertRaisesRegex(ValueError, "fit bit width"):
            _pack_unsigned([8], 3)
        with self.assertRaisesRegex(ValueError, "invalid bit width"):
            _unpack_unsigned(b"", 0, 0)

    def test_malformed_width_header_truncation_and_padding_rejected(self):
        frame = bytearray(encode(struct.pack("<ff", 1.0, 2.0), 2, 1, predictor="none")["frame"])
        bad_width = bytearray(frame)
        bad_width[14] = 0
        bad_width[-4:] = struct.pack("<I", zlib.crc32(bad_width[:-4]))
        with self.assertRaisesRegex(ValueError, "metadata"):
            decode(bad_width)
        with self.assertRaisesRegex(ValueError, "truncated"):
            decode(frame[:-1])
        frame[-5] |= 0x80
        frame[-4:] = struct.pack("<I", zlib.crc32(frame[:-4]))
        with self.assertRaisesRegex(ValueError, "padding"):
            decode(frame)

    def test_dimensions_and_mask_length_rejected(self):
        raw = struct.pack("<ff", 1.0, 2.0)
        self.assertFalse(encode(raw, 1, 1)["accepted"])
        self.assertFalse(encode(raw, 2, 1, bytes((255,)))["accepted"])

    def test_float32_extrema_and_subnormal_boundaries(self):
        for word in (0x7F7FFFFF, 0xFF7FFFFF, 0x00000001, 0x80000001):
            result = encode(struct.pack("<I", word), 1, 1, predictor="none")
            self.assertFalse(result["accepted"], hex(word))
            self.assertTrue(result["reason"])
            self.assertIsNone(result["frame"])
        for word in (0x00800000, 0x80800000):
            raw = struct.pack("<I", word)
            result = encode(raw, 1, 1, predictor="none")
            self.assertTrue(result["accepted"], result)
            self.assertEqual(decode(result["frame"])["sample"], raw)

    def test_predictor_residual_overflow_rejects_explicitly(self):
        raw = struct.pack("<IIII", 0x7F7FFFFF, 0xFF7FFFFF,
                          0x00000001, 0x80000001)
        for predictor in ("none", "horizontal", "vertical", "lorenzo"):
            result = encode(raw, 2, 2, predictor=predictor)
            self.assertFalse(result["accepted"], predictor)
            self.assertTrue(result["reason"])


if __name__ == "__main__":
    unittest.main()
