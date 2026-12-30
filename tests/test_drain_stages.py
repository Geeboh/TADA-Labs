"""Shutdown progress is an advisory snapshot and never permits activation."""
from contextlib import redirect_stdout
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from athena import __main__ as cli, drain, ledger, maintenance


class DrainStages(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "athena-install"))
        self.scope = app["drain"].__globals__
        self.out = self.enterContext(redirect_stdout(StringIO()))
        self.request = "a" * 32
        (self.base / "shutdown").write_text(self.request)

    def test_fresh_snapshot_with_per_lane_metrics_and_completed_timings(self):
        status = self.scope["drain_stages"]
        with drain.session(self.base):
            drain.report(self.base, "director", "draining", trials=0, studies=0, derivations=3)
            drain.report(self.base, "study-1", "commit", batch=8)
            drain.report(self.base, "dashboard", "joining director")
            text = status(self.base, self.request)
            self.assertIn("derivations=3", text)
            self.assertIn("study-1 commit", text)
            self.assertIn("joining director", text)
            self.assertEqual(status(self.base, "f"*32), "")
            drain.clear(self.base, "study-1")
            drain.report(self.base, "director", "final render")
            drain.report(self.base, "dashboard", "joining director")
            text = status(self.base, self.request)
            self.assertNotIn("study-1", text)
            self.assertIn("final render", text)
            with patch.object(time, "monotonic", return_value=time.monotonic()+20):
                self.assertEqual(status(self.base, self.request), "")
        self.assertEqual(status(self.base, self.request), "")
        self.assertIn("study-1/commit", self.out.getvalue())
        self.assertIn("director/final render", self.out.getvalue())

    def test_diagnostics_fail_safe_and_ignore_malformed_or_linked_records(self):
        status = self.scope["drain_stages"]
        path = self.base/"drain.json"
        path.symlink_to(self.base/"shutdown")
        self.assertFalse(status(self.base, self.request))
        path.unlink()
        for value in ("{}", "not json", "x"*33000):
            path.write_text(value)
            self.assertFalse(status(self.base, self.request))
        with drain.session(self.base), patch.object(os, "replace", side_effect=OSError("fixture")):
            drain.report(self.base, "dashboard", "joining director")
        self.assertEqual((self.base/"shutdown").read_text(), self.request)

    def test_native_fallback_reports_each_claim_source_and_zero_without_stale_sqlite(self):
        (self.base/"ledger-backend.json").touch()
        fake = Mock(return_value=Mock(stdout="[0,7,2]"))
        with patch.object(self.scope["subprocess"], "run", fake):
            text = self.scope["drain_status"](self.base)
            self.assertIn("studies=7", text)
            self.assertIn("reviews=2", text)
            compile(fake.call_args.args[0][4], "<claim summary>", "exec")
            fake.return_value.stdout = "[0,0,0]"
            self.assertIn("waiting for dashboard services", self.scope["drain_status"](self.base))
            fake.side_effect = OSError()
            self.assertIn("unavailable", self.scope["drain_status"](self.base))

    def test_drain_waits_for_lock_even_after_zero_workers(self):
        (self.base/"shutdown").unlink()
        lock = self.enterContext((self.base/"dashboard.lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX)
        acknowledged = Event()
        displayed = Event()
        original = self.scope["drain_stages"]
        def observe(*args):
            detail = original(*args)
            if "pending=0" in detail:
                displayed.set()
            return detail
        def respond():
            deadline = time.monotonic()+3
            while not (self.base/"shutdown").exists() and time.monotonic()<deadline:
                time.sleep(.01)
            with drain.session(self.base):
                drain.report(self.base, "director", "final render", pending=0)
                drain.report(self.base, "dashboard", "joining director")
                acknowledged.set()
                displayed.wait(2)
            fcntl.flock(lock, fcntl.LOCK_UN)
        thread = Thread(target=respond)
        thread.start()
        with patch.dict(self.scope, drain_stages=observe, DRAIN_PROGRESS_SECONDS=.1, FOREGROUND_DRAIN_TIMEOUT=4):
            self.scope["drain"](self.base, "127.0.0.1")
        self.assertTrue(acknowledged.is_set())
        thread.join(3)
        self.assertIn("pending=0", self.out.getvalue())
        self.assertIn("Dashboard drained", self.out.getvalue())

    def test_dashboard_skips_remaining_service_checks_when_shutdown_begins(self):
        (self.base/"shutdown").unlink()
        ledger.initialize(self.base).close()
        stop = Event()
        scheduler = Mock(session="test")
        scheduler.tick.side_effect = stop.set
        folder = self.base / "library"
        folder.mkdir(exist_ok=True)
        (folder / "index.html").write_text("previous edition")
        (folder / "register.json").write_text("{}")
        def worker(*args, **kwargs):
            kwargs["ready"].set()
            if not stop.wait(5):
                stop.set()
        options = SimpleNamespace(managed=True, start=True, handover=False, port=0, lan=None)
        with (patch.object(maintenance, "Scheduler", return_value=scheduler),
              patch.object(cli.director, "run", side_effect=worker),
              patch.object(cli.director, "render") as render, drain.session(self.base)):
            cli.dashboard(self.base, options, stop)
        render.assert_not_called()
        scheduler.tick.assert_called_once()
        scheduler.engineering_tick.assert_not_called()
        scheduler.qualification_tick.assert_not_called()
        scheduler.deep_dive_tick.assert_not_called()
        self.assertTrue(scheduler.close.called)

    def test_marker_only_fallback_on_low_space(self):
        marker = self.base / "shutdown"
        marker.unlink()
        with patch.dict(self.scope, record=Mock(side_effect=OSError("low disk"))):
            self.scope["request_shutdown"](self.base)
        self.assertTrue(marker.exists())
        self.assertEqual(marker.read_bytes(), b"")

    def test_update_deferral_preserves_stage_and_sqlstate_without_sensitive_detail(self):
        def failure(base, session, *, progress):
            progress.update(stage="Checking ledger and branches")
            error = RuntimeError("dsn never printed")
            error.sqlstate = "55P03"
            raise sqlite3.OperationalError("database is locked") from error
        with patch.object(maintenance.w, "home", return_value=self.base), patch.object(maintenance, "upgrade", side_effect=failure):
            maintenance.main("fixture")
        state = json.loads((self.base/"updates.json").read_text())
        self.assertIn("Checking ledger and branches", state["result"])
        self.assertIn("SQLSTATE 55P03", state["result"])
        self.assertNotIn("dsn", self.out.getvalue())
