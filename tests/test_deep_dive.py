"""Approval, exact resource policy, crash-safe single consumption and archive."""
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch

from athena import deep_dive as d, ledger, maintenance, web, workspace


class DeepDive(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.now=time.time()
        self.topic=dict(lab="LAB-001",question="Do structural conditions change the relationship?",
                        done=100,positive=30,negative=40,findings=2,example="LAB-001-00001",
                        dormant=False,exhausted=False)
        self.snapshot=dict(generated=self.now,history=dict(topics=[self.topic]))
        d.refresh(self.base,self.snapshot,self.now)
        self.item=d.dashboard(self.base)["active"][0]

    def change(self,action,item=None,**extra):
        row=item or self.item
        return d.control(self.base,dict(id=row["id"],revision=row["revision"],action=action,**extra),self.now)

    def test_proposals_manual_preserves_other_values_reset_and_denial(self):
        self.assertEqual(self.item["status"],"Proposed")
        self.assertEqual(self.item["mode"],"auto")
        with patch.object(d,"conduct") as call, patch.object(d,"live",return_value=True):
            d.work(self.base,"session")
            call.assert_not_called()
        settings=dict(self.item["settings"],cost=.2)
        self.assertEqual(settings["model"],self.item["settings"]["model"])
        updated=self.change("save",settings=settings,mode="manual")
        self.assertEqual(updated["settings"],settings)
        self.topic["done"]+=10
        d.refresh(self.base,dict(self.snapshot,generated=self.now+1),self.now+1)
        current=d.dashboard(self.base)["active"][0]
        self.assertEqual(current["settings"],settings)
        reset=self.change("reset",current)
        self.assertEqual(reset["mode"],"auto")
        self.assertEqual(reset["settings"],reset["defaults"])
        denied=self.change("deny",reset)
        self.assertEqual(denied["status"],"Denied")
        d.refresh(self.base,dict(self.snapshot,generated=self.now+2),self.now+2)
        self.assertFalse(d.dashboard(self.base)["active"])
        self.assertEqual(d.dashboard(self.base)["archive"][0]["status"],"Denied")

    def test_cross_lab_opportunities_and_scheduler_independence(self):
        t1=dict(self.topic,positive=85,negative=5)
        t2=dict(self.topic,lab="LAB-002",positive=5,negative=85)
        candidates=d.proposals(dict(history=dict(topics=[t1,t2])))
        self.assertEqual(candidates[0]["scope"]["labs"],["LAB-001","LAB-002"])
        scheduler=maintenance.Scheduler(self.base)
        with patch.object(d,"live",return_value=True),patch.object(maintenance.subprocess,"Popen") as spawn:
            scheduler.storage=spawn.return_value
            scheduler.storage.poll.return_value=None
            scheduler.deep_dive_tick()
            self.assertEqual(spawn.call_args.args[0][-2:],["athena.deep_dive",scheduler.session])
            scheduler.deep_dive_tick()
            spawn.assert_called_once()

    def test_approval_immutable_once_only_explicit_model_and_ceiling(self):
        settings=self.item["settings"]
        with self.assertRaises(ValueError):
            self.change("approve",settings=dict(settings,model=d.MODELS[1],max_model=d.MODELS[0]),mode="manual")
        with self.assertRaises(ValueError):
            self.change("approve",settings=dict(settings,cost=float("inf")),mode="manual")
        approved=self.change("approve",settings=settings,mode="auto")
        self.assertEqual(approved["approval"]["settings"],settings)
        with self.assertRaises(ValueError):
            self.change("approve",settings=settings,mode="auto")
        with patch.object(d,"conduct",return_value="Proposed falsification test") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"session",self.now)
            d.work(self.base,"session",self.now)
            call.assert_called_once()
            self.assertEqual(call.call_args.args[:3],(self.base,approved["approval"],"session"))
        archived=d.dashboard(self.base)["archive"][0]
        self.assertEqual(archived["status"],"Completed")
        self.assertTrue(archived["has_report"])
        self.assertNotIn("report",archived)
        self.assertEqual(d.report(self.base,archived["id"])["report"],"Proposed falsification test")

    def test_interrupted_and_denied_requests_are_never_reissued(self):
        approved=self.change("approve",settings=self.item["settings"],mode="auto")
        with patch.object(d,"conduct",side_effect=KeyboardInterrupt),patch.object(d,"live",return_value=True):
            with self.assertRaises(KeyboardInterrupt):
                d.work(self.base,"session",self.now)
        with patch.object(d,"conduct") as call,patch.object(d,"live",return_value=True):
            d.work(self.base,"next",self.now+1)
            call.assert_not_called()
        self.assertEqual(d.dashboard(self.base)["archive"][0]["status"],"Interrupted")

    def test_archive_obsolete_only_after_fresh_snapshot(self):
        empty=dict(generated=self.now+1,history=dict(topics=[]))
        d.refresh(self.base,empty,self.now+2)
        self.assertTrue(d.dashboard(self.base)["active"])
        d.refresh(self.base,dict(empty,generated=self.now+d.TTL+1),self.now+d.TTL+1)
        self.assertEqual(d.dashboard(self.base)["archive"][0]["status"],"Obsolete")

    def test_catalog_exact_model_time_and_budget_no_tools_or_fallback(self):
        approved=self.change("approve",settings=self.item["settings"],mode="auto")
        model=self.item["settings"]["model"]
        provider,identity=model.split("/",1)
        catalog=json.dumps({"models":[{"provider":provider,"id":identity}]})
        policies=[]
        def fake(argv,cwd,seconds,prompt,lock):
            policies.append(json.loads(Path(argv[argv.index("--config")+1]).read_text()))
            return catalog if argv[1]=="models" else "Bounded hypothesis"
        with patch.object(d,"_guarded_run",side_effect=fake) as run,patch.object(d,"_summaries",return_value=[]),patch.object(d,"live",return_value=True):
            with workspace.exclusive(self.base,"test-guard") as lock:
                self.assertEqual(d.conduct(self.base,approved["approval"],"test",lock),"Bounded hypothesis")
            args,_,seconds,_,_=run.call_args.args
            self.assertIn("--no-tools",args)
            self.assertIn("--no-session",args)
            self.assertIn("--no-prewalk",args)
            self.assertEqual(args[args.index("--model")+1],model)
            self.assertEqual(args[args.index("--max-cost")+1],str(self.item["settings"]["cost"]))
            self.assertLessEqual(seconds,self.item["settings"]["seconds"])
        self.assertFalse(policies[-1]["advisor"]["enabled"])
        self.assertFalse(policies[-1]["retry"]["enabled"])
        self.assertFalse(policies[-1]["retry"]["modelFallback"])
        with patch.object(d,"_guarded_run",return_value='{"models":[]}') as run:
            with workspace.exclusive(self.base,"test-guard") as lock, self.assertRaises(ValueError):
                d.conduct(self.base,approved["approval"],"test",lock)
            run.assert_called_once()
        with self.assertRaises(ValueError):
            d._catalog(json.dumps({"models":[{"provider":"gateway","id":model}]}),model)
        with patch.object(d,"_guarded_run",return_value=catalog) as run,patch.object(d,"_summaries",return_value=[]),patch.object(d,"live",return_value=False):
            with workspace.exclusive(self.base,"test-guard") as lock, self.assertRaises(RuntimeError):
                d.conduct(self.base,approved["approval"],"test",lock)
            run.assert_called_once()

    def test_guard_returns_bounded_success_and_rejects_failure(self):
        with workspace.exclusive(self.base,"test-guard") as lock:
            self.assertEqual(d._guarded_run([sys.executable,"-c","print('ok')"],self.base,2,"",lock),"ok")
            for code,seconds in (("raise SystemExit(2)",2),("print('x'*65537)",2),("import time;time.sleep(30)",.2)):
                with self.subTest(code=code),self.assertRaises(RuntimeError):
                    d._guarded_run([sys.executable,"-c",code],self.base,seconds,"",lock)

    def test_guard_survives_worker_kill_and_owns_lock_until_child_reaped(self):
        marker=self.base/"pid"
        code="import os,time,pathlib,sys;pathlib.Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)"
        worker="""import sys
from pathlib import Path
from athena import deep_dive as d, workspace as w
base=Path(sys.argv[1])
with w.exclusive(base,"deep-dive-worker") as lock:
    d._guarded_run([sys.executable,"-c",sys.argv[2],str(base/"pid")],base,1.5,"",lock)
"""
        child=subprocess.Popen([sys.executable,"-B","-S","-c",worker,str(self.base),code],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+3
            while not marker.exists() and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists())
            pid=int(marker.read_text())
            child.kill()
            child.wait(2)
            with self.assertRaises(RuntimeError):
                with workspace.exclusive(self.base,"deep-dive-worker"):
                    pass
            until=time.monotonic()+4
            while True:
                try:
                    with workspace.exclusive(self.base,"deep-dive-worker"):
                        break
                except RuntimeError:
                    if time.monotonic()>until:raise
                    time.sleep(.025)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid,0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_http_approval_same_origin_no_change_to_scientific_ledger(self):
        with closing(ledger.initialize(self.base)) as db:
            before=db.execute("SELECT count(*) FROM trials").fetchone()
        server=self.enterContext(web.server(self.base,0,lambda:None))
        task=Thread(target=server.serve_forever,daemon=True)
        task.start()
        self.addCleanup(task.join,2)
        self.addCleanup(server.shutdown)
        def request(path,body=None,headers=None):
            conn=HTTPConnection(*server.server_address,timeout=5)
            try:
                conn.request("POST" if body else "GET",path,body,headers or {})
                response=conn.getresponse()
                return response.status,response.read()
            finally:
                conn.close()
        code,page=request("/athena")
        self.assertEqual(code,200)
        self.assertIn(b"Research Decision Centre",page)
        code,raw=request("/api/deep-dives/"+self.item["id"]+"/decision")
        self.assertEqual(code,200)
        proposal=json.loads(raw)
        self.assertEqual(proposal["briefing"]["technical"]["scope"],self.item["scope"])
        self.assertEqual(proposal["history"][0]["action"],"Proposal created")
        token=re.search(rb'"X-Athena":"([0-9a-f]{64})"',page)[1].decode()
        body=json.dumps(dict(id=self.item["id"],revision=self.item["revision"],action="approve",
                             mode="auto",settings=self.item["settings"]))
        headers={"Origin":web.url(server).rstrip("/"),"X-Athena":token,"Content-Type":"application/json"}
        self.assertEqual(request("/api/deep-dives",body,headers|{"Origin":"http://example.org"})[0],403)
        self.assertEqual(request("/api/deep-dives",body,headers)[0],200)
        self.assertEqual(request("/api/deep-dives",body,headers)[0],400)
        self.assertEqual(request("/api/deep-dives/"+self.item["id"])[0],404)
        with patch.object(d,"conduct",return_value="A new test"),patch.object(d,"live",return_value=True):
            d.work(self.base,"session")
        code,result=request("/api/deep-dives/"+self.item["id"])
        self.assertEqual((code,json.loads(result)["report"]),(200,"A new test"))
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM trials").fetchone(),before)


if __name__=="__main__":
    unittest.main()
