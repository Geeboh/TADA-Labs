"""Private instrumentation and repair triage on isolated ledgers."""
from concurrent.futures import Future
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.request import build_opener, ProxyHandler

from athena import improvement, instrument, intelligence as ai, ledger, pages, reflection, web, workspace


class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def issue(self, at, dept="Extraction", kind="Department error", resolved=None):
        with self.db:
            self.db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,?,?)", (
                at,dept,"",kind,"Recheck", "recovered" if resolved else "open",resolved))

    def test_repeat_after_recovery_outweighs_fresh_one_off_and_precedes_backlog(self):
        now = time.time()
        self.issue(now-200, resolved=now-190)
        self.issue(now-110, resolved=now-104)
        self.issue(now-5)
        self.issue(now-2, "Director")
        with self.db:
            for i in range(175):
                self.db.execute("INSERT INTO trials(id,lab,number,state) VALUES(?,'LAB-001',?,?)",
                                ("fixture-"+str(i),500+i,"done" if i<100 else "queued"))
        ranked = reflection.priorities(self.db)
        self.assertEqual((ranked[0]["lab"],ranked[0]["returns"]), ("Extraction",2))
        run = improvement.due(self.db)
        self.assertTrue(run)
        improvement.assess(self.db,run,"rev")
        trigger, evidence = self.db.execute("SELECT trigger,evidence FROM improvements").fetchone()
        self.assertIn("Repair priority",trigger)
        self.assertEqual(json.loads(evidence)["repair"]["lab"],"Extraction")
        self.assertTrue(improvement.due(self.db))
        self.assertEqual(self.db.execute("SELECT lab FROM repair_reviews WHERE run=2").fetchone()[0],"Director")

    def test_burst_is_one_episode_cooldown_and_recheck(self):
        now = time.time()
        for i in range(30):
            self.issue(now-100+i,"Director")
        issue = reflection.priorities(self.db)[0]
        self.assertEqual((issue["episodes"],issue["occurrences"]), (1,30))
        improvement.assess(self.db, improvement.due(self.db),"rev")
        self.issue(now-70,"Director")
        self.assertIsNone(improvement.due(self.db))
        self.issue(now-1,"Director")
        self.assertTrue(improvement.due(self.db))
        self.assertEqual(reflection.priorities(self.db)[0]["episodes"],2)
        improvement.assess(self.db, 2, "rev")
        self.assertIsNone(improvement.due(self.db))
        with self.db:
            self.db.execute("UPDATE repair_reviews SET time=time-3601")
        self.assertTrue(improvement.due(self.db))

    def test_uninterrupted_failure_escalates_even_without_new_episode(self):
        now = time.time()
        for i in range(35):
            self.issue(now-340+10*i)
        issue = reflection.priorities(self.db)[0]
        self.assertEqual(issue["episodes"],1)
        self.assertGreaterEqual(issue["score"],55)
        self.assertTrue(improvement.due(self.db))
        self.assertIn("Repair priority",self.db.execute("SELECT trigger FROM improvements").fetchone()[0])

    def test_resolve_only_matching_earlier_failure(self):
        now = time.time()
        self.issue(now-90)
        self.issue(now)
        self.issue(now-95,"Director")
        self.issue(now-130,"Extraction","Timeout")
        reflection.resolve(self.db,{"Extraction":now-50})
        self.assertEqual(reflection.report(self.db)["recovered"],1)
        self.assertEqual(reflection.report(self.db)["open"],3)
        self.assertEqual(reflection.priorities(self.db)[0]["returns"],1)

    def test_publication_deferred_enters_repair_history_without_remote_data(self):
        with patch.object(pages,"send",side_effect=RuntimeError("private details")):
            self.assertFalse(pages.refresh(self.base))
        health = ai.dashboard(self.base)["health"]
        self.assertEqual(health["repairs"][0]["lab"],"Publication")
        self.assertNotIn("private details",json.dumps(health))
        with patch.object(pages,"send",return_value=("0"*40,False)):
            self.assertTrue(pages.refresh(self.base))
        self.assertEqual(reflection.report(self.db,"Publication")["recovered"],1)

    def test_dead_end_requires_empty_observations_and_revival_survives_restart(self):
        d = dict(lab="LAB-001",done=2,terminal="last",failed=0,running=0,queued=0,
                 enabled=True,blocked=False,paused=True)
        history = dict(labs=[dict(lab=d["lab"])],totals={},directions=[d])
        start = ai.directions(history,{},0,0)
        d["paused"] = False
        for stamp in (500,559):
            start = ai.directions(history,start,stamp,0)
            self.assertEqual(history["totals"]["dead_ends"],0)
        saved = ai.directions(history,start,560,0)
        later = ai.directions(history,json.loads(json.dumps(saved)),790,1)
        self.assertEqual(history["totals"]["dead_ends"],1)
        self.assertEqual(history["closures"][0]["kind"],"Reconsidered")
        d["done"] += 1
        ai.directions(history,later,900,1)
        self.assertEqual(history["totals"]["revived"],1)

    def test_pinned_fresh_scan_only_and_pause_invalidates_inflight(self):
        before = self.db.total_changes
        scan = ai._run(self.base,None,None)
        self.assertEqual(self.db.total_changes,before)
        with closing(ai.readonly(self.base)) as db, self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM trials")
        observer = ai.Observer(self.base)
        observer.mode = "running"
        observer.prepared = (self.base,"revision")
        task = Future()
        task.pin,task.generation = None,0
        task.set_result(scan)
        observer.accept(task)
        self.assertIsNone(observer.plan)
        task.pin = "revision"
        observer.accept(task)
        self.assertIsNotNone(observer.plan)
        observer.tick(None,"paused")
        observer.tick(None,"running")
        observer.accept(task)
        self.assertIsNone(observer.plan)
        with patch.object(workspace,"check_tree",return_value="changed"), self.assertRaises(ValueError):
            ai._run(self.base,self.base,"revision")
        stop = Event()
        stop.set()
        with self.assertRaises(InterruptedError):
            ai._run(self.base,None,None,stop)

    def test_telemetry_pressure_and_private_http_readout(self):
        observer = ai.Observer(self.base)
        observer.metrics,observer.last = ai._metrics(self.base),time.monotonic()-10
        instrument.drain()
        instrument.emit("claim",.01,busy=True,retries=1,sql=True)
        observer.sample()
        self.assertEqual(observer.period,2*ai.PERIOD)
        observer.sample()
        self.assertEqual(observer.period,ai.PERIOD)
        ledger.control(self.db,{"mode":"running"})
        self.assertTrue(ledger.claim(self.db,{"LAB-001"}))
        with self.db:
            self.db.execute("UPDATE trials SET review_note='private reviewer'")
            self.db.execute("UPDATE labs SET blocked='private directory'")
        with web.server(self.base,0,lambda:None) as server:
            worker = Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                opener = build_opener(ProxyHandler({}))
                with opener.open(web.url(server)+"athena",timeout=5) as page:
                    content = page.read()
                    self.assertIn(b"ATHENA-META",content)
                    self.assertNotIn(b"/*REPORT_STYLE*/",content)
                with opener.open(web.url(server)+"api/athena",timeout=5) as response:
                    data = json.load(response)
            finally:
                server.shutdown()
                worker.join(3)
        self.assertNotIn("private reviewer",json.dumps(data))
        self.assertNotIn("private directory",json.dumps(data))
        self.assertEqual(data["health"]["state"],"Interrupted")
        self.assertEqual([data["health"][k] for k in ("outstanding","busy","workers")],[1,0,0])
        self.assertEqual(data["telemetry"]["daily"][-1]["retries"],1)
        self.assertIsNone(data["generated"])
        with workspace.exclusive(self.base):
            self.assertEqual(ai.dashboard(self.base)["health"]["state"],"Running")
