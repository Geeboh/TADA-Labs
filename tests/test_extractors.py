"""Frozen search, independent falsification and replay of relationship methods."""
from copy import deepcopy
from itertools import product
from unittest import TestCase, mock

from athena import extractors as ex, fieldwork, methods, research


def sweep(n, lab="LAB-001", step=7):
    return research.investigate(lab, research.sweep(n, step))


def detector(x="weighted", test="order", transform="level"):
    return dict(source="suffix", x=x, y="bytes", transform=transform, test=test)


class ExtractorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.training = [sweep(n) for n in (4, 6, 8, 10)]
        cls.heldout = [sweep(n) for n in (5, 7)]

    def test_bounded_search_produces_distinct_reusable_detectors(self):
        train = deepcopy(self.training)
        proposals = ex.invent(1, train, [], set())
        self.assertEqual(train, self.training)
        self.assertEqual(proposals, ex.invent(1, train, [], set()))
        self.assertLessEqual(len(proposals), 8)
        ids = {research.digest(m) for m in proposals}
        self.assertEqual(len(ids), len(proposals))
        valid = [m for m in proposals if ex.verify(m, train, self.heldout)["passed"]]
        self.assertGreater(len({m["test"] for m in valid}), 1)
        self.assertGreater(len({m["transform"] for m in valid}), 1)
        self.assertGreater(len({m["x"] for m in valid}), 1)
        children = ex.invent(2, train, valid, ids)
        self.assertTrue(children)
        self.assertTrue(ids.isdisjoint(map(research.digest, children)))
        for m in valid:
            verdict = ex.verify(m, train, self.heldout)
            self.assertEqual((verdict["training"], verdict["heldout"]), (4, 2))
            self.assertEqual(verdict["controls"], verdict["checks"])
            self.assertEqual(set(ex.describe(m)), {"formula", "implication", "boundary", "variables", "title"})
            hit = ex.apply(m, self.heldout[0])
            self.assertTrue(hit["matches"])
            self.assertEqual(len(hit["axes"]), 2)
            self.assertTrue(all(type(v) is int for p in hit["points"] for v in p))
            research.dump([m, verdict, hit])

    def test_no_input_or_alias_leakage(self):
        duplicate = sweep(4, "INV-LAB-001")
        self.assertEqual(ex.cohort(duplicate), ex.cohort(self.training[0]))
        overlap = ex.verify(detector(), self.training, self.heldout + [duplicate])
        self.assertFalse(overlap["passed"])
        self.assertIn("overlap", overlap["reason"])
        replay = deepcopy(self.heldout)
        replay[0]["measurements"][1]["input_sha256"] = self.training[0]["measurements"][1]["input_sha256"]
        self.assertIn("overlap", ex.verify(detector(), self.training, replay)["reason"])
        self.assertFalse(ex.verify(detector(), self.training, self.heldout[:1]*8)["passed"])
        self.assertFalse(ex.verify(detector(), self.training[:1]*8, self.heldout)["passed"])
        self.assertFalse(ex.verify(detector(), self.training, [])["passed"])
        self.assertEqual(ex.invent(1, self.training[:1]*8, [], set()), [])
        single = [research.investigate("LAB-001", j) for j in range(4)]
        self.assertEqual(ex.cohort(single[0]), ex.cohort(sweep(4, step=1)))
        # All width proxies rank the same on two-point training pairs.
        self.assertEqual(len(ex.invent(1, single, [], set())), 1)
        self.assertEqual(ex.invent(1, single, [detector()], set()), [])

    def test_no_artificial_signal_from_constant_data_or_prose(self):
        flat = [sweep(n, step=64) for n in range(4, 8)]
        self.assertIsNone(ex.apply(detector(), flat[0]))
        self.assertEqual(ex.invent(2, flat, [], set()), [])
        self.assertFalse(ex.verify(detector(), self.training, flat)["passed"])
        result = dict(self.heldout[0], finding="private", why="private", question="private")
        self.assertNotIn("private", str(ex.apply(detector(), result)))
        self.assertIsNone(ex.apply(detector(), {"lab": "UNSUPPORTED", "measurements": [{}]}))

    def test_stencil_is_indexed_by_edit_count(self):
        sparse = sweep(6, "INV-LAB-001")
        measured = {r["outliers"]: r["bytes"] for r in sparse["measurements"]}
        for t, lag in (("change", 1), ("row", 6)):
            points = ex.apply(detector("edits", transform=t), sparse)["points"]
            self.assertEqual(points, [[lag, y-measured[k-lag]] for k, y in measured.items()
                                      if k-lag in measured])
        result = deepcopy(sparse)
        result["measurements"].reverse()
        self.assertEqual(ex.apply(detector(), sparse), ex.apply(detector(), result))

    def test_counterexamples_are_measured_even_when_extremes_do_not_coincide(self):
        altered = deepcopy(self.heldout)
        altered[1]["measurements"][0]["bytes"] += 1000
        for test in ("order", "minimum", "maximum"):
            method = detector(test=test)
            report = ex.verify(method, self.training, altered)
            self.assertFalse(report["passed"])
            miss = report["counterexample"]
            self.assertFalse(miss["matches"])
            self.assertEqual(miss["case"], self.heldout[1]["case"])
            self.assertIn("Counterexample", miss["measurement"])
            self.assertIn("heldout", report["reason"])
        line = detector(test="line", transform="change")
        self.assertIn("Y = (", ex.apply(line, self.training[0])["measurement"])
        self.assertFalse(ex.verify(line, self.training, altered)["passed"])

    def test_both_checkers_must_agree_and_reject_controls(self):
        with mock.patch.object(ex, "_reference", return_value=False):
            self.assertIn("disagreed", ex.verify(detector(), self.training, self.heldout)["reason"])
        with mock.patch.object(ex, "_test", return_value=True):
            self.assertIn("negative control", ex.verify(detector(), self.training, self.heldout)["reason"])
        for values in product(range(3), repeat=6):
            points = list(zip(values[:3], values[3:]))
            for test in ex.TESTS:
                self.assertIs(ex._test(test, points), ex._reference(test, points), (test, points))

    def test_too_few_points_cannot_qualify_a_line_but_can_disprove_it(self):
        trial = research.investigate("LAB-001", 0)
        self.assertIsNone(ex.apply(detector(test="line"), trial))
        trial["measurements"][1]["bits_per_strip"] = trial["measurements"][0]["bits_per_strip"]
        self.assertFalse(ex.apply(detector(test="line"), trial)["matches"])

    def test_invalid_program_or_measurement_cannot_be_admitted(self):
        for bad in (None, {"code": "exec()"}, dict(detector(), extra="unknown"),
                    detector("bytes"), detector([]), detector(test=None), detector(transform="eval(0)")):
            with self.assertRaises(ValueError):
                ex.describe(bad)
        with self.assertRaises(ValueError):
            ex.invent(True, self.training, [], set())
        with self.assertRaises(ValueError):
            ex.invent(1, self.training*20, [], set())
        for invalid in ({"outliers": 0}, {"bytes": True}, {"bytes": 4.2}, {"width": 9},
                        {"bits_per_strip": [20, 20]}, {"bits_per_strip": [3]*600}):
            result = deepcopy(self.training[1])
            result["measurements"][1].update(invalid)
            self.assertIsNone(ex.cohort(result))
            self.assertIsNone(ex.apply(detector(), result))
            self.assertFalse(ex.verify(detector(), self.training + [result], self.heldout)["passed"])

    def test_layout_series_and_transfer_measurements_stay_separate(self):
        layout = [fieldwork.run("FIELD-ACCESS-STORAGE", research.sweep(n, 7))
                  for n in (4, 6, 8, 10, 5, 7)]
        transfer = [methods.experiment("LAB-001", methods.OFFSET+j, dict(
                    program=["L", "U", "max"], expression=["L", "U", "avg"], digest="test"))
                    for j in range(1, 7)]
        for source, records in (("layout", layout), ("transfer", transfer)):
            candidates = ex.invent(1, records[:4], [], set())
            valid = [m for m in candidates if ex.verify(m, records[:4], records[4:])["passed"]]
            self.assertTrue(valid)
            for m in valid:
                self.assertEqual(m["source"], source)
                self.assertIsNone(ex.apply(m, self.training[0]))
                self.assertLessEqual(len(ex.apply(m, records[4])["points"]), 3)
        self.assertEqual(ex.cohort(layout[0]), ex.cohort(self.training[0]))
        bad = deepcopy(transfer[0])
        bad["stress"][0]["input_sha256"] = "replaced"
        self.assertIsNone(ex.cohort(bad))
