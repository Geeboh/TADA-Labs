"""Actual authority transfer, concurrent writes, worker reads and reverse export."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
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

    def test_scientific_learning_read_only_native_reconciliation(self):
        import psycopg
        from athena import knowledge_learning, discovery as d, discovery_frontier as f
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            ledger.initialize(base).close()
            try:
                operational_storage.migrate(base,dsn,backup_confirmed=True)
                schema=backend.configuration(base)["schema"]
                with closing(ledger.connect(base)) as db:
                    ledger.control(db,{"mode":"running"})
                    work_queue.seed(db)
                    p=d.recipe("multichannel",256,0,"Bs",[32,[]],[32,["delta"]])
                    with db:
                        f._add(db,p,"native fixture",[])
                        key=db.execute("SELECT job FROM discovery_questions WHERE signature=?",(f.signature(p),)).fetchone()[0]
                        a,b=d.measure(p,"A")[0],d.measure(p,"B")[0]
                        db.execute("UPDATE research_jobs SET state='done',report='fixture',started=1,finished=2 WHERE id=?",(key,))
                        db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",(key,"fixture",json.dumps(a),json.dumps(b)))
                        f.record_merit(db,dict(id=key,params=p,report="fixture",revision="fixture",topic=d.TOPIC),a,b)
                    for _ in range(100):
                        knowledge_learning.step(base,64)
                        if knowledge_learning.load(base)["cycles"]:
                            break
                    data=knowledge_learning.dashboard(base)
                    self.assertTrue(data["complete"])
                    self.assertEqual(data["counts"]["study_replayed"],1)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],1)
            finally:
                if schema:
                    with psycopg.connect(dsn,autocommit=True) as conn:
                        conn.execute("DROP SCHEMA "+postgres_ledger.schema_name(schema)+" CASCADE")

    def test_large_payload_meta_and_live_status_under_writer(self):
        self.large_payload_meta(False)

    def test_compacted_payload_meta_and_live_status_under_writer(self):
        self.large_payload_meta(True)

    def large_payload_meta(self,cold):
        """Historical packets are processed under the actual 512 MiB worker limit."""
        import psycopg
        import sys
        import time
        import subprocess
        from http.client import HTTPConnection
        from threading import Thread
        from athena import web
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            # Modules may have been imported from a previous fixture's
            # private driver directory; its cached spec survives cleanup.
            # Locate installed wheel files rather than the loaded module.
            from importlib.metadata import distribution
            dist=distribution("duckdb")
            distribution_files=dist.files
            package=next(f for f in distribution_files if str(f)=="duckdb/__init__.py")
            extension=next(f for f in distribution_files if f.name.startswith("_duckdb.") and f.suffix in (".so",".pyd"))
            path=Path(dist.locate_file(package))
            shutil.copytree(path.parent,base/backend.DRIVER/"duckdb")
            path=Path(dist.locate_file(extension))
            shutil.copy2(path,base/backend.DRIVER/path.name)
            metadata=next(f for f in distribution_files if f.name=="METADATA" and f.parent.name.endswith(".dist-info"))
            info=Path(dist.locate_file(metadata)).parent
            shutil.copytree(info,base/backend.DRIVER/info.name)
            ledger.initialize(base).close()
            try:
                operational_storage.migrate(base,dsn,backup_confirmed=True)
                schema=backend.configuration(base)["schema"]
                rows=8000 if cold else 66000
                if cold:
                    from athena import cold_storage
                    with closing(ledger.connect(base)) as db,db.raw.transaction():
                        with db.raw.cursor() as cur,cur.copy("COPY trials(id,lab,number,state,finished,result,digest) FROM STDIN") as cp:
                            for i in range(rows):
                                n=1000000+i
                                data={"lab":"LAB-001","case":n,"outcome":"Negative","question":"Fixture","payload":os.urandom(10000).hex()}
                                cp.write_row(("LAB-001-"+str(n),"LAB-001",n,"done",n,research.dump(data),research.digest(data)))
                    self.assertTrue(cold_storage.reclaim(base,backup_confirmed=True)["cold_payloads"])
                with closing(ledger.connect(base)) as db:
                    # Fixture-only native bulk loading. The payloads are
                    # synthetic, not approved discoveries or review decisions.
                    if not cold:
                        with db.raw.transaction():
                            db.raw.execute("""INSERT INTO trials(id,lab,number,state,finished,result,digest)
                            SELECT 'LAB-001-'||n,'LAB-001',n,'done',n,packet,
                            encode(sha256(convert_to(packet,'UTF8')),'hex')
                            FROM (SELECT n,json_build_object('lab','LAB-001','case',n,
                             'outcome','Negative','question','Fixture','payload',repeat('x',12000))::text packet
                             FROM generate_series(1000000,1065999) n) q""")
                            db.raw.execute("ANALYZE trials")
                    self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0],rows)
                    work_queue.seed(db)
                    # Stream under the same process memory limit used in META.
                    worker_code="""import sys,resource,os,faulthandler
faulthandler.enable()
os.umask(0o077)
from pathlib import Path
sys.path.insert(0,sys.argv[1])
resource.setrlimit(resource.RLIMIT_AS,(512<<20,512<<20))
from athena import intelligence
analysis=intelligence.analyze(Path(sys.argv[2]),{})
n=int(sys.argv[4])
assert analysis['history']['totals']['done']==n
assert sum(i['n'] for i in analysis['meta']['outcomes'] if i['outcome']=='Negative')==n
assert analysis['analytics']['mode']=='duckdb',analysis['analytics']
if sys.argv[3]=="cold":
    assert analysis['analytics']['misses']==n,analysis['analytics']
else:
    assert analysis['analytics']['hits']==n and analysis['analytics']['payload_bytes']==0,analysis['analytics']
"""
                    task=subprocess.Popen([sys.executable,"-I","-B","-S","-c",worker_code,
                                           str(ledger.__file__.split("/athena/")[0]),str(base),"cold",str(rows)],
                                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,env={"LC_ALL":"C.UTF-8","MALLOC_ARENA_MAX":"2"})
                    try:
                        with web.server(base,0,lambda:None) as server:
                            thread=Thread(target=server.serve_forever,daemon=True)
                            thread.start()
                            def read():
                                with closing(HTTPConnection(*server.server_address,timeout=5)) as http:
                                    http.request("GET","/api/status")
                                    answer=http.getresponse()
                                    return answer.status,json.loads(answer.read())
                            try:
                                # An uncommitted update must not block MVCC readers.
                                slots=ledger.settings(db)["slots"]
                                with db:
                                    db.execute("BEGIN IMMEDIATE")
                                    db.execute("UPDATE director SET slots=63")
                                    start=time.monotonic()
                                    deadline=start+15
                                    while True:
                                        code,data=read()
                                        if code==200 and not data["snapshot_stale"]:
                                            break
                                        self.assertLess(time.monotonic(),deadline,(code,data))
                                        time.sleep(.2)
                                    self.assertEqual(data["slots"],slots)
                                    self.assertEqual(data["pending"],rows)
                                    self.assertLess(time.monotonic()-start,15)
                                    db.rollback()
                            finally:
                                server.shutdown()
                                thread.join(5)
                        out,err=task.communicate(timeout=180)
                        self.assertEqual(task.returncode,0,err.decode("utf8","replace"))
                        warm=subprocess.run([sys.executable,"-I","-B","-S","-c",worker_code,
                            str(ledger.__file__.split("/athena/")[0]),str(base),"warm",str(rows)],
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,
                            env={"LC_ALL":"C.UTF-8","MALLOC_ARENA_MAX":"2"})
                        self.assertEqual(warm.returncode,0,warm.stderr.decode("utf8","replace"))
                    finally:
                        if task.poll() is None:
                            task.kill()
                            task.communicate()
            finally:
                if schema:
                    with psycopg.connect(dsn) as conn:
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")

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
                    # Reproduce a real lock conflict on a claimed trial.
                    # The failed transaction must leave its immutable receipt
                    # unacknowledged and replayable, not mark the trial failed.
                    from athena import resilience
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        db.execute("UPDATE trials SET error=error WHERE id=?",(job["id"],))
                        with closing(ledger.connect(base,timeout=.05)) as sink:
                            with self.assertRaises(sqlite3.OperationalError) as conflict:
                                result_journal.project_many(journal,sink,[receipt],research.engine())
                            self.assertTrue(resilience.busy(conflict.exception))
                            self.assertEqual(sink.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
                        self.assertEqual(len(list(journal.pending())),1)
                        db.rollback()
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
                        from unittest.mock import patch
                        def slow_report(db,index):
                            db.raw.execute("SET LOCAL statement_timeout='50ms'")
                            list(db.stream("SELECT pg_sleep(1)"))
                        with patch.object(history,"_report",side_effect=slow_report):
                            with self.assertRaises(sqlite3.OperationalError):
                                history.report(reader)
                        # The reporting savepoint recovered the transaction.
                        self.assertEqual(reader.execute("SELECT count(*) FROM director").fetchone()[0],1)
                        self.assertEqual(history.report(reader)["overall"]["done"],1)
                    # A cancelled native history refresh is a controlled
                    # HTTP 503, never a dropped socket; subsequent refresh works.
                    from athena import web
                    from http.client import HTTPConnection
                    from threading import Thread
                    with web.server(base,0,lambda:None) as server:
                        thread=Thread(target=server.serve_forever,daemon=True)
                        thread.start()
                        def history_request():
                            with closing(HTTPConnection(*server.server_address,timeout=5)) as http:
                                http.request("GET","/api/history")
                                answer=http.getresponse()
                                return answer.status,json.loads(answer.read())
                        try:
                            with patch.object(history,"_report",side_effect=slow_report):
                                self.assertEqual(history_request()[0],503)
                            code,payload=history_request()
                            self.assertEqual(code,200)
                            self.assertFalse(payload["snapshot_stale"])
                            self.assertEqual(payload["overall"]["done"],1)
                        finally:
                            server.shutdown()
                            thread.join(5)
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

    def test_native_phase_batch_cost_rollback_and_replay(self):
        from unittest.mock import patch
        import psycopg
        from athena import discovery as d, discovery_frontier as f
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            with closing(ledger.initialize(base)) as source:
                work_queue.seed(source)
                with source:
                    source.execute("UPDATE research_jobs SET state='done',finished=1")
            schema=operational_storage.migrate(base,dsn,backup_confirmed=True)["schema"]
            try:
                with closing(ledger.connect(base)) as db:
                    ledger.control(db,{"slots":64,"seconds":60})
                    ledger.control(db,{"mode":"running"})
                    f.refill(db,64,{})
                    jobs=work_queue.claim(db,32,{})
                    self.assertEqual(len(jobs),32)
                    changes=[(step,j["id"],j["stamp"]) for j in jobs for step in (1,2,3,4)]
                    changes.append((1,jobs[0]["id"],jobs[0]["stamp"]-1))
                    work_queue.progress(db,changes,"")
                    self.assertEqual(db.execute("SELECT count(*) FROM research_jobs WHERE state='running' AND step=4").fetchone()[0],32)
                    journal=result_journal.Journal(base)
                    engine=research.engine()
                    receipts=[]
                    for job in jobs:
                        arms=[d.probe(job["params"],arm) for arm in "ABBA"]
                        row=dict(parent=job["parent"],depth=job["depth"],lab_pin=job["lab_pin"],
                                 claim=job["id"],params=job["params"],topic=job["topic"],revision=job["revision"],
                                 attempt=job["attempts"],id=f'study-{job["stamp"]}',arms=arms,
                                 decision=d.compare(job["params"],arms))
                        receipts.append(result_journal.stage(journal,"study",job,engine,row))
                    # All durable identities must be checked before even the first result is applied.
                    with db:
                        db.execute("UPDATE research_jobs SET title='changed' WHERE id=?",(jobs[-1]["id"],))
                    def commit():
                        return result_journal.project_many(journal,db,receipts,engine,defer_analysis=True)
                    with self.assertRaisesRegex(result_journal.JournalError,"durable claim"):
                        commit()
                    with db:
                        db.execute("UPDATE research_jobs SET title=? WHERE id=?",(jobs[-1]["title"],jobs[-1]["id"]))
                    # Simulate an archive failure after the set-wise update but before commit.
                    with patch.object(result_journal,"_check_references",side_effect=result_journal.JournalError("archive failed")):
                        with self.assertRaisesRegex(result_journal.JournalError,"archive failed"):
                            commit()
                    self.assertEqual(db.execute("SELECT count(*) FROM research_jobs WHERE state='running'").fetchone()[0],32)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],0)
                    self.assertEqual(len(list(journal.pending())),32)
                    with patch.object(db,"execute",wraps=db.execute) as execute:
                        self.assertEqual(commit(),{r.path for r in receipts})
                        self.assertLessEqual(execute.call_count,12)
                    self.assertEqual(commit(),{r.path for r in receipts})
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],64)
                    self.assertEqual(result_journal.replay(journal,db,engine),32)
                    self.assertEqual(result_journal.replay(journal,db,engine),0)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],32)
                    self.assertEqual(db.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],32)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],32)
                    # Backfill verifies the reports and cannot double-count the
                    # live writer's assignments. Both ledgers admit undated
                    # legacy reviews first, breaking ties in trial order.
                    before=db.execute("SELECT sum(n) FROM discovery_merit").fetchone()[0]
                    f.history_step(db)
                    self.assertEqual(db.execute("SELECT sum(n) FROM discovery_merit").fetchone()[0],before)
                    with db:
                        for i,stamp in enumerate((7,None,2,2,None)):
                            db.execute("""INSERT INTO trials(id,lab,number,finished,digest,state)
                                VALUES(?,'LAB-001',?,?,?,'done')""",(f"test-{i}",i+50,stamp,"digest"))
                    admitted=trial_review.claim(db,4,elastic=True)
                    self.assertEqual([j["id"] for j in admitted],[f"test-{i}" for i in (1,4,2,3)])
            finally:
                with psycopg.connect(dsn) as conn:
                    conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")

    def test_sustained_mixed_64_slot_journal_on_authority(self):
        self.sustained_mixed_64(False)

    def test_sustained_mixed_64_slot_direct_on_authority(self):
        self.sustained_mixed_64(True)

    def test_sustained_mixed_64_slot_on_compacted_authority(self):
        self.sustained_mixed_64(True,cold=True)

    def sustained_mixed_64(self,direct,cold=False):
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
                    if cold:
                        # Real canonical evidence only: no malformed
                        # historical placeholders may enter the cold store.
                        case=99000000
                        data={"lab":"LAB-001","case":case,"payload":os.urandom(8192).hex()}
                        source.execute("""INSERT INTO trials(id,lab,number,state,finished,result,digest)
                            VALUES(?,'LAB-001',?,'done',9999999,?,?)""",
                            ("cold-qualification",case,research.dump(data),research.digest(data)))
                    else:
                        source.executemany("""INSERT INTO trials(id,lab,number,state,finished)
                            VALUES(?,'LAB-001',?,'done',1000000)""",
                            ((f"historical-{i}",1000000+i) for i in range(66000)))
            try:
                schema=operational_storage.migrate(base,dsn,backup_confirmed=True)["schema"]
                operational_storage.activate_indexes(base)
                if cold:
                    from athena import cold_storage
                    self.assertTrue(cold_storage.reclaim(base,backup_confirmed=True)["cold_payloads"])
                    # Real independent subprocess and native authority;
                    # no file-flag privilege assumed in this fixture.
                    from athena import archive_integrity
                    from dataclasses import replace
                    with closing(ledger.connect(base,read_only=True)) as source:
                        with closing(cold_storage.Reader(base,source)) as reader:
                            archive=reader.integrity()
                            admission=archive.scan()
                    with archive_integrity.Monitor(archive) as monitor:
                        overdue=replace(admission,next_scrub=0)
                        monitor.tick(overdue)
                        monitor.child.wait(timeout=30)
                        monitor.scrub_child.wait(timeout=30)
                        renewed=monitor.tick(overdue)
                    self.assertEqual(renewed.bytes_read,sum(info[0] for info in archive.inventory.values()))
                    self.assertEqual(renewed.segments,admission.segments)
                    self.assertGreater(renewed.next_scrub,__import__("time").monotonic())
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
                    window.split_budget=True
                    # The level-4 primary pacing budget must still permit
                    # a fresh 64-slot cohort with older analysis outstanding.
                    window.soft_limit=64
                    from athena import projection, resilience
                    import time
                    service=projection.Native(base,journal,engine,window,lambda job:None)
                    f.refill(db,64,{})
                    deadline=time.monotonic()+120
                    with (service, journal.sync_pool(), journal.direct_pool() if direct else nullcontext(),
                          ThreadPoolExecutor(4) as projectors, ThreadPoolExecutor(1) as analysis):
                        from threading import Event
                        analysis_gate=Event()
                        class GatedAnalysis:
                            def submit(self,fn,*args):
                                def invoke():
                                    if not analysis_gate.wait(30):
                                        raise TimeoutError("Analysis gate was not released")
                                    return fn(*args)
                                return analysis.submit(invoke)
                        gated=GatedAnalysis()
                        def tick():
                            service.poll(projectors,gated)
                            self.assertLessEqual(execution.debt(db),192)
                            self.assertLess(time.monotonic(),deadline,"Native projection failed to drain")
                        def admit(operation):
                            while True:
                                try:
                                    return operation()
                                except sqlite3.OperationalError as error:
                                    if not resilience.busy(error): raise
                                    tick()
                                    time.sleep(.01)
                        for wave in range(3):
                            while execution.remaining(db,64)<64:
                                tick()
                                time.sleep(.01)
                            # Replenish while older receipts/derivations are
                            # still outstanding, not after a per-wave drain.
                            if wave==1:
                                self.assertGreaterEqual(len(window.analysis),48)
                                self.assertEqual(execution.remaining(db,64),64)
                            reviews=admit(lambda:trial_review.claim(db,16))
                            studies=admit(lambda:work_queue.claim(db,64,{}))
                            self.assertEqual((len(reviews),len(studies)),(16,48))
                            self.assertEqual(trial_review.occupied(db)+work_queue.occupied(db),64)
                            self.assertLessEqual(execution.debt(db),192)
                            if wave==1:
                                # The first complete scientific cohort is
                                # still awaiting derivation when 64 new slots
                                # are admitted. Unblock analysis only now.
                                self.assertGreaterEqual(execution.debt(db),112)
                                analysis_gate.set()
                            futures=[pool.submit(result_journal.perform_review,journal,base,j,engine) for j in reviews]
                            futures += [pool.submit(measurement,j) for j in studies]
                            for job,future in zip(reviews+studies,futures):
                                window.release(journal,job,future.result(timeout=60))
                            self.assertEqual(trial_review.occupied(db)+work_queue.occupied(db),0)
                            if wave==0:
                                # Hold one review's exact source while an
                                # independent structural receipt commits.
                                with psycopg.connect(dsn) as blocker:
                                    blocker.execute("SET search_path TO "+postgres_ledger.schema_name(schema))
                                    blocker.execute("SELECT id FROM trials WHERE id=%s FOR UPDATE",(reviews[0]["id"],))
                                    blocker.execute("SELECT id FROM research_jobs WHERE id=%s FOR UPDATE",(studies[0]["id"],))
                                    until=time.monotonic()+15
                                    while not db.execute("SELECT 1 FROM research_jobs WHERE state='done' AND id IN (SELECT value FROM json_each(?)) LIMIT 1",
                                            (json.dumps([j["id"] for j in studies[1:]]),)).fetchone():
                                        tick()
                                        self.assertLess(time.monotonic(),until,"Locked review and study blocked all study lanes")
                                        time.sleep(.01)
                                    blocker.rollback()
                            # Start the old wave's projection, then refill the
                            # physical workers without waiting for its drain.
                            tick()
                        while window.pending or window.analysis:
                            tick()
                            time.sleep(.01)
                    self.assertEqual(service.sessions,{})
                    self.assertEqual(execution.outstanding(db),0)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],192)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],144)
                    self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
                    self.assertEqual(list(journal.pending()),[])
                    if direct:
                        self.assertEqual(db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],192)
                        self.assertEqual(db.execute("SELECT count(*) FROM evidence_objects").fetchone()[0],0)
                    # Kill the projection/derivation boundary and restart
                    # from persisted PostgreSQL authority and immutable receipt.
                    job=work_queue.claim(db,1,{})[0]
                    with journal.direct_pool() if direct else nullcontext():
                        entry=measurement(job)
                    with closing(ledger.connect(base)) as sink:
                        self.assertEqual(result_journal.project_many(journal,sink,[entry],engine,defer_analysis=True),{entry.path})
                    self.assertEqual(entry.path.exists(),not direct)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],144)
                    with closing(ledger.connect(base)) as restarted:
                        self.assertEqual(result_journal.replay(journal,restarted,engine),1)
                        self.assertEqual(result_journal.replay(journal,restarted,engine),0)
                    self.assertEqual(db.execute("SELECT count(*) FROM discovery_measurements").fetchone()[0],145)
                    self.assertEqual(db.execute("SELECT count(*) FROM projected_receipts").fetchone()[0],193)
                    self.assertFalse(entry.path.exists())
                    ledger.control(db,{"mode":"stopped"})
            finally:
                if schema:
                    with psycopg.connect(dsn) as conn:
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")
                        conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(schema+"_perf")+" CASCADE")
                        if cold:
                            for suffix in ("_archive","_cold"):
                                conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(schema+suffix)+" CASCADE")

    def test_native_retroactive_learning_and_publication(self):
        import psycopg
        from athena import discovery as d, discovery_frontier as f, pages
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        schema=None
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            self.install_driver(base,psycopg)
            with closing(ledger.initialize(base)) as source:
                work_queue.seed(source)
                with source:
                    for size in (256,512,1024):
                        p=d.recipe("multichannel",size,0,"Bs",[size,["xor"]],[size,["xor","planes"]])
                        key=work_queue.add(source,d.TOPIC,p)
                        source.execute("UPDATE research_jobs SET state='done',report=?,finished=1 WHERE id=?",("PRIVATE",key))
                        a,_,_=d.measure(p,"A")
                        b,_,_=d.measure(p,"B")
                        source.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",
                                       (key,"PRIVATE",json.dumps(a),json.dumps(b)))
            try:
                schema=operational_storage.migrate(base,dsn,backup_confirmed=True)["schema"]
                with closing(ledger.connect(base)) as db:
                    ledger.control(db,{"mode":"running"})
                    f.history_step(db)
                    self.assertGreater(db.execute("SELECT cursor FROM discovery_scan WHERE name='secondary-objectives-v1'").fetchone()[0],0)
                    root=b'<p class="lede">Original</p>'
                    files=pages.edition(db,{"index.html":root,"research.html":root},"2026-12-29T00:00:00Z")
                    self.assertTrue(json.loads(files["athena/studies/register.json"])["study_findings"])
                    self.assertNotIn(b"PRIVATE",b"".join(files.values()))
                    self.assertEqual(db.execute("SELECT count(*) FROM trials WHERE review!='pending'").fetchone()[0],0)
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
