"""Resumable, exact content proofs and progress-aware lifecycle qualification."""
from contextlib import closing, redirect_stderr
import io
import fcntl
import signal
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

    def test_withdrawal_terminates_owned_child_and_helper(self):
        app=runpy.run_path(str(workspace.ROOT/"athena-install"))
        scope=app["run_doctor"].__globals__
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(io.StringIO()):
            marker=Path(folder)/"pids"
            child=("import os,sys,subprocess,time,signal,pathlib;"
                   "helper=subprocess.Popen([sys.executable,'-c',"
                   "'import signal,time;signal.signal(signal.SIGINT,signal.SIG_IGN);signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(60)']);"
                   "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())+' '+str(helper.pid));"
                   "time.sleep(60)")
            def cancelled():
                return "fixture session withdrawn" if marker.exists() and len(marker.read_text().split())==2 else None
            with patch.dict(scope,DOCTOR_CANCEL_POLL=.03):
                with self.assertRaisesRegex(app["DoctorCancelled"],"fixture session withdrawn"):
                    app["run_doctor"]([sys.executable,"-c",child,str(marker)],workspace.ROOT,
                                      stall_timeout=10,cancel=cancelled)
            self.assert_processes_gone(marker)

    def assert_processes_gone(self,marker):
        for pid in marker.read_text().split():
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                stat=Path("/proc")/pid/"stat"
                try:
                    state=stat.read_text().rsplit(")",1)[1].split()[0]
                except FileNotFoundError:
                    break
                if state=="Z": break
                time.sleep(.02)
            else:
                self.fail("Qualification process still running: "+pid)

    def test_sigterm_supervisor_cleans_owned_doctor_group(self):
        with tempfile.TemporaryDirectory() as folder:
            marker=Path(folder)/"pids"
            child=("import os,sys,pathlib,time;"
                   "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)")
            program=("import runpy,sys; app=runpy.run_path(sys.argv[1]);"
                     "app['run_doctor']([sys.executable,'-c',sys.argv[2],sys.argv[3]],'.',stall_timeout=15)")
            proc=subprocess.Popen([sys.executable,"-B","-c",program,str(workspace.ROOT/"athena-install"),
                                   child,str(marker)],cwd=workspace.ROOT,stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL,start_new_session=True)
            try:
                deadline=time.monotonic()+5
                while not marker.exists() or not marker.read_text().strip().isdigit():
                    self.assertIsNone(proc.poll())
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(.02)
                proc.send_signal(signal.SIGTERM)
                self.assertNotEqual(proc.wait(timeout=8),0)
                self.assert_processes_gone(marker)
            finally:
                if proc.poll() is None:
                    proc.kill();proc.wait()

    def test_candidate_qualification_lease_refuses_competing_automatic_scan(self):
        app=runpy.run_path(str(workspace.ROOT/"athena-install"))
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            target=base/"target"/"athena-install"
            target.parent.mkdir()
            lock=base/"candidate-qualification.lock"
            lock.touch(mode=0o600)
            with lock.open("a") as owner:
                fcntl.flock(owner,fcntl.LOCK_EX)
                with self.assertRaisesRegex(app["DoctorCancelled"],"Another candidate"):
                    app["candidate_doctor"](base,target,cancel=lambda:None)
            # Same lease becomes available after the prior owner releases.
            scope=app["candidate_doctor"].__globals__
            with patch.dict(scope,{"_candidate_doctor":lambda *a,**kw:"qualified"}):
                self.assertEqual(app["candidate_doctor"](base,target,cancel=lambda:None),"qualified")
            lock.chmod(0o644)
            with self.assertRaisesRegex(ValueError,"Unsafe candidate qualification lock"):
                app["candidate_doctor"](base,target,cancel=lambda:None)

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
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory(dir=workspace.ROOT.parent if self._testMethodName in ("test_configurable_archive_tier_reclaim_and_restore","test_tier_rejects_wrong_existing_payload_and_unsafe_path") else None)))
        ledger.initialize(self.base).close()
        self.schema=operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)["schema"]
        def cleanup():
            with psycopg.connect(self.dsn) as db:
                db.execute("DROP SCHEMA "+postgres_ledger.schema_name(self.schema)+" CASCADE")
                for suffix in ("_archive","_cold"):
                    db.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(self.schema+suffix)+" CASCADE")
        self.addCleanup(cleanup)
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_cancel_active_read_only_postgres_query_releases_backend(self):
        import psycopg
        app=runpy.run_path(str(workspace.ROOT/"athena-install"))
        scope=app["run_doctor"].__globals__
        with tempfile.TemporaryDirectory() as folder, psycopg.connect(self.dsn,autocommit=True) as observer:
            marker=Path(folder)/"backend"
            script=("import os,sys,pathlib,psycopg;"
                    "db=psycopg.connect(os.environ['ATHENA_TEST_POSTGRES_DSN'],autocommit=True);"
                    "db.execute('BEGIN READ ONLY');"
                    "pathlib.Path(sys.argv[1]).write_text(str(db.info.backend_pid));"
                    "db.execute('SELECT pg_sleep(60)')")
            def cancelled():
                if not marker.exists() or not marker.read_text().isdigit():
                    return None
                row=observer.execute("SELECT state,wait_event FROM pg_stat_activity WHERE pid=%s",
                                     (int(marker.read_text()),)).fetchone()
                return "fixture query active" if row==("active","PgSleep") else None
            with patch.dict(scope,DOCTOR_CANCEL_POLL=.05):
                with self.assertRaisesRegex(app["DoctorCancelled"],"fixture query active"):
                    app["run_doctor"]([sys.executable,"-B","-c",script,str(marker)],workspace.ROOT,
                                      stall_timeout=12,cancel=cancelled)
            pid=int(marker.read_text())
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                if observer.execute("SELECT 1 FROM pg_stat_activity WHERE pid=%s",(pid,)).fetchone() is None:
                    break
                time.sleep(.03)
            else:
                self.fail("Cancelled read-only backend did not exit")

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
        from test_proof_journal import rewrite_proofs
        def corrupt(row):
            if row[:2]==["trials","verify-0"]:
                row[4]="0"*64
            if row[:2]==["trials","verify-1"]:
                row[3]=0
        rewrite_proofs(self.base/"doctor-proofs-v1",corrupt)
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

    def test_parquet_checkpoint_hot_tail_and_snapshot_invalidation(self):
        from athena import cold_storage as cold, cold_qualification as cq
        self.seed(12)
        cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db,db:
            for i in range(12,36):
                key,checksum,raw=self.receipt(i)
                db.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",(key,checksum,raw))
                db.execute("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",(key,checksum))
        # Multiple partition pages exercise exact counts and the fresh tail.
        with patch.object(cq,"PARTITION",8), patch.object(cold,"CHUNK_BYTES",512):
            # A prepared-reference prefix followed by hot records that each
            # exceed this fixture budget must still make bounded progress.
            original=cold._copy_payloads
            batches=[]
            def observe(db,kind,rows):
                batches.append(len(rows))
                yield from original(db,kind,rows)
            with patch.object(cold,"_copy_payloads",side_effect=observe):
                self.assertEqual(self.verify(),(12,36,24))
            self.assertEqual(batches,[1]*24)
            with patch.object(cold,"_copy_payloads",side_effect=AssertionError("unchanged hot bytes transferred")):
                self.assertEqual(self.verify(),(12,36,48))
            # Corrupt a derived checkpoint; authenticated per-row proofs may
            # still avoid downloading the current identical hot bytes.
            from test_proof_journal import rewrite_proofs
            def corrupt(row):
                if row[0]=="parquet-partition-receipts":
                    row[4]="bad"
            rewrite_proofs(self.base/"doctor-proofs-v1",corrupt)
            self.assertEqual(self.verify(),(12,36,48))
            key,checksum,raw=self.receipt(35)
            with closing(ledger.connect(self.base,read_only=True)) as reader:
                reader.execute("BEGIN")
                reader.execute("SELECT count(*) FROM receipt_objects").fetchone()
                with closing(ledger.connect(self.base)) as writer,writer:
                    writer.execute("UPDATE projected_receipts SET sha256='bad' WHERE key=?",(key,))
                self.assertEqual(v.verify(self.base,reader),(12,36,48))
            with self.assertRaisesRegex(ValueError,"acknowledgement"):
                self.verify()
            with closing(ledger.connect(self.base)) as writer,writer:
                writer.execute("UPDATE projected_receipts SET sha256=? WHERE key=?",(checksum,key))
                # Same claimed checksum, actual content changes.
                writer.execute("UPDATE receipt_objects SET record=record||' ' WHERE key=?",(key,))
            with self.assertRaises(ValueError):
                self.verify()
            with closing(ledger.connect(self.base)) as writer,writer:
                writer.execute("UPDATE receipt_objects SET record=? WHERE key=?",(raw,key))
            self.assertEqual(self.verify()[:2],(12,36))
            self.assertEqual(self.verify(),(12,36,48))
            self.assertEqual(self.verify(full=True),(12,36,0))

    def test_parquet_stale_validator_prepared_segment_not_sealed(self):
        from athena import cold_storage as cold
        self.seed(2)
        cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
            directory=cold.root(self.base,db.authority_id)
        changed_validator="f"*64
        self.assertNotEqual(changed_validator,v.contract())
        with patch.object(v,"contract",return_value=changed_validator):
            self.assertEqual(self.verify(),(2,2,0))
            # Stale-validator refs required a byte/object recheck above, and
            # must require it again even if total size and SQL metadata match.
            path=next(directory.glob("*.parquet"))
            with path.open("r+b") as handle:
                first=handle.read(1)
                handle.seek(0)
                handle.write(bytes([first[0]^1]))
                handle.flush()
                os.fsync(handle.fileno())
            with self.assertRaises(ValueError):
                self.verify()

    def test_parquet_hot_native_transfer_profile(self):
        from contextlib import nullcontext
        from athena import cold_storage as cold
        self.seed(2)
        cold.prepare(self.base)
        n=512
        with closing(ledger.connect(self.base)) as db,db:
            db.executemany("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",
                           [self.receipt(i) for i in range(2,n+2)])
        self.assertEqual(self.verify(),(2,n+2,4))
        original=cold._copy_payloads
        times=[]
        copied=[]
        def observed(db,kind,rows):
            copied.append(len(rows))
            yield from original(db,kind,rows)
        for label in ("baseline","checkpoint","checkpoint","baseline"):
            copied.clear()
            started=time.monotonic()
            with patch.object(cold,"_copy_payloads",side_effect=observed):
                if label=="baseline":
                    with patch.object(v,"closing_cache",return_value=nullcontext(None)):
                        actual=self.verify()
                else:
                    actual=self.verify()
            self.assertEqual(actual[:2],(2,n+2))
            self.assertEqual(sum(copied),n if label=="baseline" else 0)
            times.append((label,round(time.monotonic()-started,4),sum(copied)))
        print(f"Parquet native hot-tail profile {n} records: {times}")

    def test_parquet_interrupted_hot_checkpoint_is_resumable(self):
        from athena import cold_storage as cold,cold_qualification as cq
        self.seed(2)
        cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db,db:
            for i in range(2,12):
                key,checksum,raw=self.receipt(i)
                db.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",(key,checksum,raw))
        original=cold.make_record
        def fail(kind,identity,meta,raw):
            if identity==self.receipt(9)[0]:
                raise RuntimeError("injected hot proof cancellation")
            return original(kind,identity,meta,raw)
        with patch.object(cq,"PARTITION",4):
            with patch.object(cold,"make_record",side_effect=fail):
                with self.assertRaisesRegex(RuntimeError,"injected hot proof"):
                    self.verify()
            passed=self.verify()
            self.assertEqual(passed[:2],(2,12))
            self.assertGreaterEqual(passed[2],10)
            self.assertEqual(self.verify(),(2,12,14))

    def test_parquet_prepare_reclaim_restore(self):
        from athena import cold_storage
        self.seed(24)
        with closing(ledger.connect(self.base)) as db,db:
            for identity,lab,number,raw in db.execute("SELECT id,lab,number,result FROM trials WHERE state='done'"):
                data=__import__("json").loads(raw)
                data["large"]=os.urandom(4096).hex()
                db.execute("UPDATE trials SET result=?,digest=? WHERE id=?",(research.dump(data),research.digest(data),identity))
        with closing(ledger.connect(self.base)) as db:
            original=[tuple(row) for row in db.execute("SELECT id,result FROM trials WHERE state='done' ORDER BY id")]
            receipts=[tuple(row) for row in db.execute("SELECT key,record FROM receipt_objects ORDER BY key")]
        prepared=cold_storage.prepare(self.base)
        self.assertEqual(prepared["trials"],24)
        self.assertEqual(prepared["receipts"],24)
        self.assertEqual(cold_storage.prepare(self.base)["trials"],0)
        self.assertEqual(self.verify(),(24,24,48))
        compacted=cold_storage.reclaim(self.base,backup_confirmed=True)
        self.assertGreater(compacted["compacted"],0)
        self.assertTrue(compacted["cold_payloads"])
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(dict(original),dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))
            self.assertEqual(dict(receipts),dict(db.execute("SELECT key,record FROM receipt_objects")))
            self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE state='done' AND json_valid(result)").fetchone()[0],24)
            self.assertEqual(db.execute("SELECT length(result) FROM trials WHERE id=?",(original[0][0],)).fetchone()[0],len(original[0][1]))
        self.assertEqual(self.verify(full=True),(24,24,0))
        snapshot=operational_storage.checkpoint(self.base)
        with closing(__import__("sqlite3").connect(snapshot)) as db:
            self.assertEqual(dict(original),dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))
            self.assertEqual(dict(receipts),dict(db.execute("SELECT key,record FROM receipt_objects")))
        # A live release can continue adding hot records; offline restoration
        # must not require those rows to be archived before returning to hot.
        with closing(ledger.connect(self.base)) as db,db:
            data={"lab":"LAB-001","case":99000000,"values":[1,2,3]}
            db.execute("INSERT INTO trials(id,lab,number,state,result,digest) VALUES(?,?,?,?,?,?)",
                       ("new-hot","LAB-001",99000000,"done",research.dump(data),research.digest(data)))
            receipt=self.receipt(99)
            db.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",receipt)
            db.execute("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",receipt[:2])
        original.append(("new-hot",research.dump(data)));original.sort()
        restored=cold_storage.reclaim(self.base,backup_confirmed=True,restore=True)
        self.assertEqual(restored["restored"],compacted["compacted"])
        self.assertFalse(restored["cold_payloads"])
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(dict(original),dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))


    def test_configurable_archive_tier_reclaim_and_restore(self):
        from athena import cold_storage as cold
        self.seed(96)
        with closing(ledger.connect(self.base)) as db,db:
            for identity,raw in db.execute("SELECT id,result FROM trials WHERE state='done'"):
                result=json.loads(raw)
                result["large"]=os.urandom(16384).hex()
                db.execute("UPDATE trials SET result=?,digest=? WHERE id=?",
                           (research.dump(result),research.digest(result),identity))
        with closing(ledger.connect(self.base)) as db:
            identity=db.authority_id
            original=dict(db.execute("SELECT id,result FROM trials WHERE state='done'"))
            receipts=dict(db.execute("SELECT key,record FROM receipt_objects"))
        cold.prepare(self.base)
        source=cold.root(self.base,identity)
        inventory={p.name:cold.digest(p.read_bytes()) for p in source.glob("*.parquet")}
        destination=Path(self.enterContext(tempfile.TemporaryDirectory(dir=workspace.ROOT.parent)))
        with self.assertRaisesRegex(ValueError,"backup"):
            cold.relocate(self.base,destination)
        with patch.object(cold,"_manifest",side_effect=RuntimeError("interrupted activation")):
            with self.assertRaisesRegex(RuntimeError,"interrupted"):
                cold.relocate(self.base,destination,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertIsNone(db.parquet_tier)
        moved=cold.relocate(self.base,destination,backup_confirmed=True)
        self.assertTrue(moved["source_retained"])
        self.assertEqual(moved["segments"],len(inventory))
        self.assertEqual({p.name:cold.digest(p.read_bytes()) for p in source.glob("*.parquet")},inventory)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.parquet_tier,destination)
            self.assertFalse(db.cold_payloads)
            self.assertNotIn(db.contract_sha256,(postgres_ledger.contract_hash(),postgres_ledger.cold_contract_hash()))
            plan=cold.reclamation_plan(self.base,db)
            self.assertEqual(plan["segments"],len(inventory))
            descriptor=cold._tier_descriptor(self.base,db.authority_id,db.contract_sha256)
        saved=descriptor.read_bytes()
        descriptor.unlink()
        with self.assertRaisesRegex(ValueError,"archive tier"):
            ledger.connect(self.base).close()
        descriptor.write_bytes(saved)
        descriptor.chmod(0o600)
        authority=destination/identity
        authority.rename(destination/"hidden")
        with self.assertRaisesRegex(ValueError,"archive tier"):
            ledger.connect(self.base).close()
        (destination/"hidden").rename(authority)
        alternate=cold._tier_descriptor(self.base,identity,cold.tier_contract(identity,destination,True))
        alternate_saved=alternate.read_bytes()
        alternate.write_text("{}")
        with self.assertRaises(ValueError):
            cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
        alternate.write_bytes(alternate_saved)
        compacted=cold.reclaim(self.base,backup_confirmed=True)
        self.assertGreater(compacted["compacted"],0)
        self.assertGreater(compacted["physical_relation_bytes_reclaimed"],0)
        print("TIER FIXTURE:",compacted)
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.cold_payloads)
            self.assertEqual(db.parquet_tier,destination)
            self.assertEqual(dict(db.execute("SELECT id,result FROM trials WHERE state='done'")),original)
            self.assertEqual(dict(db.execute("SELECT key,record FROM receipt_objects")),receipts)
        self.assertEqual(self.verify(full=True),(96,96,0))
        # Reversing placement to the retained default validates all files.
        cold.relocate(self.base,self.base/cold.NAME,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertIsNone(db.parquet_tier)
            self.assertTrue(db.cold_payloads)
        self.assertEqual(self.verify(full=True),(96,96,0))
        cold.reclaim(self.base,backup_confirmed=True,restore=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
            self.assertEqual(dict(db.execute("SELECT id,result FROM trials WHERE state='done'")),original)
            self.assertEqual(dict(db.execute("SELECT key,record FROM receipt_objects")),receipts)

    def test_tier_rejects_wrong_existing_payload_and_unsafe_path(self):
        from athena import cold_storage as cold
        self.seed(2)
        cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db:
            identity=db.authority_id
            source=cold.root(self.base,identity)
        destination=Path(self.enterContext(tempfile.TemporaryDirectory(dir=workspace.ROOT.parent)))
        path=destination/identity
        path.mkdir(mode=0o700)
        (path/"key").write_bytes(b"x"*32)
        (path/"key").chmod(0o600)
        with self.assertRaisesRegex(ValueError,"destination hash"):
            cold.relocate(self.base,destination,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertIsNone(db.parquet_tier)
        (destination/"link").symlink_to(source,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,"symlinks"):
            cold.relocate(self.base,destination/"link",backup_confirmed=True)
        self.assertEqual(self.verify(full=True),(2,2,0))


    def test_parquet_cancel_resume_corruption_and_backup_gate(self):
        from athena import cold_storage as cold
        from unittest.mock import patch
        self.seed(12)
        original=cold._write_segment
        calls=0
        def interrupted(reader,objects,operation=None,*,pending=None):
            nonlocal calls
            calls+=1
            if calls==2:
                raise KeyboardInterrupt()
            return original(reader,objects,operation,pending=pending)
        with patch.object(cold,"BATCH",4),patch.object(cold,"_write_segment",interrupted):
            with self.assertRaises(KeyboardInterrupt):
                cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
            self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0],12)
        self.assertEqual(cold.prepare(self.base)["trials"],8)
        with self.assertRaisesRegex(ValueError,"backup"):
            cold.reclaim(self.base)
        with closing(ledger.connect(self.base)) as db:
            directory=cold.root(self.base,db.authority_id)
        file=next(directory.glob("*.parquet"))
        with file.open("r+b") as f:
            first=f.read(1); f.seek(0); f.write(bytes([first[0]^1]))
        with self.assertRaisesRegex(ValueError,"hash differs"):
            cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
            self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0],12)


    def test_parquet_group_flush_failure_rolls_back_all_unpublished_refs(self):
        from athena import cold_storage as cold, archive_publication as ap
        self.seed(24)
        with closing(ledger.connect(self.base)) as db:
            original=dict(db.execute("SELECT id,result FROM trials WHERE state='done'"))
            receipts=dict(db.execute("SELECT key,record FROM receipt_objects"))
        initial=ap.Group.__init__
        def grouped(self,fs):
            initial(self,fs)
            self.limit=4
        flush=ap.Publication.flush
        calls=[]
        def fail_after_sync(group,operation=None):
            if group.files:
                calls.append(len(group.files))
                if len(calls)==2:
                    flush(group,operation)
                    raise OSError("injected after directory sync, before commit")
            return flush(group,operation)
        with patch.object(cold,"BATCH",4),patch.object(ap.Group,"__init__",grouped),patch.object(ap.Publication,"flush",fail_after_sync):
            with self.assertRaisesRegex(OSError,"before commit"):
                cold.prepare(self.base)
        self.assertEqual(calls,[4,2])
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.raw.execute("SELECT count(*) FROM "+cold.aux(db.schema)+".refs").fetchone()[0],16)
            self.assertEqual(original,dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))
            self.assertEqual(receipts,dict(db.execute("SELECT key,record FROM receipt_objects")))
        with patch.object(cold,"BATCH",4),patch.object(ap.Group,"__init__",grouped):
            result=cold.prepare(self.base)
            self.assertEqual(result["trials"],8)
            self.assertEqual(result["receipts"],24)
        self.assertEqual(self.verify()[:2],(24,24))
        cold.reclaim(self.base,backup_confirmed=True)
        cold.reclaim(self.base,backup_confirmed=True,restore=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(original,dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))
            self.assertEqual(receipts,dict(db.execute("SELECT key,record FROM receipt_objects")))

    def test_parquet_group_file_sync_error_never_commits_refs(self):
        from athena import cold_storage as cold, archive_publication as ap
        self.seed(8)
        with patch.object(cold,"BATCH",4),patch.object(ap,"_sync_file",side_effect=OSError("file sync failure")):
            with self.assertRaisesRegex(OSError,"file sync failure"):
                cold.prepare(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.raw.execute("SELECT count(*) FROM "+cold.aux(db.schema)+".refs").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0],8)
            self.assertFalse(list(cold.root(self.base,db.authority_id).glob("*.parquet")))
        self.assertEqual(cold.prepare(self.base)["trials"],8)

    def test_parquet_abrupt_death_between_link_and_unlink_resumes(self):
        from athena import cold_storage as cold
        self.seed(8)
        with closing(ledger.connect(self.base)) as db:
            expected=dict(db.execute("SELECT id,result FROM trials WHERE state='done'"))
        script="""import os,sys
from pathlib import Path
from athena import cold_storage as cold
real=os.link
def interrupted(src,dst,*a,**kw):
    real(src,dst,*a,**kw)
    if str(dst).endswith('.parquet'): os._exit(42)
cold.os.link=interrupted
cold.prepare(Path(sys.argv[1]))
"""
        child=subprocess.run([sys.executable,"-B","-c",script,str(self.base)],cwd=workspace.ROOT,
                             timeout=30,capture_output=True)
        self.assertEqual(child.returncode,42,child.stderr.decode("utf8","replace"))
        with closing(ledger.connect(self.base)) as db:
            directory=cold.root(self.base,db.authority_id)
            self.assertEqual(db.raw.execute("SELECT count(*) FROM "+cold.aux(db.schema)+".refs").fetchone()[0],0)
        self.assertTrue(any(p.stat().st_nlink==2 for p in directory.glob("*.parquet")))
        self.assertEqual(cold.prepare(self.base)["trials"],8)
        self.assertEqual(self.verify()[:2],(8,8))
        cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(expected,dict(db.execute("SELECT id,result FROM trials WHERE state='done'")))

    def test_parquet_large_projection_remains_hot(self):
        from athena import cold_storage as cold
        self.seed(1)
        with closing(ledger.connect(self.base)) as db,db:
            data={"lab":"LAB-001","case":90000000,"finding":os.urandom(18000).hex(),"measurements":[1,2]}
            raw=research.dump(data)
            db.execute("UPDATE trials SET result=?,digest=? WHERE id='verify-0'",(raw,research.digest(data)))
        cold.prepare(self.base)
        cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(db.raw.execute("SELECT result FROM trials WHERE id='verify-0'").fetchone()[0],raw)
            self.assertEqual(db.execute("SELECT json_extract(result,'$.finding') FROM trials WHERE id='verify-0'").fetchone()[0],data["finding"])
        self.assertEqual(self.verify()[:2],(1,1))

    def test_parquet_dedup_registry_mismatch_cannot_authorize_eviction(self):
        from athena import cold_storage as cold
        self.seed(1)
        cold.prepare(self.base)
        data={"lab":"LAB-001","case":90000001,"values":os.urandom(5000).hex()}
        text=research.dump(data)
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("INSERT INTO trials(id,lab,number,state,result,digest) VALUES(?,?,?,?,?,?)",
                       ("bad-map","LAB-001",90000001,"done",text,research.digest(data)))
        with closing(ledger.connect(self.base)) as db:
            file=db.raw.execute("SELECT sha FROM "+cold.aux(db.schema)+".segments LIMIT 1").fetchone()[0]
            db.raw.execute("INSERT INTO "+cold.aux(db.schema)+".objects VALUES(%s,%s,%s)",
                           (cold.digest(text.encode()),file,len(text.encode())))
        with self.assertRaisesRegex(ValueError,"Missing Parquet evidence object"):
            cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.cold_payloads)
            self.assertEqual(db.execute("SELECT result FROM trials WHERE id='bad-map'").fetchone()[0],text)

    def test_parquet_direct_receipt_retry_uses_exact_logical_bytes(self):
        from athena import cold_storage as cold,native_receipts
        body={"job":{"id":"large-receipt","attempts":0},"engine":"fixture","runtime":"fixture",
              "result":{"payload":os.urandom(9000).hex()}}
        key=result_journal.task_key("trial",body["job"])
        checksum=result_journal.digest(result_journal.encode([1,key,body]))
        payload=result_journal.encode(dict(version=1,key=key,body=body,sha256=checksum))
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",(key,checksum,payload.decode()))
            db.execute("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",(key,checksum))
        cold.reclaim(self.base,backup_confirmed=True)
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.raw.execute("SELECT record FROM receipt_objects WHERE key=%s",(key,)).fetchone()[0].startswith(cold.PREFIX))
            native_receipts.store(db,[(key,checksum,payload)])
            self.assertEqual(native_receipts.load(db,[key]),{key:(checksum,payload.decode())})

    def test_receipt_keyset_windows_and_exclusive_observer(self):
        from athena import cold_storage as cold, operation_telemetry as ot
        from unittest.mock import patch
        self.seed(40)
        # Mixed receipts, some deliberately share an identical result body.
        with closing(ledger.connect(self.base)) as db, db:
            rows=[]
            for i in range(100):
                body={"job":{"id":f"dedup-{i}","attempts":0},"engine":"fixture","runtime":"fixture",
                      "result":{"values":[i%7]*900}}
                key=result_journal.task_key("trial",body["job"])
                checksum=result_journal.digest(result_journal.encode([1,key,body]))
                raw=result_journal.encode(dict(version=1,key=key,body=body,sha256=checksum)).decode("ascii")
                rows.append((key,checksum,raw))
            db.executemany("INSERT INTO receipt_objects(key,sha256,record) VALUES(?,?,?)",rows)
            db.executemany("INSERT INTO projected_receipts(key,sha256) VALUES(?,?)",[r[:2] for r in rows])
        initial=ot.archive_publication.Group.__init__
        def grouped(self,fs):
            initial(self,fs)
            self.limit=4
        with patch.object(cold,"BATCH",8),patch.object(ot.archive_publication.Group,"__init__",grouped):
            # Exercise deduplication across private, uncommitted windows;
            # Reader honours the same archive bound for this fixture.
            self.assertEqual(cold.prepare(self.base)["receipts"],140)
            self.assertEqual(cold.prepare(self.base)["receipts"],0)
            self.assertEqual(self.verify()[:2],(40,140))
            with cold.exclusive(self.base) as owner:
                op=ot.Operation(self.base,owner,"prepare")
                sample=op.snapshot()
                op.capture(sample)
                self.assertIn("database",sample)
                self.assertIn("refs",sample["tables"])
                self.assertNotIn(self.dsn,json.dumps(ot.public(sample)))
            self.assertEqual(cold.reclaim(self.base,backup_confirmed=True)["cold_payloads"],True)
            self.assertEqual(self.verify()[:2],(40,140))
            cold.reclaim(self.base,backup_confirmed=True,restore=True)
            with closing(ledger.connect(self.base)) as db:
                got=dict(db.execute("SELECT key,record FROM receipt_objects"))
                self.assertEqual({k:got[k] for k,_,_ in rows},{k:raw for k,_,raw in rows})
