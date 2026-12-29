"""Real bounded synthetic measurements with a 64-slot shared ledger."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import discovery as d, discovery_frontier as f, ledger, meta
from athena import research, result_journal as journal, trial_review, work_queue as q, execution, instrument


class JournalThroughput(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.db=self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db,{"slots":64,"seconds":60})
        ledger.control(self.db,{"mode":"running"})
        self.journal=journal.Journal(self.base)
        self.engine=research.engine()
        q.seed(self.db)

    def measurement(self,job):
        arms=[d.probe(job["params"],arm) for arm in "ABBA"]
        row={"parent":job["parent"],"depth":job["depth"],"lab_pin":job["lab_pin"],
             "claim":job["id"],"params":job["params"],"topic":job["topic"],
             "revision":job["revision"],"attempt":job["attempts"],
             "id":f'study-{job["stamp"]}',"arms":arms,"decision":d.compare(job["params"],arms)}
        return journal.stage(self.journal,"study",job,self.engine,row)

    def test_mixed_64_slots_replenish_and_publish_while_writer_locked(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done',finished=1")
            for i in range(48):
                case=research.sweep(2,i)
                result=research.investigate("LAB-001",case)
                identity=ledger.propose(self.db,"LAB-001",case,None,"fixture",1) or f"LAB-001-{case:05d}"
                self.db.execute("UPDATE trials SET state='done',result=?,digest=?,finished=? WHERE id=?",
                    (research.dump(result),research.digest(result),i,identity))
        # Historical volume only: synthetic placeholders are never scientific
        # evidence; the earlier 48 valid trials are the review cohort.
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,state,finished)
                VALUES(?,'LAB-001',?,'done',1000000)""",
                ((f"historical-{i}",1000000+i) for i in range(66000)))
            trial_review.seed(self.db)
        self.db.execution_window=window=execution.Window()
        instrument.drain()
        with ThreadPoolExecutor(64) as pool:
            for wave in range(3):
                f.refill(self.db,64,{})
                reviews=trial_review.claim(self.db,16)
                studies=q.claim(self.db,64,{})
                self.assertEqual((len(reviews),len(studies)),(16,48))
                self.assertEqual(trial_review.occupied(self.db)+q.occupied(self.db),64)
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    tasks=[pool.submit(journal.perform_review,self.journal,self.base,j,self.engine) for j in reviews]
                    tasks += [pool.submit(self.measurement,j) for j in studies]
                    receipts=[task.result(timeout=60) for task in tasks]
                    for job,receipt in zip(reviews+studies,receipts):
                        window.release(self.journal,job,receipt)
                    self.assertEqual(len(list(self.journal.pending())),64*(wave+1))
                    self.assertEqual(trial_review.occupied(self.db)+q.occupied(self.db),0)
                finally:
                    self.db.rollback()
                # A separate connection cannot borrow director-local authority.
                with closing(ledger.connect(self.base)) as external:
                    self.assertEqual(trial_review.occupied(external)+q.occupied(external),64*(wave+1))
                    self.assertEqual(q.claim(external,64,{}),[])
            self.assertEqual(execution.remaining(self.db,64),0)
            self.assertEqual(q.claim(self.db,64,{}),[])
            self.assertEqual(trial_review.claim(self.db,64,elastic=True),[])
            controller=meta.ProjectionBudget()
            while window.pending:
                batch=window.batch(controller.select(len(window.pending)))
                journal.project_many(self.journal,self.db,[entry for _,entry in batch],self.engine)
                controller.observe(.35,len(batch),len(window.pending))
                for job,_ in batch:
                    window.retire(job)
            self.assertEqual(execution.remaining(self.db,64),192)
            self.assertEqual(trial_review.occupied(self.db)+q.occupied(self.db),0)
            self.assertEqual(list(self.journal.pending()),[])
        counters,departments=instrument.drain()
        self.assertEqual(counters["jobs"],144)
        self.assertEqual(next(d["calls"] for d in departments if d["name"]=="Journal META review committed"),48)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],144)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],192)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)

    def test_acknowledged_inflight_receipt_remains_in_backlog_until_retired(self):
        job=ledger.claim(self.db,{"LAB-001"})
        result=research.investigate(job["lab"],job["number"])
        entry=journal.stage(self.journal,"trial",job,self.engine,result)
        self.db.execution_window=window=execution.Window()
        window.release(self.journal,job,entry)
        window.inflight=window.batch(1)
        bound=execution.remaining(self.db,64)
        with closing(ledger.connect(self.base)) as projector:
            journal.project_many(self.journal,projector,[entry],self.engine)
        self.assertEqual(execution.remaining(self.db,64),bound)
        window.retire(job)
        window.inflight=()
        self.assertEqual(execution.remaining(self.db,64),192)

    def test_analysis_debt_and_elastic_review_headroom(self):
        job=ledger.claim(self.db,{"LAB-001"})
        result=research.investigate(job["lab"],job["number"])
        entry=journal.stage(self.journal,"trial",job,self.engine,result)
        self.db.execution_window=window=execution.Window()
        window.release(self.journal,job,entry)
        window.inflight=window.batch(1)
        with closing(ledger.connect(self.base)) as projector:
            journal.project_many(self.journal,projector,[entry],self.engine,defer_analysis=True)
        self.assertEqual(execution.debt(self.db),job["cost"])
        window.defer(job)
        window.inflight=()
        self.assertEqual(execution.debt(self.db),job["cost"])
        window.review_headroom=job["cost"]
        self.assertEqual(execution.remaining(self.db,64,science=True),192-2*job["cost"])
        self.assertEqual(execution.remaining(self.db,64),192-job["cost"])
        window.review_headroom=0
        self.assertEqual(execution.remaining(self.db,64,science=True),192-job["cost"])
        journal.replay(self.journal,self.db,self.engine)
        del window.analysis[execution.identity(job)]
        self.assertEqual(execution.debt(self.db),0)

    def test_merit_replication_contradiction_and_no_duplicate_credit(self):
        def record(size,stress,a,b):
            p=d.recipe("multichannel",size,stress,"Bs",[32,["xor"]],[32,["xor","planes"]])
            job={"id":q.add(self.db,d.TOPIC,p),"params":p,"topic":d.TOPIC,
                 "revision":"fixture","report":"fixture"}
            values=lambda x:dict(Bs=x,touched=100,unrecovered=32)
            f.record_merit(self.db,job,values(a),values(b))
            return job,values(a),values(b)
        def score():
            return tuple(self.db.execute("SELECT n,"+f.MERIT_SCORE+" FROM discovery_merit m").fetchone())
        with self.db:
            job,a,b=record(256,3,100,60)
            first=score()
            f.record_merit(self.db,job,a,b)
            self.assertEqual(score(),first)
            record(512,3,100,60)
            second=score()
            self.assertGreater(second[1],first[1])
            record(1024,3,60,100)
            self.assertLess(score()[1],second[1])
        self.assertEqual(score()[0],3)
        self.assertTrue(self.db.execute("SELECT 1 FROM discovery_leads WHERE motive='Scale independently measured effect'").fetchone())

    def test_adaptive_projection_limits(self):
        budget=meta.ProjectionBudget()
        budget.observe(.001,8)
        self.assertEqual(budget.limit,16)
        budget.observe(.001,16)
        self.assertEqual(budget.limit,32)
        for _ in range(8):
            budget.observe(.5,0)
        self.assertEqual(budget.limit,1)


    def test_study_receipt_claim_mismatch_and_crash_after_projection(self):
        from unittest.mock import patch
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
        f.refill(self.db,4,{})
        job=q.claim(self.db,1,{})[0]
        receipt=self.measurement(job)
        record=self.journal.read(receipt.path)
        self.journal.retire(receipt.path,record)
        body=record["body"]
        body["job"]["metric"]="unrecovered"
        bad=self.journal.append(record["key"],body)
        with self.assertRaisesRegex(journal.JournalError,"durable claim"):
            journal.project(self.journal,self.db,bad,self.engine)
        self.assertTrue(bad.exists())
        self.assertEqual(q.occupied(self.db),1)
        self.journal.retire(bad,self.journal.read(bad))
        receipt=self.measurement(job)
        with patch.object(self.journal,"retire_many",side_effect=journal.JournalError("crash")):
            with self.assertRaises(journal.JournalError):
                journal.project(self.journal,self.db,receipt.path,self.engine)
        self.assertEqual(q.occupied(self.db),0)
        before=list(self.db.iterdump())
        self.assertEqual(journal.replay(self.journal,self.db,self.engine),1)
        self.assertEqual(list(self.db.iterdump()),before)

    def test_precomputed_proposals_and_batched_derivation_replay(self):
        from unittest.mock import patch
        from dataclasses import replace
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
        f.refill(self.db,8,{})
        jobs=q.claim(self.db,8,{})
        self.assertEqual(len(jobs),8)
        entries=[self.measurement(job) for job in jobs]
        self.assertTrue(all(entry.learning is not None for entry in entries))
        # Primary projection is independent of the proposal plan.
        self.assertEqual(journal.project_many(self.journal,self.db,entries,self.engine,defer_analysis=True),
                         {entry.path for entry in entries})
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],0)
        # A failure after writing merit/markers must roll back the entire batch,
        # leaving the durable verified results and replay markers intact.
        with patch.object(f,"_leads",side_effect=journal.JournalError("injected lead failure")):
            with self.assertRaises(journal.JournalError):
                journal.project_many(self.journal,self.db,entries,self.engine)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts WHERE key LIKE 'analysis-pending:%'").fetchone()[0],8)
        self.assertEqual(len(list(self.journal.pending())),8)
        # Recompute for receipt replay, and compare plans to worker-computed values.
        for entry in entries:
            self.assertEqual(journal.prepare(self.journal,self.db,entry.path,self.engine).learning,entry.learning)
        journal.project_many(self.journal,self.db,[replace(entry,learning=None) for entry in entries],self.engine)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],8)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts WHERE key LIKE 'analysis-pending:%'").fetchone()[0],0)
        self.assertEqual(journal.replay(self.journal,self.db,self.engine),0)
        before=self.db.execute("SELECT sum(n) FROM discovery_merit").fetchone()[0]
        f.history_step(self.db)
        self.assertEqual(self.db.execute("SELECT sum(n) FROM discovery_merit").fetchone()[0],before)

    def test_timed_receipt_claim_must_match(self):
        from athena import timed_studies
        with self.assertRaisesRegex(ValueError,"claim mismatch"):
            timed_studies.outcome({"id":"real","topic":"test","revision":"r","stamp":3,
                "kind":"storage","params":{"mode":"daily"}},
                {"claim":"other","topic":"test","revision":"r","id":"study-3","mode":"daily"})


    def test_journal_admission_reserve(self):
        from unittest.mock import patch
        from collections import namedtuple
        disk=namedtuple("Disk","total used free")
        with patch.object(journal.shutil,"disk_usage",return_value=disk(2**31,0,journal.RESERVE)):
            self.assertFalse(journal.admission_ready(self.base))
        with patch.object(journal.shutil,"disk_usage",return_value=disk(2**31,0,journal.RESERVE+journal.MAX_RECORD)):
            self.assertTrue(journal.admission_ready(self.base))


    def test_library_and_rules_receive_real_replicated_studies_without_acceptance(self):
        from athena import discoveries, rules
        import json
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
            for size in (256,512,1024):
                # Search a fixed, known bounded multichannel comparison.
                p=d.recipe("multichannel",size,0,"Bs",[size,["xor"]],[size,["xor","planes"]])
                q.add(self.db,d.TOPIC,p)
        for job in q.claim(self.db,64,{}):
            receipt=self.measurement(job)
            journal.project_many(self.journal,self.db,[receipt],self.engine)
        findings=f.library_findings(self.db)
        self.assertTrue(findings)
        self.assertIn("bit-plane transformation",findings[0]["title"])
        files=discoveries.build([],studies=findings)
        self.assertIn(b"Preliminary synthetic study",files[findings[0]["page"]])
        self.assertEqual(json.loads(files["register.json"])["records"],[])
        self.assertTrue(json.loads(files["register.json"])["study_findings"])
        with self.assertRaises(ValueError):
            discoveries.build([],public=True,studies=findings)
        report=rules.report(self.db,self.base)
        found=[r for g in report["groups"] if g["name"]=="Notable" for r in g["rules"] if r["id"].startswith("study/")]
        self.assertEqual(found[0]["accepted"],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)

    def test_publication_can_use_reserved_cohort_space(self):
        from unittest.mock import patch
        from collections import namedtuple
        disk=namedtuple("Disk","total used free")
        with patch.object(journal.shutil,"disk_usage",return_value=disk(2**31,0,journal.RESERVE-journal.MAX_RECORD)):
            self.assertFalse(journal.admission_ready(self.base))
            self.assertTrue(self.journal.append("already admitted",{"x":1}).is_file())


    def test_single_slot_priority_credit_preserves_fifo(self):
        with self.db:
            self.db.execute("UPDATE research_jobs SET state='done'")
            parent_recipe=d.recipe("multichannel",256,0,"Bs",[32,["xor"]],[32,["xor","planes"]])
            parent=q.add(self.db,d.TOPIC,parent_recipe)
            self.db.execute("UPDATE research_jobs SET state='done' WHERE id=?",(parent,))
            job=q.unpack(self.db.execute("SELECT * FROM research_jobs WHERE id=?",(parent,)).fetchone())
            f.record_merit(self.db,job,dict(Bs=100,touched=100,unrecovered=32),
                           dict(Bs=1,touched=100,unrecovered=32))
            old=[q.add(self.db,d.TOPIC,d.recipe("sparse",256,stress,"Bs",[32,["xor"]],[32,["planes"]])) for stress in range(4)]
            favored=[q.add(self.db,d.TOPIC,d.recipe("multichannel",512,stress,"Bs",[32,["xor"]],[32,["xor","planes"]]),job) for stress in range(4)]
        selected=[]
        for _ in range(4):
            claimed=q.claim(self.db,1,{})[0]
            selected.append(claimed["id"])
            with self.db:
                self.db.execute("UPDATE research_jobs SET state='done' WHERE id=?",(claimed["id"],))
        self.assertEqual(selected[0],old[0])
        self.assertGreaterEqual(sum(i in old for i in selected),2)
        self.assertTrue(any(i in favored for i in selected))
