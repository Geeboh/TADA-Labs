"""Storage transition gates: fixture PostgreSQL/Parquet and exact evidence retention."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import importlib.util
import os
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from athena import ledger, result_journal, evidence_store, storage_transition as st, storage_backends, research


class StorageTransition(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))

    def fixture(self,historical=0):
        with closing(ledger.initialize(self.base)) as db:
            with db:
                db.execute("CREATE TABLE odd_values(id INTEGER PRIMARY KEY, mixed, binary BLOB)")
                db.executemany("INSERT INTO odd_values VALUES(?,?,?)",
                    [(4,1,b"\0"),(9,1.5,b"\xff"),(11,"a\0b",None),(15,None,b"")])
                db.execute("CREATE TABLE natural_key(id TEXT PRIMARY KEY,value TEXT) WITHOUT ROWID")
                db.executemany("INSERT INTO natural_key VALUES(?,?)",[("b","2"),("a","1")])
                db.executemany("""INSERT INTO trials(id,lab,number,state,finished,review)
                                  VALUES(?, 'LAB-001', ?, 'done', ?, 'pending')""",
                               ((f"migration-history-{i}",100000+i,i) for i in range(historical)))
                db.execute("UPDATE director SET mode='stopped'")
        return st.snapshot(self.base)


    def backend_contract(self, name, location):
        with storage_backends.fixture(name,location) as db:
            db.seed(192)
            for owner,count in ((None,16),(" ",16),("a",-1),("a",0),("a",True)):
                with self.assertRaises(ValueError):
                    db.claim(owner,count)
            with self.assertRaises(ValueError):
                db.record(None,0,"unowned")
            def worker(owner):
                # Separate transactional connections. Repeated waves model
                # continuously refilled 64-slot capacity, not a live benchmark.
                ids=db.claim(owner,16)
                for task in ids:
                    db.record(owner,task,str(task))
                    db.record(owner,task,str(task)) # idempotent replay
                return [(task,owner) for task in ids]
            all_claims=[]
            with ThreadPoolExecutor(max_workers=4) as pool:
                for wave in range(3):
                    for part in pool.map(worker,[f"{wave}-{i}" for i in range(4)]):
                        all_claims.extend(part)
            self.assertEqual(len(all_claims),192)
            self.assertEqual(len(set(task for task,_ in all_claims)),192)
            task,owner=all_claims[0]
            with self.assertRaises(ValueError):
                db.record("wrong",task,str(task))
            with self.assertRaises(ValueError):
                db.record(owner,task,"changed")
            self.assertEqual({(task,owner,str(task)) for task,owner in all_claims},set(db.rows()))

    def test_sqlite_backend_contract(self):
        self.backend_contract("sqlite",self.base)
        with self.assertRaises(ValueError):
            with storage_backends.fixture("unknown",self.base):
                self.fail("Unexpected fallback")

    @unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
    def test_postgres_backend_contract(self):
        self.backend_contract("postgresql",os.environ["ATHENA_TEST_POSTGRES_DSN"])

    def test_snapshot_keeps_source_and_schema(self):
        path=self.fixture()
        with closing(st.read_only(path,immutable=True)) as db:
            definitions,specs=st.table_specs(db)
            odd=next(s for s in specs if s["table"]=="odd_values")
            self.assertEqual(odd["types"],["BIGINT","ENCODED","BYTEA"])
            self.assertEqual(st.fingerprint(st.rows(db,odd)),
                st.fingerprint(st.decoded(st.encoded(row,odd),odd) for row in st.rows(db,odd)))
            self.assertTrue(next(s for s in specs if s["table"]=="natural_key")["without_rowid"])
            self.assertTrue(any(d[0]=="trigger" for d in definitions))
        with closing(st.read_only(self.base/"director.db")) as src:
            self.assertEqual(src.execute("SELECT count(*) FROM odd_values").fetchone()[0],4)

    def test_snapshot_refuses_running_or_pending(self):
        with closing(ledger.initialize(self.base)) as db, db:
            db.execute("UPDATE director SET mode='running'")
        with self.assertRaisesRegex(ValueError,"Stop and drain"):
            st.snapshot(self.base)
        with closing(ledger.connect(self.base)) as db, db:
            db.execute("UPDATE director SET mode='stopped'")
        result_journal.Journal(self.base).append("pending",{"x":1})
        with self.assertRaisesRegex(ValueError,"Pending journal"):
            st.snapshot(self.base)

    def test_evidence_hash_recovery_and_tamper(self):
        with closing(ledger.initialize(self.base)) as db:
            ledger.control(db,{"mode":"running"})
            job=ledger.claim(db,{"LAB-001"})
            value=research.investigate(job["lab"],job["number"])
            journal=result_journal.Journal(self.base)
            path=result_journal.publish(journal,job,research.engine(),value)
            record=journal.read(path)
            # An archive fault must not commit or retire the claim.
            with patch.object(evidence_store.Store,"put_many",side_effect=result_journal.JournalError("archive fault")):
                with self.assertRaises(result_journal.JournalError):
                    result_journal.project(journal,db,path,research.engine())
            self.assertTrue(path.exists())
            self.assertEqual(db.execute("SELECT state FROM trials WHERE id=?",(job["id"],)).fetchone()[0],"running")
            inode=path.stat().st_ino
            # Already-published evidence is linked even at the publication
            # floor, not duplicated out of the admitted workers' reserve.
            with patch.object(result_journal.shutil,"disk_usage",return_value=SimpleNamespace(free=result_journal.PUBLICATION_FLOOR)):
                result_journal.project(journal,db,path,research.engine())
            key=db.execute("SELECT object_sha256 FROM evidence_objects").fetchone()[0]
            store=evidence_store.Store(self.base)
            self.assertEqual(store.get(key),result_journal.encode(record))
            self.assertEqual(store.path(key).stat().st_ino,inode)
            self.assertEqual(store.put(store.path(key),store.get(key)),key)
            self.assertFalse(path.exists())
            store.path(key).write_bytes(b"tamper")
            with self.assertRaisesRegex(result_journal.JournalError,"digest"):
                store.get(key)

    @unittest.skipUnless(importlib.util.find_spec("duckdb"),"optional DuckDB integration")
    def test_parquet_exact_roundtrip(self):
        import duckdb
        path=self.fixture()
        before=st.sha_file(path)
        output=self.base/"analytics"
        manifest=st.parquet_stage(path,output)
        self.assertEqual(before,st.sha_file(path))
        with closing(duckdb.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM read_parquet(?)",
                [str(output/"trials.parquet")]).fetchone()[0],manifest["tables"]["trials"]["rows"])
        with self.assertRaises(FileExistsError):
            st.parquet_stage(path,output)

    @unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
    def test_postgres_exact_schema_and_concurrent_queue_contract(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema="athena_stage_"+uuid4().hex
        path=self.fixture(historical=66000)
        before=st.sha_file(path)
        try:
            manifest=st.postgres_stage(path,dsn,schema)
            self.assertEqual(before,st.sha_file(path))
            self.assertEqual(manifest["authority"],"staged-only")
            self.assertEqual(manifest["tables"]["odd_values"]["rows"],4)
            self.assertGreaterEqual(manifest["tables"]["trials"]["rows"],66000)
            with self.assertRaises(psycopg.errors.DuplicateSchema):
                st.postgres_stage(path,dsn,schema)
            qualified=st.quote(schema)+'.claims'
            with psycopg.connect(dsn) as first:
                first.execute("CREATE TABLE "+qualified+"(id INT PRIMARY KEY, ready BOOL)")
                first.execute("INSERT INTO "+qualified+" SELECT i,true FROM generate_series(1,64) i")
            with psycopg.connect(dsn) as first, psycopg.connect(dsn) as second:
                query="SELECT id FROM "+qualified+" WHERE ready ORDER BY id LIMIT 32 FOR UPDATE SKIP LOCKED"
                a={row[0] for row in first.execute(query)}
                b={row[0] for row in second.execute(query)}
                self.assertEqual((len(a),len(b),len(a&b)),(32,32,0))
                self.assertEqual(second.execute("SELECT count(*) FROM "+qualified).fetchone()[0],64)
        finally:
            with psycopg.connect(dsn) as db:
                db.execute("DROP SCHEMA IF EXISTS "+st.quote(schema)+" CASCADE")
