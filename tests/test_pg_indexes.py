"""Native-only catalog qualification and exact ranked lookups at corpus scale."""
from contextlib import closing
import time
import statistics
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from athena import ledger, operational_storage, postgres_ledger, pg_indexes, discovery_frontier as f, work_queue as q, workspace, discovery

@unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL required")
class QualifiedIndexes(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        ledger.initialize(self.base).close()
        self.schema=operational_storage.migrate(self.base,self.dsn,backup_confirmed=True)["schema"]
        def cleanup():
            with psycopg.connect(self.dsn) as conn:
                conn.execute("DROP SCHEMA "+postgres_ledger.schema_name(self.schema)+" CASCADE")
        self.addCleanup(cleanup)

    def test_native_additive_index_activation_is_atomic_idempotent(self):
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.performance_indexes)
            before=db.execute("SELECT id,lab,number FROM trials ORDER BY id").fetchall()
            # Cannot change a live native catalog under another session.
            with self.assertRaises(RuntimeError):
                operational_storage.activate_indexes(self.base)
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],0)
        # Test-only reconstruction of the immediately preceding catalog.
        import psycopg
        with psycopg.connect(self.dsn) as raw:
            raw.execute("SET search_path TO "+postgres_ledger.schema_name(self.schema)+",pg_catalog")
            for name,*_ in pg_indexes.INDEXES:
                raw.execute("DROP INDEX "+name)
            raw.execute("UPDATE athena_native_manifest SET catalog_sha256=%s",
                        (postgres_ledger.catalog_hash(raw,self.schema),))
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.performance_indexes)
        original=pg_indexes.install
        def fail(raw,schema):
            original(raw,schema)
            raise ValueError("injected index build failure")
        with patch.object(pg_indexes,"install",side_effect=fail):
            with self.assertRaisesRegex(ValueError,"injected"):
                operational_storage.activate_indexes(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.performance_indexes)
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,lab,number FROM trials ORDER BY id")],
                             [tuple(r) for r in before])
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],len(pg_indexes.INDEXES))
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],0)
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.performance_indexes)
            self.assertEqual(db.contract_sha256,postgres_ledger.contract_hash())
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,lab,number FROM trials ORDER BY id")],
                             [tuple(r) for r in before])

    def test_ranked_claim_and_lead_parity_on_70000_history_rows(self):
        with closing(ledger.connect(self.base)) as db:
            # Disposable planner-only rows: never interpreted as evidence.
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas,state,finished)
                    SELECT 'hist-'||n,'history','phase','fixture','p','t','Bs','q','recipe-'||n,0,0,'done',n
                    FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO discovery_merit SELECT 'group-'||n,'fixture',100,
                    CASE WHEN n<=3 THEN 90.0 ELSE n/10.0 END,100,0,0
                    FROM generate_series(1,100) n""")
                db.raw.execute("""INSERT INTO discovery_merit_sources SELECT 'hist-'||n,'cond-'||n,
                    'group-'||(1+n%100) FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO discovery_leads SELECT 'lead-'||n,'{}','fixture','[]','hist-'||n
                    FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,parent,depth,atlas)
                    SELECT 'queued-'||n,%s,'phase',%s,'p','t','Bs','q','queued-recipe-'||n,'hist-'||n,1,1
                    FROM generate_series(1,512) n""",(workspace.ROOT.name,discovery.TOPIC))
                for tab in ("research_jobs","discovery_leads","discovery_merit","discovery_merit_sources"):
                    db.raw.execute("ANALYZE "+tab)
            eligible="j.revision=? AND j.state='queued' AND j.kind=?"
            args=(workspace.ROOT.name,"phase",discovery.TOPIC,64)
            before=q.ranked_claim_sql(eligible,False)
            after=q.ranked_claim_sql(eligible,True)
            variants=[db.execute(sql,args).fetchall() for sql in (before,after)]
            self.assertEqual([tuple(r) for r in variants[0]],[tuple(r) for r in variants[1]])
            plans=[db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+postgres_ledger.translate(sql),args).fetchone()[0][0]
                   for sql in (before,after)]
            def nodes(node):
                yield node
                for child in node.get("Plans",[]): yield from nodes(child)
            self.assertFalse(any(n.get("Relation Name")=="discovery_merit_sources" and n["Node Type"]=="Seq Scan"
                                 for n in nodes(plans[1]["Plan"])))
            print("Corpus claim plan fixture (ms, shared buffers):",
                  [(p["Execution Time"],p["Plan"].get("Shared Hit Blocks",0)+p["Plan"].get("Shared Read Blocks",0)) for p in plans])
            samples={False:[],True:[]}
            for _ in range(3):
                for flag in (False,True):
                    db.performance_indexes=flag
                    start=time.monotonic()
                    rows=f.ranked_leads(db,128)
                    samples[flag].append((time.monotonic()-start)*1000)
                    if not flag:
                        expected=[(r["signature"],r["score"]) for r in rows]
                    else:
                        self.assertEqual([(r["signature"],r["score"]) for r in rows],expected)
            print("Corpus lead rank median ms (baseline, indexed bounded):",
                  [round(statistics.median(samples[flag]),3) for flag in (False,True)])
            # All equal scores force exact fallback, including ties beyond the bounded 16 groups.
            with db:
                db.execute("UPDATE discovery_merit SET signed_sum=10")
            db.performance_indexes=False
            expected=f.ranked_leads(db,128)
            db.performance_indexes=True
            self.assertEqual([(r["signature"],r["score"]) for r in expected],
                             [(r["signature"],r["score"]) for r in f.ranked_leads(db,128)])
