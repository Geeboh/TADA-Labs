"""Qualification of native, local derived analytics against authoritative history."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import time
import unittest

from athena import analytics, backend, institution, ledger, meta, operational_storage, postgres_ledger, research


@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.dsn = os.environ["ATHENA_TEST_POSTGRES_DSN"]
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ledger.initialize(self.base).close()
        self.schema = operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)["schema"]
        def cleanup():
            with psycopg.connect(self.dsn) as db:
                db.execute("DROP SCHEMA "+postgres_ledger.schema_name(self.schema)+" CASCADE")
        self.addCleanup(cleanup)

    def seed(self,n):
        # Raw canonical and noncanonical packet formats, large logical payloads,
        # multiple current review states and stable current row identities.
        with closing(ledger.connect(self.base)) as db,db:
            for i in range(n):
                number=50000+i
                key=f"LAB-001-{number:05d}"
                result=dict(lab="LAB-001",case=number,question="Synthetic packet analytics",
                            outcome="Negative" if i%3 else "Positive",
                            input_sha256="a"*64,extra="x"*4096)
                db.execute("""INSERT INTO trials(id,lab,number,state,result,digest,review,started,finished,allocated)
                           VALUES(?,'LAB-001',?,'done',?,?,?,?,?,1)""",
                           (key,number,json.dumps(result) if i%2 else research.dump(result),
                            research.digest(result),"rejected" if i%13==0 else "pending",i+1,i+2))

    def reports(self, *, cached=True, connection=None):
        def check(db):
            observations,metrics=[],{}
            report=institution.report(db,observations=observations,
                       analytics_base=self.base if cached else None,analytics_metrics=metrics)
            return report,meta.study(db,{},observations=observations),metrics
        if connection is not None:
            return check(connection)
        with closing(ledger.connect(self.base,read_only=True)) as db:
            db.execute("BEGIN")
            return check(db)

    def test_incremental_exact_parity_and_source_changes(self):
        n=max(20,min(50000,int(os.environ.get("ATHENA_TEST_ANALYTICS_ROWS","2000"))))
        self.seed(n)
        start=time.monotonic()
        original=self.reports(cached=False)[:2]
        baseline=time.monotonic()-start
        start=time.monotonic()
        cold=self.reports()
        cold_seconds=time.monotonic()-start
        self.assertEqual(cold[:2],original)
        self.assertEqual(cold[2]["mode"],"duckdb")
        self.assertEqual(cold[2]["misses"],n)
        start=time.monotonic()
        warm=self.reports()
        warm_seconds=time.monotonic()-start
        self.assertEqual(warm[:2],original)
        self.assertEqual(warm[2]["hits"],n)
        self.assertEqual(warm[2]["payload_bytes"],0)
        print(f"Analytics {n} rows original={baseline:.3f}s cold={cold_seconds:.3f}s warm={warm_seconds:.3f}s "
              f"payload={cold[2]['payload_bytes']:,} bytes -> {warm[2]['payload_bytes']:,}")
        # Unchanged claimed digest, but actual raw changed; the native trigger
        # must invalidate the exact source identity. Review flags and current
        # lineage metadata must be reflected even on cache hits.
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE trials SET result='{}' WHERE id='LAB-001-50001'")
            db.execute("UPDATE trials SET review='accepted' WHERE id='LAB-001-50002'")
            db.execute("UPDATE trials SET finished=98765 WHERE id='LAB-001-50003'")
            db.execute("DELETE FROM extraction_sources WHERE trial='LAB-001-50004'")
        changed=self.reports()
        self.assertEqual(changed[:2],self.reports(cached=False)[:2])
        self.assertEqual(changed[2]["misses"],2)
        self.assertEqual(changed[2]["hits"],n-2)
        # An independently modified cache body cannot authorize a hit.
        import duckdb
        with closing(duckdb.connect(str(self.base/analytics.NAME/"packets.duckdb"))) as cache:
            cache.execute("UPDATE packets SET summary='[[],false]' WHERE id='LAB-001-50005'")
            cache.execute("UPDATE packets SET checked=0 WHERE id='LAB-001-50006'")
        checked=self.reports()
        self.assertEqual(checked[:2],self.reports(cached=False)[:2])
        self.assertEqual(checked[2]["misses"],3)
        self.assertEqual(checked[2]["hits"],n-3)

    def test_snapshot_and_unsafe_cache_fallback(self):
        self.seed(20)
        old=self.reports()
        self.assertEqual(old[2]["mode"],"duckdb")
        with closing(ledger.connect(self.base,read_only=True)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM trials").fetchone()
            with closing(ledger.connect(self.base)) as writer,writer:
                writer.execute("UPDATE trials SET result='{}' WHERE id='LAB-001-50001'")
            self.assertEqual(self.reports(connection=reader)[:2],old[:2])
        self.assertEqual(self.reports()[:2],self.reports(cached=False)[:2])
        (self.base/analytics.NAME).chmod(0o755)
        self.assertEqual(self.reports()[2]["mode"],"source")
        self.assertEqual(self.reports()[:2],self.reports(cached=False)[:2])


    def test_learning_census_reuses_projection_and_current_review(self):
        from athena import knowledge_learning as k
        from unittest.mock import patch
        self.seed(200)
        self.assertEqual(self.reports()[2]["misses"],200)
        def scan(cached):
            state={"scan":k.blank(),"cycles":0}
            with closing(ledger.connect(self.base,read_only=True)) as db:
                k.scan_step(db,state,512,base=self.base if cached else None)
            return state["scan"]["counts"]
        expected=scan(False)
        with patch.object(analytics,"_raw",side_effect=AssertionError("Warm census fetched payload")):
            actual=scan(True)
        self.assertEqual(actual.pop("trial_summary_reused"),200)
        self.assertEqual(actual,expected)
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("UPDATE trials SET result='{}' WHERE id='LAB-001-50001'")
            db.execute("UPDATE trials SET review='rejected' WHERE id='LAB-001-50002'")
            db.execute("DELETE FROM extraction_sources WHERE trial='LAB-001-50004'")
        actual=scan(True)
        self.assertEqual(actual.pop("trial_summary_reused"),197)
        self.assertEqual(actual,scan(False))
        # The miss with a current source identity is now usable on the next
        # snapshot; the removed identity must still fall back to raw data.
        again=scan(True)
        self.assertEqual(again.pop("trial_summary_reused"),199)
        self.assertEqual(again,scan(False))
        # Null lab with an omitted packet field is malformed, even if
        # claimed digest and the stringified row identity happen to match.
        packet=dict(case=1,outcome="Negative")
        with closing(ledger.connect(self.base)) as db,db:
            db.execute("INSERT INTO trials(id,lab,number,state,result,digest) VALUES(?,?,?,'done',?,?)",
                       ("None-00001",None,1,research.dump(packet),research.digest(packet)))
        actual=scan(True)
        actual.pop("trial_summary_reused")
        self.assertEqual(actual,scan(False))

        # The director must not block while META owns the cache.
        from athena import doctor_verify
        import fcntl
        fd=doctor_verify._safe_fd(self.base/analytics.NAME/"lock",os.O_RDWR)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(scan(True),scan(False))
        finally:
            os.close(fd)

    def test_meta_has_bounded_grace_for_learning_reader(self):
        from athena import doctor_verify
        import fcntl
        from threading import Timer
        self.seed(20)
        self.reports()
        fd=doctor_verify._safe_fd(self.base/analytics.NAME/"lock",os.O_RDWR)
        fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
        release=Timer(.05,lambda:fcntl.flock(fd,fcntl.LOCK_UN))
        release.start()
        try:
            self.assertEqual(self.reports()[2]["hits"],20)
        finally:
            release.join()
            os.close(fd)
