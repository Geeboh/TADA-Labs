"""Operations telemetry is advisory, bounded and never derived from ledger previews."""
from concurrent.futures import Future
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from athena import dispatch, flow_events, ledger, operations, work_queue


class OperationsTests(unittest.TestCase):
    def test_window_is_bounded_nonconsuming_and_resets(self):
        now=[0.0]
        rates=operations.Rates(lambda:now[0])
        rates.add("offered",12)
        self.assertIsNone(rates.sample()["per_minute"]["offered"])
        now[0]=60
        rates.add("durable",10)
        self.assertEqual(rates.sample()["per_minute"]["offered"],12)
        self.assertEqual(rates.sample()["counts"]["durable"],10)
        self.assertEqual(rates.sample(),rates.sample())
        for second in range(61,1000):
            now[0]=second
            rates.add("derived",2)
        sample=rates.sample()
        self.assertEqual(sample["window_seconds"],300)
        self.assertEqual(sample["counts"]["derived"],600)
        self.assertEqual(sample["counts"]["offered"],0)
        self.assertLessEqual(len(rates.buckets),301)

    def test_mixed_roster_weight_phase_intake_and_private_fields(self):
        base=Path("/display-fixture")
        trial=dict(id="T",lab="LAB-001",cost=2,revision="PRIVATE",number=1)
        review=dict(id="T",review_task=True,cost=1,digest="PRIVATE",policy="PRIVATE",attempt=1)
        jobs=[trial,review]+[dict(id=f"S{i}",kind="phase",topic="DISCOVERY",atlas=1,
             cost=1,stamp=str(i),recipe="PRIVATE",lab_pin="PRIVATE",params={"secret":"PRIVATE"})
             for i in range(61)]
        with flow_events.recording(base):
            with flow_events.intake(base,jobs[2]):
                sample=flow_events.execution_sample(base,jobs,{("S0","0"):4})
                self.assertEqual(sample["workers"][2]["stage"],"receipt intake")
            later=flow_events.execution_sample(base,jobs,{})
            self.assertEqual(later["workers"][2]["stage"],"executing")
            self.assertEqual(sample["workers"][2]["step"],4)
            self.assertEqual(sum(w["cost"] for w in sample["workers"]),64)
            self.assertEqual(len(sample["workers"]),63)
            self.assertEqual(sample["workers"][1]["id"],"META-REVIEW:T")
            self.assertEqual(sample["workers"][2]["lab"],"ATHENA-RESEARCH")
            self.assertNotIn("PRIVATE",json.dumps(sample))
            self.assertEqual(sample["rates"]["counts"]["offered"],1)
            self.assertEqual(later["rates"]["counts"]["offered"],1)
            session=sample["session"]
        with flow_events.recording(base):
            sample=flow_events.execution_sample(base,[],{})
            self.assertNotEqual(sample["session"],session)
            self.assertEqual(sample["rates"]["counts"]["offered"],0)

    def test_persisted_roster_matches_future_sample_not_ledger_state(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)
            with closing(ledger.initialize(base)) as db, flow_events.recording(base), dispatch.Research(base,"fixture") as coordinator:
                ledger.control(db,{"mode":"running"})
                ledger.control(db,{"slots":64,"seconds":60})
                work_queue.seed(db)
                jobs={Future():dict(id=f"rapid-{i}",lab="LAB-001",cost=1) for i in range(8)}
                finished=Future()
                finished.set_result(None)
                jobs[finished]=dict(id="already-finished",lab="LAB-001",cost=2)
                coordinator.flush(db,jobs)
                status=ledger.status(db,base)
                sample=status["research"]["supervision"]
                self.assertEqual(sample["worker_count"],8)
                self.assertEqual(sample["worker_slots"],8)
                self.assertEqual(sample["awaiting_commit_slots"],2)
                self.assertEqual(len(sample["execution"]["workers"]),8)
                self.assertEqual(sum(w["cost"] for w in sample["execution"]["workers"]),8)
                self.assertEqual(sum(l["busy"] for l in status["labs"]),0)
                self.assertLess(len(json.dumps(sample)),131072)
                self.assertGreaterEqual(status["observed_at"],sample["time"])
