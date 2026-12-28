from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
import time
from unittest import TestCase
from unittest.mock import patch

from athena import director, ledger, research, trial_review as meta, work_queue, workspace
from athena import dispatch, next_phase, timed_studies


class AutonomousReviewTests(TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"slots":64,"seconds":60})
        ledger.control(self.db,{"mode":"running"})

    def finish(self,lab,case,modify=None):
        result=research.investigate(lab,case)
        if modify:
            modify(result)
        with self.db:
            identity=ledger.propose(self.db,lab,case,None,"fixture",10) or f"{lab}-{case:05d}"
            self.db.execute("""UPDATE trials SET state='done',finished=?,result=?,digest=?
                WHERE id=?""",(case,research.dump(result),research.digest(result),identity))
        return identity

    def complete(self,job,result=None,error=None):
        f=Future()
        if error:
            f.set_exception(error)
        else:
            f.set_result(result)
        meta.complete(self.db,job,f)

    def test_independent_oracle_all_protocols(self):
        for lab in ("LAB-001","FRA-01","LAB-003","INV-LAB-001","INV-FRA-01","INV-LAB-003"):
            cases=[research.sweep(5,127),research.sweep(8,0),research.sweep(9,64)]
            if not lab.startswith("INV-"):
                cases.extend([0,23])
            for case in cases:
                with self.subTest(lab=lab,case=case):
                    result=research.investigate(lab,case)
                    meta.independent(dict(lab=lab,case=case,result=result))
                    result["measurements"][0]["packet_sha256"]="f"*64
                    with self.assertRaises(ValueError):
                        meta.independent(dict(lab=lab,case=case,result=result))

    def test_real_worker_verifies_or_escalates_and_never_publishes(self):
        ids=[self.finish("LAB-001",research.sweep(2,0)),
             self.finish("FRA-01",research.sweep(2,1)),
             self.finish("LAB-003",research.sweep(2,2),lambda r:r["measurements"][0].update(bytes=1))]
        for job in meta.claim(self.db,16):
            self.complete(job,meta.perform(self.base,job))
        states=dict(self.db.execute("SELECT trial,state FROM meta_trial_reviews"))
        self.assertEqual(states[ids[0]],"verified")
        self.assertEqual(states[ids[2]],"escalated")
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
        self.assertEqual(list(ledger.records(self.db,reviewed_only=True)),[])
        packet=director.review_queue(self.db,escalated=True)
        self.assertIn(ids[2],[r["id"] for r in packet["reviews"]])
        self.assertNotIn(ids[0],[r["id"] for r in packet["reviews"]])
        self.assertEqual(meta.status(self.db)["queued"],0)

    def test_significant_mixed_and_missing_digest_escalation(self):
        # Find a real highlight and a mixed interpretation without inventing a scientific threshold.
        from athena import highlights, science
        chosen={}
        for lab in science.LABS:
            for case in range(science.COUNT):
                r=research.investigate(lab,case)
                finding=highlights._finding(r)
                if finding and finding[1]>=20:
                    chosen.setdefault("significant",(lab,case))
                if r["outcome"] in ("Mixed","Inconclusive"):
                    chosen.setdefault("mixed",(lab,case))
        self.assertEqual(set(chosen),{"significant","mixed"})
        for lab,case in set(chosen.values()):
            self.finish(lab,case)
        with self.db:
            self.db.execute("UPDATE trials SET state='done',finished=99 WHERE id='FRA-01-00000' AND state='queued'")
        for job in meta.claim(self.db,16):
            state,reason=meta.perform(self.base,job)
            self.assertEqual(state,"escalated",reason)
            self.complete(job,(state,reason))

    def test_restart_and_stale_digest_manual_authority(self):
        identity=self.finish("LAB-001",research.sweep(2,0))
        job=meta.claim(self.db,16)[0]
        meta.recover(self.db)
        retry=meta.claim(self.db,16)[0]
        self.assertEqual(retry["attempt"],2)
        self.complete(job,("verified","stale worker"))
        self.assertEqual(meta.occupied(self.db),1)
        with patch.object(director,"render"):
            director.review(self.base,identity,"accepted","Owner-reviewed fixture")
        self.complete(retry,("verified","late worker"))
        self.assertEqual(self.db.execute("SELECT review FROM trials WHERE id=?",(identity,)).fetchone()[0],"accepted")
        self.assertEqual(meta.status(self.db)["verified"],0)
        self.assertEqual(meta.occupied(self.db),0)

    def test_bounded_failure_retries_do_not_block_backlog(self):
        identity=self.finish("LAB-001",research.sweep(2,0))
        for attempt in range(1,4):
            job=meta.claim(self.db,16)[0]
            self.assertEqual(job["attempt"],attempt)
            self.complete(job,error=TimeoutError())
        self.assertEqual(meta.status(self.db)["escalated"],1)
        self.assertEqual(meta.claim(self.db,16),[])
        self.assertEqual(self.db.execute("SELECT review FROM trials WHERE id=?",(identity,)).fetchone()[0],"pending")

    def test_historical_backfill_sustained_shared_64_slot_admission(self):
        # Model historical rows only, not measured results. Simulated worker
        # completions test allocation/ledger throughput, not scientific throughput.
        with self.db:
            self.db.execute("DROP TRIGGER meta_review_insert")
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,finished,digest)
                VALUES(?,'FRA-01',?,'done','pending',?,'fixture')""",
                ((f"history-{i:06}",100000+i,i) for i in range(65093)))
            meta.seed(self.db)
            meta.seed(self.db)
        self.assertEqual(meta.status(self.db)["queued"],65093)
        for wave in range(16):
            reviews=meta.claim(self.db,16)
            self.assertEqual(len(reviews),16)
            with self.db:
                for i in range(48):
                    # Direct synthetic claims (not executable scientific recipes).
                    self.db.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,
                        question,recipe,depth,atlas) VALUES(?,?,'phase','fixture','fixture','fixture','bytes','fixture',?,0,0)""",
                        (f"job-{wave}-{i}",workspace.ROOT.name,str(wave*48+i)))
            jobs=work_queue.claim(self.db,64,{})
            self.assertEqual(len(jobs),48)
            self.assertEqual(meta.occupied(self.db)+work_queue.occupied(self.db),64)
            self.assertEqual(meta.claim(self.db,16),[])
            self.assertEqual(work_queue.claim(self.db,64,{}),[])
            for job in reviews:
                self.complete(job,("escalated","synthetic dispatch receipt"))
            with self.db:
                self.db.execute("UPDATE research_jobs SET state='done' WHERE state='running'")
        status=meta.status(self.db)
        self.assertEqual(status["escalated"],256)
        self.assertEqual(status["queued"],65093-256)
        ledger.control(self.db,{"mode":"paused"})
        self.assertEqual(meta.claim(self.db,16),[])

    def test_timing_waits_for_meta_cohort_and_then_resumes(self):
        self.finish("LAB-001",research.sweep(2,0))
        review=meta.claim(self.db,16)[0]
        future=Future()
        running={future:review}
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        coordinator.WAVE=1
        coordinator.admitted=1
        class Held:
            def submit(self,*args):
                return Future()
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True)),
              patch.object(dispatch.storage,"sprint_resources"),
              patch.object(timed_studies,"enqueue")):
            # Enqueue explicit timing request using its ordinary contract.
            with self.db:
                work_queue.add(self.db,"fixture",{},kind="memory",
                               spec=("MEMORY","Fixture timing","bytes","Fixture"))
            coordinator.fill(self.db,Held(),running,64)
            self.assertTrue(coordinator.review_drain)
            self.assertEqual(len(running),1)
            self.complete(review,("verified","fixture receipt"))
            del running[future]
            coordinator.fill(self.db,Held(),running,64)
            self.assertFalse(coordinator.review_drain)
            self.assertEqual([j["kind"] for j in running.values()],["memory"])
            self.finish("LAB-001",research.sweep(2,1))
            self.assertEqual(meta.claim(self.db,64,elastic=True),[])

    def test_async_low_reservoir_does_not_starve_due_timing(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        class Held:
            def __init__(self): self.calls=0
            def submit(self,*args):
                self.calls+=1
                return Future()
        worker,maintenance=Held(),Held()
        coordinator.maintenance_pool=maintenance
        coordinator.refill_task=Future()
        coordinator.refill_task.set_result(None)
        with self.db:
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='FRA-01'")
            work_queue.add(self.db,"fixture",{},kind="memory",
                           spec=("MEMORY","Fixture timing","bytes","Fixture"))
        running={}
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True)),
              patch.object(timed_studies,"enqueue")):
            coordinator.fill(self.db,worker,running,64)
        self.assertEqual(maintenance.calls,0)
        self.assertEqual([j["kind"] for j in running.values()],["memory"])

    def test_publication_drains_before_isolated_timing(self):
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        class Held:
            def submit(self,*args): return Future()
        coordinator.publication_active=True
        with self.db:
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='FRA-01'")
            work_queue.add(self.db,"fixture",{},kind="memory",
                           spec=("MEMORY","Fixture timing","bytes","Fixture"))
        running={}
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(dispatch,"capacity",return_value=(64,64,True)),
              patch.object(timed_studies,"enqueue")):
            coordinator.fill(self.db,Held(),running,64)
            self.assertFalse(running)
            self.assertTrue(coordinator.review_drain)
            self.assertIn("public edition",coordinator.hold)
            coordinator.publication_active=False
            coordinator.fill(self.db,Held(),running,64)
            self.assertEqual([j["kind"] for j in running.values()],["memory"])

    def test_protocol_change_and_reactivated_digest_do_not_reuse_receipt(self):
        identity=self.finish("LAB-001",research.sweep(2,0))
        job=meta.claim(self.db,16)[0]
        self.complete(job,("verified","fixture receipt"))
        with self.db:
            self.db.execute("UPDATE trials SET test='different protocol' WHERE id=?",(identity,))
        self.assertEqual(meta.status(self.db)["escalated"],1)
        with self.db:
            self.db.execute("UPDATE trials SET digest='replacement' WHERE id=?",(identity,))
            self.db.execute("UPDATE trials SET digest=? WHERE id=?",(job["digest"],identity))
        self.assertEqual(meta.status(self.db)["queued"],1)
        retry=meta.claim(self.db,16)[0]
        self.assertGreater(retry["attempt"],job["attempt"])
        self.complete(job,("verified","stale receipt"))
        self.assertEqual(meta.occupied(self.db),1)
        with self.db:
            self.db.execute("UPDATE trials SET state='queued' WHERE id=?",(identity,))
            self.db.execute("UPDATE trials SET state='done' WHERE id=?",(identity,))
        self.complete(retry,("superseded","pre-reactivation receipt"))
        self.assertEqual(meta.status(self.db)["escalated"],1)
        self.assertGreaterEqual(self.db.execute("SELECT count(*) FROM meta_trial_review_events").fetchone()[0],2)

    def test_cross_lane_memory_reservations(self):
        from athena import memory_research as memory
        headroom=memory.RESERVE+2*(memory.PROCESS_CAP+memory.MEMORY_BUDGET)
        with patch.object(memory,"memory_headroom",return_value=headroom):
            self.assertEqual(meta.capacity(self.base,64,1),1)
            self.assertEqual(meta.capacity(self.base,64,2),0)
        self.finish("LAB-001",research.sweep(2,0))
        job=meta.claim(self.db,16)[0]
        running={Future():job}
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(memory,"memory_headroom",return_value=memory.RESERVE+memory.PROCESS_CAP+memory.MEMORY_BUDGET),
              patch.object(timed_studies,"enqueue")):
            coordinator.fill(self.db,None,running,64)
        self.assertEqual(coordinator.resource_slots,0)
        self.assertTrue(coordinator.review_reclaim)
        self.assertEqual(len(running),1)

    def test_continuous_director_automatically_reviews_historical_trial(self):
        self.finish("LAB-001",research.sweep(2,0))
        with self.db:
            self.db.execute("UPDATE labs SET enabled=0")
        stop=Event()
        with (patch.object(meta,"capacity",return_value=1),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.frontier,"commission",return_value=False),
              patch.object(director.pages,"due",return_value=False),
              patch.object(director.improvement,"due",return_value=None),
              ThreadPoolExecutor(1) as pool):
            running=pool.submit(director.run,self.base,continuous=True,shutdown=stop)
            try:
                deadline=time.monotonic()+10
                while time.monotonic()<deadline and not meta.status(self.db)["verified"]:
                    time.sleep(.05)
                self.assertEqual(meta.status(self.db)["verified"],1)
            finally:
                stop.set()
                running.result(timeout=15)
        self.assertEqual(meta.status(self.db)["queued"],0)
        self.assertEqual(meta.occupied(self.db),0)

    def test_elastic_64_claims_return_to_research_then_borrow_again(self):
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,finished,digest)
                VALUES(?,'FRA-01',?,'done','pending',?,'fixture')""",
                ((f"elastic-{i:06}",100000+i,i) for i in range(256)))
        protected=meta.claim(self.db,64)
        self.assertEqual(len(protected),16)
        loans=meta.claim(self.db,64,elastic=True)
        self.assertEqual(len(loans),48)
        self.assertEqual(meta.status(self.db)["borrowed_slots"],48)
        self.assertEqual(meta.occupied(self.db),64)
        # New research arrives; release existing loans without cancelling them.
        with self.db:
            for i in range(48):
                self.db.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,
                    question,recipe,depth,atlas) VALUES(?,?,'phase','fixture','fixture','fixture','bytes','fixture',?,0,0)""",
                    (f"return-{i}",workspace.ROOT.name,str(i)))
        self.assertEqual(work_queue.claim(self.db,64,{}),[])
        for job in loans:
            self.complete(job,("escalated","synthetic dispatch receipt"))
        jobs=work_queue.claim(self.db,64,{})
        self.assertEqual(len(jobs),48)
        self.assertEqual(meta.claim(self.db,64,elastic=True),[])
        self.assertEqual(meta.status(self.db)["borrowed_slots"],0)
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done' WHERE state='running'")
        self.assertEqual(len(meta.claim(self.db,64,elastic=True)),48)
        ledger.control(self.db,{"slots":32,"seconds":60})
        self.assertEqual(meta.claim(self.db,64,elastic=True),[])
        self.assertEqual(meta.occupied(self.db),64) # drain, never cancel
        ledger.control(self.db,{"mode":"paused"})
        self.assertEqual(meta.claim(self.db,64,elastic=True),[])

    def test_elastic_resource_budget_is_not_a_fixed_share(self):
        from athena import memory_research as memory
        with patch.object(memory,"memory_headroom",return_value=memory.RESERVE+64*meta.PROCESS_CAP):
            self.assertEqual(meta.capacity(self.base,64,elastic=True),64)
            self.assertEqual(meta.capacity(self.base,64),16)
            self.assertEqual(meta.capacity(self.base,64,ordinary_active=32,elastic=True),32)
        with patch.object(memory,"memory_headroom",return_value=None):
            self.assertEqual(meta.capacity(self.base,64,elastic=True),0)

    def test_continuous_director_lends_and_reclaims_actual_slots(self):
        with self.db:
            self.db.execute("UPDATE labs SET enabled=0")
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,finished,digest,result)
                VALUES(?,'FRA-01',?,'done','pending',?,'fixture','{"outcome":"Negative"}')""",
                ((f"cohort-{i:06}",100000+i,i) for i in range(256)))
            for case in range(24,72):
                ledger.propose(self.db,"FRA-01",case,None,"fixture",10)
        first_release=Event()
        remainder_release=Event()
        science_release=Event()
        prepared=Event()
        stop=Event()

        activity_lock=Lock()
        activity={"review":0,"science":0,"peak":0}
        def change(lane,delta):
            with activity_lock:
                activity[lane]+=delta
                activity["peak"]=max(activity["peak"],activity["review"]+activity["science"])

        def review_worker(base,job):
            change("review",1)
            try:
                gate=first_release if int(job["id"].split("-")[-1])<64 else remainder_release
                if not gate.wait(20):
                    raise TimeoutError("fixture review deadline")
                return "escalated","synthetic dispatch receipt"
            finally:
                change("review",-1)

        def science_worker(tree,job,engine):
            change("science",job["cost"])
            try:
                if not science_release.wait(20):
                    raise TimeoutError("fixture science deadline")
                return research.investigate(job["lab"],job["number"])
            finally:
                change("science",-job["cost"])

        def prepare(base,db,ready,pending,setup):
            if db.execute("SELECT enabled FROM labs WHERE lab='FRA-01'").fetchone()[0]:
                ready["FRA-01"]=base
                prepared.set()
            return None

        def wait_for(predicate):
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                if predicate():
                    return
                time.sleep(.03)
            self.fail("director did not reach expected slot allocation")

        def science_slots():
            return self.db.execute("SELECT coalesce(sum(allocated),0) FROM trials WHERE state='running'").fetchone()[0]

        with (patch.object(meta,"capacity",side_effect=lambda base,slots,*a,elastic=False,**kw:slots if elastic else meta.protected_share(slots)),
              patch.object(meta,"perform",review_worker),
              patch.object(director,"perform",science_worker),
              patch.object(director,"prepare_ready",prepare),
              patch.object(director,"render"),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.frontier,"commission",return_value=False),
              patch.object(director.exchange,"advance"),
              patch.object(director.pages,"due",return_value=False),
              patch.object(director.improvement,"due",return_value=None),
              ThreadPoolExecutor(1) as pool):
            running=pool.submit(director.run,self.base,continuous=True,shutdown=stop)
            try:
                wait_for(lambda:activity["review"]==64)
                self.assertEqual(meta.status(self.db)["borrowed_slots"],48)
                with self.db:
                    self.db.execute("UPDATE labs SET enabled=1,cap=64 WHERE lab='FRA-01'")
                self.assertTrue(prepared.wait(5))
                first_release.set()
                wait_for(lambda:activity["science"]>=48)
                with activity_lock:
                    self.assertLessEqual(activity["peak"],64)
                    self.assertLessEqual(activity["review"],16)
                self.assertLessEqual(meta.occupied(self.db)+science_slots(),192)
            finally:
                stop.set()
                first_release.set()
                remainder_release.set()
                science_release.set()
                running.result(timeout=25)
        self.assertEqual(meta.occupied(self.db),0)

    def test_async_projection_does_not_idle_admission_while_receipts_wait(self):
        from athena import result_journal
        with self.db:
            self.db.execute("UPDATE labs SET enabled=0")
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,review,finished,digest,result)
                VALUES(?,'FRA-01',?,'done','pending',?,'fixture','{"outcome":"Negative"}')""",
                ((f"async-{i:06}",200000+i,i) for i in range(220)))
        entered,release,stop=Event(),Event(),Event()
        lock=Lock()
        starts=[0]
        first_count=[0]
        project=result_journal.project_many
        def review_worker(base,job):
            with lock:
                starts[0]+=1
            return "escalated","synthetic async dispatch receipt"
        def slow_project(*args,**kwargs):
            if not entered.is_set():
                with lock:
                    first_count[0]=starts[0]
                entered.set()
                if not release.wait(15):
                    raise TimeoutError("fixture projection deadline")
            return project(*args,**kwargs)
        with (patch.object(meta,"capacity",side_effect=lambda base,slots,*a,elastic=False,**kw:slots if elastic else meta.protected_share(slots)),
              patch.object(meta,"perform",review_worker),
              patch.object(result_journal,"project_many",side_effect=slow_project),
              patch.object(director,"render"),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.frontier,"commission",return_value=False),
              patch.object(director.exchange,"advance"),
              patch.object(director.pages,"due",return_value=False),
              patch.object(director.improvement,"due",return_value=None),
              ThreadPoolExecutor(1) as pool):
            running=pool.submit(director.run,self.base,continuous=True,shutdown=stop)
            try:
                self.assertTrue(entered.wait(10))
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and starts[0]<first_count[0]+32:
                    time.sleep(.03)
                self.assertGreaterEqual(starts[0],first_count[0]+32,
                    "new work must be admitted while projector has not returned")
                self.assertLessEqual(meta.occupied(self.db),192)
            finally:
                stop.set()
                release.set()
                running.result(timeout=30)
        self.assertEqual(meta.occupied(self.db),0)
        self.assertEqual(list(result_journal.Journal(self.base).pending()),[])
        self.assertEqual(self.db.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],
                         self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0])

    def test_external_qualification_blocks_new_review_admission(self):
        self.finish("LAB-001",research.sweep(2,0))
        with self.db:
            self.db.execute("UPDATE labs SET enabled=0")
        stop=Event()
        ready=Event()
        checked=Event()
        def capacity(*args,**kwargs):
            checked.set()
            return 64
        with (patch.object(meta,"capacity",side_effect=capacity),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.relationship_lab.Service,"tick"),
              patch.object(director.frontier,"commission",return_value=False),
              patch.object(director.pages,"due",return_value=False),
              patch.object(director.improvement,"due",return_value=None),
              ThreadPoolExecutor(1) as pool):
            with workspace.exclusive(self.base,"qualification-study"):
                running=pool.submit(director.run,self.base,continuous=True,shutdown=stop,ready=ready)
                try:
                    self.assertTrue(ready.wait(5))
                    self.assertFalse(checked.wait(1.2))
                    self.assertEqual(meta.occupied(self.db),0)
                except BaseException:
                    stop.set()
                    raise
            try:
                self.assertTrue(checked.wait(5))
                deadline=time.monotonic()+5
                while not meta.status(self.db)["verified"] and time.monotonic()<deadline:
                    time.sleep(.05)
                self.assertEqual(meta.status(self.db)["verified"],1)
            finally:
                stop.set()
                running.result(timeout=15)

    def test_review_rss_can_hide_reclaimable_technical_memory(self):
        from athena import memory_research as memory
        self.finish("LAB-001",research.sweep(2,0))
        job=meta.claim(self.db,64,elastic=True)[0]
        future=Future()
        running={future:job}
        coordinator=self.enterContext(dispatch.Research(self.base,"fixture"))
        coordinator.recover(self.db)
        class Held:
            def submit(self,*args):
                return Future()
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(timed_studies,"enqueue"),
              patch.object(memory,"memory_headroom",return_value=memory.RESERVE+memory.PROCESS_CAP)):
            coordinator.fill(self.db,Held(),running,64)
            self.assertEqual(coordinator.resource_slots,0)
            self.assertTrue(coordinator.review_reclaim)
        self.complete(job,("verified","fixture receipt"))
        del running[future]
        with (patch.object(next_phase.q,"live",return_value=True),
              patch.object(timed_studies,"enqueue"),
              patch.object(memory,"memory_headroom",return_value=memory.RESERVE+memory.PROCESS_CAP+memory.MEMORY_BUDGET)):
            coordinator.fill(self.db,Held(),running,64)
            self.assertFalse(coordinator.review_reclaim)
            self.assertEqual(len(running),1)
            self.assertEqual(next(iter(running.values()))["kind"],"phase")
