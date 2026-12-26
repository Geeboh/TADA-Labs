from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from athena import briefing, ledger, research


class BriefingTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(base)))

    def trial(self, case, review="pending", lab="LAB-001"):
        result = research.investigate(lab, case)
        with self.db:
            ledger.propose(self.db, lab, case, None, "test", 1)
            self.db.execute("""UPDATE trials SET state='done',review=?,finished=rowid,
                result=?,digest=?,review_note='restricted note' WHERE lab=? AND number=?""",
                (review, research.dump(result), research.digest(result), lab, case))

    def test_recent_and_older_negative_checked_without_private_material(self):
        self.trial(16, "accepted")
        self.trial(2, "rejected")
        for i in (3, 5, 6, 7, 9):
            self.trial(i)
        rows = briefing.context(self.db, "LAB-001")
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["case"], 9)
        self.assertTrue(any(r["review"] == "accepted" and r["result"]["outcome"] == "Negative"
                            for r in rows))
        self.assertTrue(any(r["review"] == "rejected" for r in rows))
        self.assertNotIn("restricted note", json.dumps(rows))
        self.assertNotIn("measurements", json.dumps(rows))

    def test_lead_isolation_and_director_readonly(self):
        self.trial(3, lab="FRA-01")
        ledger.control(self.db, {"topic": "FRA-01", "level": 3})
        ledger.control(self.db, {"topic": "terrain", "level": 2})
        with self.db:
            self.db.execute("UPDATE labs SET blocked='private path' WHERE lab='LAB-001'")
            self.db.execute("""UPDATE trials SET state='failed',error='private error'
                             WHERE lab='LAB-001' AND number=0""")
        self.db.execute("PRAGMA query_only=ON")
        director = briefing.brief(self.db)
        self.assertEqual(len(director["interests"]), 2)
        self.assertTrue(director["labs"]["FRA-01"]["evidence"])
        lead = briefing.brief(self.db, "LAB-001")
        self.assertEqual(list(lead["labs"]), ["LAB-001"])
        self.assertEqual(lead["interests"], [{"topic": "terrain", "level": 2}])
        lab = lead["labs"]["LAB-001"]
        self.assertTrue(lab["blocked"])
        self.assertEqual(lab["recent_failures"], ["LAB-001-00000"])
        self.assertTrue(lab["open"][0]["hypothesis"])
        self.assertFalse(lab["evidence"])
        self.assertNotIn("private", json.dumps(lead))
        self.assertFalse(self.db.in_transaction)

    def test_invalid_scope_and_bad_evidence(self):
        with self.assertRaises(ValueError):
            briefing.brief(self.db, "unknown")
        self.trial(1)
        self.db.execute("UPDATE trials SET digest='bad' WHERE state='done'")
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            briefing.context(self.db, "LAB-001")
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(briefing.context(self.db, "FRA-01"), [])
