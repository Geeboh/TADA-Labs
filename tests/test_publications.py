"""Exercise publication with synthetic SQLite ledgers and in-memory prior editions."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import frontier, ledger, methods, publications, research


def rows(files):
    return {r["id"]: r for r in json.loads(files["register.json"])["records"]}


def alter(files, identity, **changes):
    """Simulate a remote edit, even one that recomputes the public checksum."""
    register = json.loads(files["register.json"])
    row = next(r for r in register["records"] if r["id"] == identity)
    row.update(changes)
    row.pop("public_sha256")
    row["public_sha256"] = research.digest(row)
    return {**files, "register.json": (research.dump(register) + "\n").encode()}


class PublicationTests(unittest.TestCase):
    def database(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = self.enterContext(closing(ledger.initialize(base)))
        ledger.control(db, {"mode": "running"})
        with db:
            db.execute("UPDATE labs SET revision=?", ("a" * 40,))
        return db

    def complete(self, db, lab, review="accepted"):
        job = ledger.claim(db, {lab})
        case = job["number"]
        result = (methods.run(lab, case, job["method"]) if "method" in job
                  else research.investigate(lab, case))
        ledger.finish(db, job, result)
        with db:
            db.execute("""UPDATE trials SET review=?, review_note='PRIVATE reviewer',
                hypothesis='PRIVATE test', reason='PRIVATE reason', test='PRIVATE case'
                WHERE id=?""", (review, job["id"]))
        return job["id"]

    def test_founding_campaign_is_replayed_and_private_fields_never_enter_the_edition(self):
        first = publications.export(None, {})
        committed = json.loads(publications.SEED.read_bytes())["records"]
        self.assertEqual(len(rows(first)), 7)
        self.assertEqual({r["id"]: r["digest"] for r in committed},
                         {k: v["digest"] for k, v in rows(first).items()})
        self.assertIn(b"Accepted findings", first["index.html"])
        self.assertIn(b"Negative", first["index.html"])
        self.assertTrue(json.loads(first["register.json"])["reviewed_only"])
        for name in first:
            self.assertRegex(name, r"^(index\.html|register\.json|q-[0-9a-f]{20}\.html)$")
        for row in rows(first).values():
            self.assertFalse({"review_note", "hypothesis", "reason", "test"} & row.keys())
            self.assertEqual(row["review"], "accepted")
            self.assertEqual(row["assigned"], [])
            path, anchor = row["page"].split("#")
            self.assertIn(anchor.encode(), first[path])
        db = self.database()
        self.complete(db, "LAB-001")  # Same observation at a different revision.
        pending = self.complete(db, "LAB-003", "pending")
        rejected = self.complete(db, "FRA-01", "rejected")
        ledger.control(db, {"topic": "PRIVATE topic", "level": 3})
        self.assertEqual(publications.export(db, first), first)
        accepted = self.complete(db, "LAB-003")
        with db:
            db.execute("UPDATE trials SET revision='/PRIVATE/checkout' WHERE id=?", (accepted,))
        files = publications.export(db, first)
        self.assertEqual(set(rows(files)), {accepted} | set(rows(first)))
        for marker in ("PRIVATE", pending, rejected):
            self.assertNotIn(marker.encode(), b"".join(files.values()))

    def test_independent_installations_accumulate_and_never_copy_markup(self):
        one, two = self.database(), self.database()
        a, b = self.complete(one, "FRA-01"), self.complete(two, "LAB-003")
        first = publications.export(one, {})
        second = publications.export(two, first)
        self.assertEqual(set(rows(second)), set(rows(first)) | {a, b})
        self.assertEqual(publications.export(one, second), second)
        self.assertEqual(publications.export(None, second), second)
        injected = {name: data if name == "register.json" else b"<script>attack()</script>"
                    for name, data in second.items()}
        self.assertEqual(publications.export(one, injected), second)
        changed = dict(rows(second)[a]["result"], finding="<script>attack()</script>")
        for bad in (alter(second, a, result=changed), alter(second, a, review_note="private"),
                    alter(second, b, digest="0" * 64), alter(second, a, review="rejected"),
                    {"index.html": b"missing register"}, {"register.json": b"{}"}):
            with self.assertRaises(ValueError):
                publications.export(one, bad)

    def test_forged_accepted_evidence_blocks_publication_even_with_a_new_digest(self):
        db = self.database()
        key = self.complete(db, "LAB-003")
        result = dict(research.investigate("LAB-003", 0), finding="forged")
        with db:
            db.execute("UPDATE trials SET result=?, digest=? WHERE id=?",
                       (research.dump(result), research.digest(result), key))
        with self.assertRaisesRegex(ValueError, "replay"):
            publications.export(db, {})

    def test_accepted_negative_search_is_preserved_without_search_history(self):
        db = self.database()
        frontier.commission(db, early=True)
        with patch.object(methods.interventions, "design", return_value=None):
            search = self.complete(db, "METHODS")
            files = publications.export(db, {})
        self.assertEqual(files, publications.export(None, files))
        result = rows(files)[search]["result"]
        self.assertEqual(result["outcome"], "Negative")
        self.assertEqual(result["cases"][0]["after"], "Declined")
        self.assertNotIn("measurements", result)

    def test_generated_search_and_transfer_use_checked_formulas_only(self):
        db = self.database()
        frontier.commission(db, early=True)
        search = self.complete(db, "METHODS", "pending")
        # Recipient trials are queued alongside earlier work.
        with db:
            db.execute("UPDATE trials SET priority=50 WHERE number>?", (methods.OFFSET,))
        recipient = self.complete(db, "LAB-001")
        transfer = publications.export(db, {})
        self.assertNotIn(search.encode(), b"".join(transfer.values()))
        self.assertIn(recipient, rows(transfer))
        with db:
            db.execute("UPDATE trials SET review='accepted' WHERE id=?", (search,))
        both = publications.export(db, transfer)
        self.assertIn(search, rows(both))
        self.assertEqual(len(rows(both)[search]["result"]["cases"]), 2)
        self.assertEqual(publications.export(None, both), both)
        recipe = rows(both)[search]["recipe"]
        self.assertEqual(recipe, rows(both)[recipient]["recipe"])
        with self.assertRaises(ValueError):
            publications.export(None, alter(both, search, recipe=dict(recipe, program=["eval"])))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            publications.export(db, alter(both, search, digest="0" * 64))
        with db:
            db.execute("UPDATE method_rounds SET runtime='different'")
        with self.assertRaisesRegex(ValueError, "engine"):
            publications.export(db, both)
