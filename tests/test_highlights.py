"""Show surprising measurements once. Keep the complete trial ledger private."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import exchange, fieldwork, highlights, ledger, methods, research


class HighlightsTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def record(self, lab, number, *, state="done", review="pending", observe=True):
        result = research.investigate(lab, number)
        identity = f"{lab}-{number:05d}"
        with self.db:
            ledger.propose(self.db, lab, number, None, "test", 1)
            self.db.execute("""UPDATE trials SET state=?, review=?, result=?, digest=?
                               WHERE id=?""", (state, review, research.dump(result),
                                               research.digest(result), identity))
            if observe:
                highlights.observe(self.db, identity, result)
        return identity

    def test_no_quota_for_routine_tiny_rejected_failed_or_unfinished_results(self):
        self.record("LAB-001", 1)
        self.record("FRA-01", 4)  # Five bytes saved before an edit cancels the saving.
        self.record("LAB-001", 0, state="running")
        self.record("LAB-003", 0, state="failed")
        self.record("FRA-01", 0, review="rejected")
        self.assertEqual(highlights.selected(self.db), [])
        self.assertEqual(highlights.selected(self.db, review=None), [])

    def test_only_strongest_effect_per_family_local_and_public_reviews_separate(self):
        weak = self.record("LAB-001", research.sweep(16, 1))
        strong = self.record("LAB-001", research.sweep(8, 1))
        unrelated = self.record("FRA-01", 0)
        self.assertEqual(highlights.selected(self.db, limit=1), [strong])
        self.assertEqual(highlights.selected(self.db), [strong, unrelated])
        self.db.execute("UPDATE trials SET review='accepted' WHERE id=?", (weak,))
        self.assertEqual(highlights.selected(self.db), [unrelated])
        self.assertCountEqual(highlights.selected(self.db, review=None), [weak, unrelated])
        self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (weak,))
        self.assertEqual(highlights.selected(self.db), [strong, unrelated])
        self.assertEqual(highlights.selected(self.db, limit=0), [])
        for bad in (-1, True, "12"):
            with self.assertRaises(ValueError):
                highlights.selected(self.db, bad)

    def test_replication_beats_a_slightly_larger_isolated_effect(self):
        best = self.record("INV-FRA-01", research.sweep(8, 1))
        matched = self.record("INV-FRA-01", research.sweep(4, 1))
        self.assertEqual(highlights.selected(self.db), [best])
        peer = self.record("INV-LAB-003", research.sweep(4, 1))
        self.assertEqual(highlights.selected(self.db), [matched])
        self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (peer,))
        self.assertEqual(highlights.selected(self.db), [best])

    def test_legacy_results_and_live_results_indexed_without_reparsing_on_read(self):
        legacy = self.record("LAB-001", research.sweep(4, 1), observe=False)
        self.assertFalse(highlights.selected(self.db))
        with self.db:
            exchange.backfill(self.db)
        self.assertEqual(highlights.selected(self.db), [legacy])
        ledger.control(self.db, {"mode": "running"})
        job = ledger.claim(self.db, {"LAB-003"})
        ledger.finish(self.db, job, research.investigate(job["lab"], job["number"]))
        self.db.execute("PRAGMA query_only=ON")
        self.db.set_authorizer(lambda op, table, column, *_:
                               1 if table == "trials" and column == "result" else 0)
        self.assertCountEqual(highlights.selected(self.db), [legacy, job["id"]])

    def test_digest_or_state_change_invalidates_the_shortlist(self):
        trial = self.record("LAB-001", 0)
        self.assertEqual(highlights.selected(self.db), [trial])
        self.db.execute("UPDATE trials SET digest='invalid' WHERE id=?", (trial,))
        highlights.observe(self.db, trial, research.investigate("LAB-001", 0))
        self.assertFalse(highlights.selected(self.db))
        trial = self.record("LAB-001", 0)
        self.db.execute("UPDATE trials SET state='failed' WHERE id=?", (trial,))
        self.assertFalse(highlights.selected(self.db))

    def test_layout_disagreement_needs_two_distinct_fixtures(self):
        result = fieldwork.run("FIELD-ACCESS-STORAGE", research.sweep(16, 33))
        self.assertGreaterEqual(highlights._finding(result)[1], 20)
        result["measurements"] = [r for r in result["measurements"] if r["fixture"] == "FRA-01"]
        self.assertEqual(highlights._finding(result)[1], 0)

    def test_generated_method_must_beat_strongest_control_even_after_noise(self):
        # Exercise the editorial threshold only. Public output additionally requires replay.
        result = dict(lab="FRA-01", case=methods.OFFSET + 1, outcome="Positive",
                      program=["L", "U", "add", "D", "sub"],
                      measurements=[dict(raw=120, left=100, up=110, bytes=76),
                                    dict(raw=200, left=150, up=100, bytes=81)])
        self.assertIsNone(highlights._finding(result))
        result["measurements"][1]["bytes"] = 80
        self.assertEqual(highlights._finding(result)[1], 20)
        result["measurements"][1]["left"] = 65
        self.assertIsNone(highlights._finding(result))
