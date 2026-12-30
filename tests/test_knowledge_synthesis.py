from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import time
import unittest
from unittest.mock import patch

from athena import discovery as d, discovery_frontier as f, knowledge_learning as k
from athena import knowledge_synthesis as s, ledger, research, work_queue as q


class Synthesis(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        q.seed(self.db)

    def trial(self,lab,n,outcome,review="pending",question="Does the transform preserve data?"):
        identity=f"{lab}-{n:05d}"
        result=dict(lab=lab,case=n,outcome=outcome,question=question,input_sha256="a"*64)
        with self.db:
            self.db.execute("""INSERT INTO trials(id,lab,number,state,review,result,digest,finished)
                VALUES(?,?,?,'done',?,?,?,?)""",
                (identity,lab,n,review,research.dump(result),research.digest(result),time.time()))
        return identity

    def cycle(self):
        old=k.load(self.base)["cycles"]
        for _ in range(200):
            k.step(self.base,64,census_only=True)
            if k.load(self.base)["cycles"]>old:
                return k.dashboard(self.base)["synthesis"]
        self.fail("census did not complete")

    def test_actual_ledger_negative_review_withdrawal_and_transfer(self):
        a=self.trial("LAB-001",50001,"Positive","accepted")
        b=self.trial("FRA-01",50002,"Negative")
        self.trial("LAB-003",50003,"Mixed","rejected")
        with self.db:
            self.db.execute("INSERT INTO cross_checks VALUES(?,?,?,?,?,?)",
                            ("LAB-001","FRA-01","question","Positive",a,b))
        view=self.cycle()
        link=view["relationships"][0]
        self.assertEqual(link["kind"],"Contrasting outcomes")
        self.assertEqual(link["outcomes"],{"Positive":1,"Negative":1})
        self.assertEqual({x["id"] for x in link["examples"]},{a,b})
        self.assertTrue(link["shared_input_witness"])
        self.assertEqual(view["transfers"][0]["target"],b)
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?",(b,))
        new=self.cycle()
        self.assertEqual(new["relationships"],[])
        self.assertEqual(new["transfers"][0]["review"],"rejected")
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE id IN (?,?)",(a,b)).fetchone()[0],2)

    def test_projection_and_raw_path_extract_identical_question_index(self):
        a=self.trial("LAB-001",50001,"Positive","accepted")
        b=self.trial("FRA-01",50002,"Negative")
        raw={"scan":k.blank(),"cycles":0}
        cached={"scan":k.blank(),"cycles":0}
        k.scan_step(self.db,raw,64)
        with patch("athena.analytics.learning_batch", return_value=[
            (r[0],r[1],r[2],r[3],"done",r[4],
             (["Does the transform preserve data?",r[5],"a"*64,None],True),True)
            for r in [(self.db.execute("SELECT rowid FROM trials WHERE id=?",(a,)).fetchone()[0],a,"LAB-001",50001,"accepted","Positive"),
                      (self.db.execute("SELECT rowid FROM trials WHERE id=?",(b,)).fetchone()[0],b,"FRA-01",50002,"pending","Negative")]
        ]):
            k.scan_step(self.db,cached,64,base=self.base)
        x=raw["scan"]["synthesis"].copy()
        y=cached["scan"]["synthesis"].copy()
        x.pop("started"); y.pop("started")
        self.assertEqual(x,y)

    def test_bounded_graph_counts_omissions_and_preserves_exact_matching(self):
        scan=k.blank()
        for i in range(2000):
            for lab,outcome in (("A","Positive"),("B","Negative")):
                s.observe(scan,f"{lab}-{i}",lab,"pending",f"question {i}",outcome,None)
        idx=scan["synthesis"]
        self.assertLessEqual(len(idx["questions"]),s.MAX_QUESTIONS)
        self.assertEqual(sum(g["n"] for g in idx["questions"].values())+idx["omitted"],4000)
        state={"scan":scan,"previous":None,"cycles":0}
        self.assertLessEqual(len(s.dashboard(state)["relationships"]),s.MAX_VIEW)
        scan=k.blank()
        s.observe(scan,"a","A","accepted","x"*241+"a","Positive",None)
        s.observe(scan,"b","B","accepted","x"*241+"b","Negative",None)
        self.assertEqual(s.dashboard(dict(scan=scan,previous=None,cycles=0))["relationships"],[])

    def test_legacy_scan_marked_partial_and_pause_unchanged(self):
        state=k.load(self.base)
        del state["scan"]["synthesis"]
        from athena import maintenance
        maintenance.write(self.base,k.FILE,json.dumps(state))
        self.assertTrue(k.load(self.base)["scan"]["synthesis"]["partial"])
        self.assertEqual(self.cycle()["status"],"Partial rolling pass")
        self.assertEqual(self.cycle()["status"],"Reconciled rolling pass")
        ledger.control(self.db,{"mode":"paused"})
        old=k.load(self.base)
        k.step(self.base,64)
        self.assertEqual(old,k.load(self.base))

    def test_adaptive_allocation_is_bounded_and_yields_under_pressure(self):
        last=dict(source="trials",budget=64,rows=64,scan_seconds=.1,source_latest=10000,source_cursor=10)
        self.assertEqual(k.budget(48,48,0,last),128)
        self.assertEqual(k.budget(48,48,1,last),16)
        self.assertEqual(k.budget(48,48,0,last,pressure=1),32)
        self.assertEqual(k.budget(48,48,0,dict(last,scan_seconds=1)),32)
        self.assertLessEqual(k.budget(48,48,0,dict(last,budget=512,rows=512)),512)

    def test_read_only_graph_under_wal_writer(self):
        self.trial("LAB-001",50001,"Positive")
        self.trial("FRA-01",50002,"Negative")
        # Hold the actual SQLite writer lock before the read-only census.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            k.step(self.base,64,census_only=True)
            self.assertEqual(k.load(self.base)["scan"]["synthesis"]["observations"],2)
        finally:
            self.db.rollback()

    def study(self,family,op):
        p=d.recipe(family,256,0,"Bs",[32,[]],[32,[op]])
        with self.db:
            self.assertTrue(f._add(self.db,p,"fixture",[]))
            key=self.db.execute("SELECT job FROM discovery_questions WHERE signature=?",(f.signature(p),)).fetchone()[0]
            a,b=d.measure(p,"A")[0],d.measure(p,"B")[0]
            self.db.execute("UPDATE research_jobs SET state='done',report=?,started=?,finished=? WHERE id=?",
                            ("fixture-"+key,time.time()-1,time.time(),key))
            self.db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",(key,"fixture-"+key,json.dumps(a),json.dumps(b)))
            f.record_merit(self.db,dict(id=key,params=p,report="fixture-"+key,revision="fixture",topic=d.TOPIC),a,b)
        return key,p

    def test_composite_provenance_and_existing_admission(self):
        a,_=self.study("multichannel","delta")
        b,_=self.study("terrain","planes")
        self.cycle()
        state=k.load(self.base)
        k.composite_challenge(self.base,state)
        self.assertEqual(state.get("composite_nominated"),1)
        row=self.db.execute("SELECT sources FROM discovery_leads WHERE motive LIKE 'STD-KSE-01:%'").fetchone()
        self.assertEqual({v["id"] for v in json.loads(row[0])},{a,b})
        ledger.control(self.db,{"mode":"paused"})
        old=state["composite_nominated"]
        k.composite_challenge(self.base,state)
        self.assertEqual(state["composite_nominated"],old)

    def test_composite_rechecks_exact_receipt_at_admission(self):
        a,p=self.study("multichannel","delta")
        b,_=self.study("terrain","planes")
        first=self.db.execute(k.STUDY_SQL+" WHERE j.id=?",(a,)).fetchone()
        second=self.db.execute(k.STUDY_SQL+" WHERE j.id=?",(b,)).fetchone()
        expected=[(a,k._study_snapshot(first)),(b,k._study_snapshot(second))]
        with self.db:
            self.db.execute("UPDATE discovery_measurements SET control='{}' WHERE job=?",(b,))
        target=dict(p,stress=7)
        self.assertFalse(k.nominate(self.db,target,dict(id=a,report=first["report"]),"stale",
                                    additional=[dict(id=b,report=second["report"])],expected=expected))
        self.assertIsNone(self.db.execute("SELECT 1 FROM discovery_leads WHERE signature=?",(f.signature(target),)).fetchone())


if __name__=="__main__":
    unittest.main()
