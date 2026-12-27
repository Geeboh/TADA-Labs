"""Operational evidence and forecasting on disposable, local ledgers."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from athena import engineering_history as history, ledger


class EngineeringHistory(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        self.now = 2_000_000*900 + 100

    def issue(self, offset, lab="Extraction", kind="Department error"):
        with self.db:
            self.db.execute("INSERT INTO lessons VALUES(?,?,?,?,'private incident','open',NULL)",
                            (self.now-offset,lab,"",kind))

    def test_burst_versus_recurrence_and_strategy_outcomes(self):
        for i in range(30):
            self.issue(i)
        before = history.analyze(self.base,[],self.now)
        self.assertFalse(before["agenda"])
        self.assertEqual(before["signals"][0]["episodes"],1)
        self.issue(180)
        report = history.analyze(self.base,[],self.now)
        issue, = report["agenda"]
        self.assertEqual(issue["level"],2)
        rows = [dict(key=issue["key"],kind=issue["kind"],stage=stage,strategy_failed=True,strategy=name,updated=self.now)
                for name,stage in (("alternative","verified"),("a","rolled back"),("b","deferred"))]
        later = history.analyze(self.base,rows,self.now)
        current, = later["agenda"]
        self.assertEqual(current["level"],3)
        self.assertGreater(current["score"],issue["score"])
        self.assertEqual(current["avoided"],["a","b"])
        self.assertEqual(current["preferred"],["alternative"])
        self.assertIsNone(next(r for r in later["strategies"] if r["strategy"]=="b")["rate"])
        self.assertNotIn("private incident",json.dumps(later))
        rows[0]["updated"] = self.now-10
        returned, = history.analyze(self.base,rows,self.now)["agenda"]
        self.assertIn("alternative",returned["avoided"])
        self.assertFalse(returned["preferred"])

    def test_cross_department_cluster_has_one_stable_transaction_case(self):
        kind = "Database contention"
        self.issue(260,"Director",kind)
        self.issue(220,"Assignment",kind)
        self.issue(90,"Director",kind)
        self.issue(5,"Assignment",kind)
        before = self.db.total_changes
        result = history.analyze(self.base,[],self.now)
        self.assertEqual(self.db.total_changes,before)
        trigger, = result["agenda"]
        self.assertEqual(trigger["key"],history.identity("Assignment",kind))
        self.assertEqual(trigger["latest"],self.now-5)
        self.assertEqual(trigger["peers"],["Assignment","Director"])
        self.assertEqual(result["correlations"][0]["groups"],2)

    def test_timer_forecast_requires_coverage_and_improves_on_constant(self):
        first = self.now//900 - 48
        intervals = list(range(first,first+48))
        events = [i*900+1 for i in intervals if i%2]
        f = history._forecast(intervals,events,self.now)
        self.assertLess(f["loss"],f["base_loss"])
        self.assertLess(f["risk"],.1)
        self.assertEqual(f["held"],16)
        self.assertIsNone(history._forecast(intervals[:-1],events,self.now)["risk"])
        self.assertIsNone(history._forecast(intervals,[],self.now)["risk"])
        self.assertEqual(history._forecast(intervals[::2],events,self.now)["pairs"],0)

    def test_pressure_and_disconnects_require_separate_samples(self):
        with closing(sqlite3.connect(self.base/"instrument.db")) as db, db:
            db.execute("CREATE TABLE measurements(time REAL, sample TEXT, departments TEXT)")
            for offset in (300,60,30):
                db.execute("INSERT INTO measurements VALUES(?,?,?)",
                    (self.now-offset,json.dumps(dict(transactions=90,retries=2,contention=1,p95=400)),
                     json.dumps([dict(name="HTTP disconnect",errors=1)])))
        result = history.analyze(self.base,[],self.now)
        self.assertEqual({r["kind"] for r in result["agenda"]},{"HTTP disconnect","Performance"})
        self.assertEqual(result["telemetry"]["retries"],6)
        self.assertFalse(result["forecast"]["series"])
        self.assertFalse(history.analyze(self.base,[],self.now+8*86400)["agenda"])
