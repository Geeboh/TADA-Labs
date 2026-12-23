"""Verify the recorded pilot without imagery or third-party modules.

These tests validate the frozen evidence and its arithmetic. Run the probe
separately to reproduce the actual image encodes and decodes.
"""

from collections import Counter
import hashlib
import json
from pathlib import Path
import unittest


PILOT = Path(__file__).resolve().parent / "research" / "constant-block-pilot"
DIGESTS = {
    "README.md": "2988f3216bcf0e73af1cc9bc06312b2865b5c97761d935d8b40ebed295042b1c",
    "probe.py": "c46d980531fac4c18398693972e915055b6d7d4a08d90bfe556a4a885382e008",
    "test_probe.py": "de7fcfb1d3b379980b833a567d033527a65729c38be2ce744c62b9c60af0c441",
    "requirements.txt": "d62742c14ab4152c7e842e8f1ad094ac3c1db17836de11f1a1bf907e80db2339",
    "results.json": "76be9e4dd2f419c695d3ea065e5a176affed51ca9f6052760ae772285ee8e53f",
}


class PilotEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((PILOT / "results.json").read_bytes())
        cls.rows = cls.report["per_tile"]

    def test_frozen_pilot(self):
        for name, expected in DIGESTS.items():
            with self.subTest(file=name):
                # Allow text checkouts configured to use CRLF.
                content = (PILOT / name).read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(hashlib.sha256(content).hexdigest(), expected)

    def test_sample_and_block_census(self):
        self.assertEqual(len(self.rows), 20)
        self.assertEqual(self.report["tiles"], len({r["tile"] for r in self.rows}))
        self.assertEqual(self.report["unique_jpegs"], len({r["source_sha256"] for r in self.rows}))
        self.assertEqual(self.report["jpeg_bytes"], sum(r["source_bytes"] for r in self.rows))
        for side in (8, 16, 32, 64, 256):
            counts = [r["constant_blocks"][str(side)] for r in self.rows]
            capacity = (256 // side) ** 2
            self.assertTrue(all(0 <= n <= capacity for n in counts))
            self.assertEqual(self.report["block_counts"][str(side)], {
                "constant": sum(counts), "total": capacity * len(self.rows)
            })

    def test_per_tile_minima_and_totals(self):
        dense = {"raster", "dense_8", "dense_16", "dense_32", "dense_64"}
        modes = dense | {"sparse_8", "sparse_16", "sparse_32", "sparse_64"}
        summary = self.report["packet_totals_by_zstd_level"]
        self.assertEqual(set(summary), {"3", "9", "19"})
        packets = 0
        for level, expected in summary.items():
            sizes = Counter()
            for row in self.rows:
                values = row["bytes"][level]
                self.assertEqual(set(values), modes | {"best_dense", "best_all"})
                self.assertEqual(values["best_dense"], min(values[m] for m in dense))
                self.assertEqual(values["best_all"], min(values[m] for m in modes))
                sizes.update(values)
                packets += len(modes)
            self.assertEqual(dict(sizes), expected)
        self.assertEqual(packets, self.report["rgb_round_trips_verified"])


if __name__ == "__main__":
    unittest.main()
