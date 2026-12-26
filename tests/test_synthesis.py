"""Predictor grammar, novelty and training search contracts."""
import unittest

from athena import synthesis as s


class SynthesisTests(unittest.TestCase):
    def test_reject_malformed_programs_before_use(self):
        for bad in (None, [], "L", [1], ["L", "U"], ["L", "add"], ["D", "L", "eval"],
                    ["L", "L", ["max"]], ["U"] + ["D", "max"] * 12):
            with self.subTest(program=bad), self.assertRaises(ValueError):
                s.encode(bad, b"ab", 1)
        for width in (True, 0, 1.5, 3):
            with self.assertRaises(ValueError):
                s.decode(["L"], b"ab", width)
        with self.assertRaises(ValueError):
            s.predict(["L"], 256, 0, 0)

    def test_byte_arithmetic_and_edges(self):
        self.assertEqual(s.predict(["U", "D", "avg"], 0, 254, 255), 254)
        self.assertEqual(s.predict(["U", "D", "sub"], 0, 1, 2), 255)
        self.assertEqual(s.predict(["L", "U", "add", "D", "min"], 255, 2, 42), 1)
        rule = ["L", "U", "max", "D", "sub"]
        tile = bytes([2, 4, 9, 1, 6, 5])
        # Row 2 predictions: 2, max(1,4)-2, max(6,9)-4.
        residual = bytes([2, 2, 5, 255, 4, 0])
        self.assertEqual(s.encode(rule, tile, 3), residual)
        self.assertEqual(s.decode(rule, residual, 3), tile)
        longest = ["D"] + ["L", "avg"] * 11
        raw = bytes(range(256))
        self.assertEqual(s.decode(longest, s.encode(longest, raw, 16), 16), raw)

    def test_novelty_targets_behavior_not_spelling(self):
        for baseline in (["L"], ["U"], ["D"], ["L", "U", "avg"], ["L", "U", "add", "D", "sub"]):
            self.assertIn(s.signature(baseline), s.BASELINES)
        self.assertEqual(s.signature(["L"]), s.signature(["L", "U", "add", "U", "sub"]))
        self.assertNotEqual(s.signature(["L", "U", "sub"]), s.signature(["U", "L", "sub"]))

    def test_reproducible_ranked_search_and_renewal(self):
        trials = s.invent(1, set(), [])
        self.assertEqual(trials, s.invent(1, set(), []))
        self.assertEqual(len(trials), 4)
        seen = {r["signature"] for r in trials}
        self.assertEqual(len(seen), len(trials))
        self.assertTrue(seen.isdisjoint(s.BASELINES))
        scores = [r["score"] for r in trials]
        self.assertEqual(scores, sorted(scores))
        for row in trials:
            self.assertEqual(row["score"], sum(t["predicted"] for t in row["training"]))
            self.assertEqual(row["signature"], s.signature(row["program"]))
            self.assertEqual(len(row["training"]), 2)
        repeat = s.invent(1, seen, [])
        self.assertTrue(repeat)
        self.assertTrue(seen.isdisjoint(row["signature"] for row in repeat))
        children = s.invent(2, seen, [row["program"] for row in trials])
        self.assertTrue(children)
        self.assertTrue(seen.isdisjoint(row["signature"] for row in children))
        self.assertTrue(all(r["parent"] is None or r["parent"] in seen for r in children))
        self.assertNotEqual(trials[0]["training"][0]["input_sha256"],
                            children[0]["training"][0]["input_sha256"])
