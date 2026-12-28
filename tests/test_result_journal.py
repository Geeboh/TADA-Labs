"""Real fsyncs, duplicate/conflict checks, SQLite outage and restart receipts."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from athena import director, ledger, research, result_journal as j, workspace


class ResultJournalTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.journal = j.Journal(self.base)

    def test_48_independent_publications_while_sqlite_writer_locked(self):
        db = self.enterContext(closing(ledger.initialize(self.base)))
        db.execute("BEGIN IMMEDIATE")
        rendezvous = threading.Barrier(48, timeout=15)
        def producer(i):
            rendezvous.wait()
            return self.journal.append(f"fixture:{i}", dict(value=i))
        with ThreadPoolExecutor(48) as pool:
            paths = list(pool.map(producer, range(48)))
        db.rollback()
        self.assertEqual(len(set(paths)), 48)
        self.assertGreater(len(set(p.parent for p in paths)), 24)
        self.assertEqual({self.journal.read(p)["body"]["value"] for p in self.journal.pending()}, set(range(48)))

    def test_concurrent_duplicate_is_idempotent_conflict_and_corruption_rejected(self):
        with ThreadPoolExecutor(8) as pool:
            paths = list(pool.map(lambda _: self.journal.append("one", {"x": 7}), range(8)))
        self.assertEqual(len(set(paths)), 1)
        self.assertEqual(len(list(self.journal.pending())), 1)
        with self.assertRaisesRegex(j.JournalError, "Conflicting"):
            self.journal.append("one", {"x": 8})
        path = paths[0]
        original = path.read_bytes()
        path.write_bytes(original.replace(b'"x":7', b'"x":8'))
        with self.assertRaises(j.JournalError):
            self.journal.read(path)

    def claimed(self):
        db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(db, {"mode": "running"})
        with db:
            db.execute("UPDATE labs SET revision=?", ("a"*40,))
        job = ledger.claim(db, {"LAB-001"})
        return db, job, research.investigate(job["lab"], job["number"])

    def test_replay_before_requeue_and_exact_digest(self):
        db, job, result = self.claimed()
        path = j.publish(self.journal, job, research.engine(), result)
        with closing(ledger.connect(self.base)) as restarted:
            self.assertEqual(j.replay(j.Journal(self.base), restarted, research.engine()), 1)
            self.assertEqual(ledger.recover(restarted), 0)
            row = restarted.execute("SELECT state,digest,result FROM trials WHERE id=?", (job["id"],)).fetchone()
            self.assertEqual(tuple(row), ("done", research.digest(result), research.dump(result)))
        self.assertFalse(path.exists())

    def test_crash_after_projection_before_ack_is_idempotent(self):
        db, job, result = self.claimed()
        path = j.publish(self.journal, job, research.engine(), result)
        with patch.object(self.journal, "retire_many", side_effect=j.JournalError("crash window")):
            with self.assertRaises(j.JournalError):
                j.project(self.journal, db, path, research.engine())
        before = list(db.iterdump())
        self.assertTrue(path.exists())
        self.assertEqual(j.replay(j.Journal(self.base), db, research.engine()), 1)
        self.assertEqual(list(db.iterdump()), before)
        self.assertFalse(path.exists())

    def test_stale_receipt_and_weak_durability_fail_closed(self):
        db, job, result = self.claimed()
        path = j.publish(self.journal, job, research.engine(), result)
        db.execute("PRAGMA synchronous=NORMAL")
        with self.assertRaisesRegex(j.JournalError, "FULL"):
            j.project(self.journal, db, path, research.engine())
        db.execute("PRAGMA synchronous=FULL")
        with db:
            db.execute("UPDATE trials SET attempts=attempts+1 WHERE id=?", (job["id"],))
        with self.assertRaisesRegex(j.JournalError, "Stale"):
            j.project(self.journal, db, path, research.engine())
        self.assertTrue(path.exists())

    def test_deferred_analysis_replays_exactly_once(self):
        db, job, result = self.claimed()
        path = j.publish(self.journal, job, research.engine(), result)
        with patch.object(ledger,"analyze_result",wraps=ledger.analyze_result) as analyze:
            self.assertEqual(j.project_many(self.journal,db,[path],research.engine(),defer_analysis=True),{path})
            analyze.assert_not_called()
            self.assertTrue(path.exists())
            self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"done")
            with patch.object(self.journal,"retire_many",side_effect=j.JournalError("crash")):
                with self.assertRaises(j.JournalError):
                    j.replay(self.journal,db,research.engine())
            self.assertEqual(analyze.call_count,1)
            self.assertEqual(j.replay(self.journal,db,research.engine()),1)
            self.assertEqual(analyze.call_count,1)
            self.assertFalse(path.exists())
            self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],1)

    def test_orphan_analysis_fails_closed(self):
        db,job,result=self.claimed()
        path=j.publish(self.journal,job,research.engine(),result)
        j.project_many(self.journal,db,[path],research.engine(),defer_analysis=True)
        path.unlink()
        with self.assertRaisesRegex(j.JournalError,"Missing deferred"):
            j.replay(self.journal,db,research.engine())
        import shutil
        shutil.rmtree(self.journal.root)
        with patch.dict(os.environ,{j.FLAG:"off"}):
            with self.assertRaisesRegex(j.JournalError,"Missing deferred"):
                director.run(self.base,limit=1)

    def test_process_death_after_durable_publication(self):
        script = """
from pathlib import Path
from athena.result_journal import Journal
import sys,time
Journal(Path(sys.argv[1])).append("killed", {"content": 42})
print("durable", flush=True)
time.sleep(60)
"""
        child = subprocess.Popen([sys.executable, "-B", "-S", "-c", script, str(self.base)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            import select
            self.assertTrue(select.select([child.stdout], [], [], 10)[0])
            self.assertEqual(child.stdout.readline(), b"durable\n")
        finally:
            child.kill()
            child.communicate(timeout=5)
        rebuilt = j.Journal(self.base)
        self.assertEqual([rebuilt.read(p)["body"] for p in rebuilt.pending()], [{"content":42}])

    def test_director_pilot_projects_and_drains(self):
        def worker(tree, job, engine):
            return research.investigate(job["lab"], job["number"])
        with (patch.dict(os.environ, {j.FLAG:"on"}),
              patch.object(workspace, "prepare", return_value=(self.base, "a"*40)),
              patch.object(director, "perform", worker)):
            self.assertEqual(director.run(self.base, 6), 6)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(len(list(ledger.records(db))), 6)
        self.assertEqual(list(self.journal.pending()), [])

    def test_director_replays_pending_even_when_disabled(self):
        db, job, result = self.claimed()
        j.publish(self.journal, job, research.engine(), result)
        with (patch.dict(os.environ, {j.FLAG:"off"}),
              patch.object(workspace, "prepare", return_value=(self.base, "a"*40))):
            self.assertEqual(director.run(self.base, 0, start=False), 0)
        self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?", (job["id"],)).fetchone()[0], "done")
        self.assertEqual(list(self.journal.pending()), [])

    def test_no_space_rejects_without_publishing(self):
        with patch.object(j.shutil, "disk_usage", return_value=type("Disk", (), {"free": 0})()):
            with self.assertRaisesRegex(j.JournalError, "reserve"):
                self.journal.append("full", {"x":2})
        self.assertEqual(list(self.journal.pending()), [])

    def test_unacknowledged_temporaries_are_never_projected(self):
        path = self.journal.path("unpublished")
        (path.parent / ".pending-interrupted").write_bytes(b"partial")
        self.assertEqual(list(j.Journal(self.base).pending()), [])
        self.assertFalse(path.exists())

    def test_ambiguous_publication_in_director_preserves_pending_claims(self):
        original = j.publish
        def published_but_interrupted(journal, job, engine, result):
            original(journal, job, engine, result)
            raise j.JournalError("interrupted after fsync")
        def worker(tree, job, engine):
            return research.investigate(job["lab"], job["number"])
        # The director intentionally defaults to min(8, available CPUs).
        # Explicitly test both a constrained and a larger cohort, independent
        # of the host/CI affinity mask. All admitted results must survive.
        for slots in (4, 8):
            with self.subTest(slots=slots), tempfile.TemporaryDirectory() as d:
                base = Path(d)
                journal = j.Journal(base)
                with closing(ledger.initialize(base)) as db:
                    ledger.control(db, {"slots":slots, "seconds":60})
                with (patch.dict(os.environ, {j.FLAG:"on"}),
                      patch.object(workspace, "prepare", return_value=(base, "a"*40)),
                      patch.object(director, "perform", worker),
                      patch.object(j, "publish", published_but_interrupted)):
                    with self.assertRaises(j.JournalError):
                        director.run(base, 6)
                expected = min(slots, 6)
                receipts = [journal.read(path) for path in journal.pending()]
                self.assertEqual(len(receipts), expected)
                ids = {receipt["body"]["job"]["id"] for receipt in receipts}
                with closing(ledger.connect(base)) as db:
                    self.assertEqual(ids, {row[0] for row in db.execute(
                        "SELECT id FROM trials WHERE state='running'")})
                    self.assertEqual(j.replay(journal, db, research.engine()), expected)
                    self.assertEqual(ledger.recover(db), 0)
                    self.assertEqual(ids, {row[0] for row in db.execute(
                        "SELECT id FROM trials WHERE state='done'")})

    def test_benchmark_matches_all_four_arms(self):
        from athena import journal_benchmark
        result = journal_benchmark.run(workers=4, records=3, size=32, scratch=self.base)
        self.assertEqual([a["arm"] for a in result["arms"]], ["sqlite","journal","journal","sqlite"])
        self.assertEqual({a["records"] for a in result["arms"]}, {12})
        self.assertEqual(len({a["output_sha256"] for a in result["arms"]}), 1)

    def test_unsafe_symlink_is_rejected(self):
        path = self.journal.path("linked")
        target = self.base / "external"
        target.write_text("must not touch")
        path.symlink_to(target)
        with self.assertRaises(j.JournalError):
            self.journal.read(path)
        with self.assertRaises(j.JournalError):
            self.journal.append("linked", {"data": 2})
        self.assertEqual(target.read_text(), "must not touch")

    def test_unified_queue_executes_journal_witness_first_and_records_evidence(self):
        from athena import dispatch, research_worker, work_queue
        with closing(ledger.initialize(self.base)) as db:
            ledger.control(db, {"mode": "running"})
            work_queue.seed(db)
            job, = work_queue.claim(db, 1, {})
            self.assertEqual(job["topic"], "data-journal-isolation")
            with workspace.exclusive(self.base, "qualification-study") as lock:
                report = research_worker.perform(self.base, job, lock, lambda step: None)
            self.assertTrue(report["decision"]["supported"])
            self.assertEqual(report["decision"]["gain"], 1.0)
            dispatch.Research(self.base, None).record(db, job, report, "")
            row = db.execute("SELECT state,a,b,report FROM research_jobs WHERE id=?", (job["id"],)).fetchone()
            self.assertEqual(tuple(row), ("done", 8.0, 0.0, report["id"]))
