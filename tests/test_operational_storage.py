"""Actual authority transfer, concurrent writes, worker reads and reverse export."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from athena import backend, ledger, operational_storage, postgres_ledger, research, trial_review
from athena import result_journal, execution, director, work_queue, history, institution, rules, intelligence, maintenance


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL required")
class OperationalStorage(unittest.TestCase):
    @staticmethod
    def install_driver(base,psycopg):
        # The isolated verifier must load the driver without PYTHONPATH.
        dep=base/backend.DRIVER
        dep.mkdir(mode=0o700)
        for name in ("psycopg","psycopg_binary","psycopg_binary.libs","typing_extensions"):
            spec=importlib.util.find_spec(name) if not name.endswith(".libs") else None
            path=(Path(spec.origin) if spec and spec.origin else None)
            if name=="psycopg_binary.libs":
                path=Path(psycopg.__file__).parent.parent/name
                if path.exists(): shutil.copytree(path,dep/name)
            elif path:
                if path.name=="__init__.py": shutil.copytree(path.parent,dep/name)
                else: shutil.copy2(path,dep/path.name)

    def test_authority_cutover_and_reverse_preserves_new_evidence(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            with closing(ledger.initialize(base)) as db:
                with self.assertRaises(RuntimeError):
                    operational_storage.migrate(base,dsn,backup_confirmed=True)
            try:
                from unittest.mock import patch
                with patch.object(operational_storage,"finish_migration",side_effect=OSError("simulated interruption")):
                    with self.assertRaises(OSError):
                        operational_storage.migrate(base,dsn,backup_confirmed=True)
                schema=backend.configuration(base)["schema"]
                with self.assertRaisesRegex(RuntimeError,"Interrupted ledger authority transfer"):
                    ledger.connect(base)
                answer=operational_storage.migrate(base,dsn,backup_confirmed=True)
                self.assertTrue(answer["resumed"])
                self.assertEqual(backend.name(base),"postgresql")
                with tempfile.TemporaryDirectory() as other:
                    with self.assertRaisesRegex(ValueError,"identity"):
                        ledger.connect(Path(other),backend="postgresql",dsn=dsn,schema=schema)
                self.assertEqual((base/backend.MARKER).stat().st_mode&0o777,0o600)
                with closing(ledger.initialize(base)) as db:
                    self.assertTrue(db.concurrent)
                    db.own_director()
                    with closing(ledger.connect(base)) as peer:
                        with self.assertRaises(RuntimeError): peer.own_director()
                    ledger.control(db,{"slots":64,"seconds":60})
                    ledger.control(db,{"mode":"running"})
                    self.assertTrue(maintenance.running(base))
                    # Independent tables can be written concurrently; a peer
                    # transaction must commit while the first transaction stays open.
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        db.execute("UPDATE labs SET cap=3 WHERE lab='LAB-001'")
                        def peer_write():
                            with closing(ledger.connect(base)) as other,other:
                                other.execute("BEGIN IMMEDIATE")
                                other.execute("INSERT INTO interests VALUES('isolated',1)")
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            pool.submit(peer_write).result(timeout=5)
                    job=ledger.claim(db,{"LAB-001"})
                    result=research.investigate(job["lab"],job["number"])
                    journal=result_journal.Journal(base)
                    receipt=result_journal.stage(journal,"trial",job,research.engine(),result)
                    result_journal.project_many(journal,db,[receipt],research.engine())
                    reviews=trial_review.claim(db,64,elastic=True)
                    actual=next(r for r in reviews if r["id"]==job["id"])
                    state,reason=trial_review.perform(base,actual)
                    self.assertIn(state,("verified","escalated"))
                    self.assertNotIn("superseded",state)
                    receipt=result_journal.stage(journal,"review",actual,research.engine(),(state,reason))
                    result_journal.project_many(journal,db,[receipt],research.engine())
                    self.assertEqual(execution.outstanding(db),0)
                    self.assertEqual(db.execute("SELECT review FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"pending")
                    work_queue.seed(db)
                    with closing(ledger.connect(base,read_only=True)) as reader:
                        self.assertEqual(len(list(reader.stream("SELECT id FROM trials WHERE state=?",("done",)))),1)
                    json.dumps(ledger.status(db,base))
                    json.dumps(history.report(db))
                    json.dumps(institution.report(db))
                    json.dumps(rules.report(db,base))
                    json.dumps(intelligence.dashboard(base))
                    self.assertTrue(director.review_queue(db,limit=16)["reviews"])
                    ledger.control(db,{"mode":"stopped"})
                # Frozen source never saw the new native completion.
                self.assertFalse((base/"director.db").exists())
                with closing(sqlite3.connect(Path(answer["snapshot"]).parent/"original.db")) as source:
                    self.assertEqual(source.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"queued")
                marker=base/backend.MARKER
                hidden=base/"temporarily-hidden-authority"
                marker.rename(hidden)
                try:
                    with self.assertRaisesRegex(RuntimeError,"Missing ledger authority marker"):
                        ledger.initialize(base)
                finally:
                    hidden.rename(marker)
                with psycopg.connect(dsn,autocommit=True) as raw:
                    raw.execute("SET search_path TO "+postgres_ledger.schema_name(schema)+",pg_catalog")
                    table,trigger=raw.execute("""SELECT c.relname,t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                        WHERE NOT t.tgisinternal AND t.tgname LIKE '%meta_witness_no_update' AND c.relnamespace=current_schema()::regnamespace""").fetchone()
                    ddl="ALTER TABLE "+postgres_ledger.quote(table)
                    raw.execute(ddl+" DISABLE TRIGGER "+postgres_ledger.quote(trigger))
                    try:
                        with self.assertRaisesRegex(ValueError,"catalog safeguards"):
                            ledger.connect(base)
                    finally:
                        raw.execute(ddl+" ENABLE TRIGGER "+postgres_ledger.quote(trigger))
                from unittest.mock import Mock
                raw=Mock()
                raw.execute.side_effect=psycopg.OperationalError("simulated disconnect during setup")
                with patch.object(psycopg,"connect",return_value=raw):
                    with self.assertRaisesRegex(sqlite3.OperationalError,"session setup unavailable"):
                        ledger.connect(base)
                raw.close.assert_called()
                checkpoint=operational_storage.checkpoint(base)
                self.assertTrue(checkpoint.is_file())
                from unittest.mock import patch
                with patch.object(operational_storage,"finish_rollback",side_effect=OSError("simulated interruption")):
                    with self.assertRaises(OSError):
                        operational_storage.rollback(base,backup_confirmed=True)
                with self.assertRaisesRegex(RuntimeError,"Interrupted ledger authority transfer"):
                    ledger.connect(base)
                answer=operational_storage.rollback(base,backup_confirmed=True)
                self.assertTrue(answer["resumed"])
                self.assertEqual(answer["backend"],"sqlite")
                with closing(ledger.connect(base)) as db:
                    self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"done")
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],2)
                    self.assertEqual(backend.verify_archive(base,db),2)
            finally:
                if schema:
                    with psycopg.connect(dsn) as conn:
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")

    def test_sustained_mixed_64_slot_journal_on_authority(self):
        import psycopg
        from athena import discovery as d, discovery_frontier as f
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            with closing(ledger.initialize(base)) as source:
                work_queue.seed(source)
                with source:
                    source.execute("UPDATE research_jobs SET state='done',finished=1")
                    for i in range(48):
                        case=research.sweep(2,i)
                        result=research.investigate("LAB-001",case)
                        identity=ledger.propose(source,"LAB-001",case,None,"fixture",1) or f"LAB-001-{case:05d}"
                        source.execute("UPDATE trials SET state='done',result=?,digest=?,finished=? WHERE id=?",
                            (research.dump(result),research.digest(result),i,identity))
                    source.executemany("""INSERT INTO trials(id,lab,number,state,finished)
                        VALUES(?,'LAB-001',?,'done',1000000)""",
                        ((f"historical-{i}",1000000+i) for i in range(66000)))
            try:
                schema=operational_storage.migrate(base,dsn,backup_confirmed=True)["schema"]
                engine=research.engine()
                journal=result_journal.Journal(base)
                def measurement(job):
                    arms=[d.probe(job["params"],arm) for arm in "ABBA"]
                    row={"parent":job["parent"],"depth":job["depth"],"lab_pin":job["lab_pin"],
                         "claim":job["id"],"params":job["params"],"topic":job["topic"],"revision":job["revision"],
                         "attempt":job["attempts"],"id":f'study-{job["stamp"]}',"arms":arms,
                         "decision":d.compare(job["params"],arms)}
                    return result_journal.stage(journal,"study",job,engine,row)
                with closing(ledger.initialize(base)) as db, ThreadPoolExecutor(64) as pool:
                    ledger.control(db,{"slots":64,"seconds":60})
                    ledger.control(db,{"mode":"running"})
                    db.execution_window=window=execution.Window()
                    for _ in range(3):
                        f.refill(db,64,{})
                        reviews=trial_review.claim(db,16)
                        studies=work_queue.claim(db,64,{})
                        self.assertEqual((len(reviews),len(studies)),(16,48))
                        self.assertEqual(trial_review.occupied(db)+work_queue.occupied(db),64)
                        # Do not use synthetic approval: independent process
                        # replay and actual ABBA measurements create receipts.
                        futures=[pool.submit(result_journal.perform_review,journal,base,j,engine) for j in reviews]
                        futures += [pool.submit(measurement,j) for j in studies]
                        for job,future in zip(reviews+studies,futures):
                            window.release(journal,job,future.result(timeout=60))
                        self.assertEqual(trial_review.occupied(db)+work_queue.occupied(db),0)
                        while window.pending:
                            batch=window.batch(32)
                            with closing(ledger.connect(base)) as projector:
                                result_journal.project_many(journal,projector,[entry for _,entry in batch],engine)
                            for job,_ in batch: window.retire(job)
                    self.assertEqual(execution.outstanding(db),0)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],192)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],144)
                    self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
                    self.assertEqual(list(journal.pending()),[])
                    ledger.control(db,{"mode":"stopped"})
            finally:
                if schema:
                    with psycopg.connect(dsn) as conn:
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")

    def test_managed_director_elastic_64_slots(self):
        # Reuse the existing director regression against the persisted native
        # authority; the fixture controls worker completion, not admission.
        import psycopg
        from test_trial_review import AutonomousReviewTests
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            self.base=Path(tmp)
            self.install_driver(self.base,psycopg)
            with closing(ledger.initialize(self.base)): pass
            try:
                schema=operational_storage.migrate(self.base,dsn,backup_confirmed=True)["schema"]
                with closing(ledger.initialize(self.base)) as self.db:
                    ledger.control(self.db,{"slots":64,"seconds":60})
                    ledger.control(self.db,{"mode":"running"})
                    AutonomousReviewTests.test_continuous_director_lends_and_reclaims_actual_slots(self)
            finally:
                if schema:
                    with psycopg.connect(dsn) as conn:
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")
