"""Real ledger, controlled admissions and a round trip through a guarded probe."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
import time
import unittest
from unittest.mock import patch

from athena import director, dispatch, ledger, next_phase as phase, research, research_worker
from athena import timed_studies, work_queue as queue, workspace


class Unified(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        ledger.control(self.db,{"slots":48,"seconds":60})
        self.coordinator = self.enterContext(dispatch.Research(self.base,"fixture"))
        self.enterContext(patch.object(phase.q,"live",return_value=True))
        self.enterContext(patch.object(dispatch,"capacity",return_value=(64,64,True)))

    def test_mixed_atomic_budget_and_control_limits(self):
        self.coordinator.recover(self.db)
        trial = ledger.claim(self.db,{"FRA-01"})
        jobs = queue.claim(self.db,64,{})
        self.assertEqual(len(jobs)+trial["cost"],48)
        self.assertIsNone(ledger.claim(self.db,{"LAB-001"}))
        snap = ledger.status(self.db,self.base)
        r = snap["research"]
        self.assertEqual(r["peak"],48)
        self.assertEqual(len(r["topics"]),len(phase.TOPICS))
        self.assertEqual(r["atlas_running"]+r["atlas_queued"],40)
        self.assertEqual(r["slots"]+sum(l["cost"] for l in snap["labs"]),48)
        self.assertFalse(any(j["owner"] for j in jobs))
        ledger.control(self.db,{"slots":1,"seconds":30})
        queue.finish(self.db,jobs[0],None,"Interrupted",[],retry=True,failed=True)
        self.assertFalse(queue.claim(self.db,64,{}))
        self.assertIsNone(ledger.claim(self.db,{"LAB-001"}))
        ledger.control(self.db,{"mode":"paused"})
        self.coordinator.recover(self.db)
        self.assertFalse(queue.claim(self.db,1,{}))
        self.assertFalse(queue.occupied(self.db))

    def test_shared_director_pool_fills_progress_and_drains(self):
        # Block the workers so all 48 must have entered the same executor.
        stop,release,filled = Event(),Event(),Event()
        seen = set()
        def observe(job):
            seen.add(job["id"])
            if len(seen)==48:
                filled.set()
            if not release.wait(15):
                raise RuntimeError("test deadline")

        def lab(tree,job,engine):
            observe(job)
            return research.investigate(job["lab"],job["number"])

        def compare(base,job,lock,progress):
            progress(1)
            observe(job)
            raise RuntimeError("deliberate interruption")

        def prepare(base,db,prepared,pending,setup):
            prepared.update({lab:base for lab in ledger.LABS})

        with (patch.object(director,"prepare_ready",prepare),
              patch.object(director,"perform",lab),
              patch.object(research_worker,"perform",compare),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.pages,"due",return_value=False),
              ThreadPoolExecutor(1) as pool):
            running = pool.submit(director.run,self.base,continuous=True,shutdown=stop,session="fixture")
            try:
                self.assertTrue(filled.wait(10))
                deadline = time.monotonic()+4
                while time.monotonic()<deadline:
                    r = queue.summary(self.db)
                    if all(job["step"]==1 for job in r["active"]):
                        break
                    time.sleep(.03)
                self.assertTrue(all(job["step"]==1 for job in r["active"]))
                self.assertEqual(r["peak"],48)
                self.assertTrue(0<r["slots"]<48)
                self.assertEqual(r["running"]+self.db.execute(
                    "SELECT count(*) FROM trials WHERE state='running'").fetchone()[0],48)
                ledger.control(self.db,{"mode":"paused"})
            finally:
                stop.set()
                release.set()
                running.result(timeout=20)
        self.assertEqual(len(seen),48)
        self.assertFalse(queue.occupied(self.db))
        self.assertEqual(ledger.settings(self.db)["mode"],"stopped")

    def test_restart_recovers_verified_negative_result_and_deduplicates(self):
        self.coordinator.recover(self.db)
        with self.db:
            self.db.execute("DELETE FROM research_jobs WHERE topic!='CON-02'")
        job, = queue.claim(self.db,1,{})
        with workspace.exclusive(self.base,"qualification-study") as lock:
            row = research_worker.perform(self.base,job,lock,lambda step:None)
        self.assertLess(row["decision"]["gain"],0)
        self.coordinator.recover(self.db)
        results = queue.summary(self.db)
        self.assertEqual(results["followups"],5)
        self.assertEqual(results["done"],1)
        self.assertEqual(results["recent"][0]["report"],row["id"])
        self.assertEqual(results["recent"][0]["values"],[a["cost"]["Bs"] for a in row["arms"][:2]])
        values,reason,children = queue.outcome(job,row)
        with self.assertRaises(ValueError):
            queue.finish(self.db,job,values,reason,children)
        with self.db:
            for params in children:
                queue.add(self.db,job["topic"],params,job)
        self.assertEqual(queue.summary(self.db)["followups"],5)
        self.assertEqual(self.db.execute("SELECT count(*) FROM research_jobs WHERE parent=?",
                                        (job["id"],)).fetchone()[0],5)
        with self.db:
            self.db.execute("UPDATE research_jobs SET finished=1 WHERE id=?",(job["id"],))
        queue.refresh(self.db)
        self.assertEqual(queue.summary(self.db)["done"],0)
        self.assertEqual(queue.summary(self.db)["followups"],5)

    def test_pause_applies_to_all_fra_questions_and_cohort_gate(self):
        self.coordinator.recover(self.db)
        ledger.control(self.db,{"lab":"FRA-01","cap":4,"paused":True})
        jobs = queue.claim(self.db,64,{})
        self.assertTrue(jobs)
        self.assertFalse(any(job["atlas"] for job in jobs))
        self.assertEqual(queue.summary(self.db)["atlas_queued"],40)
        self.coordinator.recover(self.db)
        running = {}
        with workspace.exclusive(self.base,"qualification-study"):
            self.coordinator.fill(self.db,None,running,48)
            self.assertIn("qualification",self.coordinator.hold)
        self.assertFalse(running)
        with patch.object(dispatch,"capacity",return_value=(0,0,False)):
            self.coordinator.fill(self.db,None,running,48)
            self.assertIn("memory",self.coordinator.hold)
        self.assertFalse(queue.occupied(self.db))

    def test_due_timing_work_cannot_overlap_comparisons(self):
        self.coordinator.recover(self.db)
        running = {}
        class Held:
            def submit(self,*args):
                return Future()
        self.coordinator.WAVE = 1
        with patch.object(dispatch.storage,"sprint_resources"):
            self.coordinator.fill(self.db,Held(),running,2)
            self.assertEqual([j["kind"] for j in running.values()],["phase","phase"])
            self.coordinator.fill(self.db,Held(),running,3)
            self.assertEqual(len(running),2)
            for future,job in running.items():
                future.set_result(None)
                self.coordinator.complete(self.db,job,future)
            running.clear()
            self.coordinator.flush(self.db,running)
            self.coordinator.fill(self.db,Held(),running,48)
            self.coordinator.fill(self.db,Held(),running,48)
            self.assertEqual([j["kind"] for j in running.values()],["storage"])
            self.assertEqual(queue.occupied(self.db),1)
            with self.assertRaises(RuntimeError),workspace.exclusive(self.base,"qualification-study"):
                pass

    def test_timing_report_round_trip_checks_identity_and_resumes_next_topic(self):
        self.coordinator.recover(self.db)
        timed_studies.enqueue(self.db,self.base)
        job, = queue.claim(self.db,1,{},kind="storage")
        self.assertEqual(job["topic"],"writers")
        module = timed_studies.storage

        def arm(root,topic,tag,lock):
            return dict(digest="same",synchronous=2,journal_mode="wal",writer_seconds=1,
                        elapsed=2 if tag=="A" else 1)
        with (workspace.exclusive(self.base,"qualification-study") as lock,
              patch.object(module,"sprint_resources"),patch.object(module,"sprint_probe",arm)):
            module.run(self.base,"fixture",lock,request=job)
        self.assertIsNone(timed_studies.recover(self.base,dict(job,id="wrong")))
        self.coordinator.recover(self.db)
        receipt = queue.summary(self.db)["recent"][0]
        self.assertEqual(receipt["values"],[2,1])
        self.assertEqual(receipt["state"],"done")
        timed_studies.enqueue(self.db,self.base)
        second, = queue.claim(self.db,1,{},kind="storage")
        self.assertEqual(second["topic"],"batch")

    def test_heavy_trial_reserves_the_draining_pool_before_refill(self):
        ledger.control(self.db,{"slots":2,"seconds":60})
        with self.db:
            self.db.execute("UPDATE trials SET weight=2 WHERE lab='FRA-01'")
        stop,release,prepared_once = Event(),Event(),Event()
        entrants, gate = [], Lock()

        def prepare(base,db,prepared,pending,setup):
            if prepared_once.is_set():
                prepared["FRA-01"] = base
            prepared_once.set()

        def compare(base,job,lock,progress):
            with gate:
                entrants.append(job["id"])
                second = len(entrants)==2
            if second:
                release.wait(12)
            return None

        def lab(tree,job,engine):
            stop.set()
            return research.investigate(job["lab"],job["number"])

        with (patch.object(director,"prepare_ready",prepare),patch.object(director,"perform",lab),
              patch.object(research_worker,"perform",compare),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.pages,"due",return_value=False),
              ThreadPoolExecutor(1) as pool):
            running = pool.submit(director.run,self.base,continuous=True,shutdown=stop,session="fixture")
            try:
                deadline=time.monotonic()+6
                while time.monotonic()<deadline:
                    if "Reserving 2" in queue.summary(self.db,details=False).get("hold",""):
                        break
                    time.sleep(.02)
                self.assertIn("Reserving 2",queue.summary(self.db,details=False)["hold"])
                self.assertEqual(len(entrants),2)
                release.set()
                self.assertTrue(stop.wait(6))
            finally:
                release.set()
                stop.set()
                running.result(timeout=15)
        self.assertEqual(len(entrants),2)
        self.assertEqual(self.db.execute("SELECT allocated FROM trials WHERE state='done'").fetchone()[0],2)

    def test_submission_failure_drains_then_recovers_unassigned_claims(self):
        def reject(self,fn,*args,**kwargs):
            if fn in (research_worker.perform,director.result_journal.perform_study):
                raise RuntimeError("simulated thread limit")
            return original(self,fn,*args,**kwargs)
        original = ThreadPoolExecutor.submit
        # The fixture promises 48 slots. Provide the matching synthetic disk
        # reserve instead of relying on the CI runner's /tmp free space.
        from collections import namedtuple
        Disk=namedtuple("Disk","total used free")
        with (patch.object(director.shutil,"disk_usage",return_value=Disk(20<<30,1<<30,19<<30)),
              patch.object(ThreadPoolExecutor,"submit",reject),patch.object(director,"prepare_ready"),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.pages,"due",return_value=False)):
            with self.assertRaises(dispatch.SubmissionError):
                director.run(self.base,continuous=True,session="fixture")
        self.assertEqual(queue.occupied(self.db),48)
        self.coordinator.recover(self.db)
        self.assertEqual(queue.occupied(self.db),0)
        self.assertEqual(queue.summary(self.db)["failed"],0)
        self.assertEqual(len(queue.claim(self.db,48,{})),48)

    def test_timed_command_failure_is_bounded_and_reopens_when_still_due(self):
        self.coordinator.recover(self.db)
        for attempt in range(queue.ATTEMPTS):
            timed_studies.enqueue(self.db,self.base)
            job, = queue.claim(self.db,1,{},kind="storage")
            queue.finish(self.db,job,None,"No report",[],failed=True,retry=True)
        timed_studies.enqueue(self.db,self.base)
        self.assertEqual(queue.claim(self.db,1,{},kind="storage"),[])
        with self.db:
            self.db.execute("UPDATE research_jobs SET finished=1 WHERE kind='storage'")
        timed_studies.enqueue(self.db,self.base)
        retried, = queue.claim(self.db,1,{},kind="storage")
        self.assertEqual(retried["id"],job["id"])
        self.assertEqual(retried["attempts"],1)

    def test_failed_retries_are_bounded_and_stale_progress_is_ignored(self):
        with self.db:
            queue.add(self.db,"BIT-11",{})
        for attempt in range(queue.ATTEMPTS):
            job, = queue.claim(self.db,1,{})
            self.assertEqual(job["attempts"],attempt+1)
            queue.progress(self.db,[(4,job["id"],job["stamp"]-1)],"")
            self.assertEqual(queue.running(self.db)[0]["step"],0)
            future = Future()
            future.set_exception(RuntimeError("/private/diagnostics"))
            self.coordinator.complete(self.db,job,future)
        self.assertFalse(queue.claim(self.db,1,{}))
        row = self.db.execute("SELECT state,reason FROM research_jobs").fetchone()
        self.assertEqual(row["state"],"failed")
        self.assertNotIn("private",row["reason"])
