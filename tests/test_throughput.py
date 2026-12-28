"""Offline regression for the unified pool and explicit review authority."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch

from athena import director, dispatch, ledger, meta, reflection, research, work_queue as queue
from athena import next_phase as phase, research_worker, timed_studies


class ThroughputTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode":"running"})
        ledger.control(self.db, {"slots":64,"seconds":60})

    def test_timing_duty_tracks_wall_time_and_cannot_starve_eligible_phase(self):
        control = meta.Throughput()
        self.assertTrue(control.timing_due(192,192,True))
        control.start_timing(10)
        control.finish_timing(50)
        self.assertEqual(control.credit,160)
        control.observe(50,False)
        control.observe(100,True)
        self.assertFalse(control.timing_due(10000,192,True))
        control.observe(259,True)
        self.assertFalse(control.timing_due(10000,192,True))
        control.observe(260,True)
        self.assertTrue(control.timing_due(192,192,True))
        control.start_timing(260)
        control.finish_timing(300)
        self.assertTrue(control.timing_due(0,192,False))

    def test_sustained_64_slot_claims_with_large_review_backlog_and_live_poll(self):
        # Historical rows are deliberately unqualified synthetic load, not
        # credited discoveries. The 64 workers are controlled, not a CPU claim.
        count = 65093
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,result,finished)
                VALUES(?,'FRA-01',?,'done','pending','{"outcome":"Negative"}',?)""",
                ((f"load-{i}",100000+i,1+i) for i in range(count)))
        coordinator = self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        running, polls = {}, []
        stop = Event()
        def poll():
            with closing(ledger.connect(self.base)) as db:
                while not stop.is_set():
                    with db:
                        db.execute("BEGIN")
                        snap = ledger.status(db,self.base)
                    polls.append((snap["pending"],snap["research"]["running"]))
                    stop.wait(.03)
        with (patch.object(phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True)),
              patch.object(timed_studies,"enqueue"),
              ThreadPoolExecutor(64) as pool, ThreadPoolExecutor(1) as reader):
            observer = reader.submit(poll)
            try:
                for _ in range(4):
                    entered = Barrier(65,timeout=15)
                    release = Event()
                    def work(base,job,lock,progress):
                        progress(1)
                        entered.wait()
                        if not release.wait(15):
                            raise RuntimeError("fixture deadline")
                        return None
                    try:
                        with patch.object(research_worker,"perform",work):
                            coordinator.fill(self.db,pool,running,64)
                            self.assertEqual(len(running),64)
                            entered.wait()
                            coordinator.flush(self.db,running)
                            self.assertEqual(queue.occupied(self.db),64)
                            self.assertEqual(queue.summary(self.db)["peak"],64)
                    finally:
                        release.set()
                    for future,job in list(running.items()):
                        future.result(timeout=15)
                        coordinator.complete(self.db,job,future)
                        del running[future]
                    coordinator.flush(self.db,running)
                    self.assertEqual(queue.occupied(self.db),0)
            finally:
                stop.set()
                observer.result(timeout=20)
        self.assertTrue(polls)
        self.assertTrue(all(n==count and 0<=used<=64 for n,used in polls))
        self.assertGreaterEqual(self.db.execute("SELECT sum(attempts) FROM research_jobs").fetchone()[0],256)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)

    def test_due_timing_does_not_preempt_structural_credit(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        coordinator.WAVE=1
        coordinator.admitted=192
        coordinator.throughput.credit=100
        running={}
        class Held:
            def submit(self,*args):
                return Future()
        with (patch.object(phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True))):
            coordinator.fill(self.db,Held(),running,64)
        self.assertEqual(len(running),64)
        self.assertTrue(all(j["kind"]=="phase" for j in running.values()))
        self.assertTrue(self.db.execute("SELECT 1 FROM research_jobs WHERE kind='storage' AND state='queued'").fetchone())
        # Two independent workload kinds still share one durable capacity.
        self.assertEqual(queue.occupied(self.db),64)

    def test_resource_deferred_storage_does_not_repeatedly_drain_phase(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        coordinator.WAVE=1
        running={}
        class Held:
            def submit(self,*args):
                return Future()
        with (patch.object(phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True)),
              patch.object(dispatch.storage,"sprint_resources",side_effect=RuntimeError("fixture resource ceiling"))):
            # Keep only storage as a timing request to isolate this case.
            timed_studies.enqueue(self.db,self.base)
            with self.db:
                self.db.execute("DELETE FROM research_jobs WHERE kind='memory'")
            with patch.object(timed_studies,"enqueue"):
                coordinator.admitted=1
                coordinator.fill(self.db,Held(),running,2)
                self.assertTrue(coordinator.storage_deferred)
                self.assertEqual(len(running),2)
                coordinator.admitted=10
                coordinator.fill(self.db,Held(),running,4)
                self.assertEqual(len(running),4)
                self.assertTrue(all(j["kind"]=="phase" for j in running.values()))

    def test_unexplained_episode_is_recorded_once_and_pause_clears_it(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        coordinator.resource_slots=64
        coordinator.admission_observed=True
        coordinator.unexplained_since=time.monotonic()-31
        coordinator.flush(self.db,{})
        coordinator.next_sample=0
        coordinator.flush(self.db,{})
        count=lambda: self.db.execute("SELECT count(*) FROM lessons WHERE lab='Research admission'").fetchone()[0]
        self.assertEqual(count(),1)
        reflection.resolve(self.db,{"Research admission":time.time()+10})
        self.assertEqual(self.db.execute("SELECT status FROM lessons WHERE kind='Throughput starvation'").fetchone()[0],"open")
        ledger.control(self.db,{"mode":"paused"})
        coordinator.next_sample=0
        coordinator.flush(self.db,{})
        self.assertIsNone(coordinator.unexplained_since)
        self.assertEqual(count(),1)
        self.assertEqual(self.db.execute("SELECT status FROM lessons WHERE kind='Throughput starvation'").fetchone()[0],"open")
        ledger.control(self.db,{"mode":"running"})
        coordinator.hold="Known resource ceiling"
        coordinator.admission_observed=True
        coordinator.next_sample=0
        coordinator.flush(self.db,{})
        self.assertEqual(self.db.execute("SELECT status FROM lessons WHERE kind='Throughput starvation'").fetchone()[0],"recovered")

    def test_restart_cannot_clear_incident_before_fresh_admission(self):
        with self.db:
            reflection.operational(self.db,"Research admission","fixture",kind="Throughput starvation")
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        self.assertTrue(coordinator.alerted)
        coordinator.flush(self.db,{})
        self.assertEqual(self.db.execute("SELECT status FROM lessons WHERE kind='Throughput starvation'").fetchone()[0],"open")
        with patch.object(phase.q,"live",return_value=False):
            coordinator.fill(self.db,None,{},64)
        coordinator.next_sample=0
        coordinator.flush(self.db,{})
        self.assertEqual(self.db.execute("SELECT status FROM lessons WHERE kind='Throughput starvation'").fetchone()[0],"recovered")

    def test_review_packet_can_skip_held_prefix_without_deciding(self):
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,finished)
                VALUES(?,'FRA-01',?,'done','pending',?)""",
                ((f"held-{i:03}",100000+i,i//2) for i in range(129)))
        first=director.review_queue(self.db,128)
        self.assertEqual(len(first["reviews"]),128)
        next_packet=director.review_queue(self.db,128,after=first["next_after"])
        self.assertEqual([row["id"] for row in next_packet["reviews"]],["held-128"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE state='done' AND review='pending'").fetchone()[0],129)

    def test_review_batch_is_explicit_atomic_and_renders_once(self):
        ids=[]
        for lab in ("FRA-01","LAB-001"):
            job=ledger.claim(self.db,{lab})
            ledger.finish(self.db,job,research.investigate(lab,job["number"]))
            ids.append(job["id"])
        packet = director.review_queue(self.db,verify=True)
        reviews = packet["reviews"]
        self.assertEqual({r["id"] for r in reviews},set(ids))
        self.assertTrue(all(r["replay"]=="verified" and r["decision"] is None for r in reviews))
        with patch.object(director,"render") as render:
            with self.assertRaises(ValueError):
                director.review_batch(self.base,reviews)
            for row in reviews:
                row.update(decision="accepted",note="Fixture independent review")
            original=reviews[1]["digest"]
            reviews[1]["digest"]="wrong"
            with self.assertRaisesRegex(ValueError,"digest"):
                director.review_batch(self.base,reviews)
            self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review='accepted'").fetchone()[0],0)
            reviews[1]["digest"]=original
            reviews[1]["decision"]="rejected"
            self.assertEqual(director.review_batch(self.base,reviews),2)
            self.assertEqual(sum(c.kwargs.get("reviewed",False) for c in render.call_args_list),1)
            with self.assertRaises(ValueError):
                director.review_batch(self.base,reviews)
        self.assertEqual(dict(self.db.execute("SELECT review,count(*) FROM trials WHERE state='done' GROUP BY review")),
                         {"accepted":1,"rejected":1})

    def test_per_task_blockers_do_not_override_pause(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        ledger.control(self.db,{"lab":"FRA-01","cap":4,"paused":True})
        coordinator.flush(self.db,{})
        jobs=queue.summary(self.db)["upcoming"]
        self.assertTrue(any(j["blocking_reason"]=="FRA-01 paused" for j in jobs if j["atlas"]))
