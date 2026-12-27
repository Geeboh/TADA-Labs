"""Reproducible failure mechanisms and scope checks for operational repair code."""
from contextlib import closing
import errno
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from athena import engineering_forge as forge, engineering_verify as verification
from athena import ledger, operating_policy, resilience


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Tests of improvement must still run after an improvement is installed.
        self.enterContext(patch.object(forge, "installed", return_value=forge.render()))

    def test_installed_policy_matches_renderer_for_all_future_designs(self):
        self.assertEqual(Path(operating_policy.__file__).read_text(), forge.render(*operating_policy.DESIGN))

    def test_no_untrusted_source_or_cross_policy_edits(self):
        for kind in forge.STRATEGIES:
            candidate = forge.develop(kind, 1, ["os.system", None, {}])[0]["source"]
            self.assertTrue(forge.validate(kind, candidate))
            for bad in (candidate+"\n", candidate+"import os", None, "raise SystemExit"):
                self.assertFalse(verification.verify(kind, bad, self.base)["passed"])
        self.assertFalse(forge.validate("Timeout", forge.render(timeout="double", http="errno-map")))
        self.assertFalse(forge.validate("Timeout", forge.render()))
        self.assertFalse(forge.develop("Integrity or identity", 3))
        with self.assertRaises(ValueError):
            forge.policy(forge.render()+"raise AssertionError()")

    def test_competing_candidates_and_disjoint_challenges(self):
        for kind in forge.STRATEGIES:
            proposals = forge.develop(kind, 3)
            self.assertGreaterEqual(len(proposals), 2)
            self.assertEqual(len(proposals), len({p["source"] for p in proposals}))
            checks = [verification.verify(kind,p["source"],self.base) for p in proposals if p["qualified"]]
            self.assertTrue(any(v["passed"] for v in checks),kind)
            if kind=="Database contention":
                self.assertTrue(any(not v["passed"] for v in checks))
                for result in checks:
                    if result["passed"]:
                        self.assertLess(result["after"]["missed"], result["before"]["missed"])
        self.assertFalse(list(self.base.iterdir()))

    def test_escalation_can_improve_a_previous_qualified_repair(self):
        kind = "Database contention"
        with patch.object(forge, "installed", return_value=forge.render("linear",180)):
            revised = next(c for c in forge.develop(kind,3) if c["strategy"]=="late-budget")
            self.assertTrue(revised["qualified"])
            proof = verification.verify(kind,revised["source"],self.base)
            self.assertTrue(proof["passed"])
            self.assertLess(proof["after"]["missed"],proof["before"]["missed"])

    def test_model_can_prioritise_a_strategy_and_resource_limit_escalates(self):
        kind = "Database contention"
        extra = forge.develop(kind, 1, ["hybrid"])
        self.assertIn("hybrid", [r["strategy"] for r in extra])
        self.assertLess(len(extra),len(forge.develop(kind, 3)))

    def test_repaired_baseline_preserved_and_cannot_recommend_a_noop(self):
        first = forge.render(http="errno-match")
        with patch.object(forge, "installed", return_value=first):
            self.assertFalse(any(c["qualified"] for c in forge.develop("HTTP disconnect", 3)))
            self.assertFalse(forge.validate("Performance", forge.render("linear")))
            for c in forge.develop("Performance", 3):
                self.assertTrue(forge.validate("Performance", c["source"]))
                self.assertTrue(forge.policy(c["source"]).disconnected(OSError(errno.ENOTCONN,"closed")))

    def test_real_transaction_retries_whole_operation_and_restores_timeout(self):
        program = forge.policy(forge.render("staged"))
        db = self.enterContext(closing(sqlite3.connect(self.base/"ledger.db", timeout=0)))
        db.execute("CREATE TABLE checks(seq INTEGER PRIMARY KEY)")
        peer = self.enterContext(closing(sqlite3.connect(self.base/"ledger.db")))
        peer.execute("BEGIN IMMEDIATE")
        calls = []

        @resilience.transaction
        def insert(db):
            calls.append(1)
            with db:
                db.execute("INSERT INTO checks VALUES(1)")

        def release(delay):
            self.assertEqual(delay, .015)
            peer.rollback()
        with patch.object(resilience,"operating_policy",program),patch.object(resilience.time,"sleep",release):
            insert(db)
            with self.assertRaises(sqlite3.IntegrityError):
                insert(db)
        self.assertEqual(len(calls), 3)
        self.assertEqual(db.execute("SELECT count(*) FROM checks").fetchone()[0],1)
        self.assertEqual(db.execute("PRAGMA busy_timeout").fetchone()[0],0)

    def test_timeout_needs_distinct_recent_overlapping_evidence_and_respects_limits(self):
        db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(db, {"mode":"running"})
        ledger.control(db, {"slots":8,"seconds":60})
        now = time.time()
        for i in range(2):
            with db:
                db.execute("""INSERT INTO trials(id,number,lab,weight,state,started,finished)
                       VALUES(?,?,'LAB-001',1,'failed',?,?)""",
                       (f"demo{i}",101+i,now-60+i,now-20))
                db.execute("INSERT INTO lessons VALUES(?,'LAB-001',?,'Timeout','retry','open',NULL)",
                           (now-21,f"demo{i}"))
            self.assertEqual(forge.timeout_weights(db,"LAB-001",now), [1] if i else [])
        self.assertEqual(forge.timeout_weights(db,"LAB-001",now+901),[])
        with patch.object(operating_policy,"DESIGN",["original",0,"reserve-third","original"]), \
                patch.object(operating_policy,"reserve",forge.policy(forge.render(timeout="reserve-third")).reserve):
            self.assertEqual(ledger.claim(db,{"LAB-001"})["cost"],2)
            self.assertEqual(ledger.claim(db,{"LAB-001"})["cost"],2)
            self.assertTrue(ledger.claim(db,{"FRA-01"}))
            self.assertFalse(ledger.claim(db,{"LAB-001"}))
