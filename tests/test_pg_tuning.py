"""Bounded diagnostics and measured PostgreSQL query-path optimizations."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from athena import discovery, institution, ledger, operational_storage, pg_tuning, work_queue


def seed(db):
    for i in range(257):
        db.execute("""INSERT INTO research_jobs
            (id,revision,kind,topic,programme,title,metric,question,recipe,depth,atlas)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (str(i),"r","phase",discovery.TOPIC,"p","t","m","q",str(i),0,0))
        db.execute("INSERT INTO discovery_questions VALUES(?,?,?,?,?,?,?)",
                   (str(i),"p","{}",str(i),"m"+str(i),json.dumps([i]),1))
    db.execute("INSERT INTO discovery_questions VALUES(?,?,?,?,?,?,?)",
               ("alias","p","{}","1","other","[]",2))
    db.execute("INSERT INTO discovery_measurements VALUES(?,?,?,?)",
               ("1","report",'{"bytes":20}','{"bytes":10}'))


def preview():
    return [{"id":str(i),"topic":discovery.TOPIC} for i in range(258)] + [
        {"id":"1","topic":discovery.TOPIC},{"id":"2","topic":"other"}]


class PostgreSQLTuning(unittest.TestCase):
    def _verify_preview(self, db):
        items=preview()
        wrapped=Mock(wraps=db)
        work_queue._discovery_details(wrapped,items)
        self.assertEqual(wrapped.execute.call_count,4)
        self.assertEqual(items[1]["motive"],"m1")
        self.assertEqual(items[1]["objectives"],[{"bytes":20},{"bytes":10}])
        self.assertEqual(items[1],items[-2])
        self.assertEqual(items[256]["sources"],[256])
        self.assertEqual(items[257],{"id":"257","topic":discovery.TOPIC})
        self.assertEqual(items[-1],{"id":"2","topic":"other"})

    def test_preview_uses_two_queries_per_bounded_batch(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(work_queue.SCHEMA)
            seed(db)
            self._verify_preview(db)

    def test_narrow_fetch_size_only(self):
        db=Mock()
        institution._narrow_stream(db,institution._TRIALS)
        db.stream.assert_called_once_with(institution._TRIALS,fetch_rows=128)
        db.stream.reset_mock()
        db.stream.return_value=[]
        institution._packets(db,None,{},lambda *a:None)
        db.stream.assert_called_once_with(institution._PACKETS)
        with closing(sqlite3.connect(":memory:")) as sqlite:
            self.assertEqual(list(institution._narrow_stream(sqlite,"SELECT 123")),[(123,)])

    def test_allowlist_and_failure_privacy(self):
        raw=Mock()
        counters=Mock()
        counters.fetchone.return_value=(5,1,2,3,4,0,0,0.5,1.2,10)
        raw.execute.side_effect=[
            [("fsync","on",None),("full_page_writes","on",None),
             ("work_mem","123","kB"),("shared_buffers","456","16kB"),
             ("synchronous_commit","private",None),("data_directory","private",None),
             ("random_page_cost","nan",None)], counters, RuntimeError("private")]
        result=pg_tuning.sample(raw)
        self.assertEqual(result["settings"],{"fsync":True,"full_page_writes":True,"work_mem":123})
        self.assertEqual(result["database_counters"]["xact_commit"],5)
        self.assertEqual(result["database_counters"]["reset_epoch"],10)
        self.assertTrue(result["cluster_wal_counters_unavailable"])
        self.assertNotIn("private",json.dumps(result))
        self.assertEqual(raw.execute.call_count,8)

    def test_analysis_profile_is_bounded_local_and_preserves_operator_settings(self):
        self.assertEqual(pg_tuning.session_profile({"work_mem":4096},4<<30,local=True,analytical=True),
                         {"work_mem":8192})
        for settings,headroom,local,analytical in (
                ({"work_mem":4096},None,True,True),({"work_mem":4096},1<<30,True,True),
                ({"work_mem":4096},4<<30,False,True),({"work_mem":4096},4<<30,True,False),
                ({"work_mem":16384},4<<30,True,True)):
            self.assertEqual(pg_tuning.session_profile(settings,headroom,local=local,analytical=analytical),{})
        self.assertEqual(pg_tuning.session_profile({"work_mem":4096},64<<30,local=True,analytical=True),
                         {"work_mem":16384})
        raw=Mock()
        raw.execute.return_value.fetchone.return_value=(4096,True,False)
        self.assertEqual(pg_tuning.tune_analysis_session(raw,4<<30),{"work_mem":8192})
        self.assertEqual(raw.execute.call_args.args,
                         ("SELECT set_config('work_mem',%s,false)",("8192kB",)))

    def test_managed_local_detection_never_creates_credentials_or_blocks_writer(self):
        from athena import managed_storage
        from types import SimpleNamespace
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        raw=SimpleNamespace(info=SimpleNamespace(host="127.0.0.1",port=5432,user="athena_fixture",dbname="athena_fixture"))
        self.assertFalse(pg_tuning.managed_local_connection(base,raw))
        self.assertFalse((base/managed_storage.CONFIG).exists())
        with patch.object(managed_storage,"local_config",return_value={"name":"athena_fixture"}) as config:
            self.assertTrue(pg_tuning.managed_local_connection(base,raw))
            config.assert_called_once_with(base,create=False)
        for error in (TypeError(),RecursionError(),ValueError()):
            with patch.object(managed_storage,"local_config",side_effect=error):
                self.assertFalse(pg_tuning.managed_local_connection(base,raw))
        raw.info.host="remote.example"
        with patch.object(managed_storage,"local_config") as config:
            self.assertFalse(pg_tuning.managed_local_connection(base,raw))
            config.assert_not_called()

    def test_index_counters_are_numeric_and_allowlisted(self):
        from athena.pg_indexes import INDEXES
        raw=Mock()
        name=INDEXES[0][0]
        raw.execute.return_value=[(name,12,20,8,2,3),("private",1,2,3,4,5),(INDEXES[1][0],-1,None,"private",0,1)]
        result=pg_tuning._index_activity(raw)
        self.assertEqual(result[name],{"idx_scan":12,"idx_tup_read":20,"idx_tup_fetch":8,
                                       "idx_blks_read":2,"idx_blks_hit":3})
        self.assertEqual(result[INDEXES[1][0]],{"idx_blks_read":0,"idx_blks_hit":1})
        self.assertNotIn("private",json.dumps(result))

    def test_checkpoint_counters_supported_on_pg16_and_newer(self):
        raw=Mock()
        raw.execute.return_value.fetchone.return_value=(1,2,3,4,5,6)
        for version,view in ((160000,"pg_stat_bgwriter"),(170000,"pg_stat_checkpointer")):
            raw.info.server_version=version
            result=pg_tuning._checkpoints(raw)
            self.assertEqual(result["num_timed"],1)
            self.assertEqual(result["buffers_written"],5)
            self.assertIn(view,raw.execute.call_args.args[0])

    def test_optional_query_activity_and_bounded_recommendations(self):
        raw=Mock()
        extension=Mock()
        extension.fetchone.return_value=("fixture",)
        raw.execute.side_effect=[extension,[(123,4,20.5,8,9,10,0,1,0,0,12.0),
                                            ("private",1,2,3,4,5,6,7,8,9,10)]]
        result=pg_tuning._query_activity(raw)
        self.assertEqual(result["123"]["calls"],4)
        self.assertEqual(result["123"]["wal_bytes"],12.0)
        self.assertNotIn("private",json.dumps(result))
        statement=raw.execute.call_args.args[0]
        self.assertIn("userid=",statement)
        self.assertIn("dbid=",statement)
        self.assertIn("LIMIT 32",statement)
        host={"memory_headroom_bytes":32<<30,"runtime_free_bytes":32<<30}
        sample={"settings":{"shared_buffers":16384,"effective_cache_size":100000,
            "max_wal_size":1024,"wal_buffers":512,"track_io_timing":False},
            "table_counters":{"trials":{"n_live_tup":100000},"private":{"n_live_tup":200000}}}
        plan=pg_tuning.qualification_plan(sample,host)
        self.assertTrue(plan["requires_host_qualification"])
        self.assertEqual(plan["cluster_trial"]["shared_buffers_8kB"],32768)
        self.assertEqual(plan["cluster_trial"]["max_wal_size_MB"],2048)
        self.assertEqual(set(plan["table_trials"]),{"trials"})
        self.assertNotIn("shared_buffers_8kB",pg_tuning.qualification_plan(sample,{})["cluster_trial"])

    def test_table_tuning_preserves_explicit_options(self):
        raw=Mock()
        result=Mock()
        result.fetchall.return_value=[("trials",["autovacuum_vacuum_scale_factor=0.05"],200000),
             ("research_jobs",None,99999),("private",None,1000000)]
        raw.execute.return_value=result
        self.assertEqual(pg_tuning.tune_owned_tables(raw,"athena_native_"+"a"*32),["trials"])
        statement=raw.execute.call_args.args[0]
        self.assertIn("autovacuum_analyze_scale_factor=.01",statement)
        self.assertNotIn("autovacuum_vacuum_scale_factor=",statement)
        self.assertNotIn("private",statement)

    @unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"),"dedicated PostgreSQL fixture required")
    def test_native_preview_and_scoped_counters(self):
        import psycopg
        dsn=os.environ["ATHENA_TEST_POSTGRES_DSN"]
        base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with closing(ledger.initialize(base)) as db, db:
            seed(db)
        schema=operational_storage.migrate(base,dsn,backup_confirmed=True)["schema"]
        try:
            with closing(ledger.connect(base)) as db:
                self._verify_preview(db)
                self.assertEqual(list(db.stream("SELECT 1",fetch_rows=128))[0][0],1)
            with psycopg.connect(dsn,autocommit=True) as raw:
                raw.execute("SET statement_timeout='2s'")
                raw.execute("SET default_transaction_read_only=on")
                raw.execute("SET search_path TO "+schema+",pg_catalog")
                result=pg_tuning.sample(raw)
                self.assertIsInstance(result["settings"]["fsync"],bool)
                self.assertIn("synchronous_commit",result["settings"])
                self.assertIn("xact_commit",result["database_counters"])
                self.assertIn("wal_records",result["cluster_wal_counters"])
                self.assertIn("athena_perf_queue_fifo",result["performance_index_counters"])
                self.assertIn("research_jobs",result["table_io_counters"])
                self.assertNotIn(dsn,json.dumps(result))
        finally:
            with psycopg.connect(dsn,autocommit=True) as raw:
                raw.execute(psycopg.sql.SQL("DROP SCHEMA {} CASCADE").format(psycopg.sql.Identifier(schema)))
