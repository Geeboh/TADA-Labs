"""Projection work scales with bounded batches and preserves all provenance."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import discovery as d, discovery_frontier as f, instrument, ledger
from athena import research, result_journal as journal, trends, trial_review, work_queue as q


class ProjectionCosts(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"mode":"running"})
        q.seed(self.db)

    def test_grouped_leads_retain_links_and_first_motive(self):
        def recipe(stress):
            return d.recipe("multichannel",256,stress,"Bs",[32,[]],[32,["delta"]])
        with self.db:
            f._add(self.db,recipe(0),"already asked",[])
            batch=[(recipe(i),name,[{"id":name}],None) for i in range(8) for name in ("first","second")]
            sql=[]
            self.db.set_trace_callback(sql.append)
            f._leads(self.db,batch)
            self.db.set_trace_callback(None)
            self.assertLessEqual(sum("discovery_" in s for s in sql),3)
            f._leads(self.db,batch)
            self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_links").fetchone()[0],16)
            self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_leads WHERE motive='first'").fetchone()[0],7)
            self.assertFalse(self.db.execute("SELECT 1 FROM discovery_leads WHERE motive='second'").fetchone())

    def test_history_replay_excludes_changed_or_missing_reports(self):
        jobs=[]
        with self.db:
            for i,(state,report) in enumerate((("done","new"),("done",None),("failed","r"),("done","r"))):
                p=d.recipe("multichannel",256,i,"Bs",[32,[]],[32,["delta"]])
                job=q.add(self.db,d.TOPIC,p)
                jobs.append(job)
                self.db.execute("UPDATE research_jobs SET state=?,report=? WHERE id=?",(state,report,job))
                a,b=(json.dumps(d.measure(p,k)[0]) for k in "AB")
                self.db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",(job,"r",a,b))
        for _ in range(2):
            f.history_step(self.db)
            self.assertEqual([r[0] for r in self.db.execute("SELECT job FROM discovery_merit_sources")],[jobs[-1]])
            self.assertEqual(self.db.execute("SELECT sum(n) FROM discovery_merit").fetchone()[0],1)
            self.assertFalse(set(jobs[:-1]) & {r[0] for r in self.db.execute("SELECT parent FROM discovery_leads")})

    def test_review_order_legacy_null_ties_and_changed_digest(self):
        ledger.control(self.db,{"slots":8,"seconds":60})
        with self.db:
            for i,stamp in enumerate((9,None,2,2,None,None,1)):
                self.db.execute("""INSERT INTO trials(id,lab,number,finished,digest,state)
                    VALUES(?,'LAB-001',?,?,?,'done')""",(f"test-{i}",i+50,stamp,"digest"))
            self.db.execute("UPDATE meta_trial_reviews SET digest='changed' WHERE trial='test-1'")
        first=trial_review.claim(self.db,1,elastic=True)
        rest=trial_review.claim(self.db,8,elastic=True)
        self.assertEqual([j["id"] for j in first+rest],[f"test-{i}" for i in (4,5,6,2,3,0)])
        self.assertEqual(self.db.execute("SELECT state FROM meta_trial_reviews WHERE trial='test-1'").fetchone()[0],"queued")

    def test_trend_replay_uses_exact_timestamp_and_id_cutoff(self):
        case=research.sweep(10,2)
        packet=json.dumps(dict(question="q",outcome="Negative"))
        with self.db:
            for i in range(19):
                finish=10+i if i<16 else (25,26,None)[i-16]
                start=(finish or 0)-(1 if i<8 else 5)
                self.db.execute("""INSERT INTO trials(id,lab,number,started,finished,allocated,result,state)
                    VALUES(?,'LAB-001',?,?,?,1,?,'done')""",(f"sample-{i:02d}",case+i-15,start,finish,packet))
            targets=[]
            def propose(db,lab,number,*rest):
                targets.append(number)
                return "target"
            trends.reconsider(self.db,propose,"sample-15","LAB-001",case)
            self.assertEqual(targets,[research.sweep(9,2)])

    def test_projection_stages_and_duplicate_guard(self):
        store=journal.Journal(self.base)
        engine=research.engine()
        job=ledger.claim(self.db,{"LAB-001"})
        result=research.investigate(job["lab"],job["number"])
        receipt=journal.stage(store,"trial",job,engine,result)
        with self.assertRaisesRegex(journal.JournalError,"Duplicate"):
            journal.project_many(store,self.db,[receipt,receipt],engine)
        self.assertTrue(receipt.path.exists())
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
        stages=[]
        with instrument.stages(stages.append):
            journal.project_many(store,self.db,[receipt],engine,defer_analysis=True)
            journal.replay(store,self.db,engine)
        self.assertLess(stages.index("Link and sync evidence archive"),stages.index("Wait for writer admission"))
        self.assertLess(stages.index("Check archive references"),stages.index("Commit ledger transaction"))
        self.assertLess(stages.index("Commit ledger transaction"),stages.index("Retire committed journal segments"))
        self.assertIn("Derive trial follow-ups",stages)
        self.assertEqual(stages[-1],"Journal batch complete")
        self.assertFalse(receipt.path.exists())
