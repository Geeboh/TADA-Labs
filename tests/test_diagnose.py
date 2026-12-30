"""Diagnostics never grant authority or disclose free-form evidence."""
from contextlib import closing, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from athena import adaptive, diagnose, drain, ledger, workspace


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))

    def test_sample_projection_lanes_and_exclude_private_data(self):
        trace = dict(stage="Commit ledger transaction", stage_seconds=2.5, elapsed_seconds=3.2,
                     stage_ms={"Check journal segments": 17, "private": 42}, payload="private")
        lane = dict(batch=16, batch_limit=32, active=True, committed=100, conflicts=3, last_conflict="55P03",
                    current=trace, last=dict(trace, stage="private", receipts=8, success=True))
        raw = dict(time=time.time()-50, worker_ids=["private"], worker_count=12, queued=20, hold="private",
                   tuning={"cause": "evidence I/O", "level": 2, "study_lanes": 3, "private": "private"},
                   slots=64, primary_claim_slots=18,primary_claim_limit=64,durable_admission_headroom=46,split_budget=True,
                   execution={"workers":[{"id":"private"}],"rates":{"window_seconds":30,"counts":{"projected":315,"private":999},"per_minute":{"projected":630}}},
                   projection_lanes={"study-1": lane, "private": lane, "special": {"batch": "private"}},
                   used=float("nan"), analysis_receipts=12, projection_receipts=42)
        with closing(ledger.initialize(self.base)) as db, db:
            db.execute("INSERT INTO research_supervision VALUES(?,?)", (workspace.ROOT.name, json.dumps(raw)))
            db.execute("INSERT INTO research_supervision VALUES('other',?)", (json.dumps(dict(slots=1)),))
        with patch.object(ledger, "connect", wraps=ledger.connect) as connect:
            result = diagnose.series(self.base, 0)
            connect.assert_called_once_with(self.base, read_only=True, timeout=.15, statement_timeout=.5)
        self.assertNotIn("private", json.dumps(result, allow_nan=False))
        self.assertNotIn(str(self.base), json.dumps(result))
        sample = result["samples"][0]
        self.assertEqual(sample["backend"], "sqlite")
        metrics = sample["supervision"]
        self.assertEqual(metrics["slots"], 64)
        self.assertEqual(metrics["durable_admission_headroom"],46)
        self.assertEqual(metrics["observed_rates"],{"window_seconds":30,"counts":{"projected":315},"per_minute":{"projected":630}})
        self.assertEqual(metrics["tuning"], {"cause": "evidence I/O", "level": 2, "study_lanes": 3})
        self.assertGreaterEqual(metrics["age_seconds"], 50)
        self.assertNotIn("used", metrics)
        self.assertNotIn("worker_ids", metrics)
        study = metrics["projection_lanes"]["study-1"]
        self.assertEqual(study["current"]["stage"], trace["stage"])
        self.assertEqual(study["current"]["stage_ms"], {"Check journal segments": 17})
        self.assertEqual(study["last"]["receipts"], 8)
        self.assertEqual(study["last"]["stage"], "other")
        self.assertEqual(study["last_conflict"], "55P03")

    def test_learning_export_and_freshness(self):
        from athena import knowledge_learning as learning
        now=time.time()
        state={"version":1,"cycles":2,"scan":{"cycle":2,"source":0,"cursor":100,
               "counts":{"trial_digest_checked":100,"private":99}},
               "last_step":{"at":now,"rows":10,"budget":32,"seconds":0.2,"private":"secret"},
               "scores":{"n":40,"loss":4,"baseline":10,"correct":30},"previous":{"counts":{"trial_done":90}}}
        (self.base/learning.FILE).write_text(json.dumps(state))
        a=diagnose.series(self.base,0)["samples"][0]["learning"]
        self.assertEqual(a["forecast"]["brier"],0.1)
        self.assertEqual(a["scan_counts"],{"trial_digest_checked":100})
        self.assertNotIn("private",json.dumps(a))
        state["scan"]["cursor"]=110
        state["scan"]["counts"]["trial_digest_checked"]=110
        (self.base/learning.FILE).write_text(json.dumps(state))
        b=diagnose._learning(self.base)
        result=diagnose._assessment([{"elapsed_seconds":0,"learning":a,"supervision":{"status":"stale"}},
            {"elapsed_seconds":10,"learning":b,"supervision":{"status":"fresh","worker_slots":16}}])
        self.assertEqual(result["fresh_scheduler_samples"],1)
        self.assertEqual(result["learning_count_deltas"],{"trial_digest_checked":10})
        b["scan"]["cycle"]=3
        self.assertNotIn("learning_count_deltas",diagnose._assessment([
            {"elapsed_seconds":0,"learning":a},{"elapsed_seconds":10,"learning":b}]))
        (self.base/learning.FILE).unlink()
        (self.base/learning.FILE).symlink_to("/etc/passwd")
        self.assertEqual(diagnose._learning(self.base),{"status":"unavailable"})


    def test_persisted_recent_sample_requires_active_director(self):
        with closing(ledger.initialize(self.base)) as db,db:
            db.execute("INSERT INTO research_supervision VALUES(?,?)",(workspace.ROOT.name,
                json.dumps(dict(time=time.time(),worker_count=1,worker_slots=2))))
        lock=self.base/"director.lock"
        lock.unlink(missing_ok=True)
        result=diagnose.series(self.base,0)
        self.assertEqual(result["samples"][0]["supervision"]["status"],"inactive")
        self.assertFalse(result["assessment"]["execution_observed"])
        self.assertFalse(lock.exists())
        with workspace.exclusive(self.base):
            result=diagnose.series(self.base,0)
            self.assertEqual(result["samples"][0]["supervision"]["status"],"fresh")
            self.assertTrue(result["assessment"]["execution_observed"])

    def test_bounded_failure_no_sqlite_fallback_or_error_leak(self):
        (self.base/adaptive.FILE).write_text(json.dumps([{"cause": "private", "lane": "private",
                                                          "pending": 14, "private": 52}]*100))
        result = diagnose.series(self.base, 0)
        self.assertEqual(result["recent"], [{"pending": 14}]*adaptive.RETAIN)
        with closing(ledger.initialize(self.base)) as db, db:
            db.execute("INSERT INTO research_supervision VALUES(?,?)", (workspace.ROOT.name, "private"*20000))
        self.assertEqual(diagnose.series(self.base, 0)["samples"][0]["supervision"]["status"], "oversize")
        (self.base/"ledger-backend.json").write_text("private")
        with patch.object(ledger, "connect") as connect:
            result = diagnose.series(self.base, 0)
            connect.assert_not_called()
        self.assertEqual(result["samples"][0]["backend"], "unavailable")
        self.assertNotIn("private", json.dumps(result))
        pg = SimpleNamespace(raw=Mock(), schema="private")
        pg.raw.execute.side_effect = RuntimeError("private")
        sample = diagnose.capture(self.base, pg)
        self.assertTrue(sample["waits_unavailable"])
        self.assertNotIn("private", json.dumps(sample))

    def test_drain_token_staleness_and_values(self):
        token = "a"*32
        (self.base/"shutdown").write_text(token)
        with redirect_stdout(StringIO()), drain.session(self.base):
            drain.report(self.base, "director", "workers and receipts", pending=15, private=123)
            drain.report(self.base, "study", "private", batch=5)
            drain.report(self.base, "dashboard", "joining director")
            sample = diagnose.series(self.base, 0)["samples"][0]
            self.assertEqual(sample["drain"]["director"]["values"], {"pending": 15})
            self.assertNotIn("private", json.dumps(sample))
            self.assertNotIn(token, json.dumps(sample))
            with patch.object(time, "monotonic", return_value=time.monotonic()+12):
                self.assertIsNone(diagnose._shutdown(self.base))
            (self.base/"shutdown").write_text("b"*32)
            self.assertIsNone(diagnose._shutdown(self.base))

    def test_host_pressure_and_cpu_deltas(self):
        def proc(name):
            if name == "/proc/stat":
                return StringIO("cpu 20 10 5 18 3 0 0 0 25 0\n")
            if name == "/proc/meminfo":
                return StringIO("MemAvailable: 123 kB\n")
            return StringIO("some avg10=12.3 avg60=8\nfull avg10=0.5 avg60=2\n")
        with patch("builtins.open", side_effect=proc):
            metrics, counters = diagnose._host(self.base, (36, 10, 1))
        self.assertEqual(counters, (56,18,3))
        self.assertEqual(metrics["cpu_busy_pct"], 50)
        self.assertEqual(metrics["cpu_iowait_pct"], 10)
        self.assertEqual(metrics["io_full_avg10_pct"], .5)
        self.assertEqual(metrics["cpu_some_avg10_pct"], 12.3)
        self.assertEqual(metrics["available_memory_bytes"], 123*1024)

    def test_cli_does_not_initialize_or_install(self):
        from athena import __main__ as cli
        app = runpy.run_path(str(workspace.ROOT/"athena-install"))
        scope = app["main"].__globals__
        with patch.dict(scope, git=Mock(return_value="worktree "+str(self.base)), check_origin=Mock(),
                        runtime_python=Mock(side_effect=AssertionError)), patch.object(os,"execv") as execute, \
                patch.object(os, "chdir"), patch.object(sys,"version_info",(3,12,0)):
            execute.side_effect = SystemExit()
            with self.assertRaises(SystemExit):
                scope["main"](["diagnose","--seconds","0"])
            self.assertEqual(execute.call_args.args[1][-4:], ["athena","diagnose","--seconds","0"])
        with redirect_stdout(StringIO()) as out, patch.object(workspace,"home",side_effect=AssertionError), \
                patch.object(workspace,"git",return_value="worktree "+str(self.base)), \
                patch.object(sys,"argv",["athena","diagnose","--seconds","0"]):
            cli.main()
        self.assertEqual(len(json.loads(out.getvalue())["samples"]), 1)
        self.assertEqual(list(self.base.iterdir()), [])
        with patch.object(time, "sleep") as sleep, \
                patch.object(workspace, "git", return_value="a"*40):
            series = diagnose.series(self.base)
            self.assertEqual(len(series["samples"]), 7)
            self.assertEqual(series["build"], workspace.ROOT.name if len(workspace.ROOT.name)==40 and all(c in "0123456789abcdef" for c in workspace.ROOT.name) else "a"*40)
            self.assertEqual(sleep.call_count, 6)

    def test_auto_capture_scopes_and_sanitizes_postgres_waits(self):
        db = SimpleNamespace(raw=Mock(), schema="private")
        db.raw.execute.return_value = [("active", "Lock", 2, 7.25), ("private", "private", 3, None)]
        result = diagnose.capture(self.base, db)
        sql, args = db.raw.execute.call_args_list[0].args
        self.assertEqual(args, ("private",))
        self.assertIn("a.datname=current_database()", sql)
        self.assertIn("pg_catalog.hashtextextended(%s, 2)", sql)
        self.assertIn("a.pid<>pg_backend_pid()", sql)
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(result["blocked_sessions"], 2)
        self.assertEqual(result["postgres_waits"][0]["oldest_transaction_seconds"], 7.25)

    @unittest.skipUnless(os.environ.get("ATHENA_TEST_POSTGRES_DSN"), "dedicated PostgreSQL fixture required")
    def test_postgres_waits_match_only_other_connections_on_same_authority(self):
        import psycopg
        dsn = os.environ["ATHENA_TEST_POSTGRES_DSN"]
        from athena import operational_storage, postgres_ledger
        with closing(ledger.initialize(self.base)) as db, db:
            db.execute("INSERT INTO research_supervision VALUES(?,?)",
                       (workspace.ROOT.name, json.dumps({"worker_slots": 23})))
        schema = operational_storage.migrate(self.base, dsn, backup_confirmed=True)["schema"]
        try:
            with closing(ledger.connect(self.base)) as owner, psycopg.connect(dsn) as other:
                other.execute("SELECT pg_advisory_lock_shared(hashtextextended(%s,2))", (schema+"other",))
                # A conflicting, uncommitted update must not enter the snapshot
                # or block the reader. Other authorities are never counted.
                with owner.raw.transaction():
                    owner.raw.execute("UPDATE research_supervision SET sample='{}'")
                    sample = diagnose.series(self.base, 0)["samples"][0]
                    self.assertEqual(sample["supervision"]["worker_slots"], 23)
                    self.assertEqual(sum(row["sessions"] for row in sample["postgres_waits"]), 1)
                    self.assertEqual(sample["blocked_sessions"], 0)
                    self.assertNotIn(schema, json.dumps(sample))
                    self.assertNotIn(dsn, json.dumps(sample))
        finally:
            with psycopg.connect(dsn) as conn:
                conn.execute("DROP SCHEMA "+postgres_ledger.schema_name(schema)+" CASCADE")
