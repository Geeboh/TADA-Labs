"""Use the durable scheduler and real offline evidence, without any Git operations."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from athena import ledger, research, workspace


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"slots": 4, "seconds": 60})
        ledger.control(self.db, {"mode": "running"})

    def propose(self, lab, number, priority=20):
        with self.db:
            return ledger.propose(self.db, lab, number, None, "Bounded scheduler test", priority)

    def complete(self, job):
        result = research.investigate(job["lab"], job["number"])
        research.verify(job["lab"], job["number"], result)
        ledger.finish(self.db, job, result)

    def test_bootstrap_is_one_transaction_with_normal_durability(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = self.enterContext(closing(ledger.connect(base)))
        sync = db.execute("PRAGMA synchronous").fetchone()[0]
        statements = []
        db.set_trace_callback(lambda sql: statements.append(sql.strip().split()[0].upper()))
        with patch.object(ledger, "connect", return_value=db):
            self.assertIs(ledger.initialize(base), db)
        self.assertEqual(statements.count("BEGIN"), 1)
        self.assertEqual(statements.count("COMMIT"), 1)
        self.assertLess(statements.index("BEGIN"), statements.index("CREATE"))
        self.assertEqual(statements[-1], "COMMIT")
        self.assertFalse(db.in_transaction)
        self.assertEqual(db.execute("PRAGMA synchronous").fetchone()[0], sync)
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_failed_setup_leaves_no_partial_schema_or_seed_changes(self):
        for existing in (False, True):
            base = self.base if existing else Path(self.enterContext(tempfile.TemporaryDirectory()))
            with closing(ledger.connect(base)) as reader:
                before = list(reader.iterdump())
                def interrupted(db):
                    db.execute("UPDATE trials SET review='interrupted'")
                    raise RuntimeError("interrupted backfill")
                with patch.object(ledger.rules, "backfill", interrupted):
                    with self.assertRaisesRegex(RuntimeError, "interrupted backfill"):
                        ledger.initialize(base)
                self.assertEqual(list(reader.iterdump()), before)
            with closing(ledger.initialize(base)) as recovered:
                self.assertEqual(recovered.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(recovered.execute("SELECT count(*) FROM trials").fetchone()[0], 6)

    def test_adapters_have_distinct_branches_and_restart_preserves_unique_trials(self):
        branches = [workspace.PORTFOLIO[lab]["branch"] for lab in ledger.ADAPTERS]
        self.assertEqual(len(branches), len(set(branches)))
        self.assertTrue({"main", "gh-pages"}.isdisjoint(branches))
        self.assertIsNone(self.propose("LAB-001", 0))
        first = ledger.claim(self.db, {"LAB-001"})
        with closing(ledger.initialize(self.base)) as second:
            self.assertEqual(second.execute("SELECT count(*) FROM trials").fetchone()[0], 6)
            other = ledger.claim(second, {"LAB-001"})
        self.assertNotEqual(first["id"], other["id"])
        self.assertIsNone(ledger.claim(self.db, {"LAB-001"}))
        with self.assertRaises(ValueError):
            self.propose("LAB-002", 0)

    def test_reject_another_labs_branch_and_a_second_director(self):
        tree = self.base / "LAB-001"
        tree.mkdir()
        (tree / ".git").touch()
        other = "refs/heads/" + workspace.PORTFOLIO["FRA-01"]["branch"]
        with patch.object(workspace, "git", side_effect=["same", "same", other]):
            with self.assertRaisesRegex(ValueError, "branch changed"):
                workspace.check_tree(tree, "LAB-001")
        with workspace.exclusive(self.base):
            self.assertTrue(workspace.active(self.base))
            with self.assertRaises(RuntimeError), workspace.exclusive(self.base):
                self.fail("double admission")
        self.assertFalse(workspace.active(self.base))

    def test_wait_for_heavy_work_then_enforce_global_and_lab_caps(self):
        light = ledger.claim(self.db, {"LAB-001"})
        self.assertEqual(light["cost"], 1)
        heavy = self.propose("FRA-01", research.sweep(32, 1))
        # Hold three slots open for the four-slot job, even with light work ready.
        self.assertIsNone(ledger.claim(self.db, ledger.ADAPTERS))
        self.complete(light)
        job = ledger.claim(self.db, ledger.ADAPTERS)
        self.assertEqual((job["id"], job["cost"]), (heavy, 4))
        self.assertIsNone(ledger.claim(self.db, ledger.ADAPTERS))
        ledger.fail(self.db, job, "test timeout")
        ledger.control(self.db, {"lab": "LAB-001", "cap": 1, "paused": False})
        self.assertTrue(ledger.claim(self.db, {"LAB-001"}))
        self.assertIsNone(ledger.claim(self.db, {"LAB-001"}))
        self.assertTrue(ledger.claim(self.db, {"LAB-003"}))

    def test_interest_reorders_but_every_lab_and_old_work_progress(self):
        ledger.control(self.db, {"topic": "  terrain ", "level": 3})
        admitted = []
        for _ in range(15):
            job = ledger.claim(self.db, ledger.LABS)
            admitted.append(job["lab"])
            self.complete(job)
        self.assertEqual(admitted[0], "LAB-001")
        self.assertTrue(all(Counter(admitted)[lab] >= 3 for lab in ledger.LABS))
        ledger.control(self.db, {"topic": "TERRAIN", "level": 0})
        self.assertFalse(ledger.status(self.db, self.base)["interests"])
        self.assertEqual(self.db.execute(
            "SELECT max(bonus) FROM trials WHERE state='queued'").fetchone()[0], 0)

    def test_every_fifth_turn_rescues_old_seed(self):
        for i in range(2, 8):
            self.propose("LAB-003", i)
        first_five = []
        for _ in range(5):
            job = ledger.claim(self.db, {"LAB-003"})
            first_five.append(job["number"])
            self.complete(job)
        self.assertEqual(first_five, [2, 3, 4, 5, 0])

    def test_paused_blocked_and_disabled_labs_do_not_prevent_alternatives(self):
        ledger.control(self.db, {"lab": "LAB-003", "cap": 2, "paused": True})
        with self.db:
            self.db.execute("UPDATE labs SET blocked='branch moved' WHERE lab='FRA-01'")
        ledger.control(self.db, {"mode": "paused"})
        self.assertIsNone(ledger.claim(self.db, ledger.ADAPTERS))
        ledger.control(self.db, {"mode": "running"})
        job = ledger.claim(self.db, ledger.ADAPTERS)
        self.assertEqual(job["lab"], "LAB-001")
        self.assertIsNone(ledger.claim(self.db, {"LAB-003", "FRA-01", "INV-LAB-001"}))
        ledger.fail(self.db, job, "local failure")
        labs = {r["lab"]: r for r in ledger.status(self.db, self.base)["labs"]}
        self.assertEqual(labs["LAB-003"]["mode"], "paused")
        self.assertEqual(labs["FRA-01"]["blocked"], "branch moved")
        self.assertEqual(labs["LAB-001"]["failed"], 1)
        self.assertFalse(list(ledger.records(self.db)))
        self.assertNotEqual(ledger.claim(self.db, ledger.ADAPTERS)["id"], job["id"])

    def test_interest_needs_evidence_and_incubates_once(self):
        def enabled():
            return self.db.execute("SELECT enabled FROM labs WHERE lab='INV-FRA-01'").fetchone()[0]

        flag = {"topic": "row alignment", "level": 3}
        ledger.control(self.db, flag)
        self.assertFalse(enabled())
        ledger.control(self.db, dict(flag, level=0))
        parents = []
        for width in (3, 5):
            parents.append(self.propose("FRA-01", research.sweep(width, 1)))
            self.complete(ledger.claim(self.db, {"FRA-01"}))
        self.assertFalse(enabled())
        ledger.control(self.db, flag)
        ledger.control(self.db, flag)
        self.assertTrue(enabled())
        links = self.db.execute("SELECT parent FROM trials WHERE lab='INV-FRA-01'").fetchall()
        self.assertCountEqual([r["parent"] for r in links], parents)
        self.complete(ledger.claim(self.db, {"INV-FRA-01"}))

    def test_assignment_failure_rolls_back_evidence_and_children(self):
        job = ledger.claim(self.db, {"LAB-001"})
        result = research.investigate(job["lab"], job["number"])

        def interrupted(_):
            yield "LAB-001", 10, 5, "first proposal"
            raise ValueError("assignment interrupted")

        with patch.object(research, "followups", interrupted), self.assertRaisesRegex(
                ValueError, "assignment interrupted"):
            ledger.finish(self.db, job, result)
        with closing(ledger.connect(self.base)) as peer:
            self.assertEqual(peer.execute("SELECT count(*) FROM trials").fetchone()[0], 6)
            self.assertEqual(tuple(peer.execute("SELECT state,result,digest FROM trials WHERE id=?",
                                                (job["id"],)).fetchone()), ("running", None, None))
        ledger.finish(self.db, job, result)
        with self.assertRaises(ValueError):
            ledger.finish(self.db, job, result)
        self.assertEqual(len(list(ledger.records(self.db))), 1)

    def test_recovery_requeues_twice_then_holds_interrupted_work(self):
        complete = ledger.claim(self.db, {"LAB-001"})
        self.complete(complete)
        ids = []
        for _ in range(3):
            job = ledger.claim(self.db, {"FRA-01"})
            ids.append(job["id"])
            with closing(ledger.connect(self.base)) as fresh:
                self.assertEqual(ledger.recover(fresh), 1)
                self.assertEqual(ledger.recover(fresh), 0)
        self.assertEqual(len(set(ids)), 1)
        held = self.db.execute("SELECT state,attempts,error FROM trials WHERE id=?", (ids[0],)).fetchone()
        self.assertEqual((held["state"], held["attempts"]), ("failed", 3))
        self.assertIn("interrupted", held["error"])
        self.assertEqual([r["id"] for r in ledger.records(self.db)], [complete["id"]])
        self.assertNotEqual(ledger.claim(self.db, {"FRA-01"})["id"], ids[0])

    def test_reject_invalid_controls_and_evidence_drift(self):
        for change in ({"slots": True, "seconds": 10}, {"topic": "test", "level": 4},
                       {"lab": "LAB-003", "cap": 0, "paused": False}, {"mode": "unknown"}):
            with self.assertRaises(ValueError):
                ledger.control(self.db, change)
        self.complete(ledger.claim(self.db, {"LAB-003"}))
        with self.db:
            self.db.execute("UPDATE trials SET digest='tampered' WHERE state='done'")
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            list(ledger.records(self.db))
