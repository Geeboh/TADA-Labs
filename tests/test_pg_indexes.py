"""Native-only catalog qualification and exact ranked lookups at corpus scale."""
from contextlib import closing
import time
import statistics
import os
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from athena import ledger, operational_storage, postgres_ledger, pg_indexes, pg_counts, pg_receipt_queue, native_receipts, discovery_frontier as f, work_queue as q, workspace, discovery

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
                conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(pg_counts.projection_schema(self.schema))+" CASCADE")
                conn.execute("DROP SCHEMA IF EXISTS "+postgres_ledger.quote(pg_receipt_queue.projection_schema(self.schema))+" CASCADE")
        self.addCleanup(cleanup)

    def test_native_additive_index_activation_is_atomic_idempotent(self):
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.performance_indexes)
            self.assertTrue(db.merit_projection)
            before=db.execute("SELECT id,lab,number FROM trials ORDER BY id").fetchall()
            # Cannot change a live native catalog under another session.
            with self.assertRaises(RuntimeError):
                operational_storage.activate_indexes(self.base)
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],0)
        # The derived projection can be deactivated under the same guard,
        # including before a rollback to an older software revision.
        self.assertTrue(operational_storage.activate_indexes(self.base,status_projection=False)["status_projection_removed"])
        # Test-only reconstruction of the immediately preceding catalog.
        import psycopg
        with psycopg.connect(self.dsn) as raw:
            raw.execute("SET search_path TO "+postgres_ledger.schema_name(self.schema)+",pg_catalog")
            raw.execute("DROP INDEX "+pg_indexes.SCORE_INDEX)
            for name,*_ in pg_indexes.INDEXES:
                raw.execute("DROP INDEX "+name)
            for trigger,table in zip(pg_indexes.RANK_TRIGGERS,("discovery_leads","discovery_merit_sources","discovery_merit_sources")):
                raw.execute("DROP TRIGGER "+trigger+" ON "+table)
            for function in pg_indexes.RANK_FUNCTIONS:
                raw.execute("DROP FUNCTION "+function+"()")
            raw.execute("ALTER TABLE discovery_leads DROP COLUMN athena_group")
            raw.execute("UPDATE athena_native_manifest SET catalog_sha256=%s",
                        (postgres_ledger.catalog_hash(raw,self.schema),))
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.performance_indexes)
            self.assertFalse(db.merit_projection)
        original=pg_indexes.install
        def fail(raw,schema):
            original(raw,schema)
            raise ValueError("injected index build failure")
        with patch.object(pg_indexes,"install",side_effect=fail):
            with self.assertRaisesRegex(ValueError,"injected"):
                operational_storage.activate_indexes(self.base)
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.performance_indexes)
            self.assertFalse(db.merit_projection)
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,lab,number FROM trials ORDER BY id")],
                             [tuple(r) for r in before])
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],len(pg_indexes.INDEXES))
        self.assertEqual(operational_storage.activate_indexes(self.base)["added"],0)
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.performance_indexes)
            self.assertTrue(db.merit_projection)
            self.assertEqual(db.contract_sha256,postgres_ledger.contract_hash())
            self.assertEqual([tuple(r) for r in db.execute("SELECT id,lab,number FROM trials ORDER BY id")],
                             [tuple(r) for r in before])

    def test_read_amplification_trial_counts_and_recent_order(self):
        operational_storage.activate_indexes(self.base)
        with closing(ledger.connect(self.base)) as db:
            # Large synthetic old history, not accepted research. Verify
            # actual plans and exact counts against the canonical relations.
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO trials(id,lab,number,state,review,finished,started,result)
                    SELECT 'readamp-'||n,'LAB-001',n+1000000,
                    CASE WHEN n%1000=0 THEN 'queued' WHEN n%2000=1 THEN 'failed' ELSE 'done' END,
                    'pending',n,n-1,repeat('x',512)
                    FROM generate_series(1,100000) n""")
                db.raw.execute("ANALYZE trials")
                db.raw.execute("ANALYZE "+pg_counts.table(db))
            source="SELECT state,count(*) FROM trials GROUP BY state"
            projected="SELECT dim[2] state,sum(n) total FROM "+pg_counts.table(db)+                      " WHERE relation='trials' AND n>0 GROUP BY 1"
            self.assertEqual(pg_counts.trial_state_totals(db),dict(db.raw.execute(source)))
            plans=[]
            for sql in (source,projected,projected,source):
                p=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+sql).fetchone()[0][0]
                plan=p["Plan"]
                plans.append((round(p["Execution Time"],3),plan.get("Shared Hit Blocks",0)+plan.get("Shared Read Blocks",0)))
            self.assertLess(max(plans[1][1],plans[2][1]),min(plans[0][1],plans[3][1]))
            print("Trial state census ABBA (ms, buffers):",plans)
            recent="SELECT id FROM trials WHERE state='done' ORDER BY finished DESC NULLS LAST,id DESC LIMIT 12"
            plan=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+recent).fetchone()[0][0]
            self.assertIn("athena_perf_trial_recent",str(plan))
            self.assertEqual(list(db.raw.execute(recent)),[("readamp-"+str(n),) for n in range(99999,99987,-1)])
            with db.raw.transaction():
                db.raw.execute("UPDATE trials SET state='done' WHERE id='readamp-1000'")
                self.assertEqual(pg_counts.trial_state_totals(db),dict(db.raw.execute(source)))
            db.status_projection=False
            self.assertEqual(pg_counts.trial_state_totals(db),dict(db.raw.execute(source)))

    def test_native_study_census_bounded_join_and_parity(self):
        from athena import knowledge_learning as k
        with closing(ledger.connect(self.base)) as db:
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas,state,finished)
                    SELECT 'learn-'||n,'history','phase','fixture','p','t','Bs','q','recipe-'||n,0,0,'done',n
                    FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO discovery_measurements
                    SELECT id,'report','{}','{}' FROM research_jobs WHERE id LIKE 'learn-%'""")
                db.raw.execute("""INSERT INTO discovery_merit_sources
                    SELECT id,id,'group' FROM research_jobs WHERE id LIKE 'learn-%'""")
                for table in ("research_jobs","discovery_measurements","discovery_merit_sources"):
                    db.raw.execute("ANALYZE "+table)
            args=(30000,70000,16)
            suffix=" WHERE j.rowid>? AND j.rowid<=? ORDER BY j.rowid LIMIT ?"
            expected=db.execute(k.STUDY_SQL+suffix,args).fetchall()
            actual=db.execute(k.NATIVE_STUDY_SQL+suffix,args).fetchall()
            self.assertEqual([tuple(r) for r in expected],[tuple(r) for r in actual])
            plans=[]
            for sql in (k.STUDY_SQL,k.NATIVE_STUDY_SQL,k.NATIVE_STUDY_SQL,k.STUDY_SQL):
                p=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+postgres_ledger.translate(sql+suffix),args).fetchone()[0][0]
                plan=p["Plan"]
                plans.append((round(p["Execution Time"],3),plan.get("Shared Hit Blocks",0)+plan.get("Shared Read Blocks",0)))
                if sql==k.NATIVE_STUDY_SQL:
                    self.assertNotIn("Seq Scan",str(plan))
            print("Study census ABBA (ms, buffers):",plans)

    def test_batched_merit_exact_order_condition_dedup_and_provenance(self):
        with closing(ledger.connect(self.base)) as db:
            observations=[]
            # Repeated groups, duplicate conditions under distinct job IDs,
            # conflicting directions, secondary tradeoffs, existing totals.
            for i in range(65):
                size=256*(2**((i//8)%3))
                params=discovery.recipe("multichannel",size,i%8,"Bs",[64,[]],[64,["xor"]])
                job=dict(id="merit-fixture-"+str(i),params=params,topic=discovery.TOPIC,revision="fixture")
                with db:
                    db.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",(job["id"],"fixture","phase",discovery.TOPIC,"p","t","Bs","q",str(i),0,0))
                control=dict(Bs=101+i,touched=201,unrecovered=19)
                candidate=dict(Bs=77+i if i%2 else 131+i,touched=219,unrecovered=17)
                observations.append((job,control,candidate))
            with db:
                f.record_merit(db,*observations[0])
            # The rollback benchmark and committed candidate share the same
            # starting state. Compare full provenance and exact float totals.
            tables=("discovery_merit","discovery_merit_sources","discovery_leads","discovery_links")
            def snapshot():
                return {table:sorted(tuple(row) for row in db.execute("SELECT * FROM "+table)) for table in tables}
            start=time.monotonic()
            with self.assertRaisesRegex(RuntimeError,"rollback benchmark"):
                with db:
                    proposals=[]
                    for job,control,candidate in observations[1:]:
                        f.record_merit(db,job,control,candidate,proposals=proposals)
                    f._leads(db,proposals)
                    expected=snapshot()
                    elapsed_scalar=time.monotonic()-start
                    raise RuntimeError("rollback benchmark")
            start=time.monotonic()
            with db:
                # Production batches are <=16. Test the same chronological
                # order across four independent transaction-size batches.
                for i in range(1,65,16):
                    part=observations[i:i+16]
                    proposals=f._record_merit_many(db,part)
                    f._leads(db,[proposal for job,_,_ in part for proposal in proposals.get(job["id"],())])
                elapsed_batch=time.monotonic()-start
                self.assertEqual(snapshot(),expected)
            print("64 merit contributions scalar/batched ms:",round(elapsed_scalar*1000,3),round(elapsed_batch*1000,3))

    def test_native_lead_batch_parity_rollback_and_prepared_cursor(self):
        import json
        from unittest.mock import patch
        with closing(ledger.connect(self.base)) as db:
            with db:
                parent=q.add(db,discovery.TOPIC,discovery.recipe("multichannel",512,7,"Bs",[64,[]],[64,["reverse","xor"]]))
                recipes={}
                i=0
                while len(recipes)<66:
                    recipe,_=f.systematic(i)
                    i+=1
                    if recipe is not None:
                        recipes.setdefault(f.signature(recipe),recipe)
                recipes=list(recipes.values())
                # Include an already asked signature and parent lineage.
                f._add(db,recipes[0],"existing",[])
                for i,p in enumerate(recipes[1:]):
                    f._lead(db,p,"fixture "+str(i),[{"fixture":i}],parent)
                db.execute("INSERT INTO discovery_leads VALUES(?,?,?,?,?)",
                           ("duplicate-fixture",json.dumps(recipes[1]),"duplicate","[]",parent))
                db.execute("INSERT INTO discovery_leads VALUES(?,?,?,?,?)",
                           ("existing-fixture",json.dumps(recipes[0]),"existing","[]",parent))
            leads=db.execute("SELECT signature,recipe,motive,sources,parent FROM discovery_leads ORDER BY rowid").fetchall()
            def state():
                return (sorted(tuple(row) for row in db.execute("SELECT id,parent,depth,recipe FROM research_jobs")),
                         sorted(tuple(row) for row in db.execute("SELECT signature,job,motive,sources FROM discovery_questions")),
                         sorted(tuple(row) for row in db.execute("SELECT signature FROM discovery_leads")))
            expected=None
            timings=[]
            for fast in (False,True,True,False):
                with self.assertRaisesRegex(RuntimeError,"rollback fixture"):
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        start=time.perf_counter()
                        if fast:
                            f._consume_leads(db,leads)
                        else:
                            for lead in leads:
                                parent_row=dict(db.execute("SELECT * FROM research_jobs WHERE id=?",(lead["parent"],)).fetchone())
                                f._add(db,json.loads(lead["recipe"]),lead["motive"],json.loads(lead["sources"]),parent_row)
                                db.execute("DELETE FROM discovery_leads WHERE signature=?",(lead["signature"],))
                        timings.append(round((time.perf_counter()-start)*1000,3))
                        snapshot=state()
                        if expected is None:
                            expected=snapshot
                        self.assertEqual(snapshot,expected)
                        raise RuntimeError("rollback fixture")
            self.assertEqual(len(state()[2]),len(leads))
            print("Native lead consumption ABBA (ms):",timings)
            ledger.control(db,{"mode":"running"})
            with closing(ledger.connect(self.base,read_only=True)) as reader:
                prepared=f.prepare_grammar(reader,64)
            with db:
                db.execute("INSERT OR IGNORE INTO discovery_cursor(profile) VALUES(?)",(f.PROFILE,))
                db.execute("UPDATE discovery_cursor SET position=? WHERE profile=?",("1000",f.PROFILE))
            with patch.object(f,"_prepared_batch",side_effect=AssertionError("stale preparation used")):
                f.refill(db,64,{},history=False,target_hint=256,recover=False,prepared=prepared)
            self.assertGreater(int(db.execute("SELECT position FROM discovery_cursor WHERE profile=?",(f.PROFILE,)).fetchone()[0]),1000)

    def test_native_turbo_original_batch_parity_and_rollback(self):
        from test_turbo import original_turn_parity
        with closing(ledger.connect(self.base)) as db:
            original_turn_parity(self,db)

    def test_native_recovery_preserves_old_jobs_and_questions(self):
        from unittest.mock import patch
        with closing(ledger.connect(self.base)) as db:
            ledger.control(db,{"mode":"running"})
            recipes=[discovery.recipe("multichannel",512,i,"Bs",[64,[]],[64,["xor"]]) for i in range(8)]
            with db,patch.object(workspace,"ROOT",Path("/fixture/old-build")):
                for recipe in recipes:
                    self.assertTrue(f._add(db,recipe,"recovery fixture",[]))
            original={row["signature"]:row["job"] for row in db.execute("SELECT signature,job FROM discovery_questions")}
            with db:
                db.execute("UPDATE research_jobs SET state='done',report='retained' WHERE id=?",(original[f.signature(recipes[0])],))
                db.execute("UPDATE research_jobs SET state='failed' WHERE id=?",(original[f.signature(recipes[1])],))
            state={"pending":True}
            f.refill(db,64,{},history=False,target_hint=256,recover=True,recovery_state=state)
            self.assertFalse(state["pending"])
            for i,recipe in enumerate(recipes):
                key=f.signature(recipe)
                row=db.execute("SELECT job,motive FROM discovery_questions WHERE signature=?",(key,)).fetchone()
                self.assertEqual(row["motive"],"recovery fixture")
                old=db.execute("SELECT revision,state,report FROM research_jobs WHERE id=?",(original[key],)).fetchone()
                self.assertEqual(old["revision"],"old-build")
                if i==0:
                    self.assertEqual(row["job"],original[key])
                    self.assertEqual((old["state"],old["report"]),("done","retained"))
                else:
                    self.assertNotEqual(row["job"],original[key])
                    self.assertEqual(db.execute("SELECT revision FROM research_jobs WHERE id=?",(row["job"],)).fetchone()[0],workspace.ROOT.name)

    def test_score_index_preserves_native_numeric_expression_and_order(self):
        with closing(ledger.connect(self.base)) as db:
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO discovery_merit SELECT 'score-'||n,'fixture',n+1,
                    (n%13)::double precision/7,0,0,n%3 FROM generate_series(1,20000) n""")
                db.raw.execute("ANALYZE discovery_merit")
            sql="SELECT m.group_key,"+f.MERIT_SCORE+" score FROM discovery_merit m ORDER BY score DESC,m.group_key LIMIT 17"
            result=db.execute(sql).fetchall()
            plan=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+sql).fetchone()[0][0]
            def nodes(node):
                yield node
                for child in node.get("Plans",[]):
                    yield from nodes(child)
            self.assertTrue(any(node.get("Index Name")==pg_indexes.SCORE_INDEX for node in nodes(plan["Plan"])))
            with db.raw.transaction():
                db.raw.execute("SET LOCAL enable_indexscan=off")
                db.raw.execute("SET LOCAL enable_indexonlyscan=off")
                self.assertEqual([tuple(row) for row in result],list(db.raw.execute(sql)))
            print("Ordered score index 20k groups (ms):",plan["Execution Time"])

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
                    db.merit_projection=flag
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
            db.merit_projection=False
            expected=f.ranked_leads(db,128)
            db.performance_indexes=True
            db.merit_projection=True
            self.assertEqual([(r["signature"],r["score"]) for r in expected],
                             [(r["signature"],r["score"]) for r in f.ranked_leads(db,128)])

    def test_sparse_frontier_and_transactional_membership(self):
        with closing(ledger.connect(self.base)) as db:
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas,state,finished)
                    SELECT 'hist-'||n,'history','phase','fixture','p','t','Bs','q','recipe-'||n,0,0,'done',n
                    FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas)
                    VALUES ('late-source','history','phase','fixture','p','t','Bs','q','late-source',0,0),
                           ('unknown','history','phase','fixture','p','t','Bs','q','unknown',0,0)""")
                db.raw.execute("""INSERT INTO discovery_merit SELECT 'group-'||n,'fixture',100,
                    CASE WHEN n<=3 THEN 90.0 ELSE n/10.0 END,100,0,0
                    FROM generate_series(1,100) n""")
                db.raw.execute("""INSERT INTO discovery_merit_sources SELECT 'hist-'||n,'cond-'||n,
                    'group-'||(1+n%100) FROM generate_series(1,70000) n""")
                db.raw.execute("""INSERT INTO discovery_leads SELECT 'lead-'||n,'{}','fixture','[]','hist-'||n
                    FROM generate_series(1,70000) n WHERE n%371=0""")
                db.raw.execute("INSERT INTO discovery_leads(signature,recipe,motive,sources,parent) VALUES('late','{}','fixture','[]','late-source')")
                db.raw.execute("INSERT INTO discovery_merit_sources VALUES('late-source','late-condition','group-1')")
                for tab in ("discovery_leads","discovery_merit","discovery_merit_sources"):
                    db.raw.execute("ANALYZE "+tab)
            pg_indexes.verify_rank(db.raw)
            self.assertEqual(tuple(db.execute("SELECT * FROM discovery_leads WHERE signature='late'").fetchone()),
                             ('late','{}','fixture','[]','late-source'))
            self.assertNotIn("athena_group",db.columns["discovery_leads"])
            self.assertEqual(db.execute("SELECT athena_group FROM discovery_leads WHERE signature='late'").fetchone()[0],"group-1")
            samples={}
            for mode in ("portable","legacy","native"):
                db.performance_indexes=mode!="portable"
                db.merit_projection=mode=="native"
                times=[]
                for _ in range(5):
                    start=time.monotonic()
                    ranked=f.ranked_leads(db,64)
                    times.append((time.monotonic()-start)*1000)
                    values=[(r["signature"],r["score"]) for r in ranked]
                    if mode=="portable":
                        expected=values
                    else:
                        self.assertEqual(values,expected)
                samples[mode]=round(statistics.median(times),3)
            # Compare the former historical-member probe itself, rather
            # than conflating it with the exact reference join.
            old_page="""SELECT l.signature FROM discovery_merit_sources s JOIN LATERAL
                (SELECT signature,rowid FROM discovery_leads WHERE parent=s.job OFFSET 0) l ON true
                WHERE s.group_key=%s ORDER BY l.rowid LIMIT 64"""
            new_page="""SELECT signature FROM discovery_leads WHERE athena_group=%s
                AND athena_group IS NOT NULL ORDER BY rowid LIMIT 64"""
            plan=[]
            for sql in (old_page,new_page):
                expected_page=db.raw.execute(sql,("group-1",)).fetchall() if not plan else expected_page
                self.assertEqual(db.raw.execute(sql,("group-1",)).fetchall(),expected_page)
                measured=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+sql,("group-1",)).fetchone()[0][0]
                plan.append((round(measured["Execution Time"],3),measured["Plan"].get("Shared Hit Blocks",0)+measured["Plan"].get("Shared Read Blocks",0)))
            print("Sparse group lookup (old member probes, projected pending index) ms/buffers:",plan)
            print("Sparse 70k source / 189 pending median rank ms:",samples)
            with db.raw.transaction():
                db.raw.execute("UPDATE discovery_merit_sources SET group_key='group-2' WHERE job='late-source'")
                self.assertEqual(db.raw.execute("SELECT athena_group FROM discovery_leads WHERE signature='late'").fetchone()[0],"group-2")
                db.raw.execute("UPDATE discovery_leads SET parent='unknown' WHERE signature='late'")
                self.assertIsNone(db.raw.execute("SELECT athena_group FROM discovery_leads WHERE signature='late'").fetchone()[0])
                db.raw.execute("UPDATE discovery_leads SET parent='late-source' WHERE signature='late'")
                db.raw.execute("DELETE FROM discovery_merit_sources WHERE job='late-source'")
                self.assertIsNone(db.raw.execute("SELECT athena_group FROM discovery_leads WHERE signature='late'").fetchone()[0])
            with self.assertRaisesRegex(RuntimeError,"abort"):
                with db.raw.transaction():
                    db.raw.execute("INSERT INTO discovery_merit_sources VALUES('late-source','late-condition','group-1')")
                    raise RuntimeError("abort")
            pg_indexes.verify_rank(db.raw)
            self.assertIsNone(db.raw.execute("SELECT athena_group FROM discovery_leads WHERE signature='late'").fetchone()[0])

    def test_status_projection_catalog_guard_rechecked_on_reused_writer(self):
        operational_storage.activate_indexes(self.base)
        with closing(ledger.connect(self.base)) as db:
            db.verify_write_session()
            with db.raw.transaction():
                db.raw.execute("CREATE INDEX fixture_unexpected ON "+pg_counts.table(db)+" (shard)")
                with self.assertRaisesRegex(ValueError,"status projection catalog"):
                    db.verify_contract()
                db.raw.execute("DROP INDEX "+postgres_ledger.quote(pg_counts.projection_schema(db.schema))+".fixture_unexpected")
            db.verify_write_session()

    def test_status_projection_corpus_and_exact_transactional_deltas(self):
        # Immutable synthetic history is not scientific evidence. Grow the
        # same fixture from 100k to 1M (optionally 5M) before measuring again.
        self.assertTrue(operational_storage.activate_indexes(self.base)["status_projection_added"])
        maximum=int(os.environ.get("ATHENA_TEST_SCALE_ROWS","100000"))
        self.assertIn(maximum,(100000,1000000,5000000))
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.status_projection)
            rev=workspace.ROOT.name
            owners=["LAB-001","LAB-003"]
            def snapshot():
                return (sorted(tuple(r) for r in pg_counts.research_totals(db,rev,owners,True)),
                        sorted(tuple(r) for r in pg_counts.trial_totals(db)),
                        sorted(tuple(r) for r in pg_counts.review_totals(db,"fixture")),
                        pg_counts.discoveries(db,"fixture"))
            def parity():
                actual=snapshot()
                db.status_projection=False
                try:
                    self.assertEqual(actual,snapshot())
                finally:
                    db.status_projection=True
                pg_counts.verify(db.raw,db.schema)
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO trials(id,lab,number,state,review)
                    VALUES('count-trial','LAB-001',99999999,'done','pending')""")
                db.raw.execute("""INSERT INTO meta_trial_reviews(trial,digest,policy)
                    VALUES('count-trial','fixture','fixture')""")
            previous=0
            for size in [n for n in (100000,1000000,5000000) if n<=maximum]:
                with db.raw.transaction():
                    db.raw.execute("""INSERT INTO research_jobs
                        (id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas,owner,state,finished)
                        SELECT 'scale-'||n,%s,'phase',CASE WHEN n%%2=0 THEN 'DISCOVERY' ELSE 'fixture' END,
                        'p','t','Bs','q','scale-'||n,n%%3,n%%2,
                        CASE WHEN n%%3=0 THEN NULL ELSE 'LAB-001' END,'done',n
                        FROM generate_series(%s,%s) n""",(rev,previous+1,size))
                    db.raw.execute("ANALYZE research_jobs")
                    db.raw.execute("ANALYZE "+pg_counts.table(db))
                parity()
                previous=size
                plans=[]
                for sql in (
                    "SELECT state,count(*) FROM research_jobs WHERE revision=%s GROUP BY state",
                    "SELECT dim[2],sum(n) FROM "+pg_counts.table(db)+
                    " WHERE relation='research_jobs' AND dim[1]=%s AND n>0 GROUP BY 1"):
                    result=db.raw.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "+sql,(rev,)).fetchone()[0][0]
                    plan=result["Plan"]
                    plans.append((round(result["Execution Time"],3),plan.get("Shared Hit Blocks",0)+plan.get("Shared Read Blocks",0)))
                self.assertLess(plans[1][1],plans[0][1])
                print("Status scale rows, source/projected (ms, buffers):",size,plans)
            with db.raw.transaction():
                db.raw.execute("UPDATE research_jobs SET state='failed',owner=NULL WHERE id='scale-1'")
                db.raw.execute("DELETE FROM research_jobs WHERE id='scale-2'")
                db.raw.execute("UPDATE trials SET review='accepted' WHERE id='count-trial'")
                db.raw.execute("UPDATE meta_trial_reviews SET state='verified',current=0 WHERE trial='count-trial'")
                db.raw.execute("""INSERT INTO discovery_questions(signature,profile,recipe,job,motive,sources,created)
                    VALUES('scale-question','fixture','{}','scale-3','fixture','[]',0)""")
                db.raw.execute("""INSERT INTO discovery_merit VALUES('scale-group','fixture',2,1.0,2,0,0)""")
                db.raw.execute("""INSERT INTO discovery_leads(signature,recipe,motive,sources,parent)
                    VALUES('scale-lead','{}','fixture','[]','scale-3')""")
                db.raw.execute("""INSERT INTO discovery_merit_sources VALUES('scale-3','scale-condition','scale-group')""")
            parity()
            ranked=f.ranked_leads(db,64)
            db.status_projection=False
            self.assertEqual([tuple(r) for r in ranked],[tuple(r) for r in f.ranked_leads(db,64)])
            db.status_projection=True
            with db.raw.transaction():
                db.raw.execute("INSERT INTO discovery_merit VALUES('scale-group-2','fixture',3,2.0,3,0,0)")
                db.raw.execute("INSERT INTO discovery_merit_sources VALUES('scale-4','scale-condition-2','scale-group-2')")
                db.raw.execute("UPDATE discovery_leads SET parent='scale-4' WHERE signature='scale-lead'")
            parity()
            with db.raw.transaction():
                db.raw.execute("UPDATE discovery_leads SET parent='scale-5' WHERE signature='scale-lead'")
            parity()
            before=snapshot()
            with self.assertRaisesRegex(RuntimeError,"abort"):
                with db.raw.transaction():
                    db.raw.execute("DELETE FROM discovery_leads WHERE signature='scale-lead'")
                    db.raw.execute("UPDATE research_jobs SET state='queued' WHERE id='scale-3'")
                    raise RuntimeError("abort")
            self.assertEqual(snapshot(),before)
            parity()

    def test_projection_concurrent_arrivals_and_portable_roundtrip(self):
        operational_storage.activate_indexes(self.base)
        with closing(ledger.connect(self.base)) as db:
            with db.raw.transaction():
                db.raw.execute("""INSERT INTO research_jobs(id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas)
                    VALUES ('simultaneous','history','phase','fixture','p','t','Bs','q','simultaneous',0,0)""")
        # Both transactions start without seeing the other. SSI must abort
        # an incompatible concurrent arrival, or leave the correct mapping.
        import psycopg
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier=Barrier(2)
        statements=("INSERT INTO discovery_leads(signature,recipe,motive,sources,parent) VALUES('concurrent','{}','fixture','[]','simultaneous')",
                    "INSERT INTO discovery_merit_sources VALUES('simultaneous','unique-condition','some-group')")
        def arrival(statement):
            with psycopg.connect(self.dsn,autocommit=True) as raw:
                raw.execute("SET search_path TO "+self.schema+",pg_catalog")
                try:
                    with raw.transaction():
                        raw.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                        # Establish both snapshots before either write.
                        raw.execute("SELECT count(*) FROM discovery_leads")
                        barrier.wait(timeout=10)
                        raw.execute(statement)
                    return True
                except psycopg.errors.SerializationFailure:
                    return False
                except psycopg.errors.DeadlockDetected:
                    return False
        with ThreadPoolExecutor(2) as pool:
            success=list(pool.map(arrival,statements))
        with closing(ledger.connect(self.base)) as db:
            for statement,ok in zip(statements,success):
                if not ok:
                    db.raw.execute(statement)
            pg_indexes.verify_rank(db.raw)
            self.assertEqual(db.raw.execute("SELECT athena_group FROM discovery_leads WHERE signature='concurrent'").fetchone()[0],"some-group")
            # Exercise the actual native batch path and canonical export.
            target=self.base/"export.db"
            operational_storage.export_sqlite(db,target)
            with closing(sqlite3.connect(target)) as copy:
                self.assertEqual(copy.execute("SELECT * FROM discovery_leads WHERE signature='concurrent'").fetchone(),
                                 tuple(db.execute("SELECT * FROM discovery_leads WHERE signature='concurrent'").fetchone()))
                self.assertEqual(copy.execute("SELECT count(*) FROM discovery_questions").fetchone()[0],
                                 db.execute("SELECT count(*) FROM discovery_questions").fetchone()[0])

            with db:
                db.execute("DELETE FROM discovery_leads WHERE signature='concurrent'")
            ledger.control(db,{"mode":"running"})
            ledger.control(db,{"slots":64,"seconds":60})
            # Benchmark the same 64 grammar recipes under rolled-back
            # transactions, then qualify six complete native queue waves.
            recipes=[f.systematic(i)[0] for i in range(64)]
            timings=[]
            for batch in (False,True):
                began=time.monotonic()
                with self.assertRaisesRegex(RuntimeError,"rollback benchmark"):
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if batch:
                            f._grammar_batch(db,recipes)
                        else:
                            for recipe in recipes:
                                f._add(db,recipe,"Independent grammar exploration",[])
                        raise RuntimeError("rollback benchmark")
                timings.append(round((time.monotonic()-began)*1000,3))
            print("64 grammar recipe native transaction ms (scalar, batched):",timings)
            seen=set()
            for _ in range(6):
                f.refill(db,64,{},history=False,target_hint=256)
                jobs=q.claim(db,64,{})
                self.assertEqual(len(jobs),64)
                for job in jobs:
                    self.assertNotIn(job["id"],seen)
                    seen.add(job["id"])
                # Disposable admission-only fixture, not scientific evidence.
                with db:
                    db.execute("UPDATE research_jobs SET state='done',finished=? WHERE state='running'",(time.time(),))
            self.assertEqual(len(seen),384)

    def test_receipt_obligations_exact_updates_and_rollback(self):
        self.assertTrue(operational_storage.activate_indexes(self.base,receipt_queue=True)["receipt_queue_added"])
        with closing(ledger.connect(self.base)) as db:
            self.assertTrue(db.receipt_queue)
            def parity():
                fast=[tuple(r) for r in native_receipts.pending(db)]
                db.receipt_queue=False
                try:
                    self.assertEqual(fast,[tuple(r) for r in native_receipts.pending(db)])
                finally:
                    db.receipt_queue=True
                pg_receipt_queue.verify(db.raw,self.schema)
                return [r[0] for r in fast]
            self.assertEqual(parity(),[])
            with db:
                db.raw.execute("INSERT INTO projected_receipts(key,sha256) VALUES ('a','A'),('analysis-pending:b','B')")
                db.raw.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES ('a','A','one'),('b','B','two'),('c','C','three')")
            self.assertEqual(parity(),["b","c"])
            with db:
                db.raw.execute("INSERT INTO projected_receipts(key,sha256) VALUES ('b','B'),('c','wrong')")
            self.assertEqual(parity(),["b","c"])
            with db:
                db.raw.execute("DELETE FROM projected_receipts WHERE key='analysis-pending:b'")
                db.raw.execute("UPDATE projected_receipts SET sha256='C' WHERE key='c'")
            self.assertEqual(parity(),[])
            db.raw.execute("BEGIN")
            db.raw.execute("DELETE FROM projected_receipts WHERE key='a'")
            self.assertEqual(parity(),["a"])
            db.raw.execute("ROLLBACK")
            self.assertEqual(parity(),[])
            with db:
                db.raw.execute("UPDATE receipt_objects SET sha256='changed' WHERE key='a'")
                db.raw.execute("DELETE FROM receipt_objects WHERE key='c'")
            self.assertEqual(parity(),["a"])
            with db:
                db.raw.execute("TRUNCATE receipt_objects")
            self.assertEqual(parity(),[])
        self.assertTrue(operational_storage.activate_indexes(self.base,receipt_queue=False)["receipt_queue_removed"])
        with closing(ledger.connect(self.base)) as db:
            self.assertFalse(db.receipt_queue)

    def test_receipt_obligations_concurrent_ack_and_intake(self):
        import psycopg
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        operational_storage.activate_indexes(self.base,receipt_queue=True)
        scope=postgres_ledger.schema_name(self.schema)
        # Check both orders of two independent commits; the second trigger
        # must wait on the first transaction's shared auxiliary key.
        for key,receipt_first in (("first",True),("second",False)):
            receipt=f"INSERT INTO {scope}.receipt_objects(key,sha256,record) VALUES (%s,'same','body')"
            ack=f"INSERT INTO {scope}.projected_receipts(key,sha256) VALUES (%s,'same')"
            first,second=(receipt,ack) if receipt_first else (ack,receipt)
            with psycopg.connect(self.dsn) as owner, ThreadPoolExecutor(1) as pool:
                owner.execute(first,(key,))
                entered=Event()
                def contender():
                    with psycopg.connect(self.dsn) as conn:
                        entered.set()
                        conn.execute(second,(key,))
                future=pool.submit(contender)
                try:
                    self.assertTrue(entered.wait(3))
                    with psycopg.connect(self.dsn,autocommit=True) as observer:
                        deadline=time.monotonic()+3
                        while not observer.execute("SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid)))",
                                                   (owner.info.backend_pid,)).fetchone()[0]:
                            self.assertLess(time.monotonic(),deadline,"contender did not reach shared obligation row")
                            time.sleep(.01)
                    self.assertFalse(future.done())
                finally:
                    owner.commit()
                future.result(3)
            with closing(ledger.connect(self.base)) as db:
                self.assertEqual(native_receipts.pending(db),[])
                pg_receipt_queue.verify(db.raw,self.schema)

    def test_receipt_obligations_catalog_tamper_blocks_reads_and_reused_writes(self):
        import psycopg
        operational_storage.activate_indexes(self.base,receipt_queue=True)
        with closing(ledger.connect(self.base)) as db:
            with psycopg.connect(self.dsn,autocommit=True) as raw:
                raw.execute("DROP INDEX "+postgres_ledger.quote(pg_receipt_queue.projection_schema(self.schema))+".athena_pending_receipts")
            with self.assertRaises(ValueError):
                db.verify_write_session()
            with self.assertRaises(ValueError):
                ledger.connect(self.base)


    def test_auxiliary_omission_never_qualifies_canonical_drain(self):
        from athena import result_journal
        operational_storage.activate_indexes(self.base,receipt_queue=True)
        with closing(ledger.connect(self.base)) as db:
            target=pg_receipt_queue.table(self.schema)
            with db:
                db.raw.execute("INSERT INTO receipt_objects(key,sha256,record) VALUES ('hidden','same','body')")
                db.raw.execute("DELETE FROM "+target+" WHERE key='hidden'")
            self.assertEqual(native_receipts.pending(db),[])
            self.assertEqual([r[0] for r in native_receipts.pending(db,authoritative=True)],["hidden"])
            with self.assertRaisesRegex(result_journal.JournalError,"Unprojected"):
                result_journal.require_analysis_drained(db)
            with self.assertRaisesRegex(ValueError,"differ from source"):
                pg_receipt_queue.verify(db.raw,self.schema)
            with db:
                db.raw.execute("INSERT INTO "+target+"(key,receipt,ack) VALUES ('hidden','same','same')")
            self.assertEqual(native_receipts.pending(db),[])
            self.assertEqual([r[0] for r in native_receipts.pending(db,authoritative=True)],["hidden"])
            with self.assertRaisesRegex(result_journal.JournalError,"Unprojected"):
                result_journal.require_analysis_drained(db)
