"""Independent checks of atlas v1, including every primitive subset."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from math import lcm, prod
from pathlib import Path

from fra01 import atlas


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = atlas.dataset()
        cls.maps = atlas.tables()

    def test_frozen_dataset(self):
        path = Path(__file__).resolve().parents[1] / "data" / "atlas.json"
        raw = path.read_bytes()
        self.assertEqual(json.loads(raw), self.data)
        self.assertEqual(raw, atlas.serialize())
        self.assertEqual(self.data["schema"], "fra01.atlas/1")
        digest = sha256(b"".join(self.maps)).hexdigest()
        self.assertEqual(digest, "ad5d12501d50a8b35e2429bfc03b15a8dc50dd720e35e15baa7e583e15741bae")
        self.assertEqual(self.data["summary"]["maps_sha256"], digest)

    def test_all_maps_and_inverses(self):
        identity = bytes(range(256))
        self.assertEqual(len(self.maps), 241)
        self.assertEqual(len(self.data["programs"]), 241)
        self.assertEqual(self.maps[0], identity)
        ids = []
        for i, row in enumerate(self.data["programs"]):
            t = self.maps[i]
            self.assertEqual(row["id"], i)
            self.assertEqual(sorted(t), list(identity))
            self.assertEqual(row["first"], self.maps.index(t))
            if row["first"] == i:
                ids.append(i)
            if i >= 16:
                a, b = divmod(i - 16, 15)
                self.assertEqual(row["ops"], [a + 1, b + 1])
                self.assertEqual(t, bytes(self.maps[b + 1][self.maps[a + 1][x]] for x in identity))
            else:
                self.assertEqual(row["ops"], [] if i == 0 else [i])
            inv = self.maps[row["inverse"]]
            self.assertEqual(self.maps.index(inv), row["inverse"])
            self.assertEqual(t.translate(inv), identity)
            self.assertEqual(inv.translate(t), identity)
            periods = Counter()
            for x in identity:
                y, period = t[x], 1
                while y != x:
                    y, period = t[y], period + 1
                periods[period] += 1
            self.assertEqual(periods, {length: n * length for length, n in row["cycles"]})
            self.assertEqual(lcm(*(k for k, _ in row["cycles"])), row["order"])
        self.assertEqual(tuple(ids), atlas.canonical_ids())
        self.assertEqual(len(ids), 197)

    def test_affine_representations(self):
        # Derive the affine candidate from the basis and verify its full truth table.
        for row, t in zip(self.data["programs"], self.maps, strict=True):
            columns = [t[0] ^ t[1 << j] for j in range(8)]
            predicted = bytearray([t[0]]) * 256
            for x in range(256):
                for j, column in enumerate(columns):
                    if x & (1 << j):
                        predicted[x] ^= column
            self.assertEqual("gf2" in row, t == predicted)
            if "gf2" in row:
                self.assertEqual(row["gf2"], [t[0], *columns])
        self.assertEqual(sum("gf2" in self.data["programs"][i] for i in atlas.canonical_ids()), 99)

    def test_all_values(self):
        values = self.data["values"]
        self.assertEqual([v["value"] for v in values], list(range(256)))
        self.assertIsNone(values[0]["factors"])
        self.assertEqual(values[1]["factors"], [])
        for x, v in enumerate(values):
            self.assertEqual(v["bits"], f"{x:08b}")
            self.assertEqual(v["ones"], x.bit_count())
            if x:
                self.assertEqual(prod(v["factors"]), x)
                for p in v["factors"]:
                    self.assertGreaterEqual(p, 2)
                    self.assertTrue(all(p % d for d in range(2, p)))
            orbit = []
            y = x
            for _ in range(8):
                orbit.extend([y, self.maps[10][y]])
                y = self.maps[4][y]
            self.assertEqual(v["bracelet"], min(orbit))
            self.assertEqual(v["images"], len({t[x] for t in self.maps}))
            self.assertEqual(v["fixed_by"], [i for i in atlas.canonical_ids() if self.maps[i][x] == x])

    def test_shortest_witnesses_and_counts(self):
        # Count ALL words at exact depth, including detours, without BFS pruning.
        levels = [Counter({0: 1})]
        for _ in range(5):
            counts = Counter()
            for x, n in levels[-1].items():
                for t in self.maps[1:16]:
                    counts[t[x]] += n
            levels.append(counts)
        for v in self.data["values"]:
            y = 0
            for i in v["path"]:
                self.assertIn(i, range(1, 16))
                y = self.maps[i][y]
            self.assertEqual(y, v["value"])
            depth = next(i for i, counts in enumerate(levels) if counts[y])
            self.assertEqual((len(v["path"]), v["ways"]), (depth, levels[depth][y]))
        self.assertEqual(self.data["summary"]["distance_counts"], [1, 4, 18, 79, 148, 6])

    def test_basis_census_independent_of_parallel_masks(self):
        # Use a separate set search for EVERY subset, retaining all minimum ties.
        counts = Counter()
        best = [[] for _ in range(12)]
        for subset in range(1 << 15):
            ids = tuple(i for i in range(1, 16) if subset & (1 << (i - 1)))
            ops = [self.maps[i] for i in ids]
            seen = {0}
            frontier = b"\x00"
            for step in range(1, 12):
                reached = set()
                for op in ops:
                    reached.update(frontier.translate(op))
                reached -= seen
                if not reached:
                    break
                seen.update(reached)
                if len(seen) == 256:
                    for depth in range(step, 12):
                        counts[depth] += 1
                        if not best[depth] or len(ids) < len(best[depth][0]):
                            best[depth] = [ids]
                        elif len(ids) == len(best[depth][0]):
                            best[depth].append(ids)
                    break
                frontier = bytes(reached)
        self.assertEqual(counts[5], 4907)
        self.assertEqual(len(best[5]), 67)
        self.assertEqual(len(best[5][0]), 7)
        for depth, choices in enumerate(best):
            self.assertEqual(atlas.minimal_bases(depth), tuple(choices))
        self.assertEqual(self.data["basis"], [
            {"steps": d, "covers": counts[d], "ties": len(best[d]), "example": list(best[d][0])}
            for d in range(12) if counts[d]
        ])
        for invalid in (-1, 12, 5.0, True):
            with self.assertRaises(ValueError):
                atlas.minimal_bases(invalid)
