"""A public trial may be interesting before its lab, or its review, finishes."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import bulletin, fieldwork, highlights, ledger, pages, publications, research, workspace


FIRST = "2026-12-27T00:00:00Z"
NEXT = "2026-12-27T00:15:00Z"
HOME = b'<p class="lede">FRA-01</p>'
PRIOR = {"index.html": HOME, "research.html": HOME}


def rows(files, prefix=pages.DRAFT):
    return {r["id"]: r for r in json.loads(files[prefix + "register.json"])["records"]}


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        ledger.control(self.db, {"topic": "PRIVATE topic", "level": 3})

    def complete(self):
        job = ledger.claim(self.db, {"FRA-01"})
        result = research.investigate(job["lab"], job["number"])
        ledger.finish(self.db, job, result)
        with self.db:
            self.db.execute("""UPDATE trials SET review_note='PRIVATE note', hypothesis='PRIVATE',
                      test='PRIVATE',reason='PRIVATE',revision='/PRIVATE/checkout' WHERE id=?""", (job["id"],))
        return job["id"]

    def test_interactive_pending_trial_while_lab_runs_then_promotion(self):
        trial = self.complete()
        busy = ledger.claim(self.db, {"FRA-01"})
        self.assertIn(trial, highlights.selected(self.db))
        initial = pages.edition(self.db, PRIOR, FIRST)
        self.assertEqual(set(rows(initial)), {trial})
        self.assertNotIn(trial, rows(initial, pages.REVIEW))
        item = rows(initial)[trial]
        self.assertEqual(item["review"], "pending")
        self.assertIsNone(item["parent"])
        self.assertNotIn("PRIVATE", str(initial))
        self.assertNotIn(busy["id"], str(initial))
        page = pages.DRAFT + item["page"].split("#")[0]
        for name in (page, pages.DRAFT + "index.html"):
            self.assertIn(publications.PRELIMINARY, initial[name])
            self.assertNotIn(b"Internal review", initial[name])
        self.assertIn(b"Try another case", initial[page])
        self.assertIn(b"picker.oninput", initial[page])
        self.assertIn(b"athena/preliminary/index.html", initial["research.html"])
        self.assertEqual(json.loads(initial["athena/activity.json"])["preliminary"], 1)
        self.assertEqual(pages.edition(self.db, initial, NEXT), initial)
        with self.db:
            self.db.execute("UPDATE trials SET review='accepted' WHERE id=?", (trial,))
        updated = pages.edition(self.db, initial, NEXT)
        self.assertEqual(rows(updated), {})
        self.assertNotIn(page, updated)
        self.assertIn(trial, rows(updated, pages.REVIEW))

    def test_selection_required_and_failed_replay_never_publishes(self):
        trial = self.complete()
        selected = self.enterContext(patch.object(highlights, "selected", return_value=[]))
        self.assertFalse(rows(pages.edition(self.db, PRIOR, FIRST)))
        selected.return_value = [trial]
        self.assertFalse(rows(publications.preliminary(self.db, {trial}), ""))
        result = dict(research.investigate("FRA-01", 0), finding="<script>PRIVATE</script>")
        with self.db:
            self.db.execute("UPDATE trials SET result=?, digest=? WHERE id=?",
                            (research.dump(result), research.digest(result), trial))
        files = pages.edition(self.db, PRIOR, FIRST)
        self.assertFalse(rows(files))
        self.assertNotIn("PRIVATE", str(files))

    def test_rejection_removes_only_the_owned_question_from_the_public_tip(self):
        trial = self.complete()
        initial = pages.edition(self.db, PRIOR, FIRST)
        key = pages.DRAFT + rows(initial)[trial]["page"].split("#")[0]
        with self.db:
            self.db.execute("UPDATE trials SET review='rejected' WHERE id=?", (trial,))
        updated = pages.edition(self.db, initial, NEXT)
        self.assertFalse(rows(updated))
        self.assertNotIn(key, updated)
        self.assertNotIn(trial, str(updated))
        self.assertEqual(initial[pages.REVIEW + "register.json"], updated[pages.REVIEW + "register.json"])
        path = self.base / key
        path.parent.mkdir(parents=True)
        path.write_bytes(initial[key])
        with self.assertRaises(ValueError):
            pages.commit(self.base, "base", {key: b"not a generated draft"}, {})
        self.assertTrue(path.exists())
        with (patch.object(pages, "guarded") as guard,
              patch.object(workspace, "git", side_effect=["head", "base", key, ""])):
            self.assertEqual(pages.commit(self.base, "base", {key: initial[key]}, {}), "head")
            self.assertFalse(path.exists())
            guard.assert_any_call(self.base, "add", "--", key)

    def test_field_results_replay_with_their_own_engine_and_use_public_labels(self):
        lab = "FIELD-ACCESS-STORAGE"
        case = research.sweep(16, 33)
        identity = f"{lab}-{case:05d}"
        result = fieldwork.run(lab, case)
        with self.db as db:
            db.execute("INSERT INTO labs(lab,cap) VALUES(?,2)", (lab,))
            db.execute("INSERT INTO field_labs(lab,runtime,opened,reason) VALUES(?,?,0,'PRIVATE')",
                       (lab, fieldwork.engine()))
            db.execute("""INSERT INTO trials(id,lab,number,state,digest,result,revision)
                       VALUES(?,?,?,'done',?,?,?)""",
                       (identity, lab, case, research.digest(result), research.dump(result), "f"*40))
            highlights.observe(db, identity, result)
        initial = pages.edition(self.db, PRIOR, FIRST)
        self.assertEqual(rows(initial)[identity]["engine"], fieldwork.engine())
        self.assertIn(bulletin.LABS[lab].encode(), initial["athena/index.html"])
        self.assertNotIn("PRIVATE", str(initial))
        with self.db:
            self.db.execute("UPDATE trials SET review='accepted' WHERE id=?", (identity,))
        accepted = publications.export(self.db, {})
        self.assertIn(identity, rows(accepted, ""))
        self.assertEqual(publications.export(None, accepted), accepted)
