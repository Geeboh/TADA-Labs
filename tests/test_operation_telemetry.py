import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from athena import instrument, operation_telemetry as ot, doctor_verify


class Operations(unittest.TestCase):
    def test_batch_comparison_rolls_back_unproductive_reduction(self):
        b=ot.Batch()
        for _ in range(3): b.observe(512,512*4096,4)
        self.assertEqual(b.limit,256)
        for _ in range(3): b.observe(256,256*4096,4)
        self.assertEqual(b.limit,512)
        for _ in range(20): b.observe(512,512*4096,.1)
        self.assertEqual(b.limit,512)

    def test_batch_retains_real_improvement_and_recovers(self):
        b=ot.Batch()
        for _ in range(3): b.observe(512,512*4096,5)
        self.assertEqual(b.limit,256)
        for _ in range(3): b.observe(256,256*4096,1.5)
        self.assertEqual(b.limit,256)
        for _ in range(20):
            b.observe(b.limit,b.limit*4096,.1,pressure="memory pressure")
        self.assertEqual(b.limit,64)
        for _ in range(50): b.observe(b.limit,b.limit*4096,.1)
        self.assertGreater(b.limit,64)
        self.assertLessEqual(b.limit,512)

    def test_partial_and_incomparable_batches_do_not_tune(self):
        b=ot.Batch()
        for _ in range(10): b.observe(511,1<<20,10)
        self.assertEqual(b.limit,512)
        for _ in range(6): b.observe(512,512,5)
        b.observe(256,256*1000,1)
        for _ in range(3): b.observe(256,256*1000,1)
        self.assertEqual(b.limit,512)

    def test_adaptive_byte_window_and_rollback(self):
        b=ot.Batch()
        for _ in range(3): b.observe(200,16<<20,6)
        self.assertEqual(b.byte_limit,8<<20)
        for _ in range(3): b.observe(100,8<<20,1)
        self.assertEqual(b.byte_limit,8<<20)
        self.assertLessEqual(b.byte_limit,16<<20)

    def test_memory_pressure_reduces_byte_capped_partial_batches(self):
        b=ot.Batch()
        b.observe(30,16<<20,4,pressure="memory pressure")
        self.assertEqual(b.limit,256)
        self.assertEqual(b.byte_limit,8<<20)

    def test_unavailable_observer_does_not_abort_operation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(ot.threading.Thread,"start",side_effect=RuntimeError("unavailable")):
            db=SimpleNamespace(schema="a",authority_id="b")
            with ot.observe(Path(tmp),db,"prepare") as op:
                op.batch(4,10,512)
            self.assertEqual(op.state,"completed")
            self.assertEqual(op.errors,1)

    def test_operation_failure_and_private_bounded_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            db=SimpleNamespace(schema="private_schema",authority_id="secret")
            with self.assertRaisesRegex(ValueError,"sensitive"):
                with ot.observe(base,db,"prepare") as op:
                    op.mark("source COPY")
                    op.batch(256,123456,512)
                    raise ValueError("sensitive")
            data=ot.history(base)
            self.assertEqual(data[-1]["state"],"failed")
            self.assertEqual(data[-1]["rows"],256)
            self.assertEqual(data[-1]["batch_limit"],512)
            self.assertNotIn("sensitive",json.dumps(data))
            self.assertNotIn("secret",json.dumps(data))
            self.assertNotIn("private_schema",json.dumps(data))
            self.assertEqual((base/ot.FILE).stat().st_mode & 0o777,0o600)
            (base/ot.FILE).write_text(json.dumps([{"stage":"private","phase":"private","dsn":"private"}]*100))
            data=ot.history(base)
            self.assertEqual(len(data),ot.RETAIN)
            self.assertNotIn("private",json.dumps(data))

    def test_snapshot_pressure_and_stage_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            operation=ot.Operation(Path(tmp),SimpleNamespace(schema="a",authority_id="b"),"prepare")
            operation.mark("source COPY")
            operation.mark("validation")
            operation.attribute("source COPY","validation",100)
            self.assertGreaterEqual(operation.stage_ms["source COPY"],0)
            self.assertEqual(ot.classify({"host":{"io_full_avg10_pct":45}}),"host I/O pressure")
            self.assertEqual(ot.classify({"blocked_sessions":1}),"database contention")

    def test_process_stage_telemetry_and_failure(self):
        instrument.drain()
        seen=[]
        with self.assertRaises(ValueError):
            with instrument.stages(seen.append):
                instrument.stage("one")
                instrument.stage("two")
                raise ValueError()
        self.assertEqual(seen,["one","two"])
        _, parts=instrument.drain()
        got={r["name"]:r for r in parts}
        self.assertEqual(got["Stage · one"]["errors"],0)
        self.assertEqual(got["Stage · two"]["errors"],1)

    def test_stage_overload_preserves_core_counters(self):
        instrument.drain()
        instrument.emit("job",.1,job=True)
        instrument.emit("transaction",.1,sql=True)
        for _ in range(9000):
            instrument.emit_stage("Stage · busy",.001)
        result,_=instrument.drain()
        self.assertEqual(result["jobs"],1)
        self.assertEqual(result["transactions"],1)
        self.assertEqual(result["dropped"],0)
        self.assertGreater(result["stage_dropped"],0)

    def test_query_detail_bounded_and_http_tail_separate(self):
        instrument.drain()
        instrument.emit("request",.001,http=True)
        instrument.emit("request",.2,http=True)
        for _ in range(4200):
            instrument.emit_query("athena.work_queue:10",.003)
        instrument.emit_query("athena.ledger:20",.1,error=True)
        summary,departments=instrument.drain()
        self.assertEqual(summary["requests"],2)
        self.assertEqual(summary["httpP99"],200.0)
        self.assertGreater(summary["slow_query_dropped"],0)
        self.assertEqual(summary["dropped"],0)
        sites={site["site"]:site for site in summary["slow_query_sites"]}
        self.assertEqual(sites["athena.ledger:20"]["errors"],1)
        self.assertEqual(sites["athena.work_queue:10"]["calls"],4095)

    def test_progress_displays_recent_rate_separately(self):
        with patch.object(doctor_verify,"report") as report, patch.object(doctor_verify.time,"monotonic",side_effect=[0,0,4,4,8,8]):
            p=doctor_verify.Progress("fixture",1000)
            p.advance(count=400)
            p.advance(count=40)
        self.assertIn("55/s avg",report.call_args.args[0])
        self.assertIn("10/s recent",report.call_args.args[0])
