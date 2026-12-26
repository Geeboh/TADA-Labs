"""Only measured, current evidence should become a rule on the local dashboard."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import director, exchange, fieldwork, ledger, research, rules


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})

    def record(self, result, review="pending", index=True):
        lab, number = result["lab"], result["case"]
        digest = research.digest(result)
        with self.db:
            identity = f"{lab}-{number:05d}"
            ledger.enqueue(self.db, lab, number, None, "private reason", 1, "private question", "test", 1)
            self.db.execute("""UPDATE trials SET state='done',digest=?,result=?,finished=rowid,
                               review=?,review_note='private note',revision='fixture' WHERE id=?""",
                            (digest, research.dump(result), review, identity))
            if index:
                rules.observe(self.db, identity, result, digest)
        return identity

    def groups(self):
        return {r["name"]: r["rules"] for r in rules.report(self.db, self.base)["groups"]}

    def test_live_trial_counts_review_and_withdrawal(self):
        self.assertEqual(list(self.groups()), ["Ordinary", "Notable", "Surprising", "Groundbreaking"])
        self.assertFalse(any(self.groups().values()))
        job = ledger.claim(self.db, {"FRA-01"})
        self.assertFalse(any(self.groups().values()))
        result = research.investigate(job["lab"], job["number"])
        ledger.finish(self.db, job, result)
        director.render(self.base, curated=True)
        card = self.groups()["Notable"][0]
        self.assertEqual(card["formula"], "C(0) < R ≤ C(1)")
        self.assertEqual(card["accepted"], 0)
        self.assertTrue(card["examples"][0]["page"].startswith("/library/q-"))
        self.assertIn("strip", card["implication"])
        director.review(self.base, job["id"], "rejected", "synthetic audit")
        self.assertFalse(any(self.groups().values()))

    def test_distinct_rule_observations_and_no_private_prose(self):
        for step in (32, 33):
            self.record(research.investigate("LAB-001", research.sweep(16, step)))
        self.db.execute("PRAGMA query_only=ON")
        groups = self.groups()
        self.assertNotIn("private", json.dumps(groups))
        self.assertEqual(len(groups["Ordinary"]), 1)
        self.assertEqual(groups["Ordinary"][0]["observations"], 2)
        self.assertEqual(groups["Notable"][0]["id"], "row")
        self.assertEqual(groups["Surprising"][0]["id"], "decrease")
        self.assertFalse(groups["Groundbreaking"])

    def test_layout_witness_and_tamper_removal(self):
        field = "FIELD-ACCESS-STORAGE"
        with self.db:
            self.db.execute("INSERT INTO labs(lab,cap) VALUES(?,2)", (field,))
        identity = self.record(fieldwork.run(field, research.sweep(17, 32)), "accepted")
        card = self.groups()["Surprising"][0]
        self.assertEqual(card["accepted"], 1)
        self.assertIn("A(x) < A(y)", card["formula"])
        self.assertIn("rows per frame", card["examples"][0]["measurement"])
        with self.db:
            self.db.execute("UPDATE trials SET digest='bad' WHERE id=?", (identity,))
            rules.backfill(self.db)
        self.assertFalse(any(self.groups().values()))

    def test_predictor_expression_and_independent_confirmation_gate(self):
        program = ["L", "U", "avg", "D", "max"]
        self.assertEqual(rules._predictor(program), "P = max(avg(L, U), D)")
        self.assertEqual(rules._predictor(["U", "U", "avg"]), "P = U")
        with self.assertRaises(ValueError):
            rules._predictor(["arbitrary"])
        data = dict(case=100001, program=program, question="Synthetic gate fixture",
                    measurements=[dict(raw=200, left=180, up=210, bytes=80)]*2)
        for lab in ledger.LABS:
            identity = self.record(dict(data, lab=lab), "accepted" if lab != "LAB-003" else "pending")
        self.assertFalse(self.groups()["Groundbreaking"])
        with self.db:
            self.db.execute("UPDATE trials SET review='accepted' WHERE id=?", (identity,))
        self.assertEqual(self.groups()["Groundbreaking"][0]["accepted"], 3)
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (identity,))
        self.assertFalse(self.groups()["Groundbreaking"])

    def test_legacy_index_is_bounded_and_idempotent(self):
        for step in range(65):
            self.record(research.investigate("LAB-001", research.sweep(2, step)), index=False)
        with closing(ledger.initialize(self.base)) as db:
            self.assertEqual(rules.report(db, self.base)["remaining"], 1)
        exchange.advance(self.db)
        self.assertEqual(rules.report(self.db, self.base)["remaining"], 0)
        self.assertEqual(self.groups()["Ordinary"][0]["observations"], 65)
        with closing(ledger.initialize(self.base)):
            self.assertEqual(self.groups()["Ordinary"][0]["observations"], 65)
