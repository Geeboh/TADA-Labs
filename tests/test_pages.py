"""Keep the private director independent of branch publication."""
from contextlib import closing, nullcontext
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import ledger, pages, workspace

FIRST = "2026-12-27T00:00:00Z"
SECOND = "2026-12-27T00:15:00Z"
HOME = b'<h1>FRA-01</h1><p class="lede">Public</p><form>Existing controls</form>'
INDEX = {"index.html": HOME, "research.html": HOME}


class PagesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.root)))

    def test_no_churn_update_once_and_preserve_both_existing_indexes(self):
        initial = pages.edition(self.db, INDEX, FIRST)
        self.assertTrue(all(pages.owned(k) for k in initial))
        self.assertEqual(initial, pages.edition(self.db, initial, SECOND))
        ledger.control(self.db, {"mode": "running"})
        job = ledger.claim(self.db, {"LAB-001"})
        updated = pages.edition(self.db, initial, SECOND)
        record = json.loads(updated["athena/activity.json"])
        self.assertEqual(record["updated"], SECOND)
        self.assertEqual(record["reviewed"], 7)
        self.assertEqual(record["activity"]["running"], 1)
        self.assertNotIn(job["reason"].encode(), updated["athena/index.html"])
        for key in INDEX:
            self.assertIn(b'athena/reviewed/index.html', updated[key])
            self.assertEqual(updated[key].count(pages.BEGIN), 1)
            self.assertEqual(updated[key].split(pages.BEGIN)[0] + updated[key].split(pages.END)[1], HOME)
        self.assertEqual(updated["athena/reviewed/register.json"], initial["athena/reviewed/register.json"])
        for source in (b"unknown layout", HOME + pages.BEGIN, HOME + pages.END, HOME + HOME):
            with self.assertRaises(ValueError):
                pages.link(source, SECOND, 7)

    def test_publication_cannot_stage_private_paths_or_follow_symlinks(self):
        for key in ("director.db", "athena/../index.html", "athena/reviewed/.git/config",
                    "athena/trees/LAB-001/report.html", ".github/workflows/file.yml"):
            with self.assertRaises(ValueError):
                pages.commit(self.root, "base", {}, {key: b"private"})
        (self.root / ".nojekyll").touch()
        (self.root / "athena").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            pages.read(self.root)

    def test_push_only_public_branch_without_force_and_never_cross_origin(self):
        good = "git@github.com:Geeboh/TADA-Labs.git"
        with patch.object(workspace, "git", side_effect=[good, good]):
            pages.destination(self.root)
        for bad in ("https://github.com/Other/TADA-Labs", good + "\n" + good, "file:///tmp/archive"):
            with patch.object(workspace, "git", side_effect=[good, bad]), self.assertRaises(ValueError):
                pages.destination(self.root)
        with (patch.object(pages, "destination"), patch.object(pages, "guarded") as guarded,
              patch.object(pages, "checkout", return_value=nullcontext(self.root)),
              patch.object(workspace, "git", return_value="base"),
              patch.object(pages, "read", return_value=INDEX),
              patch.object(pages, "commit", return_value="next")):
            self.assertEqual(pages.send(self.db, self.root), ("next", True))
            guarded.assert_called_with(self.root, "push", "--no-follow-tags", "origin", "next:refs/heads/gh-pages")

    def test_failure_waits_and_resumes_without_exposing_errors_or_changing_science(self):
        with patch.dict("os.environ", ATHENA_PAGES="off"):
            self.assertFalse(pages.due(self.db))
        with patch.dict("os.environ", ATHENA_PAGES="on"):
            self.assertTrue(pages.due(self.db))
            with patch.object(pages, "send", side_effect=RuntimeError("PRIVATE token")):
                self.assertFalse(pages.refresh(self.root))
            status = pages.status(self.db)
            self.assertNotIn("PRIVATE", str(ledger.status(self.db, self.root)))
            self.assertIn("deferred", status["status"])
            self.assertFalse(pages.due(self.db))
            with patch.object(pages.time, "time", return_value=status["checked"]+900):
                self.assertTrue(pages.due(self.db))
                with patch.object(pages, "send", return_value=("new", True)):
                    self.assertTrue(pages.refresh(self.root))
        self.assertEqual(pages.status(self.db)["revision"], "new")
        self.assertEqual(self.db.execute("SELECT count(*) FROM trials WHERE state='queued'").fetchone()[0], 6)

    def test_live_status_uses_directors_setting_across_shells(self):
        with patch.dict("os.environ", ATHENA_PAGES="off"), self.db:
            pages.record_session(self.db, True)
        with patch.dict("os.environ", ATHENA_PAGES="on"):
            with workspace.exclusive(self.root):
                self.assertFalse(pages.status(self.db, self.root)["enabled"])
                self.assertFalse(ledger.status(self.db, self.root)["publication"]["enabled"])
            self.assertTrue(pages.status(self.db, self.root)["enabled"])
