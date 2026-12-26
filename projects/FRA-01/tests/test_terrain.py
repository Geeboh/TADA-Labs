"""Independent pair enumeration and minimax closure for the query experiments."""
from itertools import combinations_with_replacement, product
import json
import unittest

from fra01 import terrain


class PairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.by_word = sorted(product(range(256), repeat=2), key=lambda x: (x[0] - x[1], x[0]))
        cls.d = [b - a for a, b in cls.by_word]
        cls.report = terrain.pair_run()

    def test_reference_sort_and_inverse(self):
        for word, pair in enumerate(self.by_word):
            self.assertEqual(terrain.rank_pair(*pair), word)
            self.assertEqual(terrain.unrank_pair(word), pair)

    def test_all_prefix_extrema_and_decisions(self):
        for bits in range(17):
            size = 65536 >> bits
            for i in range(1 << bits):
                candidates = self.d[i * size:(i + 1) * size]
                lo, hi = min(candidates), max(candidates)
                self.assertEqual(terrain.difference_bounds(i, bits), (lo, hi))
                if bits == 8:
                    for t in range(-256, 256):
                        expected = True if t < lo else False if t >= hi else None
                        self.assertIs(terrain.decide(i, bits, t), expected)
        self.assertIs(terrain.decide(127, 8, 0), None)
        self.assertIs(terrain.decide(126, 8, 0), True)
        self.assertIs(terrain.decide(128, 8, 0), False)

    def test_bounds_independent_of_triangular_lengths(self):
        counts = [0] * 511
        for d in self.d:
            counts[d + 255] += 1
        true_sizes = [65536]
        for n in counts:
            true_sizes.append(true_sizes[-1] - n)
        layouts = self.report["layouts"]
        for bits, row in enumerate(layouts["ranked"]["prefixes"]):
            size = 65536 >> bits
            maximum = sum((n // size + (65536 - n) // size) * size for n in true_sizes)
            self.assertEqual(row["all_thresholds_definite_sum"], maximum)
            self.assertEqual(row["thresholds_attaining_bound"], 512)
        for name, expected in (("raw", 256), ("interleaved", 61440), ("ranked", 65280)):
            rows = layouts[name]["prefixes"]
            self.assertEqual(rows[8]["gt0_definite"], expected)
            self.assertEqual(rows[8]["first_byte_recoverable"], 65536 if name == "raw" else 0)
            self.assertEqual(rows[-1]["all_thresholds_definite_sum"], 512 * 65536)
            self.assertEqual(rows[-1]["first_byte_recoverable"], 65536)

    def test_independent_directed_flips(self):
        layouts = self.report["layouts"]
        ranked = layouts["ranked"]["one_bit"]
        errors = 0
        signs = [0] * 16
        for word, d in enumerate(self.d):
            for bit in range(16):
                other = self.d[word ^ (1 << bit)]
                signs[bit] += (d > 0) != (other > 0)
                errors += abs(d - other)
        self.assertEqual(ranked["gt0_changes_by_bit_lsb_first"], signs)
        self.assertEqual(ranked["gt0_changes"], sum(signs))
        self.assertEqual(ranked["signed_difference_abs_error_sum"], errors)
        self.assertEqual(ranked["thresholds_matching_initial_segment_boundary"], 512)
        for name in ("raw", "interleaved"):
            baseline = layouts[name]["one_bit"]
            self.assertEqual(baseline["decoded_hamming_sum"], 16 * 65536)
            self.assertEqual(baseline["gt0_changes"], 130560)
            self.assertGreater(ranked["decoded_hamming_sum"], baseline["decoded_hamming_sum"])
            self.assertLess(ranked["gt0_changes"], baseline["gt0_changes"])

    def test_invalid_inputs(self):
        for args in ((-1, 0), (0, 256), (True, 1), (1, 1.0)):
            with self.assertRaises(ValueError):
                terrain.rank_pair(*args)
        for bad in (-1, 65536, False, 7.0):
            with self.assertRaises(ValueError):
                terrain.unrank_pair(bad)
        for args in ((1, 0), (256, 8), (-1, 1), (0, 17), (0, True)):
            with self.assertRaises(ValueError):
                terrain.difference_bounds(*args)
        with self.assertRaises(ValueError):
            terrain.decide(1, 8, 0.1)


def _closure(grid, terminals):
    """Floyd-Warshall with min and max, separate from forests and flood-fill."""
    width = len(grid[0])
    z = {y * width + x: h for y, row in enumerate(grid)
         for x, h in enumerate(row) if h is not None}
    levels = {}
    for i, j in product(z, repeat=2):
        d = abs(i // width - j // width) + abs(i % width - j % width)
        levels[i, j] = max(z[i], z[j]) if d <= 1 else 256
    for k, i, j in product(z, repeat=3):
        levels[i, j] = min(levels[i, j], max(levels[i, k], levels[k, j]))
    return {p: levels[p] for p in combinations_with_replacement(sorted(terminals), 2)
            if levels[p] < 256}


class TerrainTests(unittest.TestCase):
    def test_all_small_masks_flat_ties_and_splits(self):
        for values in product((None, 0, 255), repeat=6):
            grid = [values[:3], values[3:]]
            terminals = [i for i in (0, 2, 3, 5) if values[i] is not None]
            expected = _closure(grid, terminals)
            self.assertEqual(terrain.skeleton(grid, terminals).levels(), expected)
            for split in (1, 2):
                halves, seam, joined = terrain.split_skeleton(grid, terminals, split)
                self.assertEqual(joined.levels(), expected)
                for _, a, b in seam:
                    self.assertTrue({a, b} <= set(halves.terminals))

    def test_prune_contract_and_leave_domain(self):
        heights = [[0, 30, 4, 12, 1], [None, None, 255, None, None]]
        small = terrain.skeleton(heights, [0, 4])
        self.assertEqual(small.nodes, {0: 0, 4: 1})
        self.assertEqual(small.edges, ((30, 0, 4),))
        heights.append([0, 0, 0, 0, 0])
        heights[1][0] = heights[1][4] = 2
        self.assertEqual(terrain.skeleton(heights, [0, 4]).levels()[0, 4], 2)
        self.assertEqual(terrain.skeleton([[0, None, 0]], [0, 2]).levels(), {(0, 0): 0, (2, 2): 0})

    def test_full_trial_and_missing_column(self):
        result = terrain.terrain_run()
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(result["example_levels"], {"intact": 17, "barrier": None,
                                                     "lower": 17, "upper": 255})
        self.assertEqual(result["missing_column_unknown_pair_levels"], 64 * (255 - 17))
        trials = result["trials"]
        self.assertEqual(trials["barrier"]["unreachable"], 64)
        self.assertEqual(trials["intact"]["pair_level_checks"], 136 * 256)
        self.assertEqual(trials["intact"]["estimated_bytes"], {
            "raw_grid": 692, "terminal_level_table": 316, "whole_forest": 259,
            "local_forests_plus_seam": 944, "reduced_join": 259,
        })

    def test_invalid_grids_and_terminals(self):
        for grid in ([], [[]], [[-1]], [[256]], [[1, 0], [1]], [[False]]):
            with self.assertRaises(ValueError):
                terrain.skeleton(grid, [])
        for terminals in ([1], [-1], [2], [0.0], [False]):
            with self.assertRaises(ValueError):
                terrain.skeleton([[0, None]], terminals)
        with self.assertRaises(ValueError):
            terrain.terrain_run(None)
        for split in (0, 2, 1.0):
            with self.assertRaises(ValueError):
                terrain.split_skeleton([[1, 1]], [], split)
