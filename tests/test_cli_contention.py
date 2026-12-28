"""Manual lifecycle and priority controls must not initialize a live ledger."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from athena import __main__ as cli, ledger, research, resilience, workspace


class CLIContentionTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        self.enterContext(patch.object(workspace, "home", return_value=self.base))
        self.guard = self.enterContext(patch.object(workspace, "guard"))
        ledger.control(self.db, {"mode": "running"})
        job = ledger.claim(self.db, {"LAB-001"})
        ledger.finish(self.db, job, research.investigate(job["lab"], job["number"]))
        self.evidence = self.db.execute("SELECT id,digest FROM trials WHERE state='done'").fetchall()

    def command(self, name, **options):
        with patch.object(cli, "cli", return_value=Namespace(command=name, **options)):
            return cli.main()

    def test_doctor_default_and_explicit_readonly_work_during_held_writer(self):
        # This is the lock that made the old launcher's default doctor fail:
        # WAL readers can enter, but no new BEGIN IMMEDIATE is possible.
        self.assertEqual(self.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        with workspace.exclusive(self.base):
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.execute("UPDATE director SET seconds=59")
                with patch.object(ledger, "initialize", side_effect=AssertionError("live schema write")):
                    for explicit in (False, True):
                        out = StringIO()
                        with redirect_stdout(out):
                            self.command("doctor", read_only=explicit)
                        report = json.loads(out.getvalue())
                        self.assertTrue(report["gitGuard"])
                        self.assertTrue(report["active"])
                        self.assertEqual(report["evidence"], 1)
                self.assertTrue(self.db.in_transaction, "doctor must not release the held writer")
            finally:
                self.db.rollback()
        self.assertEqual(self.guard.call_count, 2)
        self.assertEqual(ledger.settings(self.db)["seconds"], 60)
        self.assertEqual(self.db.execute("SELECT id,digest FROM trials WHERE state='done'").fetchall(), self.evidence)

    def test_doctor_still_rejects_invalid_evidence(self):
        with self.db:
            self.db.execute("UPDATE trials SET digest='invalid' WHERE state='done'")
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            self.command("doctor", read_only=False)

    def test_doctor_fresh_bootstrap_and_explicit_readonly_missing_ledger(self):
        fresh = self.base / "fresh"
        fresh.mkdir()
        with self.assertRaises(sqlite3.Error):
            cli.doctor(fresh, read_only=True)
        self.assertFalse((fresh / "director.db").exists())
        out = StringIO()
        with redirect_stdout(out):
            cli.doctor(fresh)
        self.assertEqual(json.loads(out.getvalue())["evidence"], 0)
        with closing(ledger.connect(fresh)) as db:
            self.assertEqual(ledger.settings(db)["mode"], "stopped")

    def test_mode_controls_get_priority_while_a_writer_is_active(self):
        path = self.base / "control-admission.lock"
        with (workspace.exclusive(self.base), patch.object(cli.signal, "signal"),
              patch.object(ledger, "initialize", side_effect=AssertionError("live schema write")),
              ThreadPoolExecutor(1) as pool):
            for command, expected in (("pause", "paused"), ("resume", "running"), ("stop", "stopped")):
                previous = ledger.settings(self.db)["mode"]
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    # A real in-flight writer holds SQLite. The CLI must gain
                    # exclusive control admission before the writer releases.
                    self.db.execute("UPDATE director SET seconds=60")
                    future = pool.submit(self.command, command)
                    deadline = time.monotonic() + 3
                    while True:
                        try:
                            with resilience.admission(path, priority=False, deadline=time.monotonic()):
                                pass
                        except sqlite3.OperationalError:
                            break
                        self.assertFalse(future.done(), "control exited before acquiring priority")
                        self.assertLess(time.monotonic(), deadline, "priority admission not acquired")
                        time.sleep(.01)
                    with closing(ledger.connect(self.base)) as reader:
                        self.assertEqual(ledger.settings(reader)["mode"], previous)
                    self.assertFalse(future.done())
                finally:
                    self.db.commit()
                future.result(timeout=5)
                self.assertEqual(ledger.settings(self.db)["mode"], expected)
        self.assertEqual(self.db.execute("SELECT id,digest FROM trials WHERE state='done'").fetchall(), self.evidence)
