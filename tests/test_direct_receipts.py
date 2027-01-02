"""Independent qualification of native group commit, ambiguity and replay."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from athena import (backend, evidence_store, ledger, native_receipts as n,
                    operational_storage, postgres_ledger, pg_receipt_queue, research, result_journal as j)
import test_operational_storage


class Outage(unittest.TestCase):
    def test_only_availability_errors_allow_fallback(self):
        for state,expected in (("08P01",True),("57P01",True),("40001",True),
                               ("53000",True),("42501",False),("23514",False),("42P01",False)):
            error=sqlite3.OperationalError("fixture")
            error.sqlstate=state
            self.assertEqual(n.availability(error),expected)
        self.assertTrue(n.availability(sqlite3.OperationalError("database is locked")))
        self.assertFalse(n.availability(ValueError("Wrong authority")))

    def test_bounded_retry_and_durable_fallback_with_no_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=j.Journal(Path(tmp))
            result=research.investigate("LAB-001",0)
            job={"id":"LAB-001-00000","lab":"LAB-001","number":0,"attempts":0}
            with journal.direct_pool(), patch.object(ledger,"connect",side_effect=sqlite3.OperationalError("PostgreSQL connection unavailable")) as connect:
                first=j.stage(journal,"trial",job,research.engine(),result)
                second=j.stage(journal,"trial",job,research.engine(),result)
                self.assertEqual(connect.call_count,2)
                status=journal.direct_status()
                self.assertEqual((status["submitted"],status["fallback"],status["pending"]),(2,2,0))
                self.assertTrue(status["retrying"])
            self.assertIsNone(first.record)
            self.assertEqual(first.path,second.path)
            self.assertEqual(journal.read(first.path)["sha256"],first.sha256)

    def test_integrity_error_does_not_publish_a_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal=j.Journal(Path(tmp))
            error=sqlite3.OperationalError("session setup unavailable")
            error.sqlstate="42501"
            job={"id":"LAB-001-00000","lab":"LAB-001","number":0,"attempts":0}
            with journal.direct_pool(), patch.object(ledger,"connect",side_effect=error) as connect:
                with self.assertRaises(j.JournalError):
                    j.stage(journal,"trial",job,research.engine(),research.investigate("LAB-001",0))
                self.assertEqual(connect.call_count,1)
                self.assertEqual(journal.direct_status()["failed"],1)
            self.assertEqual(list(journal.pending()),[])

    def test_group_bounds_and_receipts_wait_for_commit(self):
        with tempfile.TemporaryDirectory() as tmp, n.Pool(Path(tmp)) as pool:
            release=threading.Event()
            entered=threading.Event()
            batches=[]
            def write(batch):
                entered.set()
                self.assertTrue(release.wait(10))
                batches.append(batch)
            with patch.object(pool,"_write",side_effect=write), ThreadPoolExecutor(64) as workers:
                start=threading.Barrier(64)
                def submit(i):
                    start.wait()
                    return pool.publish(str(i),"sum",b"x")
                futures=[workers.submit(submit,i) for i in range(64)]
                try:
                    self.assertTrue(entered.wait(5))
                    self.assertFalse(any(f.done() for f in futures))
                    self.assertGreater(pool.status()["pending"],0)
                finally:
                    release.set()
                self.assertTrue(all(f.result(10) for f in futures))
                self.assertEqual(sum(map(len,batches)),64)
                self.assertLessEqual(max(map(len,batches)),n.MAX_BATCH)
                self.assertLess(len(batches),64)


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL required")
class Native(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        test_operational_storage.OperationalStorage.install_driver(self.base,psycopg)
        ledger.initialize(self.base).close()
        cfg=operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)
        self.schema=cfg["schema"]
        self.addCleanup(self.drop)
        self.db=self.enterContext(closing(ledger.connect(self.base)))
        self.assertTrue(n.supported(self.db))
        self.journal=j.Journal(self.base)
        self.engine=research.engine()
        ledger.control(self.db,{"mode":"running"})
        with self.db:
            self.db.execute("UPDATE labs SET revision=?",("a"*40,))

    def drop(self):
        import psycopg
        with psycopg.connect(self.dsn,autocommit=True) as db:
            db.execute("DROP SCHEMA "+postgres_ledger.schema_name(self.schema)+" CASCADE")
            db.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(pg_receipt_queue.projection_schema(self.schema))+" CASCADE")

    def claim(self):
        job=ledger.claim(self.db,{"LAB-001"})
        self.assertIsNotNone(job)
        return job,research.investigate(job["lab"],job["number"])

    def stage(self,job,result):
        return j.stage(self.journal,"trial",job,self.engine,result)

    def test_large_receipt_batch_exact_readback_and_conflict_rollback(self):
        def item(i):
            body={"job":{"id":f"fresh-{i}","attempts":0},"engine":"fixture",
                  "runtime":"fixture","result":{"values":str(i)*(1<<20)}}
            key=j.task_key("trial",body["job"])
            checksum=j.digest(j.encode([1,key,body]))
            return key,checksum,j.encode(dict(version=1,key=key,body=body,sha256=checksum))
        items=list(map(item,range(8)))
        first=items[0]
        with patch.object(n,"load",wraps=n.load) as load:
            n.store(self.db,items)
            load.assert_called_once_with(self.db,[x[0] for x in items],lock=True)
        n.store(self.db,items)
        self.assertEqual(n.load(self.db,[x[0] for x in items]),
                         {key:(sha,raw.decode("ascii")) for key,sha,raw in items})
        changed=j.decode_record(first[2])
        changed["body"]["result"]["values"]="z"*(1<<20)
        changed["sha256"]=j.digest(j.encode([1,first[0],changed["body"]]))
        fourth=item(9)
        with self.assertRaises(j.JournalError):
            n.store(self.db,[fourth,*items[1:7],(first[0],changed["sha256"],j.encode(changed))])
        self.assertNotIn(fourth[0],n.load(self.db,[fourth[0]]))

    def test_replay_after_durable_inbox_before_ack_and_after_primary(self):
        one,result1=self.claim()
        two,result2=self.claim()
        with self.journal.direct_pool(), patch.object(j.Journal,"append",side_effect=AssertionError("unexpected file")), patch.object(evidence_store.Store,"__init__",side_effect=AssertionError("unexpected archive")):
            first=self.stage(one,result1)
            second=self.stage(two,result2)
            self.assertTrue(first.record and second.record)
            self.assertEqual(self.db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],2)
            self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
            self.assertEqual(j.project_many(self.journal,self.db,[first],self.engine,defer_analysis=True),{first.path})
            self.assertFalse(first.path.exists())
        # No local evidence files and the writer connection has been closed.
        with closing(ledger.connect(self.base)) as reopened:
            self.assertEqual(j.replay(j.Journal(self.base),reopened,self.engine),2)
            self.assertEqual(j.replay(j.Journal(self.base),reopened,self.engine),0)
            self.assertEqual(ledger.recover(reopened),0)
            for job,result in [(one,result1),(two,result2)]:
                row=reopened.execute("SELECT state,digest,result FROM trials WHERE id=?",(job["id"],)).fetchone()
                self.assertEqual(tuple(row),("done",research.digest(result),research.dump(result)))
            self.assertEqual(reopened.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],2)
            self.assertEqual(reopened.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],0)
            self.assertEqual(backend.verify_archive(self.base,reopened),2)
        self.assertFalse(list(self.journal.pending()))

    def test_valid_hidden_receipt_recovers_from_canonical_authority(self):
        # Drain the fixture before installing the optional projection; reopen
        # with its new catalog binding before creating genuine evidence.
        ledger.control(self.db,{"mode":"stopped"})
        self.db.close()
        operational_storage.activate_indexes(self.base,receipt_queue=True)
        self.db=self.enterContext(closing(ledger.connect(self.base)))
        ledger.control(self.db,{"mode":"running"})
        job,result=self.claim()
        with self.journal.direct_pool():
            entry=self.stage(job,result)
            self.assertTrue(entry.record)
        key=j.decode_record(entry.record)["key"]
        target=pg_receipt_queue.table(self.schema)
        with self.db:
            self.db.raw.execute("DELETE FROM "+target+" WHERE key=%s",(key,))
        self.assertEqual(n.pending(self.db),[])
        self.assertEqual(j.replay(self.journal,self.db,self.engine),1)
        self.assertEqual(j.replay(self.journal,self.db,self.engine),0)
        self.assertEqual(self.db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"done")
        self.assertEqual(backend.verify_archive(self.base,self.db),1)

    def test_pinned_installer_recovers_native_and_hidden_receipts(self):
        import runpy, shutil, sys
        from athena import workspace
        source=Path(__file__).resolve().parents[1]
        current=self.base/"versions"/("a"*40)/"athena-install"
        current.parent.mkdir(parents=True)
        current.touch()
        shutil.copytree(source/"athena",current.parent/"athena",
                        ignore=shutil.ignore_patterns("__pycache__"))
        bin_dir=self.base/"fixture-bin"
        bin_dir.mkdir()
        omp=bin_dir/"omp"
        omp.write_text("#!/bin/sh\nprintf 'true\\n'\n")
        omp.chmod(0o700)
        ledger.control(self.db,{"mode":"stopped"})
        self.db.close()
        operational_storage.activate_indexes(self.base,receipt_queue=True)
        self.db=self.enterContext(closing(ledger.connect(self.base)))
        ledger.control(self.db,{"mode":"running"})
        one,result=self.claim()
        two,result2=self.claim()
        with patch.object(workspace,"ROOT",current.parent), self.journal.direct_pool():
            first=self.stage(one,result)
            second=self.stage(two,result2)
            self.assertTrue(first.record and second.record)
            j.project_many(self.journal,self.db,[first],self.engine,defer_analysis=True)
        # Ensure one obligation is missing from the derived worklist.
        key=j.decode_record(second.record)["key"]
        with self.db:
            self.db.raw.execute("DELETE FROM "+pg_receipt_queue.table(self.schema)+" WHERE key=%s",(key,))
        self.db.close()
        app=runpy.run_path(str(source/"athena-install"))
        with patch.dict(app["recover_pinned_journal"].__globals__,dict(
            runtime_python=lambda *_:sys.executable,
            ENV=dict(os.environ,PATH=str(bin_dir)+":"+os.environ.get("PATH","")))):
            app["recover_pinned_journal"](self.base,current,force=True)
        with closing(ledger.connect(self.base)) as db:
            j.require_analysis_drained(db)
            for job,answer in ((one,result),(two,result2)):
                row=db.execute("SELECT state,digest FROM trials WHERE id=?",(job["id"],)).fetchone()
                self.assertEqual(tuple(row),("done",research.digest(answer)))
            self.assertEqual(backend.verify_archive(self.base,db),2)

    def test_ambiguous_commit_fallback_reconciles_exactly_once(self):
        job,result=self.claim()
        with self.journal.direct_pool():
            write=self.journal._direct_pool._write
            def uncertain(batch):
                write(batch)
                raise sqlite3.OperationalError("Native commit failed; outcome may be uncertain")
            with patch.object(self.journal._direct_pool,"_write",side_effect=uncertain) as attempts:
                fallback=self.stage(job,result)
                self.assertEqual(attempts.call_count,2)
            self.assertIsNone(fallback.record)
            self.assertTrue(fallback.path.exists())
            self.assertEqual(self.journal.direct_status()["fallback"],1)
            self.assertEqual(self.db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],1)
        # Native and local copies are identical even if both commits appeared
        # to fail. There is no duplicate archive, evidence, or derivation.
        with closing(ledger.connect(self.base)) as reopened:
            self.assertEqual(j.replay(self.journal,reopened,self.engine),1)
            self.assertEqual(j.replay(self.journal,reopened,self.engine),0)
            self.assertEqual(reopened.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],1)
            self.assertEqual(reopened.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],0)
            self.assertEqual(backend.verify_archive(self.base,reopened),1)
        self.assertFalse(fallback.path.exists())

    def test_conflicting_duplicate_rolls_back_and_no_ack(self):
        job,result=self.claim()
        with self.journal.direct_pool():
            entry=self.stage(job,result)
            record=j.decode_record(entry.record)
            record["body"]["job"]["cost"]+=1
            checksum=j.digest(j.encode([1,record["key"],record["body"]]))
            record["sha256"]=checksum
            with self.assertRaises(j.JournalError):
                self.journal._direct_pool.publish(record["key"],checksum,j.encode(record))
            self.assertEqual(self.db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],1)
            self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
        self.assertFalse(list(self.journal.pending()))

    def test_tampered_durable_bytes_fail_closed(self):
        job,result=self.claim()
        with self.journal.direct_pool():
            entry=self.stage(job,result)
        with self.db:
            self.db.execute("UPDATE receipt_objects SET record=?",("{}",))
        with self.assertRaises(j.JournalError):
            j.project_many(self.journal,self.db,[entry],self.engine,defer_analysis=True)
        with self.assertRaises(j.JournalError):
            j.replay(self.journal,self.db,self.engine)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"running")

    def test_conflicting_acknowledgment_detected_on_restart(self):
        job,result=self.claim()
        with self.journal.direct_pool():
            entry=self.stage(job,result)
        j.project_many(self.journal,self.db,[entry],self.engine)
        with self.db:
            self.db.execute("UPDATE projected_receipts SET sha256=? WHERE key=?",
                            ("0"*64,j.decode_record(entry.record)["key"]))
        with self.assertRaises(j.JournalError):
            j.replay(self.journal,self.db,self.engine)

    def test_four_real_native_derivation_workers_and_atomic_rollback(self):
        from athena import discovery as d, discovery_frontier as f, work_queue as q, projection, execution, meta
        ledger.control(self.db,{"slots":64,"seconds":60})
        with self.db:
            for family,block,op in (("terrain",64,"xor"),("multichannel",32,"planes"),
                                    ("imagery",128,"delta"),("periodic",256,"reverse")):
                for size in (256,512):
                    for stress in range(8):
                        q.add(self.db,d.TOPIC,d.recipe(family,size,stress,"Bs",[block,[]],[block,[op]]))
        jobs=q.claim(self.db,64,{})
        self.assertEqual(len(jobs),64)
        # Choose four intentionally disjoint families in receipt FIFO order.
        jobs.sort(key=lambda job:job["params"]["family"])
        window=execution.Window()
        entries=[]
        with self.journal.direct_pool():
            for job in jobs:
                arms=[d.probe(job["params"],arm) for arm in "ABBA"]
                row={"parent":job["parent"],"depth":job["depth"],"lab_pin":job["lab_pin"],
                     "claim":job["id"],"params":job["params"],"topic":job["topic"],"revision":job["revision"],
                     "attempt":job["attempts"],"id":f'study-{job["stamp"]}',"arms":arms,
                     "decision":d.compare(job["params"],arms)}
                entry=j.stage(self.journal,"study",job,self.engine,row)
                entries.append(entry)
                window.release(self.journal,job,entry)
        for start in range(0,64,16):
            self.assertEqual(len(j.project_many(self.journal,self.db,entries[start:start+16],self.engine,defer_analysis=True)),16)
        for job in jobs:
            window.defer(job)
        self.assertEqual(len(projection.independent_tail(list(window.analysis.values())[:16],
                                                        list(window.analysis.values())[16:])),16)
        with patch.object(f,"_leads",side_effect=RuntimeError("injected derivation failure")):
            with self.assertRaisesRegex(j.JournalError,"receipt retained"):
                j.project_many(self.journal,self.db,entries[:8],self.engine)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts WHERE key LIKE 'analysis-pending:%'").fetchone()[0],64)
        service=projection.Native(self.base,self.journal,self.engine,window,lambda job:None)
        service.analysis_lanes=4
        for name in projection.ANALYSIS_LANES:
            service.budgets[name]=meta.ProjectionBudget()
            service.budgets[name].limit=16
        work=service.work
        barrier=threading.Barrier(4)
        launched=[]
        def paired(batch,defer):
            if len(launched)<4:
                launched.append(threading.get_ident())
                barrier.wait(10)
            return work(batch,defer)
        with service, ThreadPoolExecutor(4) as pool, patch.object(service,"work",side_effect=paired):
            service.poll(pool,pool)
            self.assertEqual(set(service.tasks),set(projection.ANALYSIS_LANES))
            deadline=time.monotonic()+45
            while window.analysis:
                service.poll(pool,pool)
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.01)
        self.assertEqual(len(set(launched)),4)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],64)
        self.assertEqual(self.db.execute("SELECT count(*) FROM discovery_merit_sources").fetchone()[0],64)
        self.assertEqual(self.db.execute("SELECT count(*) FROM projected_receipts WHERE key LIKE 'analysis-pending:%'").fetchone()[0],0)
        self.assertEqual(j.replay(self.journal,self.db,self.engine),0)
