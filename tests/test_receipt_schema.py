"""Additive native receipt storage, exact historical compatibility and cutover."""
from contextlib import closing, redirect_stderr
import json
import io
import os
import runpy
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from athena import backend, ledger, operational_storage, postgres_ledger, result_journal, storage_transition


def receipt(index=1):
    # Synthetic, explicitly non-scientific archive fixture. No result is
    # accepted or interpreted by testing the canonical storage boundary.
    body={"job":{"id":f"fixture-{index}","attempts":0},"engine":"fixture","runtime":"fixture","result":{}}
    key=result_journal.task_key("trial",body["job"])
    checksum=result_journal.digest(result_journal.encode([1,key,body]))
    return (key,checksum,result_journal.encode(dict(version=1,key=key,body=body,sha256=checksum)).decode("ascii"))


class ReceiptStorage(unittest.TestCase):
    def test_fresh_bootstrap_reports_legacy_pinned_guard_result_without_secrets(self):
        # A prior pinned runtime has the old predicate but not the new paged
        # function. Exercise real child/watchdog and bounded legacy fallback,
        # using a synthetic pinned package instead of a live authority.
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        base=root/"state"; base.mkdir()
        (base/"ledger-backend.json").write_text("{}")
        pinned=root/"pinned"; package=pinned/"athena"; package.mkdir(parents=True)
        (package/"__init__.py").touch()
        (package/"ledger.py").write_text("""class DB:
    def execute(self, sql): assert sql == 'BEGIN'
    def close(self): pass
def connect(base, *, read_only, timeout, statement_timeout):
    assert read_only and statement_timeout == 120 and timeout == .2
    return DB()
""")
        transition=package/"storage_transition.py"
        transition.write_text("def assert_receipts_drained(db): pass\n")
        app=runpy.run_path(str(Path(ledger.__file__).parents[1]/"athena-install"))
        check=app["require_drained_journal"]
        with patch.dict(check.__globals__,{"runtime_python":lambda *a:sys.executable}):
            log=io.StringIO()
            with redirect_stderr(log):
                check(base,authority_version=pinned)
            self.assertIn("Verified drained authority",log.getvalue())
            transition.write_text("""class QueryCanceled(Exception):
    sqlstate='57014'
def assert_receipts_drained(db):
    raise QueryCanceled('private-credential-fixture')
""")
            log=io.StringIO()
            with redirect_stderr(log), self.assertRaisesRegex(RuntimeError,"Native receipt drain could not be verified"):
                check(base,authority_version=pinned)
            self.assertIn("QueryCanceled SQLSTATE 57014",log.getvalue())
            self.assertNotIn("private-credential-fixture",log.getvalue())
            self.assertNotIn("Verified drained authority",log.getvalue())

    def test_legacy_hash_and_sqlite_additive_upgrade(self):
        self.assertEqual(postgres_ledger.contract_hash(legacy=True),
                         "bd30731ded0fc769b8c1d9fe162b37ad6a44f4a842256a7e8c5fd0f032cacdc7")
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            with closing(ledger.initialize(base)) as db:
                with db:
                    db.execute("DROP TABLE receipt_objects")
                old=db.execute("SELECT id,lab,number FROM trials ORDER BY id").fetchall()
                self.assertFalse(postgres_ledger.verify_schema(db))
                self.assertFalse(backend.has_receipt_objects(db))
            with closing(ledger.initialize(base)) as db:
                self.assertTrue(postgres_ledger.verify_schema(db))
                self.assertEqual(db.execute("SELECT id,lab,number FROM trials ORDER BY id").fetchall(),old)
                self.assertEqual(db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],0)

    def test_direct_archive_integrity_and_pending_cutover_rejection(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            with closing(ledger.initialize(base)) as db:
                item=receipt()
                with db:
                    db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",item)
                self.assertEqual(backend.verify_receipt_objects(db,allow_pending=True),1)
                with self.assertRaisesRegex(ValueError,"Outstanding or conflicting native receipts"):
                    storage_transition.assert_drained(db)
                with self.assertRaisesRegex(ValueError,"Direct receipt integrity"):
                    backend.verify_archive(base,db)
                with db:
                    db.execute("INSERT INTO projected_receipts VALUES(?,?)",item[:2])
                self.assertEqual(backend.verify_archive(base,db),1)
                storage_transition.assert_drained(db)
                with db:
                    db.execute("UPDATE receipt_objects SET record=record||' '")
                with self.assertRaisesRegex(ValueError,"Direct receipt integrity"):
                    backend.verify_receipt_objects(db,allow_pending=True)
                with db:
                    db.execute("UPDATE receipt_objects SET record=?",(item[2],))
                    db.execute("UPDATE projected_receipts SET sha256='different'")
                with self.assertRaisesRegex(ValueError,"Outstanding or conflicting native receipts"):
                    storage_transition.assert_drained(db)
                with self.assertRaisesRegex(ValueError,"Direct receipt integrity"):
                    backend.verify_archive(base,db)

    def test_identical_file_and_native_fallback_count_once(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            item=receipt()
            journal=result_journal.Journal(base)
            path=journal.append(item[0],json.loads(item[2])["body"])
            from athena.evidence_store import Store
            archive_key=Store(base).put_many([(path,item[2].encode("ascii"))])[0]
            with closing(ledger.initialize(base)) as db:
                with db:
                    db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",item)
                    db.execute("INSERT INTO projected_receipts VALUES(?,?)",item[:2])
                    db.execute("INSERT INTO evidence_objects VALUES(?,?)",(item[0],archive_key))
                self.assertEqual(backend.verify_archive(base,db),1)


    def test_activation_cli_orders_guard_drain_preflight_then_activation(self):
        from argparse import Namespace
        from athena import __main__ as cli
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            order=[]
            args=Namespace(command="storage",action="receipts",start=True)
            def command(argv,**kwargs):
                stage=argv[-1] if argv[-1] in ("stop","launch") else "doctor"
                order.append(stage)
                if stage=="launch":
                    self.assertNotIn("ATHENA_POSTGRES_DSN",kwargs["env"])
            def activate(path):
                self.assertEqual(path,base)
                order.append("activate")
                return {"backend":"postgresql","receipt_objects":True}
            app={"drain":lambda *a:order.append("drain"),
                 "run_doctor":lambda argv,root:subprocess.run(argv,cwd=root,check=True,timeout=600),
                 "selected_address":lambda *a:"127.0.0.1"}
            with (patch.object(cli,"cli",return_value=args),patch.object(cli.workspace,"home",return_value=base),
                  patch.object(cli.workspace,"guard",side_effect=lambda *a:order.append("guard")),
                  patch.object(cli,"show"),patch.object(runpy,"run_path",return_value=app),
                  patch.object(backend,"configuration",return_value={"backend":"postgresql","phase":"active"}),
                  patch.object(operational_storage,"activate_receipts",side_effect=activate),
                  patch.object(subprocess,"run",side_effect=command),
                  patch.dict(os.environ,{"ATHENA_POSTGRES_DSN":"private-fixture"})):
                cli.main()
            self.assertEqual(order,["guard","stop","drain","doctor","activate","doctor","launch"])


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
class NativeReceiptStorage(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        self.psycopg=psycopg
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        ledger.initialize(self.base).close()
        schema=operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)["schema"]
        self.schema=schema
        def cleanup():
            with psycopg.connect(self.dsn) as db:
                db.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")
        self.addCleanup(cleanup)

    def downgrade_fixture_to_legacy(self):
        # Test-only reconstruction of the exact qualified previous schema.
        with self.psycopg.connect(self.dsn) as raw:
            raw.execute("SET search_path TO "+postgres_ledger.schema_name(self.schema)+",pg_catalog")
            raw.execute("DROP TABLE receipt_objects")
            catalog=postgres_ledger.catalog_hash(raw,self.schema)
            raw.execute("UPDATE athena_native_manifest SET contract_sha256=%s,catalog_sha256=%s",
                        (postgres_ledger.contract_hash(legacy=True),catalog))

    def test_catalog_batch_fingerprint_matches_legacy_queries_and_detects_change(self):
        from hashlib import sha256
        import psycopg
        with psycopg.connect(os.environ["ATHENA_TEST_POSTGRES_DSN"],autocommit=True) as raw:
            raw.execute("SET search_path TO "+postgres_ledger.schema_name(self.schema)+",pg_catalog")
            def legacy():
                return sha256(json.dumps([raw.execute(q,(self.schema,)).fetchall()
                    for q in postgres_ledger._CATALOG_STATEMENTS],sort_keys=True).encode()).hexdigest()
            baseline=legacy()
            self.assertEqual(postgres_ledger.catalog_hash(raw,self.schema),baseline)
            raw.execute("CREATE INDEX test_catalog_fingerprint ON research_jobs(topic)")
            try:
                changed=postgres_ledger.catalog_hash(raw,self.schema)
                self.assertNotEqual(changed,baseline)
                self.assertEqual(changed,legacy())
            finally:
                raw.execute("DROP INDEX test_catalog_fingerprint")

    def test_exclusive_additive_migration_and_atomic_failure(self):
        self.downgrade_fixture_to_legacy()
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.receipt_objects)
            before=list(map(tuple,db.execute("SELECT id,lab,number FROM trials ORDER BY id")))
            with self.assertRaises(RuntimeError):
                operational_storage.activate_receipts(self.base)
        # Simulate an operation failing *after* DDL inside the transaction.
        original=postgres_ledger.create_receipt_table
        def fail(raw):
            original(raw)
            raise ValueError("injected migration interruption")
        with patch.object(postgres_ledger,"create_receipt_table",side_effect=fail):
            with self.assertRaisesRegex(ValueError,"injected migration interruption"):
                operational_storage.activate_receipts(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.receipt_objects)
            self.assertEqual(list(map(tuple,db.execute("SELECT id,lab,number FROM trials ORDER BY id"))),before)
        self.assertTrue(operational_storage.activate_receipts(self.base)["receipt_objects"])
        self.assertTrue(operational_storage.activate_receipts(self.base)["already_active"])
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.receipt_objects)
            self.assertEqual(db.contract_sha256,postgres_ledger.contract_hash())
            self.assertEqual(list(map(tuple,db.execute("SELECT id,lab,number FROM trials ORDER BY id"))),before)
            self.assertEqual(db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],0)
            self.assertEqual(list(db.stream("SELECT id FROM trials",fetch_rows=128)),
                             list(db.stream("SELECT id FROM trials")))
            db.rollback()
            with self.assertRaises(ValueError):
                list(db.stream("SELECT id FROM trials",fetch_rows=129))

    def test_reverse_transfer_preserves_direct_records(self):
        item=receipt()
        with closing(ledger.connect(self.base)) as db:
            with db:
                db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",item)
            self.assertEqual(backend.verify_receipt_objects(db,allow_pending=True),1)
            self.assertFalse(db.in_transaction)
            with self.assertRaisesRegex(ValueError,"Outstanding or conflicting native receipts"):
                storage_transition.assert_drained(db)
            with db:
                db.execute("INSERT INTO projected_receipts VALUES(?,?)",item[:2])
            self.assertEqual(backend.verify_archive(self.base,db),1)
        result=operational_storage.rollback(self.base,backup_confirmed=True)
        self.assertEqual(result["backend"],"sqlite")
        with closing(ledger.connect(self.base)) as db:
            self.assertEqual(tuple(db.execute("SELECT * FROM receipt_objects").fetchone()),item)
            self.assertEqual(backend.verify_archive(self.base,db),1)

    def test_installer_refuses_unprojected_native_receipts(self):
        item=receipt()
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",item)
        app=runpy.run_path(str(Path(ledger.__file__).parents[1]/"athena-install"))
        check=app["require_drained_journal"]
        # Use the existing qualified test driver path for the disposable
        # read-only subprocess. Production selects the managed environment.
        with (patch.dict(check.__globals__,{"runtime_python":lambda *a:sys.executable}),
              patch.dict(os.environ,{"PYTHONPATH":os.pathsep.join(sys.path)})):
            with self.assertRaisesRegex(RuntimeError,"Native receipt drain could not be verified"):
                check(self.base)
            with closing(ledger.connect(self.base)) as db,db:
                db.execute("INSERT INTO projected_receipts VALUES(?,?)",item[:2])
            check(self.base)
            with closing(ledger.connect(self.base)) as db,db:
                db.execute("INSERT INTO projected_receipts VALUES(?,?)",("analysis-pending:"+item[0],item[1]))
            with self.assertRaisesRegex(RuntimeError,"Native receipt drain could not be verified"):
                check(self.base)

    def test_paged_native_activation_check_matches_legacy_and_rejects_late_conflicts(self):
        items=sorted(receipt(i) for i in range(7))
        with closing(ledger.connect(self.base)) as db,db:
            for item in items:
                db.execute("INSERT INTO receipt_objects VALUES(?,?,?)",item)
                db.execute("INSERT INTO projected_receipts VALUES(?,?)",item[:2])
        def verify():
            progress=[]
            with closing(ledger.connect(self.base,read_only=True,statement_timeout=3)) as db:
                db.execute("BEGIN")
                with patch.object(storage_transition,"DRAIN_PAGE_ROWS",2):
                    storage_transition.assert_receipts_drained_progress(db,progress.append)
                storage_transition.assert_receipts_drained(db)
            return progress
        self.assertEqual(verify(),["Analysis obligations checked"]+[
            f"Receipt acknowledgements {n} checked" for n in (2,4,6,7)])
        # A mismatch in the final partial page must never be concealed by
        # progress from earlier pages. Missing acknowledgement is also fatal.
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE projected_receipts SET sha256=? WHERE key=?",("0"*64,items[-1][0]))
        with self.assertRaisesRegex(ValueError,"Outstanding or conflicting"):
            verify()
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("DELETE FROM projected_receipts WHERE key=?",(items[-1][0],))
        with self.assertRaisesRegex(ValueError,"Outstanding or conflicting"):
            verify()
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("INSERT INTO projected_receipts VALUES(?,?)",items[-1][:2])
            db.execute("INSERT INTO projected_receipts VALUES(?,?)",("analysis-pending:"+items[0][0],items[0][1]))
        with self.assertRaisesRegex(ValueError,"Outstanding durable analysis"):
            verify()
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("DELETE FROM projected_receipts WHERE key=?",("analysis-pending:"+items[0][0],))
        self.assertEqual(verify()[-1],"Receipt acknowledgements 7 checked")

    def test_legacy_native_checkpoint_has_empty_additive_table(self):
        self.downgrade_fixture_to_legacy()
        checkpoint=operational_storage.checkpoint(self.base)
        with closing(storage_transition.read_only(checkpoint)) as db:
            self.assertTrue(postgres_ledger.verify_schema(db))
            self.assertEqual(db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],0)

    def test_legacy_sqlite_snapshot_imports_without_mutating_source(self):
        # Independent additive migration from the pre-receipt source shape.
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            with closing(ledger.initialize(base)) as db,db:
                db.execute("DROP TABLE receipt_objects")
            snapshot=storage_transition.snapshot(base)
            before=storage_transition.sha_file(snapshot)
            schema="athena_native_"+uuid4().hex
            try:
                postgres_ledger.migrate(snapshot,self.dsn,schema)
                with closing(postgres_ledger.Session(self.dsn,schema,read_only=True)) as db:
                    self.assertTrue(db.receipt_objects)
                    self.assertEqual(db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0],0)
                self.assertEqual(before,storage_transition.sha_file(snapshot))
            finally:
                with self.psycopg.connect(self.dsn) as db:
                    db.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.schema_name(schema)+" CASCADE")
