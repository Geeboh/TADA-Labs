"""Evidence-backed commissioning, routing, replay and selective documentation."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import briefing, director, exchange, fieldwork, history, ledger, research, workspace

FIELD = "FIELD-ACCESS-STORAGE"


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        ledger.control(self.db, {"topic": FIELD, "level": 3})

    def fixture(self, lab, step, review="pending", width=16):
        number = research.sweep(width, step)
        data = research.investigate(lab, number)
        with self.db:
            ledger.propose(self.db, lab, number, None, "historical measurement", 1)
            self.db.execute("""UPDATE trials SET state='done',revision='test',finished=rowid,review=?,
                        result=?,digest=? WHERE lab=? AND number=?""",
                       (review, research.dump(data), research.digest(data), lab, number))
        return f"{lab}-{number:05d}"

    def evidence(self):
        self.fixture("LAB-001", 31)
        self.fixture("FRA-01", 32)
        self.fixture("LAB-001", 33)

    def test_flags_and_sweeps_of_one_predictor_do_not_create_a_new_field(self):
        for step in range(3):
            self.fixture("LAB-001", step)
        self.fixture("INV-LAB-001", 4)
        self.fixture("LAB-003", 5, "rejected")
        self.assertIsNone(exchange.advance(self.db))
        self.assertFalse(exchange.report(self.db)["fields"])
        with self.assertRaises(ValueError):
            ledger.propose(self.db, FIELD, 55, None, "not commissioned", 1)
        with self.assertRaises(ValueError):
            workspace.branch_spec("FIELD-../../private")

    def test_incorporation_real_worker_replay_history_and_restarts(self):
        self.evidence()
        self.assertEqual(exchange.advance(self.db), FIELD)
        job = ledger.claim(self.db, {FIELD})
        with patch.object(workspace, "check_tree", return_value=job["revision"]):
            result = director.perform(self.base, job, research.engine())
        with self.assertRaises(ValueError):
            ledger.finish(self.db, job, dict(result, finding="unsupported"))
        ledger.finish(self.db, job, result)
        self.assertEqual(director.replay(self.db, job["id"])["engine"], fieldwork.engine())
        ledger.control(self.db, {"lab": FIELD, "cap": 2, "paused": True})
        with closing(ledger.initialize(self.base)) as restarted:
            self.assertIsNone(ledger.claim(restarted, {FIELD}))
            exchange.advance(restarted)
            state = next(r for r in ledger.status(restarted, self.base)["labs"] if r["lab"] == FIELD)
            self.assertEqual((state["done"], state["mode"], state["cap"]), (1, "paused", 2))
            self.assertEqual(state["branch"], "field/access-storage")
            report = history.report(restarted)
            self.assertEqual(sum(f["lab"] == FIELD for f in report["exchange"]["fields"]), 1)
            self.assertEqual(next(l for l in report["labs"] if l["lab"] == FIELD)["done"], 1)
            self.assertTrue(briefing.brief(restarted, FIELD)["labs"][FIELD]["incoming"])
            with patch.object(fieldwork, "engine", return_value="changed"):
                with self.assertRaisesRegex(ValueError, "field engine"):
                    exchange.check_runtime(restarted)

    def test_any_programme_can_receive_a_finding_but_only_compatible_labs_run_it(self):
        source = self.fixture("LAB-003", 19)
        ledger.control(self.db, {"lab": "FRA-01", "cap": 2, "paused": True})
        exchange.advance(self.db)
        for lab in ("METHODS", "LAB-005", "FRA-01", "LAB-001"):
            self.assertEqual(exchange.incoming(self.db, lab)[0]["id"], source)
        self.assertEqual(exchange.report(self.db)["checks"], 1)
        ledger.control(self.db, {"lab": "FRA-01", "cap": 2, "paused": False})
        exchange.advance(self.db)
        exchange.advance(self.db)
        self.assertEqual(exchange.report(self.db)["checks"], 2)
        self.assertEqual(exchange.report(self.db)["completed"], 0)
        with self.db:
            self.db.execute("UPDATE trials SET priority=20 WHERE parent=?", (source,))
        job = ledger.claim(self.db, {"FRA-01"})
        self.assertEqual(job["parent"], source)
        ledger.finish(self.db, job, research.investigate(job["lab"], job["number"]))
        self.assertEqual(exchange.report(self.db)["completed"], 1)
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (source,))
        self.assertNotIn(source, [s["id"] for s in exchange.incoming(self.db, "METHODS")])

    def test_curated_library_keeps_complete_ledger_without_publishing_every_case(self):
        self.evidence()
        exchange.advance(self.db)
        job = ledger.claim(self.db, {FIELD})
        ledger.finish(self.db, job, fieldwork.run(FIELD, job["number"]))
        library = director.render(self.base, curated=True)
        shortlist = json.loads((library / "register.json").read_text())["records"]
        self.assertIn(job["id"], [item["id"] for item in shortlist])
        all_trials = list(ledger.records(self.db))
        self.assertLess(len(shortlist), len(all_trials))
        director.render(self.base, curated=True, check=True)
        archive = director.render(self.base, curated=False)
        self.assertEqual(len(json.loads((archive / "register.json").read_text())["records"]), len(all_trials))
        self.assertNotEqual(library, archive)
        self.assertEqual(json.loads((library / "register.json").read_text())["records"], shortlist)
        self.assertTrue((self.base / "library.selection").exists())

    def test_pause_preserved_and_legacy_doctor_compatible(self):
        self.evidence()
        ledger.control(self.db, {"mode": "paused"})
        self.assertIsNone(exchange.advance(self.db))
        self.assertFalse(exchange.report(self.db)["fields"])
        with self.db:
            self.db.execute("DROP TABLE field_labs")
        exchange.check_runtime(self.db)
        self.assertEqual(len(list(ledger.records(self.db))), 3)
