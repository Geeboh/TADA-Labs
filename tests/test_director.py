import json
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch

from athena import director, funding, history, improvement, ledger, research, workspace


class DirectorTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.root)))
        ledger.control(self.db, {"mode": "running"})
        ledger.control(self.db, {"slots": 8, "seconds": 10})

    def test_provision_all_enabled_labs_before_finite_batch_and_parallel_execution(self):
        # A fast seed in the first lab previously exhausted the finite budget.
        seen = []
        barrier = Barrier(6, timeout=10)
        def worker(tree, job, engine):
            seen.append((tree, job["number"]))
            barrier.wait()
            return research.investigate(job["lab"], job["number"])
        def prepare(base, lab):
            if lab == "FRA-01":
                time.sleep(0.08)
            return base / lab, "a" * 40
        with patch.object(workspace, "prepare", prepare), patch.object(director, "perform", worker):
            self.assertEqual(director.run(self.root, 6), 6)
        self.assertCountEqual(seen, [(self.root/lab, case) for lab in ledger.LABS for case in (0, 1)])
        self.assertEqual(history.report(self.db)["overall"]["peak"], 6)
        director.render(self.root, check=True)
        with closing(ledger.connect(self.root)) as db:
            self.assertEqual(len(list(ledger.records(db))), 6)

    def test_continuous_science_runs_while_another_lab_is_provisioning(self):
        waiting, release, stop, worked, published = Event(), Event(), Event(), Event(), Event()

        def prepare(base, lab):
            if lab == "FRA-01":
                waiting.set()
                if not release.wait(10):
                    raise RuntimeError("fixture deadline")
            return base / lab, "a" * 40

        def worker(tree, job, engine):
            if job["lab"] == "LAB-001":
                worked.set()
            return research.investigate(job["lab"], job["number"])

        with (patch.object(workspace, "prepare", prepare),
              patch.object(director, "perform", worker),
              patch.object(director.intelligence.Observer, "tick"),
              patch.object(director.intelligence.Observer, "collect"),
              patch.object(director.relationship_lab.Service, "tick"),
              patch.object(director.pages, "due", return_value=True),
              patch.object(director.pages, "refresh", side_effect=lambda base: published.set()),
              ThreadPoolExecutor(1) as pool):
            running = pool.submit(director.run, self.root, continuous=True, shutdown=stop)
            try:
                self.assertTrue(waiting.wait(5), "peer never entered provisioning")
                self.assertTrue(worked.wait(3), "ready lab starved by unrelated provisioning")
                self.assertTrue(published.wait(3), "public edition starved by unrelated provisioning")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if self.db.execute("SELECT count(*) FROM trials WHERE lab='LAB-001' AND state='done'").fetchone()[0]:
                        break
                    time.sleep(.025)
                else:
                    self.fail("ready lab did not commit evidence during peer provisioning")
                self.assertFalse(release.is_set())
                self.assertFalse(running.done())
            finally:
                stop.set()
                release.set()
                running.result(timeout=15)

    def test_publication_runs_when_admission_blocked_and_never_duplicates(self):
        published, release, stop = Event(), Event(), Event()
        def publish(base):
            published.set()
            if not release.wait(8):
                raise RuntimeError("fixture deadline")
            return True
        with (patch.object(director.result_journal,"admission_ready",return_value=False),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.pages,"due",return_value=True),
              patch.object(director.pages,"refresh",side_effect=publish) as refresh,
              patch.object(director,"prepare_ready") as provision,
              ThreadPoolExecutor(1) as pool):
            running=pool.submit(director.run,self.root,continuous=True,shutdown=stop)
            try:
                self.assertTrue(published.wait(5),"public edition blocked by admission")
                time.sleep(.2)
                self.assertEqual(refresh.call_count,1)
                provision.assert_not_called()
            finally:
                stop.set()
                release.set()
                running.result(timeout=15)

    def test_timeout_learns_and_checks_recovery(self):
        first = ledger.claim(self.db, {"FRA-01"})
        ledger.fail(self.db, first, TimeoutExpired("worker", 10))
        retry = ledger.claim(self.db, {"FRA-01"})
        self.assertEqual(first["id"], retry["id"])
        self.assertEqual(retry["cost"], 4)
        self.assertIsNone(ledger.claim(self.db, {"FRA-01"}))
        self.assertTrue(ledger.claim(self.db, {"LAB-003"}))
        ledger.finish(self.db, retry, research.investigate("FRA-01", retry["number"]))
        report = history.report(self.db)
        self.assertEqual(report["reflection"]["recovered"], 1)
        self.assertEqual(report["overall"]["failed"], 1)
        self.assertEqual(report["overall"]["done"], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM prior_attempts").fetchone()[0], 1)
        self.assertEqual(ledger.claim(self.db, {"FRA-01"})["cost"], 1)

    def test_reject_moved_worktree_without_losing_other_labs(self):
        def worker(tree, job, engine):
            if job["lab"] == "LAB-001":
                raise ValueError("moved")
            return research.investigate(job["lab"], job["number"])
        with patch.object(workspace, "prepare", return_value=(self.root, "abc")), patch.object(director, "perform", worker):
            director.run(self.root, 8)
        self.assertTrue(self.db.execute("SELECT blocked FROM labs WHERE lab='LAB-001'").fetchone()[0])
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE lab='LAB-001' AND state='done'").fetchone()[0], 0)
        self.assertTrue(list(ledger.records(self.db)))

    def test_cross_lab_disagreement_generates_matched_experiments(self):
        n = research.sweep(4, 1)
        for lab in ("FRA-01", "LAB-001"):
            with self.db:
                self.db.execute("UPDATE labs SET revision='abc' WHERE lab=?", (lab,))
                ledger.propose(self.db, lab, n, None, "test", 30)
                self.db.execute("UPDATE trials SET priority=30 WHERE number=? AND lab=?", (n, lab))
            job = ledger.claim(self.db, {lab})
            ledger.finish(self.db, job, research.investigate(lab, n))
        matches = self.db.execute("SELECT number,lab FROM trials WHERE id IN (SELECT target FROM signals)").fetchall()
        self.assertEqual(len(matches), 2)
        self.assertEqual(matches[0]["number"], matches[1]["number"])
        self.assertNotEqual(matches[0]["number"], n)

    def test_activation_holds_existing_reservations_and_rollback(self):
        lab = "LAB-001"
        with self.db:
            for i in range(96):
                n = research.sweep(32, i)
                key = ledger.propose(self.db, lab, n, None, "fixture", 1)
                self.db.execute("""UPDATE trials SET state='done',allocated=4,started=?,finished=?,result=?
                    WHERE id=?""", (i, i+.4, json.dumps({"outcome":"Negative"}), key))
            for n in range(96,100):
                ledger.propose(self.db, lab, research.sweep(32,n), None, "fixture", 99)
            self.db.execute("UPDATE labs SET cap=8 WHERE lab=?", (lab,))
        first = ledger.claim(self.db, {lab})
        self.assertEqual(first["cost"], 4)
        with self.db:
            self.db.execute("INSERT INTO improvements(trigger,decision,sample,incidents) VALUES('test','running',96,0)")
        improvement.assess(self.db, 1, "revision")
        self.assertEqual(improvement.report(self.db)["version"], 1)
        self.assertEqual(ledger.claim(self.db, {lab})["cost"], 2)
        self.assertEqual(self.db.execute("SELECT allocated FROM trials WHERE id=?", (first["id"],)).fetchone()[0], 4)
        ledger.fail(self.db, first, TimeoutExpired("worker", 1))
        ticket = improvement.due(self.db)
        self.assertTrue(ticket)
        improvement.assess(self.db, ticket, "revision")
        self.assertEqual(improvement.report(self.db)["policy"], {})
        self.assertEqual(improvement.report(self.db)["runs"][0]["decision"], "rolled back")
        with self.db:
            self.db.execute("INSERT INTO improvements(trigger,decision) VALUES('backlog','running')")
        improvement.assess(self.db, ticket+1, "revision")
        self.assertEqual(improvement.report(self.db)["policy"], {})
        self.assertIn("timeout", improvement.report(self.db)["runs"][0]["reason"])

    def test_timeout_during_replay_vetoes_activation(self):
        first = ledger.claim(self.db, {"LAB-001"})
        with self.db:
            self.db.execute("INSERT INTO improvements(trigger,decision) VALUES('backlog','running')")

        def concurrent_incident(rows, current):
            with closing(ledger.connect(self.root)) as peer:
                ledger.fail(peer, first, TimeoutExpired("worker", 1))
            return dict(policy={"LAB-001/2": 1}, improved=True, reason="improved")

        with patch.object(improvement.calibration, "evaluate", concurrent_incident):
            improvement.assess(self.db, 1, "revision")
        self.assertEqual(improvement.policy(self.db), (0, {}))
        self.assertIn("timeout", improvement.report(self.db)["runs"][0]["reason"])

    def test_negative_findings_count_but_repetition_alone_does_not(self):
        for case in range(12):
            with self.db:
                ledger.propose(self.db, "LAB-003", case, None, "fixture", 2)
                self.db.execute("""UPDATE trials SET state='done',finished=?,result=?
                    WHERE number=? AND lab='LAB-003'""", (case,json.dumps({"outcome":"Negative"}), case))
        self.assertEqual(funding.award(self.db,"LAB-003")[0], 0)
        with self.db:
            for case, outcome in enumerate(("Positive","Mixed")):
                self.db.execute("""UPDATE trials SET review='accepted',result=?
                    WHERE number=? AND lab='LAB-003'""", (json.dumps({"outcome":outcome}),case))
        self.assertEqual(funding.award(self.db,"LAB-003")[0], 2)

    def test_incomplete_historical_results_do_not_block_funding(self):
        for case in range(12):
            with self.db:
                ledger.propose(self.db, "LAB-003", case, None, "fixture", 2)
                self.db.execute("""UPDATE trials SET state='done',finished=?,result=?
                    WHERE number=? AND lab='LAB-003'""",
                    (case, (None, "{invalid", "[]", '{"outcome":[]}')[case%4], case))
        self.assertEqual(funding.award(self.db,"LAB-003")[0],0)

    def test_published_copy_can_be_replayed_but_cannot_preapprove_future_work(self):
        identity = "LAB-001-00000"
        self.assertTrue(director.replay(self.db, identity))
        with self.assertRaisesRegex(ValueError, "completed local evidence"):
            director.review(self.root, identity, "accepted", "earlier edition")
        job = ledger.claim(self.db, {"LAB-001"})
        with self.assertRaisesRegex(ValueError, "completed local evidence"):
            director.review(self.root, identity, "accepted", "in progress")
        ledger.finish(self.db, job, research.investigate("LAB-001", 0))
        self.assertEqual(director.replay(self.db, identity)["review"], "pending")
        director.review(self.root, identity, "accepted", "independently replayed")
        self.assertEqual(director.replay(self.db, identity)["review"], "accepted")
        with self.assertRaisesRegex(ValueError, "already recorded"):
            director.review(self.root, identity, "rejected", "duplicate")

    def test_pinned_reports_replay_and_match_interactive_output(self):
        from athena import documentation
        pin = workspace.ROOT / "docs" / "athena-library"
        records = json.loads((pin / "register.json").read_bytes())["records"]
        self.assertEqual(len(records),7)
        rows = [director.replay(self.db, row["id"]) for row in records]
        self.assertEqual(documentation.build(rows, reviewed_only=True),
                         {p.name: p.read_bytes() for p in pin.iterdir()})
