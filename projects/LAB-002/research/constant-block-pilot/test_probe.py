"""Small offline checks independent of the EOX pack."""
import unittest

import numpy as np
import zstandard as zstd

from probe import TAGS, decode, encode


class Checks(unittest.TestCase):
    def test_modes(self):
        rng = np.random.default_rng(42)
        noise = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
        mixed = noise.copy()
        mixed[:128] = [12, 0, 255]
        one = np.zeros_like(noise)
        one[0, 0] = 1
        for i, data in enumerate((np.zeros_like(noise), np.full_like(noise, 255), noise, mixed, one)):
            for tag, mode in enumerate(TAGS):
                with self.subTest(case=i, mode=mode):
                    packet = encode(data, tag, zstd.ZstdCompressor(level=3, write_checksum=True))
                    np.testing.assert_array_equal(data, decode(packet))
                    with self.assertRaises(zstd.ZstdError):
                        decode(packet[:-1] + bytes([packet[-1] ^ 1]))

    def test_unknown_mode(self):
        with self.assertRaises(ValueError):
            decode(bytes([255]))


if __name__ == "__main__":
    unittest.main()
