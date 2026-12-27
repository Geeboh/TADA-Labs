from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import sqlite3
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from athena import director, ledger, research, resilience, workspace
from athena.__main__ import dashboard


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        self.db.execute("PRAGMA busy_timeout=5")

    def test_stale_snapshot_retries_whole_transaction(self):
        calls = []
        @resilience.transaction
        def operation(db):
            with db:
                db.execute("BEGIN")
                db.execute("SELECT * FROM director").fetchone()
                if not calls:
                    with closing(ledger.connect(self.base)) as peer:
                        ledger.control(peer, {"slots": 3, "seconds": 60})
                calls.append(1)
                db.execute("UPDATE director SET seconds=61")
        operation(self.db)
        self.assertEqual(len(calls), 2)
        self.assertEqual(ledger.settings(self.db)["slots"], 3)
        self.assertEqual(ledger.settings(self.db)["seconds"], 61)

    def test_completed_result_retries_under_real_write_lock(self):
        job = ledger.claim(self.db, {"LAB-001"})
        result = research.investigate(job["lab"], job["number"])
        held, release = Event(), Event()
        def writer():
            with closing(ledger.connect(self.base)) as peer, peer:
                peer.execute("BEGIN IMMEDIATE")
                held.set()
                release.wait(3)
        thread = Thread(target=writer)
        thread.start()
        self.assertTrue(held.wait(2))
        timer = Thread(target=lambda: (time.sleep(.12), release.set()))
        timer.start()
        try:
            ledger.finish(self.db, job, result)
        finally:
            release.set()
            thread.join()
            timer.join()
        row = self.db.execute("SELECT state,digest,attempts FROM trials WHERE id=?", (job["id"],)).fetchone()
        self.assertEqual(tuple(row), ("done", research.digest(result), 1))

    def test_editor_failure_isolated_and_recorded(self):
        def worker(tree, job, engine):
            return research.investigate(job["lab"], job["number"])
        with patch.object(workspace, "prepare", return_value=(self.base, "abc")), patch.object(director, "perform", side_effect=worker), patch.object(director, "render", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertEqual(director.run(self.base, limit=6), 6)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0], 6)
        self.assertTrue(self.db.execute("SELECT 1 FROM lessons WHERE lab='Documentation' AND kind='Database contention'").fetchone())

    def test_interrupted_health(self):
        status = ledger.status(self.db, self.base)
        self.assertEqual(status["health"], "interrupted")
        self.assertFalse(status["active"])

    def test_managed_dashboard_recovers_director_and_keeps_session(self):
        shutdown, recovered = Event(), Event()
        attempts = []
        def run(base, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise sqlite3.OperationalError("database is locked")
            with workspace.exclusive(base):
                kwargs["ready"].set()
                recovered.set()
                shutdown.wait(5)
        args = SimpleNamespace(managed=True, start=True, handover=False, port=0, lan=None)
        with patch.object(director, "run", side_effect=run), patch.object(director, "render"):
            thread = Thread(target=dashboard, args=(self.base, args, shutdown))
            thread.start()
            try:
                self.assertTrue(recovered.wait(5))
                self.assertEqual(len(attempts), 2)
                self.assertTrue((self.base / "dashboard.session").is_file())
                self.assertTrue(self.db.execute("SELECT 1 FROM lessons WHERE lab='Director'").fetchone())
            finally:
                shutdown.set()
                thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertFalse((self.base / "dashboard.session").exists())


    def test_priority_lock_survives_process_boundary_and_releases_on_exit(self):
        # A separate CLI/control process retains its kernel lock only for its
        # lifetime. No persistent flag can permanently stop research.
        path=self.base/"control-admission.lock"
        argv=[sys.executable,"-B","-S","-c",
              "import sys,time; from athena import resilience; "
              "from pathlib import Path; "
              "guard=resilience.admission(Path(sys.argv[1]),priority=True,deadline=time.monotonic()+1); "
              "guard.__enter__(); print('ready',flush=True); time.sleep(30)",str(path)]
        with subprocess.Popen(argv,stdout=subprocess.PIPE,text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),"ready")
                self.db.admission_seconds=.05
                with self.assertRaises(sqlite3.OperationalError):
                    with self.db:
                        self.fail("Research entered while another process held priority")
            finally:
                child.kill()
                child.wait(timeout=2)
        ledger.control(self.db,{"slots":9,"seconds":60})
        self.assertEqual(ledger.settings(self.db)["slots"],9)
        self.assertEqual(self.db.execute("PRAGMA busy_timeout").fetchone()[0],5)

    def test_cli_configure_existing_store_does_not_reinitialize_under_contention(self):
        from athena import __main__ as cli
        with patch.object(workspace,"home",return_value=self.base), \
             patch.object(ledger,"initialize",side_effect=AssertionError("No schema/backfill for an existing control")), \
             patch.object(sys,"argv",["athena","configure","--slots","9","--seconds","60"]):
            cli.main()
        self.assertEqual(ledger.settings(self.db)["slots"],9)
