from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from unittest.mock import patch
import time
import unittest
from athena import knowledge_learning as k, ledger, discovery as d, discovery_frontier as f, work_queue as q


class KnowledgeLearning(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        q.seed(self.db)

    def study(self,size,stress=0,done=True):
        p=d.recipe("multichannel",size,stress,"Bs",[32,[]],[32,["delta"]])
        with self.db:
            self.assertTrue(f._add(self.db,p,"fixture",[]))
            key=self.db.execute("SELECT job FROM discovery_questions WHERE signature=?",(f.signature(p),)).fetchone()[0]
            if done:
                self.finish(key,p,time.time()-1)
        return key,p

    def finish(self,key,p,start):
        a,b=d.measure(p,"A")[0],d.measure(p,"B")[0]
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done',report=?,started=?,finished=? WHERE id=?",("fixture-"+key,start,start+1,key))
            self.db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",(key,"fixture-"+key,json.dumps(a),json.dumps(b)))
            f.record_merit(self.db,dict(id=key,params=p,report="fixture-"+key,revision="fixture",topic=d.TOPIC),a,b)

    def cycle(self):
        old=k.load(self.base)["cycles"]
        for _ in range(100):
            k.step(self.base,64)
            if k.load(self.base)["cycles"]>old:
                return
        self.fail("scan did not complete")

    def test_adaptive_study_batches_resume_exact_cursor(self):
        for stress in range(8):
            self.study(256,stress)
        state=k.load(self.base)
        state["scan"]["source"]=1
        state["study_batch"]=8
        # Force a time slice at each row. Do not mistake a partial batch
        # for the end of the source.
        clock=iter(range(10000))
        with patch.object(k.time,"monotonic",side_effect=lambda:next(clock)*3):
            while state["scan"]["source"]==1:
                k.scan_step(self.db,state,16)
        self.assertEqual(state["scan"]["counts"]["study_replayed"],8)
        self.assertEqual(state["scan"]["counts"]["study_done"],
            self.db.execute("SELECT count(*) FROM research_jobs WHERE state='done'").fetchone()[0])

    def test_reconcile_replay_forecast_and_pause(self):
        for stress in range(8):
            self.study(256,stress)
        key,p=self.study(512,done=False)
        self.cycle()
        state=k.load(self.base)
        self.assertEqual(state["previous"]["counts"]["study_replayed"],8)
        self.assertEqual(len(k.dashboard(self.base)["departments"]),12)
        self.assertIn(key,state["forecasts"])
        forecast=state["forecasts"][key]
        self.finish(key,p,forecast["at"]+1)
        k.step(self.base,64)
        self.assertEqual(k.dashboard(self.base)["forecast"]["n"],1)
        # Corrupt a measurement and ensure it is excluded from next census.
        with self.db:
            self.db.execute("UPDATE discovery_measurements SET control='{}' WHERE job=?",(key,))
        self.cycle()
        self.assertEqual(k.dashboard(self.base)["counts"]["study_unrecoverable"],1)
        ledger.control(self.db,{"mode":"paused"})
        previous=k.load(self.base)
        k.step(self.base,64)
        self.assertEqual(k.load(self.base),previous)

    def test_structural_replay_cache_exact_input_and_hmac(self):
        from athena import learning_proofs
        identity,p=self.study(256)
        with patch.object(d,"measure",wraps=d.measure) as measured:
            self.cycle()
            self.assertGreaterEqual(measured.call_count,2)
        with patch.object(d,"measure",wraps=d.measure) as measured:
            self.cycle()
            self.assertEqual(measured.call_count,0)
        self.assertEqual(k.dashboard(self.base)["counts"]["study_proof_reused"],1)
        # Each successful replay still uses the current recipe/report and
        # both measurements. Changed bytes with unchanged report -> recheck.
        with self.db:
            self.db.execute("UPDATE discovery_measurements SET control='{}' WHERE job=?",(identity,))
        with patch.object(d,"measure",wraps=d.measure) as measured:
            self.cycle()
            self.assertGreaterEqual(measured.call_count,2)
        self.assertEqual(k.dashboard(self.base)["counts"]["study_unrecoverable"],1)
        # Restore original exact input, then corrupt the derived MAC.
        with self.db:
            self.db.execute("UPDATE discovery_measurements SET control=? WHERE job=?",
                            (json.dumps(d.measure(p,"A")[0]),identity))
        with closing(sqlite3.connect(self.base/learning_proofs.NAME/"replay.db")) as cache,cache:
            cache.execute("UPDATE proofs SET mac='bad'")
        with patch.object(d,"measure",wraps=d.measure) as measured:
            self.cycle()
            self.assertGreaterEqual(measured.call_count,2)
        with closing(sqlite3.connect(self.base/learning_proofs.NAME/"replay.db")) as cache,cache:
            cache.execute("UPDATE proofs SET checked=0")
        with patch.object(d,"measure",wraps=d.measure) as measured:
            self.cycle()
            self.assertGreaterEqual(measured.call_count,2)

    def test_group_cutoff_matches_uncached_reference(self):
        scan=k.blank()
        expected=k.blank()
        for i in range(4000):
            key=str(i%2000)
            for state in (scan,expected):
                if state is expected:
                    state.pop("rank_cutoff",None)
                g=k.group(state,key,key)
                if g:
                    g["n"]+=1
        self.assertEqual(scan["groups"],expected["groups"])
        self.assertEqual(scan["counts"],expected["counts"])

    def test_packet_path_adapts_to_real_cost_and_retries(self):
        state={}
        self.assertFalse(k.packet_path(state,True))
        k.packet_cost(state,False,{"packet_path":"source"},100,.1)
        self.assertTrue(k.packet_path(state,True))
        k.packet_cost(state,True,{"packet_path":"projection"},100,.2)
        self.assertFalse(k.packet_path(state,True))
        # A forced probe on a later changed/slow source can reverse selection.
        state["packet_strategy"]["batches"]=31
        self.assertTrue(k.packet_path(state,True))
        for _ in range(12):
            k.packet_cost(state,True,{"packet_path":"projection"},100,.01)
        self.assertTrue(k.packet_path(state,True))
        k.packet_cost(state,True,{"packet_path":"source"},100,.5)
        self.assertFalse(k.packet_path(state,True))
        self.assertFalse(k.packet_path(state,False))

    def test_budget_and_backlog(self):
        self.assertGreater(k.budget(64,0,0),k.budget(64,64,0))
        self.assertEqual(k.budget(64,0,100),16)
        self.assertLessEqual(k.budget(100000,0,0),512)

    def test_stale_prediction_cannot_be_counted(self):
        key,p=self.study(256,done=False)
        state=k.load(self.base)
        state["forecasts"][key]=dict(at=time.time(),p=.9,recipe_digest=d.digest(p))
        self.finish(key,p,time.time()-10)
        k.forecasts(self.db,state)
        self.assertEqual(state["scores"],{"excluded":1})

    def test_changed_objective_excluded_even_with_same_condition(self):
        key,p=self.study(256,done=False)
        state=k.load(self.base)
        state["forecasts"][key]=dict(at=time.time()-10,p=.9,recipe_digest=d.digest(p))
        changed=dict(p,objective="touched")
        self.assertEqual(f.signature(p),f.signature(changed))
        with self.db:
            self.db.execute("UPDATE research_jobs SET recipe=? WHERE id=?",(json.dumps(changed),key))
        self.finish(key,changed,time.time()-1)
        k.forecasts(self.db,state)
        self.assertEqual(state["scores"],{"excluded":1})

    def test_nomination_respects_pause_and_deduplication(self):
        key,p=self.study(256)
        source=dict(id=key,report="fixture-"+key)
        target=dict(p,stress=7)
        self.assertTrue(k.nominate(self.db,target,source,"test"))
        self.assertFalse(k.nominate(self.db,target,source,"test"))
        ledger.control(self.db,{"mode":"paused"})
        self.assertFalse(k.nominate(self.db,dict(p,stress=6),source,"test"))
