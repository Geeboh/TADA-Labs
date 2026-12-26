"""Production code only sees generated data. No scientific dependencies are needed."""
import json
import unittest
from collections import Counter
from unittest.mock import patch

from athena import science


class ResearchTests(unittest.TestCase):
    def test_complete_grid_replay_and_outcomes(self):
        self.assertEqual(len(set(science.GRID)), 24)
        for lab in science.LABS:
            counts = Counter()
            for case in range(science.COUNT):
                record = science.run(lab, case)
                science.verify(lab, case, json.loads(json.dumps(record)))
                counts[record["outcome"]] += 1
                self.assertCountEqual(record["next"], set(range(science.COUNT)) - {case})
                self.assertIn(record["recipient"], set(science.LABS) - {lab})
                self.assertEqual(len({m["input_sha256"] for m in record["measurements"]}), 2)
            self.assertEqual(counts, {"Positive": 15, "Negative": 4, "Mixed": 5}
                             if lab == "LAB-003" else {"Positive": 15, "Negative": 5, "Mixed": 4})

    def test_controlled_reversal_and_feedback(self):
        small = science.run("LAB-001", 0)
        larger = science.run("LAB-001", 1)
        self.assertEqual([(r["raw"], r["bytes"]) for r in small["measurements"]],
                         [(22, 14), (22, 23)])
        self.assertEqual(larger["measurements"][1]["bits_per_strip"], [2, 8])
        self.assertEqual(small["next"][0], 1)  # Try larger tile after reversal.
        self.assertEqual(larger["next"][0], 5)  # Increase step after a win.
        self.assertEqual(science.run("LAB-003", 20)["next"][0], 16)  # Lower after loss.

    def test_evidence_tampering_and_independent_cost_oracle(self):
        for key, value in (("next", []), ("finding", "invented"), ("outcome", "Positive"),
                           ("case", False), ("input_sha256", "incorrect")):
            record = science.run("FRA-01", 0)
            record[key] = value
            with self.assertRaises(ValueError):
                science.verify("FRA-01", 0, record)
        record = science.run("FRA-01", 0)
        record["measurements"][0]["bytes"] += 1
        with patch.object(science, "run", return_value=record):
            with self.assertRaisesRegex(ValueError, "independent"):
                science.verify("FRA-01", 0, record)

    def test_generated_investigations_round_trip_at_boundaries(self):
        for lab in science.LABS:
            for n, step, edits in ((2, 0, 4), (3, 22, 3), (5, 1, 0), (64, 127, 64)):
                trial = science.probe(lab, n, step, edits)
                self.assertEqual(len(trial["bits_per_strip"]), (n+3)//4)
            self.assertEqual(science.probe(lab, 5, 0, 0)["bits_per_strip"], [0, 0])

    def test_corruption_truncation_and_bad_padding(self):
        packet = science._frame(1, 2, bytes([0, 0, 2, 10]))
        self.assertEqual(science._decode(packet), bytes([0, 1, 0, 1]))
        for malformed in (packet[:-1], bytes([0])+packet[1:],
                          science._frame(1, 2, bytes([0, 0, 2, 26])),
                          science._frame(1, 2, bytes([0, 0, 2])),
                          science._frame(1, 2, bytes([0, 0, 2, 10, 0]))):
            with self.assertRaises(ValueError):
                science._decode(malformed)

    def test_domain(self):
        for case in (-1, 24, 0.5, True):
            with self.assertRaises(ValueError):
                science.run("LAB-003", case)
        for params in ((1, 0, 0), (65, 1, 1), (3, 128, 2), (4, 0, 17), (4, 1, True)):
            with self.assertRaises(ValueError):
                science.probe("FRA-01", *params)
        with self.assertRaises(ValueError):
            science.run("LAB-002", 0)
