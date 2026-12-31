"""Native PostgreSQL migration qualification, using the actual ledger operations."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import os
import json
import unittest

from athena import ledger, storage_transition, postgres_ledger, result_journal, research, trial_review, work_queue, execution, workspace


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
class NativePostgres(unittest.TestCase):
    def test_connectivity_preflight_on_real_postgresql(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from athena import backend, storage_preflight
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            marker=base/backend.MARKER
            marker.write_text(json.dumps(dict(contract=1,backend="postgresql",
                dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"],schema="absent_"+uuid4().hex,
                authority_id="fixture",source_sha256="fixture",phase="active")))
            marker.chmod(0o600)
            original=marker.read_bytes()
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(storage_preflight.report(base),0)
            self.assertIn("full doctor still required",output.getvalue())
            self.assertEqual(marker.read_bytes(),original)

    def test_native_migration_and_operational_contract(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema="athena_native_"+uuid4().hex
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            with closing(ledger.initialize(base)) as source:
                with source:
                    source.execute("CREATE TABLE sqlitex_userdata(id INTEGER)")
                    with self.assertRaisesRegex(ValueError,"Source schema differs"):
                        postgres_ledger.verify_schema(source)
                    source.execute("DROP TABLE sqlitex_userdata")
                    # Synthetic historical rows deliberately have no scientific
                    # evidence; never convert them into accepted findings.
                    source.executemany("""INSERT INTO trials(id,lab,number,state,finished)
                      VALUES(?,'LAB-001',?,'done',?)""",
                      ((f"historical-{i}",1000000+i,i+100) for i in range(66000)))
            snapshot=storage_transition.snapshot(base)
            before=storage_transition.sha_file(snapshot)
            try:
                manifest=postgres_ledger.migrate(snapshot,dsn,schema)
                self.assertGreaterEqual(manifest["trials"]["rows"],66000)
                self.assertEqual(before,storage_transition.sha_file(snapshot))
                with closing(ledger.connect(base,backend="postgresql",dsn=dsn,schema=schema)) as db:
                    with closing(postgres_ledger.Session(dsn,schema,read_only=True)) as reader:
                        self.assertEqual(reader.execute("SELECT mode FROM director").fetchone()[0],"stopped")
                        with self.assertRaises(ValueError):
                            reader.execute("WITH x AS (SELECT 1) UPDATE director SET mode='running'")
                        with self.assertRaises(ValueError):
                            reader.execute("DROP TABLE director")
                    ledger.control(db,{"slots":64,"seconds":60})
                    ledger.control(db,{"mode":"running"})
                    job=ledger.claim(db,{"LAB-001"})
                    ledger.finish(db,job,research.investigate(job["lab"],job["number"]))
                    self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"done")
                    work_queue.seed(db)
                    # Exactly three full 64-slot review waves, projected by
                    # the existing journal implementation, not a toy queue.
                    journal=result_journal.Journal(base)
                    engine=research.engine()
                    for _ in range(3):
                        reviews=trial_review.claim(db,64,elastic=True)
                        self.assertEqual(len(reviews),64)
                        self.assertEqual(execution.outstanding(db),64)
                        paths=[journal.append(result_journal.task_key("review",j),
                            dict(kind="review",job=j,engine=engine,runtime=workspace.ROOT.name,
                            result=["escalated","Synthetic contract; scientific assessment required"])) for j in reviews]
                        for i in range(0,64,32):
                            result_journal.project_many(journal,db,paths[i:i+32],engine)
                    self.assertEqual(execution.outstanding(db),0)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],192)
                    self.assertEqual(db.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],192)
                    self.assertEqual(db.execute("SELECT count(*) FROM meta_trial_review_events").fetchone()[0],192)
                    self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
                    self.assertEqual(list(journal.pending()),[])
                    studies=work_queue.claim(db,64,{})
                    self.assertTrue(studies)
                    self.assertLessEqual(len(studies),64)
                    status=ledger.status(db,base)
                    self.assertIn("research",status)
                    json.dumps(status)
                    ledger.control(db,{"mode":"stopped"})
                    self.assertEqual(work_queue.claim(db,64,{}),[])
                    self.assertEqual(trial_review.claim(db,64,elastic=True),[])
                # Original remains unchanged; no production authority switch.
                with closing(storage_transition.read_only(snapshot,immutable=True)) as src:
                    self.assertEqual(src.execute("SELECT mode FROM director").fetchone()[0],"stopped")
                    self.assertEqual(src.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
            finally:
                with psycopg.connect(dsn) as conn:
                    conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")
