"""Prospective research choices with real SQLite claims and controlled outcomes."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import time
import unittest
from unittest.mock import patch

from athena import experiment, extraction, ledger, research


LAB = "LAB-001"


class InterventionTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})

    def row(self, key):
        return self.db.execute("SELECT rowid,* FROM trials WHERE id=?", (key,)).fetchone()

    def complete(self, key, outcome="Positive", seconds=1):
        row = self.row(key)
        begin = time.time() - seconds - 1
        result = dict(lab=row["lab"], case=row["number"], outcome=outcome)
        self.db.execute("""UPDATE trials SET state='done',result=?,digest=?,allocated=1,
            started=?,finished=? WHERE id=?""",
            (research.dump(result), research.digest(result), begin, begin+seconds, key))

    def proposal(self, i=0, run=1, adopted=False):
        # Consecutive coordinates in small widths keep demands and flags identical.
        n = research.s.COUNT + 4*i
        keys = []
        for number in (n, n+2):
            parent = ledger.propose(self.db, LAB, number, None, "source", 1)
            self.complete(parent)
            keys.append(ledger.propose(self.db, LAB, number+1, parent, "test", 99))
        default, candidate = keys
        policy = dict(lab=LAB, protocol="Suffix sweep", action="Positive → vary step",
                      active=True, train=100, held=50, rate=.6, baseline=.4)
        study = {"candidates": {LAB: [candidate]}, "policies": [policy]}
        plan = dict(expires=time.time()+120, epoch=experiment.epoch(self.db),
                    study=study, run=run, support=getattr(self, "support", []),
                    adopted=adopted, fingerprint=research.digest(study))
        return default, candidate, plan

    def enrol(self, i, arm, reversal, run=1, adopted=False, seconds=1):
        default, candidate, plan = self.proposal(i, run, adopted)
        with patch.object(experiment.secrets, "randbelow", return_value=int(arm == "B")):
            picked = experiment.choose(self.db, self.row(default), plan)
        identity = candidate if arm == "B" else default
        self.assertEqual(picked["id"], identity)
        self.complete(identity, "Negative" if reversal else "Positive", seconds)
        return identity

    def adopted(self):
        with self.db:
            # 16/64 vs 48/64 reversals, equal cost, all timed and settled.
            for i in range(128):
                self.enrol(i, "A" if i < 64 else "B", i % 64 < (16 if i < 64 else 48))
        report, recent = experiment.report(self.db)
        self.assertEqual((report["state"], report["nextRun"], report["adopted"]), ("Adopted", 2, True))
        self.support = report["support"]
        self.assertLess(report["p"], .025)
        self.assertEqual([a["hits"] for a in report["arms"]], [16, 48])
        self.assertLessEqual(len(recent), 24)

    def test_enrolment_and_claim_share_one_commit(self):
        with self.db:
            default, candidate, plan = self.proposal()
            self.db.execute("UPDATE labs SET served=2 WHERE lab=?", (LAB,))
        self.db.execute("""CREATE TEMP TRIGGER fail_claim BEFORE UPDATE OF state ON trials
            WHEN NEW.state='running' BEGIN SELECT raise(ABORT,'interrupted'); END""")
        with patch.object(experiment.secrets, "randbelow", return_value=1):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "interrupted"):
                ledger.claim(self.db, {LAB}, plan)
            self.assertEqual(self.db.execute("SELECT count(*) FROM meta_choices").fetchone()[0], 0)
            self.assertEqual(self.row(candidate)["state"], "queued")
            self.db.execute("DROP TRIGGER fail_claim")
            self.assertEqual(ledger.claim(self.db, {LAB}, plan)["id"], candidate)
        with closing(ledger.connect(self.base)) as restored:
            choice = restored.execute("SELECT * FROM meta_choices").fetchone()
            self.assertEqual((choice["trial"], choice["other"], choice["arm"]), (candidate, default, "B"))
            self.assertEqual(self.row(default)["state"], "queued")
            self.assertEqual(self.row(candidate)["state"], "running")
            self.assertEqual(experiment.report(restored)[0]["state"], "Collecting")

    def test_selector_failure_rolls_back_only_the_experiment(self):
        with self.db:
            default, candidate, plan = self.proposal()
            self.db.execute("UPDATE labs SET served=2 WHERE lab=?", (LAB,))
        choose = experiment.choose

        def break_after_enrolment(*args):
            choose(*args)
            raise RuntimeError("simulated interruption")

        with patch.object(experiment.secrets, "randbelow", return_value=1), \
             patch.object(experiment, "choose", side_effect=break_after_enrolment) as attempt:
            self.assertEqual(ledger.claim(self.db, {LAB}, plan)["id"], default)
            attempt.assert_called_once()
        self.assertEqual(self.row(candidate)["state"], "queued")
        self.assertEqual(self.db.execute("SELECT count(*) FROM meta_choices").fetchone()[0], 0)

    def test_normal_and_oldest_turns_and_timeouts_are_preserved(self):
        with self.db:
            default, candidate, plan = self.proposal()
        with patch.object(experiment.secrets, "randbelow", return_value=1) as draw:
            self.assertEqual(ledger.claim(self.db, {LAB}, plan)["id"], default)
            with self.db:
                self.db.execute("UPDATE trials SET state='queued',attempts=0 WHERE id=?", (default,))
                self.db.execute("UPDATE labs SET served=4 WHERE lab=?", (LAB,))
            self.assertEqual(ledger.claim(self.db, {LAB}, plan)["number"], 0)
            with self.db:
                self.db.execute("UPDATE trials SET state='queued' WHERE state='running'")
                self.db.execute("UPDATE labs SET served=2 WHERE lab=?", (LAB,))
                self.db.execute("INSERT INTO lessons VALUES(?,?,?,'Timeout','retry','open',NULL)",
                                (time.time(), LAB, default))
            self.assertEqual(ledger.claim(self.db, {LAB}, plan)["id"], default)
            self.assertEqual(self.row(candidate)["state"], "queued")
            draw.assert_not_called()

    def test_stale_unequal_or_previously_enrolled_choices_cannot_override(self):
        with self.db:
            default, candidate, plan = self.proposal()
            baseline = self.row(default)
            with patch.object(experiment.secrets, "randbelow", return_value=0) as draw:
                for modified in (dict(plan, expires=0), dict(plan, epoch=-1)):
                    self.assertEqual(experiment.choose(self.db, baseline, modified)["id"], default)
                for field in ("weight", "bonus", "attempts"):
                    self.db.execute(f"UPDATE trials SET {field}={field}+1 WHERE id=?", (candidate,))
                    self.assertEqual(experiment.choose(self.db, baseline, plan)["id"], default)
                    self.db.execute(f"UPDATE trials SET {field}={field}-1 WHERE id=?", (candidate,))
                draw.assert_not_called()
                self.assertEqual(experiment.choose(self.db, baseline, plan)["id"], default)
                self.assertEqual(experiment.choose(self.db, baseline, plan)["id"], default)
                # The unselected alternative must not be enrolled in a second pair.
                _, second, other = self.proposal(1)
                self.assertEqual(experiment.choose(self.db, self.row(candidate), other)["id"], candidate)
                draw.assert_called_once()
            self.assertEqual(self.db.execute("SELECT count(*) FROM meta_choices").fetchone()[0], 1)

    def test_audit_witness_survives_plan_changes_and_incomplete_plans_are_idle(self):
        with self.db, patch.object(experiment.secrets, "randbelow", return_value=0) as draw:
            default, candidate, plan = self.proposal()
            baseline = self.row(default)
            for bad in (None, {}, dict(plan, study={}), dict(plan, fingerprint="old"),
                        dict(plan, adopted=True), dict(plan, run=None)):
                self.assertEqual(experiment.choose(self.db, baseline, bad)["id"], default)
            draw.assert_not_called()
            self.assertEqual(experiment.choose(self.db, baseline, plan)["id"], default)
            draw.assert_called_once()
            plan["study"]["policies"][0]["held"] = 0
            row = self.db.execute("SELECT * FROM meta_witness").fetchone()
            witness = json.loads(row["snapshot"])
            self.assertEqual(witness["study"], plan["fingerprint"])
            self.assertEqual((witness["baseline"], witness["candidate"], witness["arm"]),
                             (default, candidate, "A"))
            self.assertEqual((row["action"], witness["rule"]["held"]), ("Positive → vary step", 50))
            self.assertEqual(witness["digest"], self.row(self.row(candidate)["parent"])["digest"])
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("UPDATE meta_witness SET snapshot='{}'")

    def test_monitor_requires_current_historical_and_winning_rule(self):
        self.adopted()
        with self.db:
            default, candidate, plan = self.proposal(128, 2, True)
            self.assertTrue(experiment.report(self.db, plan["study"])[0]["adopted"])
            self.complete(self.row(candidate)["parent"], "Negative")
            plan["epoch"] = experiment.epoch(self.db)
            self.assertEqual(experiment.choose(self.db, self.row(default), plan)["id"], default)
            policy = plan["study"]["policies"][0]
            policy["action"] = "Negative → vary step"
            plan.update(fingerprint=research.digest(plan["study"]),
                        support=[[LAB, policy["protocol"], policy["action"]]])
            self.assertEqual(experiment.choose(self.db, self.row(default), plan)["id"], default)
            self.assertFalse(experiment.report(self.db, plan["study"])[0]["adopted"])

    def test_monitor_rolls_back_on_withdrawal_of_historical_qualification(self):
        self.adopted()
        with self.db:
            self.enrol(128, "B", True, 2, True)
        result, _ = experiment.report(self.db, {"policies": []})
        self.assertEqual((result["state"], result["support"], result["adopted"]),
                         ("Rolled back", [], False))

    def test_no_peeking_or_adoption_after_missing_evidence_or_excessive_cost(self):
        with self.db:
            for i in range(127):
                self.enrol(i, "A" if i % 2 else "B", not i % 2)
            self.assertEqual(experiment.report(self.db)[0]["state"], "Collecting")
            last = self.enrol(127, "B", True)
            self.db.execute("UPDATE trials SET state='running' WHERE id=?", (last,))
            self.assertEqual(experiment.report(self.db)[0]["state"], "Pending")
            self.complete(last, "Negative")
            self.db.execute("INSERT INTO prior_attempts VALUES(?,?,1,1,21,1)", (LAB, last))
            state, _ = experiment.report(self.db)
            self.assertEqual(state["state"], "Retained")
            self.assertEqual(state["arms"][1]["slot_seconds"], 85)
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (self.row(last)["parent"],))
            state, _ = experiment.report(self.db)
            self.assertEqual(state["arms"][1]["invalid"], 1)
            self.assertEqual(state["state"], "Retained")

    def test_monitored_deployment_rolls_back_on_regression(self):
        self.adopted()
        with self.db:
            for i in range(128, 143):
                self.enrol(i, "B", False, run=2, adopted=True)
            self.assertEqual(experiment.report(self.db)[0]["state"], "Monitoring")
            self.enrol(143, "B", False, run=2, adopted=True)
        state, _ = experiment.report(self.db)
        self.assertEqual((state["state"], state["adopted"], state["nextRun"]), ("Rolled back", False, 3))

    def test_healthy_deployment_expires_and_returns_to_random_comparison(self):
        self.adopted()
        with self.db:
            for i in range(128, 256):
                self.enrol(i, "B", True, run=2, adopted=True)
            default, _, plan = self.proposal(256, run=2, adopted=True)
            self.assertEqual(experiment.choose(self.db, self.row(default), plan)["id"], default)
        result, admissions = experiment.report(self.db)
        self.assertEqual(result["arms"][1]["assigned"], 128)
        self.assertEqual((result["state"], result["adopted"], result["nextRun"]), ("Recheck", False, 3))
        self.assertTrue(all(item["kind"] == "Monitor" for item in admissions))

    def test_withdrawal_of_prior_support_revokes_deployment(self):
        self.adopted()
        with self.db:
            self.enrol(128, "B", True, run=2, adopted=True)
            self.db.execute("UPDATE trials SET digest='tampered' WHERE id=(SELECT trial FROM meta_choices WHERE seq=1)")
        self.assertEqual(experiment.report(self.db)[0]["state"], "Rolled back")

    def test_idle_direction_can_reopen_once_after_full_scan(self):
        lab = "INV-LAB-001"
        case = research.sweep(6, 3)
        with self.db:
            self.db.execute("UPDATE labs SET enabled=1 WHERE lab=?", (lab,))
            source = ledger.propose(self.db, lab, case, None, "exception", 1)
            self.complete(source, "Negative")
            seq = extraction.high_water(self.db)
            self.db.execute("""INSERT INTO extraction_rounds(generation,last_seq,engine,decision)
                VALUES(1,?,?,'admitted')""", (seq, extraction.engine()))
            self.db.execute("INSERT INTO extraction_methods(id,generation,recipe,pos) VALUES('test',1,'{}',0)")
            self.db.execute("INSERT INTO extraction_evidence VALUES('test',?,0)", (seq,))
            self.assertIsNone(experiment.revisit(self.db, [lab]))
            self.db.execute("UPDATE extraction_methods SET pos=?", (seq,))
            proposal = experiment.revisit(self.db, [lab])
            self.assertEqual(proposal[:3], (lab, "test", source))
            self.db.execute("UPDATE labs SET paused=1 WHERE lab=?", (lab,))
            experiment.revival(self.db, proposal)
            self.assertEqual(self.db.execute("SELECT count(*) FROM meta_revivals").fetchone()[0], 0)
            self.db.execute("UPDATE labs SET paused=0 WHERE lab=?", (lab,))
            experiment.revival(self.db, proposal)
            target = self.db.execute("SELECT target FROM meta_revivals").fetchone()[0]
            self.assertEqual((self.row(target)["parent"], self.row(target)["state"]), (source, "queued"))
            self.complete(target)
            self.assertIsNone(experiment.revisit(self.db, [lab]))
            self.assertEqual(self.db.execute("SELECT count(*) FROM meta_revivals").fetchone()[0], 1)
