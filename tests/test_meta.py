"""Controlled histories and out-of-time tests of the advisory research policy."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from athena import ledger, meta, research


class MetaTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def trial(self, step, outcome, when, *, parent=None, lab="LAB-001", width=6, review="pending"):
        # Mock outcomes, intentionally independent of the underlying codec.
        number = research.sweep(width, step)
        with self.db:
            trial = ledger.propose(self.db, lab, number, parent, "PRIVATE", 1)
            self.assertTrue(trial)
            if outcome:
                result = dict(lab=lab, case=number, outcome=outcome, finding="PRIVATE")
                self.db.execute("""UPDATE trials SET state='done',digest=?,result=?,finished=?,review=?
                    WHERE id=?""", (research.digest(result), research.dump(result), when, review, trial))
        return trial

    def history(self, invert=False):
        for i in range(36):
            source = self.trial(2*i, "Negative" if i%2 else "Positive", i*2+1)
            self.trial(2*i+1, "Negative" if invert and i >= 24 else "Positive", i*2+2, parent=source)
        new = self.trial(100, "Negative", 100)
        return self.trial(101, None, None, parent=new)

    def test_disjoint_validation_replay_and_withdrawal(self):
        candidate = self.history()
        marker = self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        report = meta.study(self.db, {})
        self.assertEqual(marker, self.db.total_changes)
        self.assertNotIn("PRIVATE", json.dumps(report, allow_nan=False))
        self.assertEqual(report["decision"], "Qualified for A/B")
        policy, = report["policies"]
        self.assertEqual((policy["train"], policy["held"], policy["preferred"]), (24, 12, 6))
        self.assertEqual((policy["rate"], policy["baseline"]), (1, .5))
        self.assertLess(policy["loss"], policy["baseline_loss"])
        self.assertEqual(meta.candidates(report, "LAB-001"), [candidate])
        self.assertEqual(meta.bonus(report, "LAB-001"), candidate)
        self.assertEqual(report["forecasts"][0]["trial"], candidate)
        self.assertTrue(report["ideas"][0]["active"])
        self.assertEqual(meta.study(self.db, report)["decision"], "Retained")
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE finished=72")
        new = meta.study(self.db, report)
        self.assertEqual(new["decision"], "Rolled back")
        self.assertFalse(new["forecasts"])
        self.assertFalse(meta.bonus(new, "LAB-001"))

    def test_overfit_train_reverses_in_holdout(self):
        self.history(invert=True)
        report = meta.study(self.db, {})
        self.assertEqual(report["decision"], "Observing")
        self.assertEqual(report["policies"][0]["rate"], 0)
        self.assertGreater(report["policies"][0]["loss"], report["policies"][0]["baseline_loss"])
        self.assertFalse(report["forecasts"])
        self.assertFalse(report["ideas"][0]["active"])

    def test_siblings_ties_and_invalid_evidence_cannot_qualify(self):
        parent = self.trial(0, "Negative", 0)
        for i in range(1, 48):
            self.trial(i, "Positive", 1, parent=parent)
        report = meta.study(self.db, {})
        self.assertEqual(report["eligible"], 47)
        policy = report["policies"][0]
        self.assertEqual(policy["train"]+policy["held"], 1)
        self.assertFalse(policy["active"])
        self.assertFalse(report["trends"])
        with self.db:
            self.db.execute("UPDATE trials SET digest='invalid' WHERE id=?", (parent,))
        self.assertEqual(meta.study(self.db, {})["eligible"], 0)

    def test_observe_not_rank_mixed_rejected_or_incompatible_pairs(self):
        parent = self.trial(0, "Negative", 1)
        child = self.trial(0, "Positive", 2, lab="FRA-01", parent=parent)
        self.trial(0, "Positive", 3, lab="INV-LAB-001", parent=parent)
        self.trial(1, "Mixed", 4, parent=parent)
        self.trial(2, "Positive", 5, parent=parent, review="rejected")
        self.trial(3, "Positive", 1, parent=parent)
        with self.db:
            self.db.execute("INSERT INTO highlights VALUES(?, 'demo', 'FRA-01', ?, 80, 'pending')",
                            (child, research.sweep(6, 0)))
        report = meta.study(self.db, {"_closures": [dict(lab="LAB-001", trial=parent, kind="Revived", time=1)]})
        self.assertEqual(report["eligible"], 1)
        effects = {r["outcome"]: r for r in report["outcomes"]}
        for label in ("Negative", "Revived"):
            row = effects[label]
            self.assertEqual((row["n"], row["continued"], row["crossed"], row["salvaged"]), (1, 1, 1, 1))
        later = meta.study(self.db, {"_closures": [dict(lab="LAB-001",trial=parent,kind="Dead end",time=6)]})
        event = next(r for r in later["outcomes"] if r["outcome"]=="Dead end")
        self.assertEqual((event["continued"],event["crossed"],event["salvaged"]),(0,0,0))
        self.assertFalse(report["candidates"])
        self.assertEqual(meta.protocol("FIELD-ACCESS-STORAGE", 31), "FIELD-ACCESS-STORAGE")
        self.assertFalse(meta.protocol("METHODS", 42))
        self.assertFalse(meta.protocol("LAB-001", 200000))
        self.assertNotEqual(meta.protocol("LAB-001", 32), meta.protocol("INV-LAB-001", 32))

    def test_cross_programme_disagreement_suggests_third_predictor_without_promotion(self):
        source = self.trial(3, "Negative", 1)
        other = self.trial(3, "Positive", 2, lab="FRA-01")
        queued = self.trial(3, None, None, lab="LAB-003")
        report = meta.study(self.db, {})
        idea, = report["ideas"]
        self.assertEqual((idea["source"], idea["trial"]), (source, queued))
        self.assertIn(other, idea["reason"])
        self.assertFalse(report["candidates"])
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (other,))
        self.assertFalse(meta.study(self.db, {})["ideas"])

    def test_trends_do_not_mix_protocols_or_negative_shifts_with_failures(self):
        for i in range(32):
            self.trial(i, "Positive" if i<16 else "Negative", i)
        trend, = meta.study(self.db, {})["trends"]
        self.assertEqual((trend["lab"], trend["earlier"], trend["recent"], trend["n"]), ("LAB-001", 0, 1, 16))
        invalid = {"candidates": {"LAB-001": ["FRA-01-00024", "LAB-001-02985; rm", "LAB-001-10000"]}}
        self.assertEqual(meta.bonus(invalid, "LAB-001"), "")
