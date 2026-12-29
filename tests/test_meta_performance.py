"""Bound the observer's read amplification without changing scientific gates."""
from contextlib import closing
import json
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import experiment, institution, intelligence, ledger, meta, research


class MetaPerformance(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def add(self, number, *, review="pending", tamper=False):
        identity = f"LAB-001-{number:05d}"
        packet = dict(lab="LAB-001",case=number,question="Bounded test",outcome="Negative",
                      private="REDACTED-PACKET-"+("x"*4096))
        digest = "tampered" if tamper else research.digest(packet)
        # Exercise alternate serialization and the canonical-digest fallback.
        self.db.execute("""INSERT INTO trials(id,lab,number,state,result,digest,review,started,finished,allocated)
            VALUES(?,'LAB-001',?,'done',?,?,?,1,2,1)""",
            (identity,number,json.dumps(packet),digest,review))
        return identity

    def test_history_and_policy_share_one_decode_and_preserve_rejection(self):
        with self.db:
            for number in range(100,200):
                self.add(number,review="rejected" if number==101 else "pending",tamper=number==103)
            self.db.execute("UPDATE trials SET result='malformed' WHERE number=105")
        expected = meta.study(self.db,{})
        with patch.object(meta, "_records", side_effect=AssertionError("second corpus pass")), \
             patch.object(meta, "decode_packet", wraps=meta.decode_packet) as decode:
            actual = intelligence.analyze(self.base,{})
        self.assertEqual(actual["meta"], expected)
        self.assertEqual(actual["history"]["totals"]["done"],100)
        self.assertEqual(actual["history"]["totals"]["other"],1)
        self.assertEqual(actual["meta"]["outcomes"][0]["n"],97)
        self.assertEqual(decode.call_count, self.db.execute(
            "SELECT count(*) FROM trials WHERE state IN ('done','queued')").fetchone()[0])
        self.assertNotIn("REDACTED-PACKET-",json.dumps(actual))

    def test_comparison_block_queries_do_not_grow_per_assignment(self):
        with self.db:
            for n in range(32):
                trial = self.add(100+n)
                parent = self.add(200+n)
                self.db.execute("UPDATE trials SET parent=? WHERE id=?",(parent,trial))
                self.db.execute("""INSERT INTO meta_choices(stamp,run,arm,lab,trial,parent,source,digest,strategy)
                    SELECT 1,1,'B','LAB-001',?,id,'Negative',digest,'Randomised' FROM trials WHERE id=?""",
                    (trial,parent))
        queries = []
        self.db.set_trace_callback(queries.append)
        report, _ = experiment.report(self.db)
        self.assertEqual(report["arms"][1]["completed"],32)
        self.assertEqual(report["arms"][1]["invalid"],0)
        self.assertLessEqual(len(queries),4)

    def test_detector_coverage_handles_repeated_positions_and_sequence_gaps(self):
        with self.db:
            for n in range(100,104):
                self.add(n)
            self.db.execute("DELETE FROM extraction_sources WHERE seq=2")
            self.db.execute("INSERT INTO extraction_rounds(generation,tested,decision) VALUES(1,5,'admitted')")
            self.db.executemany("INSERT INTO extraction_methods(id,generation,pos,recipe) VALUES(?,1,?,'{}')",
                                [(str(i),pos) for i,pos in enumerate([0,1,2,3,3,7])])
        counts = institution.report(self.db)["methods"]
        self.assertEqual(counts["scanned"],0+1+1+2+2+3)
        self.assertEqual(counts["remaining"],3*6-counts["scanned"])

    def test_disposable_worker_stage_timings_and_timeout_context(self):
        report, _ = intelligence._run(self.base,None,None)
        for stage in ("packet verification","lineage aggregation","detector coverage",
                      "policy evaluation","prospective comparison","counterexample search"):
            self.assertGreaterEqual(report["analysis_stages_ms"][stage],0)
        with patch.object(intelligence.subprocess,"Popen") as start, \
             patch.object(intelligence.time,"monotonic",side_effect=[0,121]):
            process = start.return_value.__enter__.return_value
            process.poll.return_value = 0
            process.communicate.side_effect = TimeoutExpired("worker",.4,
                stderr=b"META stage packet verification 4096 rows at 123ms\nPRIVATE")
            with self.assertRaisesRegex(TimeoutError,"packet verification 4096 rows") as exc:
                intelligence._run(self.base,None,None)
            self.assertNotIn("PRIVATE",str(exc.exception))
