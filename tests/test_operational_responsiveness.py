"""HTTP availability is not scientific readiness, even during blocked reads."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch
import json
import re
import time
import unittest

from athena import ledger, web, workspace
from athena.operations_status import Operations


class OperationalResponsiveness(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.ops=Operations()
        # For the installation-fence test, own the real exclusive lock before
        # starting the HTTP status sampler, which also probes that lock. A
        # nonblocking acquisition racing the sampler is not the scenario.
        self.installation_guard=self.enterContext(ExitStack())
        if self._testMethodName=="test_installation_fences_early_controls_and_keeps_http_available":
            self.installation_guard.enter_context(workspace.exclusive(self.base,"installation"))
        self.http=self.enterContext(web.server(self.base,0,lambda:None,operations=self.ops))
        thread=Thread(target=self.http.serve_forever,args=(.01,),daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(self.http.shutdown)
        _,html=self.get("/")
        token=re.search(r'"X-Athena":"([0-9a-f]{64})"',html)[1]
        self.headers={"Origin":web.url(self.http).rstrip("/"),"X-Athena":token,"Content-Type":"application/json"}

    def get(self,path,change=None):
        c=HTTPConnection(*self.http.server_address,timeout=3)
        try:
            c.request("GET" if change is None else "POST",path,
                      None if change is None else json.dumps(change),
                      {} if change is None else self.headers)
            with c.getresponse() as result:
                raw=result.read().decode()
                return result.status,raw if path=="/" else json.loads(raw)
        finally:
            c.close()

    def eventually(self,condition):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            value=condition()
            if value:
                return value
            time.sleep(.02)
        self.fail("condition did not become true")

    def test_recovery_gates_details_but_not_controls(self):
        self.ops.mark("Verifying archived evidence")
        with patch.object(ledger,"status",side_effect=AssertionError("scientific read during recovery")):
            for path in ("/api/status","/api/history","/api/rules"):
                self.assertEqual(self.get(path)[0],503)
            state=self.eventually(lambda: self.get("/api/operations")[1].get("control_available"))
            self.assertTrue(state)
            self.assertEqual(self.get("/api/operations")[1]["lifecycle"]["stage"],"Verifying archived evidence")
            self.assertEqual(self.get("/api/control",{"mode":"paused"})[0],200)
            self.eventually(lambda: (self.get("/api/operations")[1].get("settings") or {}).get("mode")=="paused")
            self.assertIsNone(self.get("/api/operations")[1]["lifecycle"]["execution"])

    def test_scientific_read_cannot_block_operational_request(self):
        self.ops.mark("Scheduler ready","ready")
        entered,release=Event(),Event()
        original=ledger.status
        def blocked(*args,**kwargs):
            entered.set()
            if not release.wait(3):
                raise RuntimeError("fixture timeout")
            return original(*args,**kwargs)
        with patch.object(ledger,"status",blocked), ThreadPoolExecutor(1) as pool:
            task=pool.submit(self.get,"/api/status")
            try:
                self.assertTrue(entered.wait(2))
                samples=[]
                for _ in range(20):
                    start=time.monotonic()
                    code,data=self.get("/api/operations")
                    samples.append(time.monotonic()-start)
                    self.assertEqual(code,200)
                    self.assertEqual(data["lifecycle"]["state"],"ready")
                    self.assertFalse(task.done())
                self.assertLess(max(samples),.5)
                print("Operational fixture HTTP max ms:",round(max(samples)*1000,2))
            finally:
                release.set()
            self.assertEqual(task.result(3)[0],200)

    def test_installation_fences_early_controls_and_keeps_http_available(self):
        self.ops.mark("Recovering durable receipts")
        try:
            self.eventually(lambda: self.get("/api/operations")[1].get("settings_current"))
            self.assertEqual(self.get("/api/control",{"mode":"stopped"})[0],503)
            state=self.eventually(lambda: (p if (p:=self.get("/api/operations")[1])["settings_current"] and not p["control_available"] else None))
            self.assertEqual(state["lifecycle"]["state"],"starting")
        finally:
            self.installation_guard.close()
        self.eventually(lambda: self.get("/api/operations")[1].get("control_available"))
        self.assertEqual(self.get("/api/control",{"mode":"paused"})[0],200)

    def test_pressure_hysteresis_and_current_worker_sample(self):
        self.ops.mark("Scheduler ready","ready")
        for _ in range(2): self.ops.observe_settings(None)
        self.assertFalse(self.ops.snapshot()["settings_pressure"])
        self.ops.observe_settings(None)
        self.assertTrue(self.ops.snapshot()["settings_pressure"])
        for _ in range(3):
            self.ops.observe_settings(dict(snapshot_stale=False,snapshot_read_seconds=.01))
        self.assertFalse(self.ops.snapshot()["settings_pressure"])
        self.ops.publish({"execution":{"version":1,"workers":[{"cost":2},{"cost":4}]}})
        self.assertEqual(self.ops.snapshot()["execution"]["slots"],6)
        self.ops.mark("Recovering","starting")
        self.assertIsNone(self.ops.snapshot()["execution"])
