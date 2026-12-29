"""Cross-lab evidence routes must not be inferred from truncated job lists."""
from contextlib import closing
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import discovery_frontier as frontier, flow, history, ledger, work_queue


def routes(status):
    return {(edge["from"], edge["target"]): edge for edge in status["flow"]["routes"]}


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def status(self, active=True):
        with patch.object(ledger, "active", return_value=active):
            return ledger.status(self.db, self.base)

    def test_live_trial_edges_beyond_next_and_history_beyond_recent(self):
        source = "LAB-001-00000"
        key = ("LAB-001", "FRA-01")
        with self.db:
            self.db.execute("UPDATE trials SET state='done',finished=1 WHERE id=?", (source,))
            for case, state in enumerate(["queued"] * 4 + ["running", "failed"] + ["done"] * 15, 10):
                self.db.execute("""INSERT INTO trials(id,lab,number,parent,state,finished)
                    VALUES(?,'FRA-01',?,?,?,?)""", (f"FRA-01-{case:05d}", case, source, state, case))
            self.db.execute("UPDATE trials SET result=? WHERE state='done'",
                            (json.dumps(dict(outcome="Negative", question="Question")),))
            self.db.execute("UPDATE trials SET parent=? WHERE id='LAB-001-00001'", (source,))
            self.db.execute("INSERT INTO prior_attempts VALUES('FRA-01','FRA-01-00015',1,1,2,1)")
        self.db.execute("PRAGMA query_only=ON")
        status = self.status()
        self.assertEqual(list(routes(status)), [key])
        edge = routes(status)[key]
        self.assertEqual((edge["queued"], edge["running"], edge["done"]), (4, 1, 12))
        self.assertEqual(len(edge["examples"]), 3)
        self.assertTrue(all(example.startswith(source + " → FRA-01-") for example in edge["examples"]))
        report = history.report(self.db)
        self.assertEqual(report["overall"]["transfers"], 0)  # Different case numbers.
        edge = routes(report)[key]
        self.assertEqual((edge["done"], edge["failed"]), (15, 1))  # No duplicate for a retry.
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='FRA-01'")
        edge = routes(self.status(active=False))[key]
        self.assertEqual((edge["held"], edge["interrupted"], edge["running"], edge["queued"]), (4, 1, 0, 0))

    def test_running_claims_are_not_observed_transfer_recipients(self):
        source = "LAB-001-00000"
        with self.db:
            self.db.execute("UPDATE trials SET state='done',finished=1 WHERE id=?", (source,))
            self.db.execute("""INSERT INTO trials(id,lab,number,parent,state)
                VALUES('FRA-01-00010','FRA-01',10,?,'running')""", (source,))
        work_queue.seed(self.db)
        sample=dict(time=time.time(),execution=dict(version=1,workers=[
            dict(id="FRA-01-00010",stage="executing")]))
        work_queue.progress(self.db,[],"",sample=sample)
        key=("LAB-001","FRA-01")
        edge=routes(self.status())[key]
        self.assertEqual((edge["running"],edge["observed"]),(1,1))
        sample["execution"]["workers"][0]["stage"]="receipt intake"
        work_queue.progress(self.db,[],"",sample=sample)
        self.assertEqual(routes(self.status())[key]["observed"],0)
        sample["execution"]["workers"][0]["stage"]="executing"
        sample["time"]-=30
        work_queue.progress(self.db,[],"",sample=sample)
        self.assertEqual(routes(self.status())[key]["observed"],0)

    def test_discovery_deduplicates_direct_and_converging_receipts_outside_preview(self):
        work_queue.seed(self.db)
        first = dict(id="R-original", topic="BIT-02", report="private")
        second = dict(id="R-asi", topic="adaptive-blocks")
        third = dict(id="LAB-003-00002", lab="LAB-003", digest="private")
        local = dict(id="R-local", topic="DISCOVERY")
        with self.db:
            for n in range(3):
                recipe, _ = frontier.systematic(n)
                self.assertTrue(frontier._add(self.db, recipe, "original", [first]))
                frontier._lead(self.db, recipe, "another", [first, second, third], None)
                frontier._lead(self.db, recipe, "same", [third, local], None)
            last = self.db.execute("SELECT job FROM discovery_questions ORDER BY rowid DESC LIMIT 1").fetchone()[0]
            self.db.execute("UPDATE research_jobs SET state='running' WHERE id=?", (last,))
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='FRA-01'")
        self.db.execute("PRAGMA query_only=ON")
        snap = self.status()
        self.assertFalse(any(j["topic"] == "DISCOVERY" for j in snap["research"]["upcoming"]))
        edges = routes(snap)
        self.assertEqual(set(edges), {(lab, flow.RESEARCH) for lab in ("LAB-003", "LAB-004", "FRA-01")})
        self.assertNotIn("private", json.dumps(snap["flow"]))
        for edge in edges.values():
            self.assertEqual((edge["running"], edge["held"], edge["queued"]), (1, 2, 0))
        self.assertTrue(all(e["interrupted"] == 1 for e in routes(self.status(False)).values()))

    def test_history_catches_up_incrementally_and_refreshes_current_job_state(self):
        work_queue.seed(self.db)
        lab = dict(id="LAB-001-00001", lab="LAB-001")
        atlas = dict(id="R-a", topic="RAD-02")
        with self.db:
            for n in range(4):
                recipe, _ = frontier.systematic(n)
                frontier._add(self.db, recipe, "primary", [lab])
                frontier._lead(self.db, recipe, "more", [lab, atlas], None)
            self.db.execute("UPDATE research_jobs SET state='done',finished=2 WHERE topic<>'DISCOVERY'")
            self.db.execute("UPDATE research_jobs SET state='failed',finished=1 WHERE topic='DISCOVERY'")
        index = flow.DiscoveryIndex(batch=2)
        self.db.execute("PRAGMA query_only=ON")
        self.assertFalse(routes(self.status()))  # Older than the preview.
        first = history.report(self.db, flow_index=index)
        self.assertFalse(first["flow"]["complete"])
        self.assertEqual(routes(first)["LAB-001", flow.RESEARCH]["failed"], 2)
        second = history.report(self.db, flow_index=index)
        self.assertTrue(second["flow"]["complete"])
        self.assertEqual(routes(second)["LAB-001", flow.RESEARCH]["failed"], 4)
        self.assertEqual(routes(second)["FRA-01", flow.RESEARCH]["failed"], 4)
        with patch.object(flow, "_sources", side_effect=AssertionError("rescanned old receipts")):
            self.assertEqual(second, history.report(self.db, flow_index=index))
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='queued' WHERE topic='DISCOVERY'")
            self.db.execute("UPDATE research_jobs SET state='done',finished=3 WHERE id="
                            "(SELECT job FROM discovery_questions WHERE rowid=4)")
            frontier._lead(self.db, recipe, "later", [dict(id="R-b", topic="BIT-02")], None)
        current = routes(history.report(self.db, flow_index=index))
        self.assertEqual(current["FRA-01", flow.RESEARCH]["done"], 2)
        self.assertEqual(current["LAB-001", flow.RESEARCH]["done"], 1)
        self.assertEqual(current["LAB-001", flow.RESEARCH]["failed"], 0)
        self.assertEqual(routes(self.status())["FRA-01", flow.RESEARCH]["queued"], 3)
        self.assertFalse(history.report(self.db, flow_index=flow.DiscoveryIndex(capacity=1))["flow"]["complete"])

    def test_older_revision_has_no_active_edges_and_replacement_job_is_refreshed(self):
        work_queue.seed(self.db)
        recipe, _ = frontier.systematic(0)
        with self.db:
            frontier._add(self.db, recipe, "original", [dict(id="R-original", topic="BIT-02")])
            self.db.execute("UPDATE research_jobs SET state='failed' WHERE topic='DISCOVERY'")
        key = ("FRA-01", flow.RESEARCH)
        index = flow.DiscoveryIndex()
        self.assertEqual(routes(history.report(self.db, flow_index=index))[key]["failed"], 1)
        with patch.object(flow.workspace, "ROOT", self.base / "versions" / ("b" * 40)):
            self.assertFalse(routes(self.status()))
            self.assertFalse(routes(history.report(self.db, flow_index=index)))
            work_queue.seed(self.db)
            with self.db:
                replacement = work_queue.add(self.db, "DISCOVERY", recipe)
                self.db.execute("UPDATE discovery_questions SET job=?", (replacement,))
                self.db.execute("UPDATE research_jobs SET state='done' WHERE id=?", (replacement,))
            self.db.execute("PRAGMA query_only=ON")
            edge = routes(history.report(self.db, flow_index=index))[key]
            self.assertEqual(edge["examples"], ["R-original → " + replacement])
            self.assertEqual((edge["done"], edge["failed"]), (1, 0))

    def test_live_poll_does_not_visit_terminal_history_after_analyze(self):
        work_queue.seed(self.db)
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,parent)
                VALUES(?,'FRA-01',?,'done','LAB-001-00001')""",
                ((f"FRA-01-{n:05d}", n) for n in range(10, 5010)))
            self.db.execute("""INSERT INTO research_jobs
                (id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas,state)
                SELECT id,?,'phase','DISCOVERY','DISCOVERY','study','Bs','question',id,1,1,'done'
                FROM trials WHERE state='done'""", (flow.workspace.ROOT.name,))
            self.db.execute("ANALYZE")
        snap = dict(active=True, labs=[dict(lab="FRA-01", mode="active")], recent=[],
                    research=dict(revision=flow.workspace.ROOT.name, recent=[]))
        self.db.execute("PRAGMA query_only=ON")
        # A table walk would take tens of thousands of SQLite VM steps.
        self.db.set_progress_handler(lambda: 1, 10000)
        try:
            self.assertEqual(flow.live(self.db, snap), {"routes": []})
        finally:
            self.db.set_progress_handler(None, 0)
