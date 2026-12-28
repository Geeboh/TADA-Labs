"""Live flow counts and provenance come from the persisted director snapshot."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import discovery_frontier, ledger, research, work_queue


class ResearchFlowTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def test_complete_lane_counts_not_preview_counts(self):
        q = work_queue
        q.seed(self.db)
        with self.db:
            for position in range(90):
                recipe, _ = discovery_frontier.systematic(position)
                q.add(self.db, "DISCOVERY", recipe)
            self.db.execute("UPDATE research_jobs SET state='running',step=2 "
                            "WHERE topic='BIT-02'")
            self.db.execute("UPDATE research_jobs SET state='failed' WHERE topic='RAD-01'")
            self.db.execute("UPDATE research_jobs SET state='done' WHERE owner='LAB-004'")
        r = q.summary(self.db)
        self.assertEqual(len(r["upcoming"]), 64)
        self.assertGreater(r["queued"], len(r["upcoming"]))
        self.assertGreaterEqual(r["lanes"]["ATHENA-RESEARCH"]["queued"], 90)
        self.assertEqual(r["lanes"]["FRA-01"]["running"], 1)
        self.assertEqual(r["lanes"]["FRA-01"]["failed"], 1)
        self.assertGreater(r["lanes"]["LAB-004"]["done"], 0)
        self.assertIn("LAB-005", r["lanes"])
        for state in ("queued", "running", "done", "failed"):
            self.assertEqual(r[state], sum(l[state] for l in r["lanes"].values()))
        self.assertNotIn("lanes", q.summary(self.db, details=False))

    def test_trial_parent_lab_comes_from_actual_ledger(self):
        number = research.sweep(16, 31)
        source = ledger.propose(self.db, "LAB-001", number, None, "source", 20)
        job = ledger.propose(self.db, "FRA-01", number, source, "replication", 20)
        with self.db:
            self.db.execute("UPDATE trials SET state='done',finished=1 WHERE id=?", (source,))
        snap = ledger.status(self.db, self.base)
        fra = next(x for x in snap["labs"] if x["lab"] == "FRA-01")
        self.assertEqual(fra["next"]["id"], job)
        self.assertEqual(fra["next"]["parent_lab"], "LAB-001")
        with self.db:
            self.db.execute("UPDATE trials SET state='running',allocated=2 WHERE id=?", (job,))
        fra = next(x for x in ledger.status(self.db, self.base)["labs"] if x["lab"] == "FRA-01")
        self.assertEqual(fra["running"][0]["parent_lab"], "LAB-001")
        with self.db:
            self.db.execute("UPDATE trials SET state='done',finished=2 WHERE id=?", (job,))
        result = ledger.status(self.db, self.base)["recent"][0]
        self.assertEqual((result["id"], result["parent_lab"]), (job, "LAB-001"))
