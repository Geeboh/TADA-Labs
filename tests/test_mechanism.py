import unittest

from athena import mechanism, research, science


class RowAlignmentTests(unittest.TestCase):
    def test_repeated_drops_and_predictor_controls(self):
        case = research.sweep(4, 1)
        result = mechanism.run("INV-LAB-001", case)
        self.assertEqual(result["outcome"], "Positive")
        self.assertEqual(result["decreases"], [4, 8, 12, 16])
        self.assertEqual(result["misses"], [])
        sizes = {r["outliers"]: r["bytes"] for r in result["measurements"]}
        self.assertEqual([sizes[k] for k in (0, 3, 4, 5)], [14, 23, 14, 23])
        for lab in ("INV-FRA-01", "INV-LAB-003"):
            other = mechanism.run(lab, case)
            self.assertEqual(other["outcome"], "Negative")
            self.assertEqual(other["misses"], result["decreases"])

    def test_eight_bit_saturation_prevents_a_strict_drop(self):
        for step, expected in ((63, "Positive"), (64, "Negative")):
            result = mechanism.run("INV-LAB-001", research.sweep(8, step))
            self.assertEqual(result["outcome"], expected)

    def test_bounded_cases_and_replayable_followups(self):
        for n in (2, 5, 64):
            for lab in science.LABS:
                case = research.sweep(n, 0)
                result = mechanism.run("INV-" + lab, case)
                self.assertNotEqual(result["recipient"], result["lab"])
                self.assertIn(result["recipient"], ["INV-" + x for x in science.LABS])
                self.assertTrue(result["next"])
                self.assertNotIn(case, result["next"])
                for child in result["next"]:
                    self.assertEqual(len(mechanism.protocol(child)), 2)
                edits = [r["outliers"] for r in result["measurements"]]
                self.assertEqual(edits, sorted(set(edits)))
                self.assertLessEqual(max(edits), min(n*n, 64))
                self.assertEqual(len(edits), len(result["cases"]))

    def test_rejects_seed_and_unknown_lab(self):
        with self.assertRaises(ValueError):
            mechanism.protocol(0)
        for lab in ("LAB-001", "INV-OTHER"):
            with self.assertRaises(ValueError):
                mechanism.run(lab, science.COUNT)
