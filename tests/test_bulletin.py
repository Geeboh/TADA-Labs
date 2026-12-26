"""Protect the boundary between ATHENA's private ledger and its public snapshot."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest

from athena import bulletin, ledger, methods


STAMP = "2026-12-27T12:34:56Z"


class BulletinTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(base)))

    def test_new_campaign_and_standalone_page(self):
        self.db.execute("PRAGMA query_only=ON")
        stats = bulletin.snapshot(self.db)
        self.assertEqual((stats["done"], stats["queued"]), (0, 6))
        self.assertEqual(set(stats["labs"]), set(ledger.LABS))
        page = bulletin.render(stats, STAMP, 7).decode()
        self.assertIn(f'<time datetime="{STAMP}">', page)
        self.assertIn("12:34:56 UTC", page)
        self.assertIn("7 reviewed trials", page)
        self.assertIn("synthetic", page)
        self.assertIn("Content-Security-Policy", page)
        for path in ("reviewed/index.html", "../index.html", "../research.html", "activity.json"):
            self.assertIn(f'href="{path}"', page)
        for token in ("<script", "src=", "/api/", "localhost", "http:", "https:"):
            self.assertNotIn(token, page)

    def test_only_public_labels_and_counts_leave_the_ledger(self):
        private = "PRIVATE<img src=x>"
        with self.db as db:
            db.execute("INSERT INTO interests VALUES(?,3)", (private,))
            db.execute("INSERT INTO events VALUES(0,?)", (private,))
            db.execute("INSERT INTO labs(lab) VALUES(?)", (private,))
            db.execute("INSERT INTO trials(lab) VALUES(?)", (private,))
            db.execute("UPDATE trials SET reason=?,error=?,review_note=?,result=?",
                       (private, private, private, json.dumps(dict(finding=private))))
            db.execute("UPDATE trials SET state='done' WHERE number=0")
            db.execute("UPDATE trials SET state='running' WHERE lab='FRA-01' AND number=1")
            db.execute("UPDATE trials SET state='failed' WHERE lab='LAB-003' AND number=1")
            db.execute("INSERT INTO trials(lab,state) VALUES('LAB-001',?)", (private,))
            for n, decision in enumerate(("admitted", "declined"), 1):
                db.execute("INSERT INTO trials(lab,number,state,result) VALUES('METHODS',?,'done',?)",
                           (methods.OFFSET+n, json.dumps(dict(decision=decision, reason=private))))
            db.execute("INSERT INTO trials(lab,number,state) VALUES('LAB-001',?,'done')", (methods.OFFSET+1,))
            db.execute("INSERT INTO trials(lab,state) VALUES('INV-LAB-001','queued')")
        stats = bulletin.snapshot(self.db)
        self.assertEqual(stats["methods"], dict(admitted=1, declined=1, trials=1))
        self.assertEqual(stats["labs"]["LAB-001"], dict(done=2, running=0, queued=1, failed=0))
        self.assertEqual((stats["done"], stats["running"], stats["queued"], stats["failed"]), (6, 1, 2, 1))
        self.assertNotIn("PRIVATE", json.dumps(stats))
        page = bulletin.render(stats, STAMP, 1).decode()
        self.assertNotIn("PRIVATE", page)
        self.assertIn("INV-LAB-001", page)
        self.assertIn("1 reviewed trial →", page)

    def test_refuse_non_utc_or_text_in_count_fields(self):
        stats = bulletin.snapshot(self.db)
        for stamp in ("2026-12-27T12:34:56+01:00", "2026-12-27", "<script>"):
            with self.assertRaises(ValueError):
                bulletin.render(stats, stamp, 0)
        with self.assertRaises(ValueError):
            bulletin.render(stats, STAMP, -1)
        stats["labs"]["FRA-01"]["queued"] = "<script>"
        with self.assertRaises(ValueError):
            bulletin.render(stats, STAMP, 0)
