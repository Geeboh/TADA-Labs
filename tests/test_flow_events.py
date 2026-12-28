"""Transient, ordered research activity between dashboard snapshots."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from athena import director, dispatch, flow_events as flow, ledger, research, work_queue, workspace


class FlowEvents(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        self.enterContext(patch.object(flow, "HORIZON", 600))

    def test_snapshot_windows_and_director_restarts(self):
        self.assertIsNone(flow.snapshot(self.base)["session"])
        job = dict(id="R-01", topic="DISCOVERY", atlas=1, cost=1, parent="R-00",
                   recipe="not public", lab_pin="not public", report="not public")
        with patch.object(flow, "CAPACITY", 2), flow.recording(self.base):
            other = self.base / "other"
            with flow.recording(other):
                flow.services(other, meta=True, extraction=False)
                for event in ("start", "step", "done"):
                    flow.emit(other, event, job)
                snapshot = flow.snapshot(other)
                self.assertEqual((snapshot["first"], snapshot["last"]), (2, 3))
                self.assertEqual([e["seq"] for e in snapshot["events"]], [2, 3])
                self.assertEqual(snapshot["events"][0]["lab"], "ATHENA-RESEARCH")
                self.assertTrue(snapshot["active"])
                self.assertEqual(snapshot["services"], {"meta": True, "extraction": False})
                self.assertEqual(flow.snapshot(self.base)["services"], {})
                self.assertNotIn("not public", json.dumps(snapshot))
                snapshot["events"][0]["lab"] = "modified"
                self.assertNotEqual(snapshot, flow.snapshot(other))
                self.assertEqual(flow.snapshot(self.base)["events"], [])
            self.assertFalse(flow.snapshot(other)["active"])
            self.assertEqual(flow.snapshot(other)["services"], {})
            with patch.object(flow, "HORIZON", -1):
                stale = flow.snapshot(other)
                self.assertEqual((stale["events"], stale["first"], stale["last"]), ([], 4, 3))
            with flow.recording(other):
                restarted = flow.snapshot(other)
                self.assertNotEqual(snapshot["session"], restarted["session"])
                self.assertEqual(restarted["last"], 0)

    def test_actual_trial_assignments_and_committed_results(self):
        def perform(tree, job, engine):
            return research.investigate(job["lab"], job["number"])
        with (patch.object(workspace, "prepare", return_value=(self.base, "abc")),
              patch.object(director, "perform", perform)):
            self.assertEqual(director.run(self.base, 6), 6)
        motion = flow.snapshot(self.base)
        self.assertFalse(motion["active"])
        started = [e["id"] for e in motion["events"] if e["event"] == "start"]
        finished = [e["id"] for e in motion["events"] if e["event"] == "done"]
        actual = [row[0] for row in self.db.execute("SELECT id FROM trials WHERE state='done'")]
        self.assertEqual(len(started), 6)
        self.assertCountEqual(started, actual)
        self.assertCountEqual(finished, actual)
        self.assertTrue(all(e["slots"] >= 1 for e in motion["events"]))
        with flow.recording(self.base), patch.object(director, "render"):
            director.review(self.base, actual[0], "accepted", "private note")
            with self.assertRaises(ValueError):
                director.review(self.base, actual[0], "accepted", "private note")
            events = flow.snapshot(self.base)["events"]
            self.assertEqual([e["event"] for e in events], ["accepted"])
            self.assertNotIn("private note", json.dumps(events))

    def test_trial_errors_match_committed_state(self):
        for error in (subprocess.TimeoutExpired("private", 1), RuntimeError("private"), ValueError("private")):
            with (self.subTest(error=error),
                  patch.object(workspace, "prepare", return_value=(self.base, "abc")),
                  patch.object(director, "perform", side_effect=error)):
                self.assertEqual(director.run(self.base, 1), 1)
                start, result = flow.snapshot(self.base)["events"]
                self.assertEqual(start["event"], "start")
                self.assertEqual(start["id"], result["id"])
                state, = self.db.execute("SELECT state FROM trials WHERE id=?", (start["id"],)).fetchone()
                self.assertEqual(result["event"], {"failed": "failed", "queued": "retry"}[state])
                self.assertNotIn("private", json.dumps(result))

    def test_all_arms_between_polls_and_no_finish_until_sql_commits(self):
        def perform(base, job, lock, progress):
            for step in range(1, 5):
                progress(step)
            return {"id": "study-1"}
        with self.db:
            work_queue.add(self.db, "BIT-02", {})
        job, = work_queue.claim(self.db, 1, {})
        with (flow.recording(self.base), ThreadPoolExecutor(1) as pool,
              dispatch.Research(self.base, "private-session") as runner,
              patch.object(dispatch.research_worker, "perform", perform),
              patch.object(work_queue, "outcome", return_value=([8, 4], "match", []))):
            running = {}
            runner._submit(pool, running, [job])
            future, = running
            future.result(timeout=3)
            with (patch.object(work_queue, "finish", side_effect=sqlite3.OperationalError("database is locked")),
                  self.assertRaises(sqlite3.OperationalError)):
                runner.complete(self.db, job, future)
            batch = flow.snapshot(self.base)["events"]
            self.assertEqual([e["event"] for e in batch], ["start"] + ["step"] * 4)
            self.assertEqual([e["step"] for e in batch[1:]], [1, 2, 3, 4])
            runner.complete(self.db, job, future)
            runner.flush(self.db, {})
            final = flow.snapshot(self.base)["events"]
            self.assertEqual(final[:-1], batch)
            self.assertEqual(final[-1]["event"], "done")
            self.assertTrue(all(e["lab"] == "FRA-01" for e in final))
            self.assertNotIn("private-session", json.dumps(final))

    def test_interrupted_research_retries_and_terminal_failure(self):
        with self.db:
            work_queue.add(self.db, "adaptive-blocks", {})
        with (flow.recording(self.base), ThreadPoolExecutor(1) as pool,
              dispatch.Research(self.base, "session") as runner,
              patch.object(dispatch.research_worker, "perform", side_effect=RuntimeError("private error"))):
            for _ in range(work_queue.ATTEMPTS):
                job, = work_queue.claim(self.db, 1, {"LAB-004": {"revision": "abc"}})
                running = {}
                runner._submit(pool, running, [job])
                future, = running
                runner.complete(self.db, job, future)
            batch = flow.snapshot(self.base)["events"]
            self.assertEqual([e["event"] for e in batch], ["start", "retry"] * (work_queue.ATTEMPTS - 1)
                             + ["start", "failed"])
            self.assertTrue(all(e["lab"] == "LAB-004" for e in batch))
            self.assertNotIn("private error", json.dumps(batch))
