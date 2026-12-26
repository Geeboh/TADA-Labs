from hashlib import sha256
from random import Random
import unittest
from unittest.mock import patch

from athena import interventions as edits, method_checks, synthesis


class InterventionTests(unittest.TestCase):
    def test_equal_flips_stable_ties_complete_frame_costs(self):
        # Two tied maxima at offsets 0 and 9, and a third at 16. Take the first two.
        data = bytes([255] + [0]*8 + [255] + [0]*6 + [255, 0])
        row = edits.apply(["U"], ["D"], data, 6)
        self.assertEqual(row["count"], 2)
        for arm, positions in (("control", (16, 17)), ("intervention", (0, 9))):
            changed = bytearray(data)
            for i in positions:
                changed[i] ^= 128
            self.assertEqual(row[arm], method_checks.cost(["U"], bytes(changed), 6))
        expected = bytes(i in (0, 9) for i in range(len(data)))
        self.assertEqual(row["mask_sha256"], sha256(expected).hexdigest())

    def test_incorrect_ranking_or_edits_fail_closed(self):
        data = bytes(range(16))
        with patch.object(synthesis, "predict", return_value=0), self.assertRaises(ValueError):
            edits.apply(["L"], ["D"], data, 4)
        with patch.object(edits, "_flip", return_value=data), self.assertRaises(ValueError):
            edits.apply(["L"], ["D"], data, 4)
        for malformed in (["eval"], ["D", "L"], ["min"]):
            with self.assertRaises(ValueError):
                edits.apply(["L"], malformed, data, 4)
        for width in (0, 3, True, 256):
            with self.assertRaises(ValueError):
                edits.apply(["L"], ["D"], data, width)
        with self.assertRaises(ValueError):
            edits.apply(["L"], ["D"], b"abc", 3)

    def test_disjoint_repeatable_trial_and_mutation(self):
        result = edits.design(["L"], 1, set(), [])
        self.assertEqual(result, edits.design(["L"], 1, set(), []))
        check = result["validation"]
        self.assertNotIn(check["input_sha256"], {r["input_sha256"] for r in result["training"]})
        self.assertNotEqual(check["control"], check["intervention"])
        self.assertEqual(check["count"], 32)
        self.assertEqual(result["signature"], edits._fingerprint(result["expression"]))
        seeds = [(result["expression"], result["signature"])]
        mutations = [(e, p) for e, p in edits._candidates(Random(4), seeds) if p]
        self.assertTrue(mutations)
        for expr, parent in mutations:
            synthesis.validate(expr)
            self.assertNotEqual(expr, result["expression"])
            self.assertEqual(parent, result["signature"])

    def test_equivalent_masks_and_inert_protocols_cannot_qualify(self):
        expression = ["L", "U", "add", "D", "add"]
        equivalent = ["D", "U", "add", "L", "add"]
        signature = edits._fingerprint(expression)
        self.assertIsNotNone(signature)
        self.assertEqual(signature, edits._fingerprint(equivalent))
        self.assertIsNone(edits._fingerprint(["L", "U", "add", "D", "D", "sub", "add"]))
        with patch.object(edits, "_candidates", return_value=[(equivalent, None)]):
            self.assertIsNone(edits.design(["L"], 1, {signature}, []))
            self.assertIsNone(edits.design(["L"], 1, set(), [expression]))
            win, tie = dict(control=10, intervention=20), dict(control=10, intervention=10)
            with patch.object(edits, "apply", side_effect=[win, win, tie, tie]):
                self.assertIsNone(edits.design(["L"], 1, set(), []))
            with patch.object(edits, "apply", side_effect=[win, win, win, tie]):
                with self.assertRaises(ValueError):
                    edits.design(["L"], 1, set(), [])
