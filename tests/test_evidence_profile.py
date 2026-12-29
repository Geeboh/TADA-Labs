from contextlib import closing
from pathlib import Path
import tempfile
import unittest
import os
from athena import evidence_profile as p, ledger, research, result_journal as j, operational_storage, postgres_ledger


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        ledger.initialize(self.base).close()

    def seed(self):
        with closing(ledger.connect(self.base)) as db,db:
            for n in range(3):
                key=f"LAB-001-{100000+n}"
                result=dict(lab="LAB-001",case=100000+n,outcome="Negative",payload="x"*4096)
                raw=research.dump(result)
                db.execute("""INSERT INTO trials(id,lab,number,state,result,digest,attempts)
                            VALUES(?,?,?,'done',?,?,1)""",(key,"LAB-001",100000+n,raw,research.digest(result)))
                job=dict(id=key,attempts=0)
                body=dict(job=job,result=result,engine="fixture",runtime="fixture")
                receipt=j.task_key("trial",job)
                checksum=j.digest(j.encode([1,receipt,body]))
                record=j.encode(dict(version=1,key=receipt,sha256=checksum,body=body)).decode("ascii")
                db.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",(receipt,checksum,record))
                db.execute("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",(receipt,checksum))

    def check(self):
        self.seed()
        metrics=p.profile(self.base,3)
        self.assertEqual(metrics["trials"],3)
        self.assertEqual(metrics["receipts"],3)
        self.assertEqual(metrics["matching_payloads"],3)
        self.assertEqual(metrics["unique_payloads"],3)
        self.assertLess(metrics["compressed_logical_bytes"],metrics["factored_logical_bytes"])
        self.assertLess(metrics["factored_logical_bytes"],metrics["source_bytes"])
        self.assertEqual(p.profile(self.base,1)["trials"],1)
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE receipt_objects SET record='{}'")
        with self.assertRaises(ValueError):
            p.profile(self.base,3)

    def test_portable_exact_factoring(self):
        self.check()

    @unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
    def test_native_exact_factoring(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=operational_storage.migrate(self.base,dsn,backup_confirmed=True)["schema"]
        try:
            self.check()
        finally:
            with psycopg.connect(dsn) as db:
                db.execute("DROP SCHEMA "+postgres_ledger.schema_name(schema)+" CASCADE")
