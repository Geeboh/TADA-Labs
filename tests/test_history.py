from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest

from athena import history, ledger, workspace


class HistoryTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(path)))

    def trial(self, lab, case, start, end, state="done", outcome="Negative",
              parent=None, slots=1, review="pending"):
        identity = f"{lab}-{case:05d}"
        data = json.dumps({"question": "Same question", "outcome": outcome}) if state == "done" else None
        self.db.execute("""INSERT INTO trials
            (id,lab,number,started,finished,state,result,parent,allocated,review)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (identity, lab, case, start, end, state, data, parent, slots, review))
        return identity

    def test_empty_ledger_includes_dormant_labs(self):
        self.db.execute("PRAGMA query_only=ON")
        report = history.report(self.db)
        self.assertIsNone(report["started"])
        self.assertEqual((report["periods"], report["signals"]), ([], []))
        self.assertEqual({x["lab"] for x in report["labs"]}, set(workspace.PORTFOLIO))
        self.assertTrue(all(x["peak"] == 0 and x["median_ms"] is None for x in report["labs"]))

    def test_utc_days_worker_overlap_costs_and_failed_intervals(self):
        self.trial("LAB-001", 2, 86396, 86399, slots=2, review="accepted")
        self.trial("LAB-001", 3, 86398, 86402, slots=3)
        self.trial("LAB-001", 4, 86399, 86400, state="failed")
        self.trial("LAB-001", 5, 86404, 86406, outcome="Mixed")
        self.trial("LAB-001", 6, 86405, None, state="failed")
        self.trial("LAB-001", 7, 86405, None, state="running")
        self.db.execute("PRAGMA query_only=ON")
        report = history.report(self.db)
        self.assertEqual(report["started"], 86396)
        lab = next(x for x in report["labs"] if x["lab"] == "LAB-001")
        self.assertEqual([lab[k] for k in ("done", "failed", "accepted", "negative", "mixed",
                                           "distinct", "slot_seconds", "median_ms", "peak")],
                         [3, 2, 1, 2, 1, 2, 21.0, 2500.0, 2])
        self.assertEqual(report["periods"], [
            dict(date="1970-01-01", lab="LAB-001", done=1, failed=0, negative=1, slot_seconds=6.0),
            dict(date="1970-01-02", lab="LAB-001", done=2, failed=2, negative=1, slot_seconds=15.0),
        ])

    def test_overall_recomputes_concurrency_median_and_distinct_pairs(self):
        self.trial("FRA-01", 2, 2, 10, slots=4)
        self.trial("LAB-003", 2, 1, 4)
        self.trial("LAB-003", 3, 3, 5, state="failed")
        self.trial("LAB-001", 4, 11, 12, outcome="Mixed", review="accepted")
        summary = history.report(self.db)["overall"]
        self.assertEqual(summary["active_labs"], 3)
        self.assertEqual(summary["peak"], 3)
        self.assertEqual(summary["median_ms"], 2500.0)
        self.assertEqual(summary["slot_seconds"], 38.0)
        self.assertEqual(summary["distinct"], 2)
        self.assertEqual((summary["done"], summary["failed"], summary["accepted"]), (3, 1, 1))

    def test_transfers_require_a_completed_matching_child_and_signals_are_recorded(self):
        source = self.trial("FRA-01", 2, 0, 1)
        target = self.trial("LAB-003", 2, 1, 2, parent=source)
        self.trial("LAB-001", 2, 1, 2, state="failed", parent=source)
        self.trial("LAB-001", 3, 3, 4, parent=source)
        self.db.execute("INSERT INTO signals VALUES(?,?,?,?,?)", ("FRA-01", "Check", source, target, 2))
        report = history.report(self.db)
        self.assertEqual(report["started"], 0)
        self.assertEqual([(r["lab"], r["transfers"]) for r in report["labs"] if r["transfers"]],
                         [("FRA-01", 1)])
        self.assertEqual(report["signals"], [dict(lab="FRA-01", reason="Check",
                                                source=source, target=target, time=2.0)])
