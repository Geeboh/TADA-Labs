import json
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from athena import adaptive, diagnose, director, dispatch, drain, execution, instrument, ledger, projection


class ManualPool:
    def __init__(self):
        self.tasks=[]

    def submit(self, operation, *args):
        future=Future()
        self.tasks.append((future,operation,args))
        return future


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.window=execution.Window()
        self.committed=[]
        self.service=projection.Native(self.base,None,"engine",self.window,self.committed.append)

    def add(self,n,age=0):
        for i in range(n):
            job=dict(kind="phase",id=str(i),stamp=i,revision="revision",attempts=1,cost=1)
            entry=SimpleNamespace(finished=time.monotonic()-age+i*.00001,path=i)
            self.window.pending[execution.identity(job)]=(job,entry)

    def test_parallel_derivation_only_for_disjoint_native_receipts(self):
        self.add(48)
        for job,entry in self.window.batch(48):
            self.window.defer(job)
            entry.record=b"native"
            entry.learning_keys=frozenset({("signature",job["id"])})
        pool=ManualPool()
        self.service.poll(pool,pool)
        self.assertEqual(set(self.service.tasks),{"analysis","analysis-1"})
        first=self.service.tasks["analysis"][1]
        second=self.service.tasks["analysis-1"][1]
        self.assertFalse(set(j["id"] for j,_ in first)&set(j["id"] for j,_ in second))
        self.service.tasks["analysis-1"][0].set_result(set())
        self.service.poll(pool,pool)
        self.assertEqual(set(self.service.tasks),{"analysis","analysis-1"})
        refill=self.service.tasks["analysis-1"][1]
        self.assertFalse({j["id"] for j,_ in refill}&{j["id"] for j,_ in first+second})
        # Completion can refill only disjoint work; no duplicate receipt.
        self.service.tasks["analysis"][0].set_result(set())
        self.service.poll(pool,pool)
        self.assertLess(len(self.window.analysis),48)
        # Same signature or unknown footprint remains ordered and serial.
        all_items=list(self.window.analysis.values())
        self.assertEqual(projection.independent_tail(first,[(second[0][0],first[0][1])]),[])
        if all_items:
            all_items[0][1].learning_keys=None
            self.assertEqual(projection.independent_tail(all_items[:1],all_items[1:]),[])

    def test_tail_never_overtakes_conflicting_predecessor(self):
        def item(n,*keys):
            return ({"id":n},SimpleNamespace(record=b"native",learning_keys=frozenset(keys)))
        first=[item(0,"a")]
        remaining=[item(1,"a","b"),item(2,"c"),item(3,"b","d"),item(4,"d"),item(5,"e"),
                   ({"id":6},SimpleNamespace(record=b"native",learning_keys=None)),item(7,"f")]
        self.assertEqual([job["id"] for job,_ in projection.independent_tail(first,remaining)],[2,5])

    def test_four_lane_turns_do_not_bypass_truncated_predecessors(self):
        self.add(64,6)
        for job,entry in self.window.batch(64):
            self.window.defer(job)
            entry.record=b"native"
            entry.learning_keys=frozenset({job["id"]})
        self.service.analysis_lanes=4
        self.service.slow_limit["analysis"]=8
        self.service.slow_limit["analysis-1"]=4
        items=list(self.window.analysis.values())
        # Item 8 cannot run alongside the head; item 15 must not overtake 8.
        items[8][1].learning_keys=frozenset({"0","shared"})
        items[15][1].learning_keys=frozenset({"shared"})
        pool=ManualPool()
        self.service.poll(pool,pool)
        self.assertEqual(set(self.service.tasks),set(projection.ANALYSIS_LANES))
        assigned=[job["id"] for _,batch,_ in self.service.tasks.values() for job,_ in batch]
        self.assertEqual(len(assigned),len(set(assigned)))
        self.assertNotIn("8",assigned)
        self.assertNotIn("15",assigned)
        self.assertEqual(len(self.service.tasks["analysis-1"][1]),4)
        for name,(future,_,_) in self.service.tasks.items():
            if name!="analysis":
                future.set_result(set())
        self.service.poll(pool,pool)
        self.assertIn("analysis",self.service.tasks)
        refill=[job["id"] for name,(_,batch,_) in self.service.tasks.items() if name!="analysis" for job,_ in batch]
        self.assertFalse(set(refill)&set(assigned))
        self.assertNotIn("8",refill)
        self.assertNotIn("15",refill)
        supervisor=adaptive.Supervisor(self.base)
        comparison=dispatch.Research(self.base,"active")
        self.service.analysis_lanes=2
        self.window.split_budget=True
        with patch.object(adaptive,"_capture",return_value={}):
            for _ in range(4):
                supervisor.next=0
                supervisor.tick(pool,self.service,64,comparison)
            self.assertEqual(self.service.analysis_lanes,4)
            self.service.conflicts["analysis"]=1
            supervisor.next=0
            supervisor.tick(pool,self.service,64,comparison)
            self.assertEqual(self.service.analysis_lanes,3)
            self.assertLessEqual(self.window.soft_limit,192)

    def test_proactive_reservoir_at_full_slots_and_rate_decay(self):
        r=dispatch.Research(self.base,"fixture")
        r.tuning={"projection_per_min":1200}
        r.maintenance_pool=ManualPool()
        r.refill_seconds=4
        db=SimpleNamespace(execute=lambda *args:[])
        with patch.object(dispatch.phase.q,"live",return_value=True), patch.object(dispatch.phase,"pin",return_value=True), patch.object(dispatch.queue,"eligible_count",return_value=30):
            r.reservoir_tick(db,{"busy":{"kind":"phase","cost":64}},64)
        self.assertIsNotNone(r.refill_task)
        old=r.reservoir_watermark
        r.tuning={"projection_per_min":0}
        self.assertGreaterEqual(r.reservoir_threshold(64),old-2)
        self.assertLessEqual(r.reservoir_threshold(64),448)

    def test_refill_overlaps_only_after_native_history_writer_closes(self):
        r=dispatch.Research(self.base,"fixture")
        r.maintenance_pool=ManualPool()
        r.reservoir_queued=0
        r.reservoir_watermark=128
        r.history_task=Future()
        r.maybe_refill(64,{})
        self.assertIsNone(r.refill_task)
        r.history_census.set()
        r.maybe_refill(64,{})
        self.assertIsNotNone(r.refill_task)
        # New history work may not overtake an unfinished refill.
        r.history_task.set_result(None)
        pool=ManualPool()
        r.history_tick(pool,"running",{})
        self.assertFalse(pool.tasks)

    def test_history_census_event_follows_actual_writer_close(self):
        from athena import knowledge_learning
        r=dispatch.Research(self.base,"fixture")
        closed=Event()
        class Connection:
            concurrent=True
            def close(self):
                closed.set()
        def census(*args):
            self.assertTrue(closed.is_set())
            self.assertTrue(r.history_census.is_set())
        with patch.object(ledger,"connect",side_effect=lambda *a,**kw:Connection()), \
             patch.object(dispatch.discovery_frontier,"history_step",side_effect=lambda db:self.assertFalse(r.history_census.is_set())), \
             patch.object(knowledge_learning,"step",side_effect=census):
            r.learn_history(16)
        r.history_census.clear()
        def large_census(*args,**kwargs):
            self.assertTrue(r.history_census.is_set())
            self.assertTrue(kwargs.get("census_only"))
        with patch.object(ledger,"connect",return_value=Connection()), \
             patch.object(dispatch.discovery_frontier,"history_step"), \
             patch.object(knowledge_learning,"step",side_effect=large_census):
            r.learn_history(64,census_only=True)
        r.history_census.clear()
        with patch.object(ledger,"connect",return_value=Connection()), \
             patch.object(dispatch.discovery_frontier,"history_step"), \
             patch.object(knowledge_learning,"step",side_effect=lambda *a:self.assertFalse(r.history_census.is_set())):
            r.learn_history(64)
        self.assertFalse(r.history_census.is_set())
        with patch.object(ledger,"connect",return_value=Connection()), \
             patch.object(dispatch.discovery_frontier,"history_step",side_effect=RuntimeError("failed")), \
             self.assertRaisesRegex(RuntimeError,"failed"):
            r.learn_history(16)
        self.assertFalse(r.history_census.is_set())

    def test_predictive_refill_and_no_progress_history_turn(self):
        r=dispatch.Research(self.base,"fixture")
        r.tuning={"projection_per_min":1200}
        r.refill_seconds=8
        self.assertGreater(r.reservoir_threshold(64),128)
        self.assertLessEqual(r.reservoir_threshold(64),7*64)
        r.reservoir_queued=0
        r.reservoir_watermark=128
        pool=ManualPool()
        r.history_tick(pool,"running",{})
        self.assertIsNone(r.history_task)
        r.refill_task=Future()
        r.refill_task.set_result((0,.5))
        r.history_tick(pool,"running",{})
        self.assertIsNotNone(r.history_task)

    def test_measured_slowdown_tunes_then_recovers_without_touching_evidence(self):
        self.add(184,252)
        for job,_ in self.window.batch(25):
            self.window.defer(job)
        self.assertEqual((len(self.window.pending),len(self.window.analysis)),(159,25))
        service=self.service
        comparison=dispatch.Research(self.base,"active")
        supervisor=adaptive.Supervisor(self.base)
        pool=ManualPool()
        service.poll(pool,pool)
        for trace in service.traces.values():
            trace.mark("Sync archive partitions")
            trace.since-=7
        stages=set()
        with (ThreadPoolExecutor(1) as diagnostics,
              patch.object(ledger,"connect",side_effect=ValueError("private data")),
              patch.object(diagnose,"capture",return_value=dict(host={"io_full_avg10_pct":55.01}))):
            for i in range(8):
                supervisor.next=0
                supervisor.tick(diagnostics,service,64,comparison)
                stages.add(self.window.soft_limit)
                supervisor.probe.result(2)
            self.assertEqual(stages,{64,96,128,160,192})
            self.assertEqual(service.study_lanes,1)
            self.assertEqual(comparison.tuning["cause"],"storage pressure")
            self.assertEqual((len(self.window.pending),len(self.window.analysis)),(159,25))
            with patch.object(execution,"debt",return_value=184):
                self.assertEqual(execution.remaining(SimpleNamespace(execution_window=self.window),64),0)
            for _ in range(64):
                for future,_,_ in service.tasks.values():
                    future.set_result(set())
                service.poll(pool,pool)
                if not service.tasks:
                    break
            self.assertFalse(self.window.pending or self.window.analysis)
            for _ in range(9):
                supervisor.next=0
                supervisor.tick(diagnostics,service,64,comparison)
                if supervisor.probe:
                    supervisor.probe.result(2)
        self.assertEqual((self.window.soft_limit,service.study_lanes,supervisor.level),(192,4,0))
        self.assertEqual(adaptive.history(self.base)[-1]["cause"],"recovering")
        self.assertNotIn("private",json.dumps(adaptive.history(self.base)))

    def test_no_probe_on_healthy_work_and_no_tuning_for_unrelated_pressure(self):
        supervisor=adaptive.Supervisor(self.base)
        comparisons=dispatch.Research(self.base,"active")
        supervisor.last=dict(at=time.time(),io_full_avg10_pct=99,cause="storage pressure")
        pool=ManualPool()
        for slots in [1,64,3,1]:
            supervisor.tick(pool,self.service,slots,comparisons)
            self.assertEqual(self.window.soft_limit,3*slots)
        self.assertFalse(pool.tasks)
        comparisons.unexplained_since=time.monotonic()-30
        supervisor.next=0
        supervisor.tick(pool,self.service,64,comparisons)
        self.assertEqual(len(pool.tasks),1)
        self.assertEqual(comparisons.tuning["cause"],"admission delay")
        self.assertEqual(self.window.soft_limit,192)

    def test_diagnostic_shape_splits_primary_and_combined_capacity(self):
        self.add(42,6)
        for job,_ in self.window.batch(42):
            self.window.defer(job)
        self.window.split_budget=True
        self.window.soft_limit=64
        db=SimpleNamespace(execution_window=self.window)
        with patch.object(execution,"debt",return_value=60):
            self.assertEqual(execution.remaining(db,64),46)
            self.window.review_headroom=8
            self.assertEqual(execution.remaining(db,64,science=True),38)
            self.assertEqual(execution.remaining(db,64),46)
        with patch.object(execution,"debt",return_value=192):
            self.assertEqual(execution.remaining(db,64),0)
        comparisons=dispatch.Research(self.base,"active")
        supervisor=adaptive.Supervisor(self.base)
        supervisor.level=4
        with ThreadPoolExecutor(1) as pool, patch.object(adaptive,"_capture",return_value={}):
            for _ in range(9):
                supervisor.next=0
                supervisor.tick(pool,self.service,64,comparisons)
                if supervisor.probe:
                    supervisor.probe.result(2)
            self.assertEqual(supervisor.level,0)
            self.assertEqual(self.window.soft_limit,192)
            self.assertEqual(comparisons.tuning["cause"],"scientific derivation")
        # Analysis queue is not mistaken for primary congestion. A true
        # primary stall still throttles even if analysis has an older stage.
        self.add(18,9)
        self.service.poll(ManualPool(),ManualPool())
        # add() reuses identity numbers but pending is separate for this
        # synthetic scheduler observation; no actual ledger is mutated.
        for name,tr in self.service.traces.items():
            tr.since-=10 if name=="analysis" else 3
        with ThreadPoolExecutor(1) as pool, patch.object(adaptive,"_capture",return_value={}):
            for _ in range(4):
                supervisor.next=0
                supervisor.tick(pool,self.service,64,comparisons)
                if supervisor.probe:
                    supervisor.probe.result(2)
            self.assertGreater(supervisor.level,0)

    def test_controlled_retry_does_not_resubmit_to_another_stripe(self):
        self.add(48)
        pool=ManualPool()
        self.service.poll(pool,pool)
        self.assertEqual(len(self.service.tasks),4)
        failed,batch,_=self.service.tasks["study"]
        failed.set_exception(sqlite3.OperationalError("database is locked"))
        with patch.object(projection.resilience,"diagnostic"):
            self.service.poll(pool,pool)
        self.assertEqual(self.service.status()["study"]["conflicts"],1)
        self.assertFalse(set(j["id"] for j,_ in batch)&set(j["id"] for j,_ in self.window.inflight))
        self.assertEqual(len(self.window.pending),48)
        self.service.cooling.clear()
        self.service.retry.clear()
        for _ in range(10):
            ids=[j["id"] for j,_ in self.window.inflight]
            self.assertEqual(len(ids),len(set(ids)))
            for future,_,_ in self.service.tasks.values():
                future.set_result(set())
            self.service.poll(pool,pool)
            if not self.window.pending:
                break
        self.assertCountEqual([j["id"] for j in self.committed],map(str,range(48)))

    def test_trace_isolated_and_reports_worker_time(self):
        trace=projection.BatchTrace(time.monotonic()-3)
        def op():
            instrument.stage("Check archive references")
            self.assertEqual(trace.sample()["stage"],"Check archive references")
            with instrument.stages(lambda name:None):
                instrument.stage("other")
            raise ValueError("test")
        with self.assertRaises(ValueError):
            projection._traced(trace,op)
        status=trace.sample()
        self.assertNotIn("other",status["stage_ms"])
        self.assertGreaterEqual(status["stage_ms"]["executor queue"],3000)
        self.assertEqual(status["stage"],"awaiting director")

    def test_drain_shows_post_claim_wait_and_does_not_resume_admission(self):
        stop,joined,release=Event(),Event(),Event()
        def publication(base):
            stop.set()
            release.wait(8)
        def stage(base,component,stage,**values):
            if component=="director" and stage=="publisher":
                joined.set()
        with (patch.object(director.result_journal,"admission_ready",return_value=False),
              patch.object(director.intelligence.Observer,"tick"),
              patch.object(director.intelligence.Observer,"collect"),
              patch.object(director.pages,"due",return_value=True),
              patch.object(director.pages,"refresh",side_effect=publication) as refresh,
              patch.object(drain,"report",side_effect=stage) as reports,
              patch.object(director,"prepare_ready") as prepare, ThreadPoolExecutor(1) as pool):
            task=pool.submit(director.run,self.base,continuous=True,shutdown=stop)
            try:
                self.assertTrue(joined.wait(5))
                self.assertFalse(task.done())
                self.assertTrue(any(call.args[2]=="workers and receipts" and call.kwargs["pending"]==0
                                    for call in reports.call_args_list))
            finally:
                release.set()
                task.result(10)
            prepare.assert_not_called()
            self.assertEqual(refresh.call_count,1)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(ledger.settings(db)["mode"],"stopped")

    def test_watchdog_samples_when_director_is_stuck(self):
        supervisor=adaptive.Supervisor(self.base)
        supervisor.observation=(time.monotonic()-10,dict(stage_seconds=0,
            oldest_seconds=0,pending=0,derivations=0,eligible_seconds=0,conflicts=0))
        captured=Event()
        with (ThreadPoolExecutor(1) as pool,
              patch.object(adaptive,"_capture",side_effect=lambda base,row:captured.set()) as probe,
              supervisor.watchdog(pool)):
            self.assertTrue(captured.wait(3))
            row=probe.call_args.args[1]
            self.assertGreaterEqual(row["director_seconds"],10)
            self.assertEqual(row["cause"],"director delay")

    def test_progress_does_not_fight_completed_claims(self):
        comparison=dispatch.Research(self.base,"session")
        comparison.journal=True
        comparison.next_sample=time.monotonic()+60
        for job in [dict(id="retired",kind="phase",stamp=1),dict(id="active",kind="phase",stamp=2)]:
            comparison.steps.put((2,job))
        changes=[]
        with (patch.object(dispatch.flow_events,"emit") as emit,
              patch.object(dispatch.queue,"progress",side_effect=lambda db,steps,*args,**kw:changes.extend(steps))):
            comparison.flush(None,{Future():job})
        self.assertEqual(emit.call_count,2)
        self.assertEqual(changes,[(2,"active",2)])
