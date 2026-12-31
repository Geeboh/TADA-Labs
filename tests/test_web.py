from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event, Thread
import sqlite3
import time
import unittest
from unittest.mock import Mock, patch

from athena import documentation, ledger, resilience, web, workspace


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.start = Mock()
        self.httpd = self.enterContext(web.server(self.base, 0, self.start))
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        self.origin = f"http://127.0.0.1:{self.httpd.server_port}"
        thread = Thread(target=self.httpd.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.httpd.shutdown)
        html = self.request("/").decode()
        self.assertNotIn("/*REPORT_STYLE*/", html)
        self.assertNotIn("__TOKEN__", html)
        instance = json.loads(self.request("/api/status"))["instance"]
        self.assertIn(f'next.instance !== "{instance}"', html)
        token = re.search(r'"X-Athena":"([0-9a-f]{64})"', html)[1]
        self.headers = {"Origin": self.origin, "X-Athena": token, "Content-Type": "application/json"}

    def request(self, path, code=200, body=None, headers=None):
        conn = HTTPConnection(*self.httpd.server_address, timeout=5)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers or {})
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, code, data[:120])
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            if path.startswith("/library/"):
                self.assertIn("sandbox allow-scripts", response.getheader("Content-Security-Policy"))
            if code != 200:
                self.assertIn("error", json.loads(data))
            return data
        finally:
            conn.close()

    def post(self, change, code=200):
        return json.loads(self.request("/api/control", code, json.dumps(change), self.headers))

    def test_science_submission_controls_and_no_ledger_mutation(self):
        from athena import deep_dive
        before=json.loads(self.request("/api/status"))["labs"]
        self.request("/api/science",403,json.dumps({"text":"topology"}),{})
        created=json.loads(self.request("/api/science",200,json.dumps({"text":"topology"}),self.headers))["result"]
        duplicate=json.loads(self.request("/api/science",200,json.dumps({"text":"topology"}),self.headers))["result"]
        self.assertTrue(created["created"])
        self.assertFalse(duplicate["created"])
        self.assertEqual(created["id"],duplicate["id"])
        self.assertEqual(json.loads(self.request("/api/science"))["items"][0]["text"],"topology")
        self.request("/api/science",400,json.dumps({"text":"topology","approve":True}),self.headers)
        with workspace.exclusive(self.base,"installation"):
            self.request("/api/science",503,json.dumps({"text":"blocked"}),self.headers)
        proposal=json.loads(self.request("/api/science",200,json.dumps({"nominate":created["id"]}),self.headers))["result"]
        self.assertEqual(proposal["status"],"Proposed")
        self.assertEqual(len(deep_dive.dashboard(self.base)["active"]),1)
        self.assertEqual(before,json.loads(self.request("/api/status"))["labs"])
        self.start.assert_not_called()

    def test_research_diagram_is_self_contained_and_shares_existing_polls(self):
        from athena import flow_events
        html = self.request("/").decode()
        for asset in ("flow.js", "flow.css", "transfers.js"):
            self.assertNotIn("/*" + asset + "*/", html)
        self.assertIn("const researchCycle =", html)
        self.assertIn("function drawTransfers(", html)
        self.assertIn("@keyframes cycle-current", html)
        self.assertNotIn("<script src=", html)
        with flow_events.recording(self.base):
            flow_events.emit(self.base, "start", {"id": "LAB-001-00001", "lab": "LAB-001", "cost": 2})
            status = json.loads(self.request("/api/status"))
            self.assertTrue(status["motion"]["active"])
            self.assertEqual(status["motion"]["events"][0]["slots"], 2)
            self.assertIn("routes", status["flow"])
            self.assertEqual(status["labs"][0]["busy"], 0)
            self.assertTrue(json.loads(self.request("/api/history"))["flow"]["complete"])

    def test_study_status_separate_from_trial_counts_and_control_health(self):
        from athena import study_overview
        html = self.request("/").decode()
        self.assertLess(html.index('id="studies"'), html.index('id="labs"'))
        self.assertIn('href="/athena#representations"', html)
        self.assertIn('["representations","FRA-01",representationView]', self.request("/athena").decode())
        before = json.loads(self.request("/api/status"))
        studies = json.loads(self.request("/api/studies"))
        self.assertEqual(studies["instance"], before["instance"])
        self.assertEqual(studies["hold"], "Director stopped")
        self.assertEqual(len(studies["atlas"]), 40)
        self.assertEqual(studies["atlas"][0]["topic"], "BIT-02")
        self.assertEqual(studies["next_topic"], "data-journal-isolation")
        self.assertNotIn("arms", studies)
        self.assertEqual(before["labs"], json.loads(self.request("/api/status"))["labs"])
        self.post({"mode": "running"})
        self.assertIn("managed dashboard", json.loads(self.request("/api/studies"))["hold"])
        self.post({"mode": "paused"})
        self.assertEqual(json.loads(self.request("/api/studies"))["hold"], "Director paused")
        with patch.object(study_overview, "overview", side_effect=OSError("private-path")):
            self.assertNotIn(b"private-path", self.request("/api/studies", 503))
            self.assertEqual(json.loads(self.request("/api/status"))["mode"], "paused")

    def test_study_gate_checks_ownership_updates_and_qualification_without_starting_work(self):
        self.post({"mode":"running"})
        scheduler = Mock(session="secret", qualifier=None, child=None)
        with patch.object(workspace, "ROOT", self.base/"versions"/("1"*40)):
            def hold():
                return web._study_hold(self.base, scheduler)
            self.assertIn("session", hold())
            (self.base/"dashboard.session").write_text(scheduler.session)
            self.assertEqual(hold(), "")
            (self.base/"updates.off").touch()
            self.assertIn("updates are off", hold())
            (self.base/"updates.off").unlink()
            scheduler.qualifier = Mock()
            scheduler.qualifier.poll.return_value = None
            self.assertIn("Qualification", hold())
            scheduler.qualifier.poll.return_value = 0
            scheduler.child = Mock()
            scheduler.child.poll.return_value = None
            self.assertIn("update check", hold())
            (self.base/"shutdown").touch()
            self.assertIn("shutting down", hold())
        scheduler.research_tick.assert_not_called()

    def test_live_status_and_controls(self):
        self.assertEqual(json.loads(self.request("/api/status"))["mode"], "stopped")
        self.assertEqual(self.post({"mode": "running"}), {"ok": True})
        self.start.assert_called_once_with()
        with workspace.exclusive(self.base):
            self.post({"mode": "running"})
            self.start.assert_called_once_with()
        self.post({"lab": "LAB-001", "cap": 2, "paused": True})
        self.post({"slots": 4, "seconds": 8})
        self.post({"mode": "paused"})
        self.post({"topic": "Terrain", "level": 2})
        status = json.loads(self.request("/api/status"))
        self.assertIn({"topic": "terrain", "level": 2}, status["interests"])
        self.assertEqual((status["mode"], status["slots"], status["seconds"]), ("paused", 4, 8))
        lab = next(l for l in status["labs"] if l["lab"] == "LAB-001")
        self.assertEqual((lab["mode"], lab["cap"]), ("paused", 2))

    def test_priority_control_drains_existing_writer_before_new_research(self):
        self.post({"slots": 8, "seconds": 60})
        path = self.base/"control-admission.lock"
        entering = [Event() for _ in range(4)]
        admitted = [Event() for _ in entering]
        def competitor(i):
            with closing(ledger.connect(self.base)) as db:
                entering[i].set()
                with db:
                    admitted[i].set()
                    db.execute("BEGIN IMMEDIATE")
                    slots = ledger.settings(db)["slots"]
                    ledger.event(db, "Synthetic competing research commit")
                    return slots
        with closing(ledger.connect(self.base)) as holder, ThreadPoolExecutor(5) as pool:
            holder.execute("BEGIN IMMEDIATE")
            try:
                # Shortened normal retry policy proves this is not a regular
                # research retry. SQLite itself still experiences real BUSY.
                with patch.object(resilience.operating_policy, "delays", return_value=()):
                    control = pool.submit(self.post, {"slots": 9, "seconds": 60})
                    deadline = time.monotonic()+2
                    while True:
                        try:
                            with resilience.admission(path, priority=False, deadline=time.monotonic()):
                                pass
                        except sqlite3.OperationalError:
                            break
                        self.assertLess(time.monotonic(), deadline, "Priority admission was not acquired")
                        time.sleep(.01)
                    peers = [pool.submit(competitor,i) for i in range(len(entering))]
                    self.assertTrue(all(e.wait(1) for e in entering))
                    time.sleep(.6)  # longer than the shortened ordinary SQL budget
                    self.assertFalse(any(e.is_set() for e in admitted))
                    self.assertFalse(control.done())
                    # WAL readers remain live while the pending control waits.
                    self.assertEqual(json.loads(self.request("/api/status"))["slots"], 8)
                    holder.commit()
                    self.assertEqual(control.result(timeout=3), {"ok": True})
                    self.assertEqual([job.result(timeout=3) for job in peers], [9]*4)
            finally:
                holder.rollback()
        self.assertEqual(json.loads(self.request("/api/status"))["slots"], 9)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE message=?", ("Synthetic competing research commit",)).fetchone()[0],4)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_busy_control_reports_failure_without_late_commit_and_recovers(self):
        self.post({"slots": 8, "seconds": 60})
        with closing(sqlite3.connect(self.base/"director.db")) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            try:
                with patch.object(resilience, "CONTROL_SECONDS", .12):
                    reply=self.post({"slots": 9, "seconds": 60},503)
                self.assertIn("Change not saved",reply["error"])
                self.assertEqual(json.loads(self.request("/api/status"))["slots"],8)
                self.assertTrue(list(self.base.glob("engineering-trace-*.json")))
            finally:
                blocker.rollback()
        self.assertEqual(json.loads(self.request("/api/status"))["slots"],8)
        with closing(ledger.connect(self.base)) as db, db:
            # Simulate a previously persisted incident (the held database
            # prevented the first failed request logging this one).
            from athena import reflection
            reflection.operational(db,"Dashboard controls","Fixture","Database contention")
        self.post({"slots": 9,"seconds":60})
        self.assertEqual(json.loads(self.request("/api/status"))["slots"],9)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.execute("SELECT status FROM lessons WHERE lab='Dashboard controls'").fetchone()[0],"recovered")

    def test_start_failure_truthfully_reports_committed_mode(self):
        self.start.side_effect=RuntimeError("synthetic start failure")
        result=self.post({"mode":"running"},503)
        self.assertIn("Running mode saved",result["error"])
        self.assertEqual(json.loads(self.request("/api/status"))["mode"],"running")
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.execute("SELECT 1 FROM lessons WHERE lab='Dashboard director start'").fetchone())

    def test_origin_authentication_and_limits(self):
        body = b'{"mode":"running"}'
        for override in ({"Host": "example.org"}, {"Origin": "null"}, {"Origin": "http://localhost"},
                         {"X-Athena": "no"}, {"Origin": ""}):
            self.request("/api/control", 403, body, self.headers | override)
        self.request("/api/status", 403, headers={"Host": "example.org"})
        self.request("/", 403, headers={"Origin": "http://example.org"})
        self.request("/api/control", 403, body, {"X-Athena": self.headers["X-Athena"]})
        self.request("/api/control", 415, body, self.headers | {"Content-Type": "text/plain"})
        self.request("/api/control", 413, body.ljust(2049), self.headers)
        self.request("/api/control", 400, b"bad json", self.headers)
        self.request("/api/control", 404)
        self.request("/api/status", 404, body, self.headers)
        self.post({"slots": 0, "seconds": 2}, 400)
        self.post(["start"], 400)
        self.start.assert_not_called()
        self.assertEqual(json.loads(self.request("/api/status"))["mode"], "stopped")

    def test_only_generated_regular_files(self):
        folder = self.base / "library"
        folder.mkdir()
        name = documentation.page("LAB-001", "Test?", "trial").split("#")[0]
        for path, data in {**documentation.build([]), name: b"trial"}.items():
            (folder / path).write_bytes(data)
            self.assertEqual(self.request("/library/" + path), data)
        (folder / "notes.html").write_text("private")
        for path in ("notes.html", "../director.db", "%2e%2e/director.db", "q-x.html", ""):
            self.request("/library/" + path, 404)
        target = folder / name
        target.unlink()
        target.symlink_to(self.base / "director.db")
        self.request("/library/" + name, 404)
        target.unlink()
        os.mkfifo(target)
        self.request("/library/" + name, 404)
        folder.rename(self.base / "saved")
        folder.symlink_to(self.base / "saved")
        self.request("/library/index.html", 404)
