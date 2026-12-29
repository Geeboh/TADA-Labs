"""Resumable, exact content proofs and progress-aware lifecycle qualification."""
from contextlib import closing, redirect_stderr
import io
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from athena import doctor_verify as v, ledger, operational_storage, postgres_ledger, research, result_journal, workspace


class DoctorWatchdog(unittest.TestCase):
    def test_progressing_child_allowed_past_inactivity_budget(self):
        app=runpy.run_path(str(workspace.ROOT/"athena-install"))
        command=[sys.executable,"-u","-c",
            "import sys,time\nfor i in range(8):\n print('ATHENA · Doctor · '+str(i),file=sys.stderr,flush=True);time.sleep(.07)"]
        with redirect_stderr(io.StringIO()) as log:
            app["run_doctor"](command,workspace.ROOT,stall_timeout=.35)
        self.assertIn("Doctor · 7",log.getvalue())

    def test_stalled_or_failed_child_never_qualifies(self):
        app=runpy.run_path(str(workspace.ROOT/"athena-install"))
        with redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,"no progress"):
                app["run_doctor"]([sys.executable,"-c","import time; time.sleep(60)"],
                                   workspace.ROOT,stall_timeout=.15)
            with self.assertRaises(subprocess.CalledProcessError):
                app["run_doctor"]([sys.executable,"-c","raise SystemExit(7)"],
                                   workspace.ROOT,stall_timeout=2)

    def test_portable_full_check_detects_changed_evidence(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(io.StringIO()):
            base=Path(folder)
            with closing(ledger.initialize(base)) as db:
                data={"lab":"LAB-001","case":999999}
                with db:
                    db.execute("INSERT INTO trials(id,lab,number,state,result,digest) VALUES(?,?,?,?,?,?)",
                               ("fixture","LAB-001",999999,"done",research.dump(data),research.digest(data)))
                self.assertEqual(v.verify(base,db),(1,0,0))
                with db:
                    db.execute("UPDATE trials SET result='{}' WHERE id='fixture'")
                with self.assertRaises(ValueError):
                    v.verify(base,db)


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
class NativeDoctor(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.schema=operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)["schema"]
        def cleanup():
            with psycopg.connect(self.dsn) as db:
                db.execute("DROP SCHEMA "+postgres_ledger.schema_name(self.schema)+" CASCADE")
        self.addCleanup(cleanup)
        self.enterContext(redirect_stderr(io.StringIO()))

    def receipt(self,i):
        body={"job":{"id":f"verifier-{i}","attempts":0},"engine":"fixture","runtime":"fixture",
              "result":{"values":[i+j for j in range(256)]}}
        key=result_journal.task_key("trial",body["job"])
        checksum=result_journal.digest(result_journal.encode([1,key,body]))
        raw=result_journal.encode(dict(version=1,key=key,body=body,sha256=checksum)).decode("ascii")
        return key,checksum,raw

    def seed(self,n):
        with closing(ledger.connect(self.base)) as db, db:
            trials=[]
            for i in range(n):
                case=90000000+i
                data={"lab":"LAB-001","case":case,"values":[i+j for j in range(256)]}
                trials.append((f"verify-{i}","LAB-001",case,"done",research.dump(data),research.digest(data)))
            db.executemany("INSERT INTO trials(id,lab,number,state,result,digest) VALUES(?,?,?,?,?,?)",trials)
            receipts=[self.receipt(i) for i in range(n)]
            db.executemany("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",receipts)
            db.executemany("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",[r[:2] for r in receipts])

    def verify(self,**kwargs):
        with closing(ledger.connect(self.base,read_only=True)) as db:
            db.execute("BEGIN")
            return v.verify(self.base,db,**kwargs)

    def test_cold_and_repeat_verification_identical_with_changed_rows(self):
        n=max(2,min(50000,int(os.environ.get("ATHENA_TEST_DOCTOR_ROWS","2000"))))
        self.seed(n)
        stamp=time.monotonic()
        self.assertEqual(self.verify(),(n,n,0))
        cold=time.monotonic()-stamp
        stamp=time.monotonic()
        self.assertEqual(self.verify(),(n,n,2*n))
        warm=time.monotonic()-stamp
        self.assertEqual(self.verify(full=True),(n,n,0))
        print(f"Doctor synthetic {2*n} evidence rows cold={cold:.3f}s exact-byte proof reuse={warm:.3f}s")
        # Raw byte alteration with unchanged claimed digest must not reuse proof.
        with closing(ledger.connect(self.base)) as db, db:
            db.execute("UPDATE trials SET result='{}' WHERE id='verify-0'")
        with self.assertRaises(ValueError):
            self.verify()
        result={"lab":"LAB-001","case":90000000,"values":[j for j in range(256)]}
        with closing(ledger.connect(self.base)) as db, db:
            db.execute("UPDATE trials SET result=? WHERE id='verify-0'",(research.dump(result),))
            db.execute("UPDATE receipt_objects SET record=record||' ' WHERE key=?",(self.receipt(0)[0],))
        with self.assertRaisesRegex(ValueError,"Direct receipt integrity"):
            self.verify()
        with closing(ledger.connect(self.base)) as db, db:
            db.execute("UPDATE receipt_objects SET record=? WHERE key=?",(self.receipt(0)[2],self.receipt(0)[0]))
            db.execute("UPDATE projected_receipts SET sha256='bad' WHERE key=?",(self.receipt(0)[0],))
        with self.assertRaisesRegex(ValueError,"acknowledgement"):
            self.verify()
        with closing(ledger.connect(self.base)) as db, db:
            db.execute("UPDATE projected_receipts SET sha256=? WHERE key=?",(self.receipt(0)[1],self.receipt(0)[0]))
            db.execute("UPDATE trials SET number=999999999 WHERE id='verify-0'")
        with self.assertRaisesRegex(ValueError,"invalid evidence"):
            self.verify()

    def test_prior_native_proofs_remain_usable(self):
        self.seed(12)
        # Exercise the exact former scan and its authenticated fingerprint
        # format before invoking the adaptive candidate.
        with closing(ledger.connect(self.base,read_only=True)) as db:
            db.execute("BEGIN")
            with v.proofs(self.base,db) as cache:
                v._native(db,"trials",cache,v.Progress("Trial evidence",12),full=False)
                v._native(db,"receipts",cache,v.Progress("Direct receipts",12),full=False)
        self.assertEqual(self.verify(),(12,12,24))
        # Full cold verification uses the new sequential path and must
        # generate fingerprints that the existing warm scan accepts.
        self.assertEqual(self.verify(full=True),(12,12,0))
        self.assertEqual(self.verify(),(12,12,24))

    def test_authentication_expiry_and_interruption(self):
        self.seed(260)
        original=v.verify_receipt
        verifier=v.contract()
        calls=0
        def interrupted(*args):
            nonlocal calls
            calls+=1
            if calls==200:
                raise RuntimeError("injected interruption")
            return original(*args)
        with patch.object(v,"contract",return_value=verifier), patch.object(v,"verify_receipt",side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError,"injected interruption"):
                self.verify()
        # First receipt batch and all trials committed before interruption.
        trial_count,receipt_count,reused=self.verify()
        self.assertEqual((trial_count,receipt_count),(260,260))
        self.assertGreaterEqual(reused,260+128)
        path=self.base/"doctor-proofs-v1"/"proofs.db"
        with closing(sqlite3.connect(path)) as cache,cache:
            cache.execute("UPDATE proofs SET mac=? WHERE kind='trials' AND identity='verify-0'",("0"*64,))
            cache.execute("UPDATE proofs SET checked=0 WHERE kind='trials' AND identity='verify-1'")
        self.assertEqual(self.verify(),(260,260,518))
        self.assertEqual(self.verify(),(260,260,520))

    def test_snapshot_and_unsafe_cache(self):
        self.seed(2)
        self.assertEqual(self.verify(),(2,2,0))
        with closing(ledger.connect(self.base,read_only=True)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM receipt_objects").fetchone()
            with closing(ledger.connect(self.base)) as writer,writer:
                writer.execute("UPDATE receipt_objects SET record=record||' ' WHERE key=?",(self.receipt(0)[0],))
            self.assertEqual(v.verify(self.base,reader),(2,2,4))
        with self.assertRaises(ValueError):
            self.verify()
        with closing(ledger.connect(self.base)) as writer,writer:
            writer.execute("UPDATE receipt_objects SET record=? WHERE key=?",(self.receipt(0)[2],self.receipt(0)[0]))
        (self.base/"doctor-proofs-v1").chmod(0o755)
        self.assertEqual(self.verify(),(2,2,0))

    def test_offline_conversion_resume_and_incremental_qualification(self):
        from athena import evidence_conversion as a
        self.seed(130)
        import psycopg
        def clean_aux():
            with psycopg.connect(self.dsn) as db:
                db.execute("DROP SCHEMA IF EXISTS "+a.aux(self.schema)+" CASCADE")
        self.addCleanup(clean_aux)
        original=a.Archive.save
        calls=0
        def interrupted(archive,*args):
            nonlocal calls
            calls+=1
            if calls==66:
                raise RuntimeError("conversion interrupted")
            return original(archive,*args)
        with patch.object(a.Archive,"save",interrupted):
            with self.assertRaisesRegex(RuntimeError,"conversion interrupted"):
                a.convert(self.base)
        with self.assertRaisesRegex(ValueError,"conversion incomplete"):
            self.verify()
        with closing(sqlite3.connect(self.base/"evidence-conversion-v1"/"archive.db")) as cache:
            key,data=cache.execute("SELECT digest,data FROM objects LIMIT 1").fetchone()
            with cache:
                cache.execute("UPDATE objects SET data=X'00' WHERE digest=?",(key,))
            with self.assertRaises((ValueError,__import__("zlib").error)):
                a.convert(self.base)
            with cache:
                cache.execute("UPDATE objects SET data=? WHERE digest=?",(data,key))
        result=a.convert(self.base)
        self.assertEqual(result["evidence"],130)
        self.assertEqual(result["receipts"],130)
        self.assertGreaterEqual(result["resumed_proofs"],64)
        with patch.object(a.Archive,"save",side_effect=AssertionError("historical payload fetched")):
            self.assertEqual(self.verify(),(130,130,260))
        with closing(ledger.connect(self.base,read_only=True)) as db:
            db.execute("BEGIN")
            with a.archive(self.base,db,a.generation(db)) as archive:
                self.assertEqual(archive.audit(),260)
        # Change only actual source bytes, retaining the claimed digest.
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE trials SET result='{}' WHERE id='verify-0'")
        with self.assertRaises(ValueError):
            self.verify()
        data={"lab":"LAB-001","case":90000000,"values":list(range(256))}
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE trials SET result=? WHERE id='verify-0'",(research.dump(data),))
        self.assertEqual(self.verify(),(130,130,259))
        self.assertEqual(self.verify(),(130,130,260))
        # Receipt acknowledgement is always verified, separately from proof reuse.
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE projected_receipts SET sha256='bad' WHERE key=?",(self.receipt(0)[0],))
        with self.assertRaisesRegex(ValueError,"acknowledgement"):
            self.verify()
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE projected_receipts SET sha256=? WHERE key=?",(self.receipt(0)[1],self.receipt(0)[0]))
        self.assertEqual(self.verify(full=True),(130,130,0))
        with psycopg.connect(self.dsn) as raw:
            with self.assertRaises(psycopg.Error),raw.transaction():
                raw.execute("DELETE FROM "+a.aux(self.schema)+".versions")
        with closing(ledger.connect(self.base,read_only=True)) as db:
            db.execute("BEGIN")
            with a.archive(self.base,db,a.generation(db)) as archive:
                with archive.db:
                    archive.db.execute("UPDATE objects SET data=X'00' WHERE digest=(SELECT object FROM entries LIMIT 1)")
                with self.assertRaises((ValueError,__import__("zlib").error)):
                    archive.audit()
                with archive.db:
                    archive.db.execute("DELETE FROM entries WHERE sequence=(SELECT min(sequence) FROM entries)")
                with self.assertRaisesRegex(ValueError,"inventory"):
                    archive.audit()
