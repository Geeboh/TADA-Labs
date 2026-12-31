from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import backend, engineering, history_authority, history_native, history_transfer, intelligence, ledger, operational_storage
from athena import postgres_ledger, storage_transition


class MemorySink:
    def __init__(self):
        self.tables={}

    def insert(self,table,columns,rows):
        self.tables[table]=list(rows)

    def read(self,table,columns):
        return iter(self.tables.get(table,()))


class HistoryTransfer(unittest.TestCase):
    def test_interrupted_forward_and_reverse_fences_resume(self):
        import shutil
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            sample=dict(time=100.25,jobs=3,retries=1,errors=0,transactions=5)
            intelligence._store(base,sample,[],[],None)
            with closing(engineering.journal(base)) as db,db:
                db.execute("INSERT INTO jobs VALUES(?,?,?,?)",("a",100.25,"approved","{}"))
            original=history_authority.new_checkpoint(base)
            source=history_authority.legacy_inventory(base)
            state=dict(phase="native-prepared",schema="athena_history_"+"a"*32,
                       authority="a"*32,directory=original.name,files=source)
            history_authority.publish(base,state)
            # Kill-equivalent boundary: first file renamed, no fence yet.
            os.replace(base/"instrument.db",original/"instrument.db")
            active=history_authority.finish_native(base,history_authority.read(base))
            self.assertEqual(active["phase"],"native")
            for name in history_transfer.TABLES:
                self.assertTrue((base/name).is_dir())
                with self.assertRaises(sqlite3.OperationalError):
                    sqlite3.connect(base/name)
            self.assertEqual(history_authority.hash_file(original/"instrument.db"),source["instrument.db"])
            # Stand-in reverse checkpoint; native integration independently
            # verifies PostgreSQL row parity before this publication step.
            reverse=history_authority.new_checkpoint(base)
            for name in history_transfer.TABLES:
                shutil.copyfile(original/name,reverse/name)
            state=dict(active,phase="legacy-prepared",directory=reverse.name,
                       files={name:history_authority.hash_file(reverse/name) for name in history_transfer.TABLES})
            history_authority.publish(base,state)
            (base/"instrument.db").rmdir()
            shutil.copyfile(reverse/"instrument.db",base/"instrument.db")
            legacy=history_authority.install_legacy(base,history_authority.read(base))
            self.assertEqual(legacy["phase"],"legacy")
            for name in history_transfer.TABLES:
                self.assertEqual(history_authority.hash_file(base/name),state["files"][name])
            (base/history_authority.MARKER).unlink()
            with self.assertRaisesRegex(ValueError,"Missing operational history"):
                history_authority.read(base)

    def test_aborted_native_preparation_restores_original(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            intelligence._store(base,dict(time=100.25,jobs=3,retries=1,errors=0,transactions=5),[],[],None)
            original=history_authority.new_checkpoint(base)
            source=history_authority.legacy_inventory(base)
            state=dict(phase="native-prepared",schema="athena_history_"+"a"*32,
                       authority="a"*32,directory=original.name,files=source)
            history_authority.publish(base,state)
            os.replace(base/"instrument.db",original/"instrument.db")
            (base/"instrument.db").mkdir(mode=0o700)
            history_authority.abort_native(base,state)
            self.assertEqual(history_authority.read(base)["phase"],"legacy")
            self.assertEqual(history_authority.hash_file(base/"instrument.db"),source["instrument.db"])
            (base/history_authority.EVER).chmod(0o666)
            with self.assertRaises(ValueError):
                history_authority.read(base)

    def test_symlinked_history_sidecar_is_refused(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            sample=dict(time=100.25,jobs=3,retries=1,errors=0,transactions=5)
            intelligence._store(base,sample,[],[],None)
            (base/"instrument.db-wal").symlink_to(base/"instrument.db")
            with self.assertRaisesRegex(ValueError,"Unsafe operational history"):
                history_transfer.copy_source(base/"instrument.db",MemorySink())
    def test_source_rows_and_aggregate_exactly_retained(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            sample=dict(time=100.25,jobs=3,retries=1,errors=0,transactions=5)
            intelligence._store(base,sample,[],[(100.25,"test","detail")],(100.25,2.5,1.25,123))
            with closing(engineering.journal(base)) as db,db:
                db.execute("INSERT INTO jobs VALUES(?,?,?,?)",("a",100.25,"approved",json.dumps({"events":[1,2]})))
            sink=MemorySink()
            for source in history_transfer.TABLES:
                path=base/source
                before=storage_transition.sha_file(path)
                result=history_transfer.copy_source(path,sink)
                self.assertTrue(all(v["rows"]==1 for v in result.values()))
                self.assertEqual(storage_transition.sha_file(path),before)
            self.assertEqual(sink.tables["daily"],[(0,0,3,1,0,5,1)])
            self.assertEqual(json.loads(sink.tables["jobs"][0][-1]),{"events":[1,2]})
            class Corrupt(MemorySink):
                def read(self,table,columns):
                    return iter(())
            with self.assertRaisesRegex(ValueError,"readback mismatch"):
                history_transfer.copy_source(base/"engineering.db",Corrupt())

    def test_installed_execution_never_selects_sqlite(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            with self.assertRaisesRegex(ValueError,"requires PostgreSQL"):
                history_native.require_production(base,base/"versions"/("a"*40))


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL required")
class NativeHistory(unittest.TestCase):
    def test_migrate_live_retry_and_exact_reverse_export(self):
        import psycopg
        from test_operational_storage import OperationalStorage
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        cfg=None
        catalogs=[]
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            OperationalStorage.install_driver(base,psycopg)
            ledger.initialize(base).close()
            sample=dict(time=100.25,jobs=3,retries=1,errors=0,transactions=5)
            intelligence._store(base,sample,[],[],None)
            with closing(engineering.journal(base)) as db,db:
                db.execute("INSERT INTO jobs VALUES(?,?,?,?)",("a",100.25,"approved",json.dumps({"id":"a","events":[1]})))
            try:
                operational_storage.migrate(base,dsn,backup_confirmed=True)
                cfg=backend.configuration(base)
                with patch.object(history_authority,"finish_native",side_effect=RuntimeError("fixture interrupted")):
                    with self.assertRaisesRegex(RuntimeError,"fixture interrupted"):
                        history_native.migrate(base,backup_confirmed=True)
                prepared=history_authority.read(base)
                catalogs.append(prepared["schema"])
                with psycopg.connect(dsn,autocommit=True) as conn:
                    conn.execute("UPDATE "+storage_transition.quote(prepared["schema"])+".sample_receipts SET digest='tampered'")
                with self.assertRaisesRegex(ValueError,"receipt identities differ"):
                    history_native.migrate(base,backup_confirmed=True)
                history_native.transition(base,False)
                manifest=history_native.migrate(base,backup_confirmed=True)
                catalogs.append(history_authority.read(base)["schema"])
                self.assertEqual(manifest["jobs"]["rows"],1)
                self.assertEqual(manifest["measurements"]["rows"],1)
                next_sample=dict(sample,time=101.5)
                # No file-backed SQLite call is allowed on the live native
                # paths (including authority verification and query readers).
                with patch.object(sqlite3,"connect",side_effect=AssertionError("SQLite opened")):
                    with self.assertRaisesRegex(ValueError,"Conflicting telemetry sample identity"):
                        intelligence._store(base,sample,[],[],None)
                    intelligence._store(base,next_sample,[],[],None)
                    intelligence._store(base,next_sample,[],[],None)
                    with closing(intelligence.readonly(base,"instrument.db")) as db:
                        self.assertEqual(tuple(db.execute("SELECT jobs,retries,samples FROM daily").fetchone()),(6,2,2))
                    with closing(engineering.journal(base)) as db,db:
                        db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)",("a",101.5,"merged",json.dumps({"id":"a","events":[1,2]})))
                    with closing(intelligence.readonly(base,"engineering.db")) as db:
                        self.assertEqual(engineering.records(db),[{"id":"a","events":[1,2]}])
                result=history_native.export(base,backup_confirmed=True)
                self.assertEqual(result["inventory"]["measurements"]["rows"],2)
                self.assertEqual(result["inventory"]["jobs"]["rows"],1)
                with closing(sqlite3.connect(Path(result["directory"])/"engineering.db")) as db:
                    self.assertEqual(db.execute("SELECT stage FROM jobs").fetchone()[0],"merged")
                history_native.transition(base,False)
                # Actual candidate subprocess transfer under inherited lock
                # OFDs, with a pre-history caller's Exception recovery boundary.
                import runpy,sys
                from athena import workspace
                scope=runpy.run_path(str(workspace.ROOT/"athena-install"))["launch"].__globals__
                home=base/"fixture-home"
                chosen=home/".local/bin/athena"
                chosen.parent.mkdir(parents=True)
                chosen.symlink_to(workspace.ROOT/"athena-install")
                def failed_start(*args,**kwargs):
                    self.assertEqual(history_authority.read(base)["phase"],"native")
                    with closing(engineering.journal(base)) as db,db:
                        db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?)",
                                   ("a",102.0,"merged",json.dumps({"id":"a","events":[1,2,3]})))
                    raise ValueError("fixture startup failure")
                with patch.dict(os.environ,{"HOME":str(home)}),patch.dict(scope,{
                    "runtime_python":lambda *args:sys.executable,"_launch_dashboard":failed_start,
                }),workspace.exclusive(base,"installation"):
                    with self.assertRaisesRegex(ValueError,"fixture startup failure"):
                        scope["launch"](workspace.ROOT,base,"127.0.0.1")
                rollback=history_authority.read(base)
                self.assertEqual(rollback["phase"],"legacy")
                catalogs.append(rollback["schema"])
                with closing(sqlite3.connect(base/"engineering.db")) as db:
                    self.assertEqual(json.loads(db.execute("SELECT record FROM jobs WHERE id='a'").fetchone()[0])["events"],[1,2,3])
                with closing(sqlite3.connect(base/"engineering.db")) as db,db:
                    db.execute("INSERT INTO jobs VALUES(?,?,?,?)",("b",102.5,"approved",'{"id":"b"}'))
                history_native.transition(base,True)
                catalogs.append(history_authority.read(base)["schema"])
                self.assertEqual(len(catalogs),len(set(catalogs)))
                with closing(intelligence.readonly(base,"engineering.db")) as db:
                    self.assertEqual([r["id"] for r in engineering.records(db)],["b","a"])
            finally:
                if cfg:
                    with psycopg.connect(dsn,autocommit=True) as conn:
                        for name in set(catalogs+[history_native.schema(cfg)]):
                            conn.execute("DROP SCHEMA IF EXISTS "+storage_transition.quote(name)+" CASCADE")
                        conn.execute("DROP SCHEMA "+postgres_ledger.schema_name(cfg["schema"])+" CASCADE")
