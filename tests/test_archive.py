"""The archive can answer one query without generating the discovery library."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import archive, ledger, research


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))

    def populate(self, count=60):
        records = []
        for case in range(10, 10 + count):
            lab = "LAB-001" if case % 2 else "FRA-01"
            result = dict(question="Which 1% case?" if case % 3 else "What did we observe?",
                          finding=f"Case {case} ended", outcome="Negative", lab=lab, case=case,
                          boundary="One synthetic comparison", why="Observed difference",
                          measurements=["private vector"])
            review = ("accepted", "pending", "rejected")[case % 3]
            records.append((f"{lab}-{case:05d}", lab, case, review, research.dump(result), research.digest(result)))
        with self.db:
            self.db.executemany("""INSERT INTO trials(id,lab,number,review,result,digest,state,finished,
                review_note,error,reason) VALUES(?,?,?,?,?,?,'done',100,'private note','private log','private reason')""",
                                records)
            # Exercise both the compact index and older trials awaiting historical backfill.
            self.db.execute("""INSERT INTO observed SELECT id,lab,number,json_extract(result,'$.question'),
                        'Negative',finished FROM trials WHERE state='done' AND number<40""")
        self.db.execute("PRAGMA query_only=ON")

    def test_empty_queue_and_malformed_filters(self):
        report = archive.report(self.db, "")
        self.assertEqual(report["count"], 0)
        self.assertEqual(report["results"], [])
        for query in ("q=a&q=b", "q=%00", "foo=b", "review=done", "q=" + "x"*161,
                      "page=-1", "page=not-a-number", "page=0", "q=%ff"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                archive.report(self.db, query)

    def test_only_requested_rows_are_loaded_and_output_excludes_internal_fields(self):
        self.populate(8185)
        with patch.object(archive, "_summary", wraps=archive._summary) as load:
            page = archive.report(self.db, "page=2")
            self.assertEqual(load.call_count, 25)
        self.assertEqual((page["count"], page["pages"], page["page"]), (8185, 328, 2))
        self.assertEqual(page["labs"], ["FRA-01", "LAB-001"])
        self.assertNotIn("private", json.dumps(page))
        self.assertFalse((self.base / "library").exists())
        last = archive.report(self.db, "page=9999")
        self.assertEqual((last["page"], len(last["results"])), (328, 10))
        first = archive.report(self.db, "")
        self.assertFalse({r["id"] for r in first["results"]} & {r["id"] for r in page["results"]})
        self.assertFalse(self.db.in_transaction)

    def test_search_id_question_literal_characters_and_combined_filters(self):
        self.populate()
        row, = archive.report(self.db, "q=fra-01-00012")["results"]
        self.assertEqual(row["finding"], "Case 12 ended")
        self.assertEqual(row["review"], "accepted")
        self.assertEqual(archive.report(self.db, "q=1%25")["count"], 40)
        self.assertEqual(archive.report(self.db, "q=WHAT&lab=LAB-001&review=accepted")["count"], 10)
        self.assertEqual(archive.report(self.db, "q=fra-01&review=rejected")["count"], 10)
        self.assertEqual(archive.report(self.db, "q=%27+OR+1%3D1")["count"], 0)

    def test_tampered_evidence_is_not_displayed(self):
        self.populate()
        self.db.execute("PRAGMA query_only=OFF")
        with self.db:
            self.db.execute("UPDATE trials SET digest='bad' WHERE number=10")
        with self.assertRaisesRegex(ValueError, "evidence mismatch"):
            archive.report(self.db, "q=FRA-01-00010")
