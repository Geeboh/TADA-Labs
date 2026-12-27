"""Exercise exhaustion through the actual subprocess, registration and recipient workers."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import director, frontier, history, ledger, methods, research, workspace


class FrontierTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})

    def exhaust(self):
        # A tiny finite legacy campaign. Only its neighbour catalogue is shortened.
        with patch.object(research, "followups", return_value=[]):
            for _ in range(6):
                job = ledger.claim(self.db, ledger.LABS)
                ledger.finish(self.db, job, research.investigate(job["lab"], job["number"]))

    def run_campaign(self, limit):
        def prepare(base, lab):
            return base, "a" * 40
        with (patch.object(workspace, "prepare", side_effect=prepare) as provision,
              patch.object(workspace, "check_tree", return_value="a" * 40)):
            self.assertEqual(director.run(self.base, limit), limit)
        self.assertIn("METHODS", [call.args[1] for call in provision.call_args_list])

    def test_exhaustion_restart_repeated_invention_and_real_transfers(self):
        self.exhaust()
        self.run_campaign(1)
        generation = "METHODS-100001"
        first = director.replay(self.db, generation)
        self.assertEqual(first["engine"], methods.engine())
        self.assertEqual(first["review"], "pending")
        self.assertEqual(first["result"]["decision"], "admitted")
        self.assertEqual(set(first["assigned"]), {f"{lab}-100001" for lab in ledger.LABS})
        self.assertEqual(frontier.report(self.db)["trials"], 0)
        self.run_campaign(7)
        report = history.report(self.db)
        self.assertEqual(report["overall"]["done"], 14)
        self.assertEqual(report["methods"]["admitted"], 2)
        self.assertEqual(report["methods"]["trials"], 6)
        self.assertEqual(report["overall"]["transfers"], 6)
        latest, previous = report["methods"]["recent"]
        self.assertNotEqual(previous["program"], latest["program"])
        self.assertNotEqual(previous["expression"], latest["expression"])
        self.assertEqual(frontier.inputs(self.db, "METHODS", 100002)["parents"][0]["id"], generation)
        # A descendant search is linked to its seed but earns no recipient credit.
        parents = frontier._parents(self.db)
        expected = {}
        for parent in parents:
            outcomes = self.db.execute("""SELECT json_extract(result,'$.outcome') FROM trials
                WHERE parent=? AND lab!='METHODS'""", (parent["id"],))
            expected[parent["id"]] = sum({"Positive": 2, "Mixed": 1, "Negative": 0}[r[0]] for r in outcomes)
        self.assertEqual({row["id"]: row["wins"] for row in parents}, expected)
        self.assertEqual([row["id"] for row in parents],
                         sorted(expected, key=lambda key: (expected[key], key), reverse=True))
        self.assertEqual(director.replay(self.db, generation), dict(first,
            assigned=sorted(first["assigned"] + ["METHODS-100002"])))
        for lab in ledger.LABS:
            row = director.replay(self.db, lab+"-100001")
            self.assertEqual(row["result"]["program"], previous["program"])
            self.assertEqual(row["result"]["expression"], previous["expression"])
            self.assertEqual(row["result"]["method_digest"], first["digest"])
            self.assertEqual(len(row["result"]["stress"]), 2)
            self.assertEqual(row["review"], "pending")
        ledger.control(self.db, {"topic": "row alignment", "level": 3})
        self.assertFalse(self.db.execute("SELECT 1 FROM trials WHERE lab LIKE 'INV-%'").fetchone())
        director.render(self.base, check=True)
        library = director.render(self.base, curated=False)
        register = json.loads((library / "register.json").read_bytes())
        self.assertEqual(len(register["records"]), 14)
        self.assertEqual(sum(r["lab"] == "METHODS" for r in register["records"]), 2)
        with patch.object(methods, "engine", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "method engine"):
                director.run(self.base, limit=1)
            self.assertEqual(ledger.settings(self.db)["mode"], "stopped")
            with self.assertRaisesRegex(ValueError, "method engine"):
                frontier.commission(self.db, early=True)
        self.assertEqual(self.db.execute("SELECT count(*) FROM method_rounds").fetchone()[0], 2)

    def test_pause_block_retry_and_full_budget_are_not_exhaustion(self):
        for mode in ("running", "paused", "stopped"):
            ledger.control(self.db, {"mode": mode})
            self.assertFalse(frontier.commission(self.db))
        ledger.control(self.db, {"mode": "running"})
        job = ledger.claim(self.db, ledger.LABS)
        with self.db:
            self.db.execute("UPDATE labs SET paused=1,blocked='unavailable'")
        self.assertFalse(frontier.commission(self.db))
        self.assertEqual(director.run(self.base, 0), 0)
        with self.db:
            self.db.execute("UPDATE labs SET paused=0,blocked=''")
        ledger.recover(self.db)
        ledger.control(self.db, {"mode": "running"})
        self.exhaust()
        for mode in ("paused", "stopped"):
            ledger.control(self.db, {"mode": mode})
            self.assertFalse(frontier.commission(self.db))
        ledger.control(self.db, {"mode": "running"})
        ledger.control(self.db, {"lab": "METHODS", "cap": 1, "paused": True})
        self.assertFalse(frontier.commission(self.db))
        ledger.control(self.db, {"lab": "METHODS", "cap": 1, "paused": False})
        self.assertTrue(frontier.commission(self.db))
        self.assertFalse(frontier.commission(self.db))
        ticket = ledger.claim(self.db, {"METHODS"})
        self.assertEqual(ticket["cost"], 1)
        self.assertFalse(frontier.commission(self.db))
        self.assertEqual(ledger.recover(self.db), 1)
        retry = ledger.claim(self.db, {"METHODS"})
        self.assertEqual((ticket["id"], ticket["method"]), (retry["id"], retry["method"]))
        self.assertNotEqual(job["id"], retry["id"])

    def test_unsuccessful_search_records_negative_evidence_then_replans(self):
        self.exhaust()
        frontier.commission(self.db)
        job = ledger.claim(self.db, {"METHODS"})
        with patch.object(methods.interventions, "design", return_value=None):
            result = methods.run("METHODS", job["number"], job["method"])
            ledger.finish(self.db, job, result)
        self.assertEqual(result["decision"], "declined")
        self.assertEqual(frontier.report(self.db)["declined"], 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE state='queued'").fetchone()[0], 0)
        self.assertTrue(result["measurements"])
        self.assertEqual(frontier.commission(self.db), "METHODS-100002")
        retry = ledger.claim(self.db, {"METHODS"})
        self.assertEqual(set(retry["method"]["seen"]), {r["signature"] for r in result["measurements"]})

    def test_failed_or_empty_search_does_not_spin(self):
        self.exhaust()
        for generation in (1, 2):
            self.assertTrue(frontier.commission(self.db))
            job = ledger.claim(self.db, {"METHODS"})
            if generation == 1:
                ledger.fail(self.db, job, RuntimeError("probe unavailable"))
            else:
                with patch.object(methods.synthesis, "invent", return_value=[]):
                    result = methods.run("METHODS", job["number"], job["method"])
                    ledger.finish(self.db, job, result)
            self.assertIsNone(frontier.commission(self.db))
            with self.assertRaisesRegex(ValueError, "Retry pending"):
                frontier.commission(self.db, early=True)
            with self.db:
                self.db.execute("UPDATE trials SET finished=1 WHERE id=?", (job["id"],))
        self.assertTrue(frontier.commission(self.db))

    def test_overlap_freezes_scores_and_bounds_recipient_backlog(self):
        self.exhaust()
        ledger.control(self.db, {"slots": 4, "seconds": 30})
        ledger.control(self.db, {"lab": "LAB-001", "cap": 1, "paused": False})
        frontier.commission(self.db)
        first = ledger.claim(self.db, {"METHODS"})
        ledger.finish(self.db, first, methods.run("METHODS", first["number"], first["method"]))
        check = ledger.claim(self.db, {"LAB-001"})
        with self.assertRaisesRegex(ValueError, "recipient"):
            frontier.commission(self.db, early=True)
        self.assertEqual(frontier.commission(self.db), "METHODS-100002")
        self.assertIsNone(frontier.commission(self.db))
        second = ledger.claim(self.db, {"METHODS"})
        self.assertIsNone(frontier.commission(self.db))
        self.assertEqual(second["method"]["parents"][0]["wins"], 0)
        ledger.finish(self.db, second, methods.run("METHODS", second["number"], second["method"]))
        self.assertIn("LAB-001", frontier.report(self.db)["status"])
        self.assertIsNone(frontier.commission(self.db))
        ledger.finish(self.db, check, methods.run(check["lab"], check["number"], check["method"]))
        self.assertTrue(frontier.commission(self.db))
        # Later transfer outcomes and newly installed signatures cannot change
        # the parent ranking or probe set recorded at the time of commission.
        self.assertEqual(frontier.inputs(self.db, "METHODS", second["number"]), second["method"])
        director.replay(self.db, second["id"])
        director.replay(self.db, check["id"])

    def test_paused_or_blocked_queues_are_deferred_but_not_unbounded(self):
        self.exhaust()
        with self.db:
            for lab in ("LAB-001", "LAB-003"):
                ledger.propose(self.db, lab, 9, None, "deferred case", 1)
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='LAB-001'")
            self.db.execute("UPDATE labs SET blocked='offline' WHERE lab='LAB-003'")
        self.assertTrue(frontier.commission(self.db))
        first = ledger.claim(self.db, {"METHODS"})
        ledger.finish(self.db, first, methods.run("METHODS", first["number"], first["method"]))
        with patch.object(frontier, "HELD_LIMIT", 1):
            self.assertIsNone(frontier.commission(self.db))
        with self.db:
            self.db.execute("UPDATE labs SET paused=1 WHERE lab='FRA-01'")
        self.assertIsNone(frontier.commission(self.db))
        with self.db:
            self.db.execute("UPDATE labs SET paused=0 WHERE lab='FRA-01'")
        self.assertTrue(frontier.commission(self.db))
        self.assertIsNone(ledger.claim(self.db, {"LAB-001", "LAB-003"}))

    def test_parallel_search_once_every_builtin_protocol_has_evidence(self):
        self.exhaust()
        ledger.control(self.db, {"slots": 4, "seconds": 30})
        with self.db:
            for lab in ledger.LABS:
                for name in (lab, "INV-" + lab):
                    for step in range(15):
                        key = ledger.propose(self.db, name, research.sweep(4, step), None, "fixture", 1)
                        result = research.investigate(name, research.sweep(4, step))
                        self.db.execute("UPDATE trials SET state='done',finished=1,result=?,digest=? WHERE id=?",
                                        (research.dump(result), research.digest(result), key))
            ledger.propose(self.db, "LAB-001", 12, None, "untried parameter", 1)
            self.db.execute("UPDATE trials SET state='queued' WHERE lab='INV-LAB-003'")
        self.assertIsNone(frontier.commission(self.db))
        with self.db:
            self.db.execute("UPDATE trials SET state='done' WHERE lab='INV-LAB-003'")
            self.db.execute("UPDATE trials SET state='queued' WHERE id='FRA-01-00001'")
            self.db.execute("INSERT INTO labs(lab,cap) VALUES ('FIELD-ACCESS-STORAGE',4)")
            self.db.execute("""INSERT INTO trials(id,lab,number,state,finished)
                VALUES('FIELD-ACCESS-STORAGE-00024','FIELD-ACCESS-STORAGE',24,'done',1)""")
        self.assertFalse(frontier._saturated(self.db))
        with self.db:
            self.db.execute("UPDATE trials SET state='done' WHERE id='FRA-01-00001'")
        self.assertTrue(frontier.commission(self.db))
        job = ledger.claim(self.db, {"METHODS"})
        self.assertIsNotNone(ledger.claim(self.db, {"LAB-001"}))
        ledger.finish(self.db, job, methods.run("METHODS", job["number"], job["method"]))
        self.assertTrue(frontier.commission(self.db))

    def test_replay_gate_and_installation_are_atomic(self):
        frontier.commission(self.db, early=True)
        with self.assertRaises(ValueError):
            frontier.commission(self.db, early=True)
        job = ledger.claim(self.db, {"METHODS"})
        result = methods.run("METHODS", job["number"], job["method"])
        for key, value in (("program", ["eval"]), ("design", {}), ("decision", "declined")):
            with self.assertRaisesRegex(ValueError, "replay"):
                ledger.finish(self.db, job, dict(result, **{key: value}))
        with patch.object(ledger, "enqueue", side_effect=ValueError("interrupted")):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                ledger.finish(self.db, job, result)
        self.assertFalse(self.db.execute("SELECT 1 FROM method_probes").fetchone())
        self.assertEqual(self.db.execute("SELECT state FROM trials WHERE lab='METHODS'").fetchone()[0], "running")
        ledger.finish(self.db, job, result)
        with patch.object(methods, "engine", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "engine"):
                director.replay(self.db, job["id"])
        with self.db:
            self.db.execute("UPDATE trials SET digest='invalid' WHERE id=?", (job["id"],))
        with self.assertRaisesRegex(ValueError, "invalid method admission"):
            frontier.inputs(self.db, "FRA-01", 100001)
