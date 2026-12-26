import unittest
from copy import deepcopy

from athena.calibration import evaluate


def samples(lab, weight, times, offset=0):
    return [dict(lab=lab, number=i, id=f"{lab}-{i}", weight=weight, elapsed_ms=ms)
            for i, ms in enumerate(times, offset)]


class CalibrationTests(unittest.TestCase):
    def test_adjacent_moves_only_and_no_input_mutation(self):
        rows = samples("A", 1, [2000]*4) + samples("B", 4, [20]*4) + samples("C", 2, [1000]*4)
        rows += samples("A", 1, [2000]*2, 4) + samples("B", 4, [20]*2, 4) + samples("C", 2, [1000]*2, 4)
        current = {"D/2": 1}
        original = deepcopy((rows, current))
        result = evaluate(rows, current)
        self.assertEqual(result, evaluate(rows, current))
        self.assertEqual((rows, current), original)
        self.assertTrue(result["improved"])
        self.assertEqual(result["policy"], {"B/4": 2, "C/2": 4, "D/2": 1})
        self.assertEqual((result["train"], result["heldout"]), (12, 6))
        self.assertEqual((result["before"], result["after"]), (36, 20))
        self.assertFalse(evaluate(rows, result["policy"])["improved"])

    def test_current_four_cannot_jump_to_one_despite_fast_history(self):
        rows = samples("A", 2, [30]*6)
        self.assertEqual(evaluate(rows, {"A/2": 4})["policy"], {"A/2": 2})
        self.assertEqual(evaluate(rows, {})["policy"], {"A/2": 1})

    def test_holdout_does_not_train_a_replacement(self):
        rows = samples("A", 2, [1]*4 + [250, 999])
        result = evaluate(rows, {})
        self.assertEqual(result["candidate"], {"A/2": 1})
        self.assertFalse(result["improved"])
        self.assertEqual(result["policy"], {})
        self.assertEqual((result["before"], result["after"]), (0, 6))

    def test_aggregate_win_cannot_mask_a_regressing_lab(self):
        rows = samples("A", 2, [1200]*4) + samples("B", 2, [10]*4)
        rows += samples("A", 2, [1500]*2, 4) + samples("B", 2, [500]*2, 4)
        result = evaluate(rows, {})
        self.assertLess(result["after"], result["before"])
        self.assertIn("regressed", result["reason"])
        self.assertEqual(result["policy"], {})

    def test_latency_class_veto_and_cost_of_under_reservation(self):
        rows = samples("A", 2, [1000]*4 + [500, 1000])
        result = evaluate(rows, {})
        self.assertEqual(result["targets"]["2"], dict(count=1, before=0, after=2))
        self.assertEqual(result["targets"]["4"], dict(count=1, before=6, after=0))
        self.assertFalse(result["improved"])
        # Three short and one medium training trial tie at loss three for slots 1 and 2.
        tie = samples("B", 2, [20, 20, 20, 500, 20, 20])
        self.assertEqual(evaluate(tie, {})["candidate"], {})

    def test_invalid_insufficient_or_unmatched_observations_hold(self):
        current = {"A/4": 2}
        rows = samples("A", 4, [2000]*6)
        for fixture in ([], rows[:5], rows[:4] + samples("B", 4, [2000]*2),
                        rows[:-1] + [rows[0]], samples("A", 4, [float("nan")]*6)):
            result = evaluate(fixture, current)
            self.assertFalse(result["improved"])
            self.assertEqual(result["policy"], current)
