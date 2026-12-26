"""A discovery is one replayable example. The complete trial edition stays separate."""
from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from athena import __main__ as cli
from athena import archive, director, documentation, editions, ledger, method_checks, methods
from athena import publications, research, workspace


def files(folder):
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def records(edition):
    return {r["id"]: r for r in json.loads(edition["register.json"])["records"]}


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.enterContext(closing(ledger.initialize(self.base)))
        ledger.control(self.db, {"mode": "running"})
        with self.db:
            self.db.execute("UPDATE labs SET revision=?", ("f"*40,))

    def complete(self, lab, case):
        with self.db:
            ledger.propose(self.db, lab, case, None, "PRIVATE", 90)
            self.db.execute("""UPDATE trials SET priority=90, reason='PRIVATE', hypothesis='PRIVATE',
                         test='PRIVATE', review_note='PRIVATE' WHERE lab=? AND number=?""", (lab, case))
        job = ledger.claim(self.db, {lab})
        self.assertEqual(job["number"], case)
        ledger.finish(self.db, job, research.investigate(lab, case))
        return job["id"]

    def command(self, *flags):
        with (patch.object(workspace, "home", return_value=self.base),
              patch("sys.argv", ["athena", "library", *flags]), redirect_stdout(StringIO()) as output):
            cli.main()
        return Path(output.getvalue().strip())

    def test_migrate_old_volumes_and_only_export_all_trials_on_request(self):
        featured = self.complete("FRA-01", 0)
        routine = self.complete("LAB-001", 1)
        library = self.base / "library"
        library.mkdir()
        with patch.object(editions, "LIMIT", 1):
            previous = dict(editions.emit(ledger.records(self.db)))
        for name, data in previous.items():
            (library / name).write_bytes(data)
        with self.assertRaises(ValueError):
            self.command("--check")
        self.assertEqual(files(library), previous)
        self.assertEqual(self.command(), library / "index.html")
        current = files(library)
        self.assertEqual(set(records(current)), {featured})
        self.assertNotIn(b"PRIVATE", b"".join(current.values()))
        retired = previous.keys() - current.keys()
        self.assertTrue(retired)
        for name in retired:
            copy, = self.base.glob(f"past-pages-*/{name}")
            self.assertEqual(copy.read_bytes(), previous[name])
        full = self.base / "trial-archive"
        self.assertFalse(full.exists())
        self.assertEqual(self.command("--all"), full / "index.html")
        exported = files(full)
        self.assertEqual(set(records(exported)), {featured, routine})
        self.assertIn(b"Trial archive", exported["index.html"])
        self.assertIn(b"Compare all trials", b"".join(exported.values()))
        self.assertNotIn(b"Compare all trials", b"".join(current.values()))
        self.assertEqual(self.command("--all", "--check"), full / "index.html")
        self.assertEqual(self.command("--check"), library / "index.html")
        self.assertEqual(files(library), current)

    def test_migration_refuses_unrelated_files_and_linked_volumes_before_replacement(self):
        library = director.render(self.base)
        self.complete("FRA-01", 0)
        unrelated = library / "notes.txt"
        unrelated.write_text("PRIVATE")
        before = files(library)
        with self.assertRaises(ValueError):
            director.render(self.base)
        self.assertEqual(files(library), before)
        target = unrelated.rename(self.base / "notes.txt")
        linked = library / ("q-" + "0"*20 + ".html")
        linked.symlink_to(target)
        with self.assertRaises(ValueError):
            director.render(self.base)
        self.assertTrue(linked.is_symlink())
        self.assertEqual(target.read_text(), "PRIVATE")
        self.assertEqual((library / "index.html").read_bytes(), before["index.html"])

    def test_check_rejects_missing_stale_or_linked_dashboard_selection_without_repairing_it(self):
        self.complete("FRA-01", 0)
        director.render(self.base)
        marker = self.base / "library.selection"
        saved = marker.rename(self.base / "original")
        with self.assertRaises(ValueError):
            director.render(self.base, check=True)
        self.assertFalse(marker.exists())
        marker.write_text("[]")
        with self.assertRaises(ValueError):
            director.render(self.base, check=True)
        self.assertEqual(marker.read_text(), "[]")
        marker.unlink()
        marker.symlink_to(saved)
        with self.assertRaises(ValueError):
            director.render(self.base, check=True)
        with self.assertRaises(ValueError):
            director.render(self.base)
        self.assertTrue(marker.is_symlink())

    def test_curated_render_reads_only_selected_evidence_and_archive_still_verifies_every_trial(self):
        selected = self.complete("LAB-001", 0)
        routine = self.complete("LAB-001", 1)
        full = director.render(self.base, curated=False)
        before = files(full)
        with self.db:
            self.db.execute("UPDATE trials SET digest='invalid' WHERE id=?", (routine,))
        self.assertEqual(set(records(files(director.render(self.base)))), {selected})
        with self.assertRaisesRegex(ValueError, "invalid evidence"):
            director.render(self.base, curated=False)
        self.assertEqual(files(full), before)

    def test_no_filler_and_one_representative_per_effect_even_across_labs(self):
        routine = self.complete("FRA-01", 4)
        self.assertEqual(records(files(director.render(self.base))), {})
        weak = self.complete("LAB-001", research.sweep(16, 1))
        strong = self.complete("LAB-001", research.sweep(8, 1))
        other = self.complete("LAB-003", 0)
        single = self.complete("FRA-01", 0)
        library = files(director.render(self.base))
        self.assertEqual(set(records(library)), {strong, single})
        self.assertEqual(library["index.html"].count(b'class="card"'), 2)
        self.assertEqual({r["id"] for r in archive.report(self.db, "")["results"]},
                         {routine, weak, strong, other, single})
        director.review(self.base, weak, "accepted", "PRIVATE review")
        updated = records(files(self.base / "library"))
        self.assertEqual(set(updated), {weak, single})
        self.assertEqual(updated[weak]["review"], "accepted")
        self.assertEqual(set(records(files(self.base / "reviewed"))), {weak})
        recent = {r["id"]: r["page"] for r in ledger.status(self.db, self.base)["recent"]}
        self.assertEqual(recent[weak], updated[weak]["page"])
        self.assertFalse(recent[strong])
        self.assertFalse(recent[routine])
        director.review(self.base, single, "rejected", "PRIVATE review")
        self.assertEqual(set(records(files(self.base / "library"))), {weak, other})
        self.assertEqual(archive.report(self.db, "review=rejected")["results"][0]["id"], single)

    def test_local_and_public_pages_share_stable_anchors_and_standalone_evidence(self):
        trial = self.complete("LAB-001", research.sweep(8, 1))
        evidence = director.replay(self.db, trial, allow_published=False)
        self.assertTrue(evidence["assigned"])
        link = documentation.page(evidence["lab"], evidence["result"]["question"], trial)
        path, anchor = link.split("#")
        local = files(director.render(self.base))
        public = publications.preliminary(self.db, set())
        for edition in (local, public):
            self.assertEqual(set(edition), {"index.html", "register.json", path})
            row = records(edition)[trial]
            self.assertEqual(row["page"], link)
            self.assertEqual(row["assigned"], [])
            self.assertNotIn("measurements", row["result"])
            self.assertNotIn(b"PRIVATE", b"".join(edition.values()))
            self.assertIn(f'href="{link}"'.encode(), edition["index.html"])
            page = edition[path].decode()
            self.assertEqual(page.count("<article "), 1)
            self.assertIn(f'id="{anchor}"', page)
            self.assertNotRegex(page, r"\b(?:src|srcset|action)=|<link\b|fetch\(|Compare all trials")
            for text in ("<style>", "<script>", "data-cases=", "Why it happens", "Why it matters",
                         evidence["result"]["boundary"], evidence["digest"], f"athena replay {trial}"):
                self.assertIn(text, page)
        self.assertIn(f'href="/archive?q={trial}"'.encode(), local[path])
        self.assertNotIn(b"/archive", b"".join(public.values()))
        director.review(self.base, trial, "accepted", "PRIVATE review")
        self.assertEqual(records(files(self.base / "library"))[trial]["page"], link)
        self.assertFalse(records(publications.preliminary(self.db, set())))

    def test_different_predictors_share_a_question_but_keep_distinct_pages_and_trial_anchors(self):
        lab = "LAB-001"
        paths, questions = set(), set()
        for generation, program in enumerate((["L", "U", "avg"], ["L", "U", "add", "D", "sub"]), 1):
            number = methods.OFFSET + generation
            trial = f"{lab}-{number:05d}"
            question = method_checks.investigate(lab, number, program, generation)["question"]
            questions.add(question)
            path, anchor = documentation.discovery_page(lab, question, trial).split("#")
            paths.add(path)
            self.assertEqual(anchor, documentation.page(lab, question, trial).split("#")[1])
        self.assertEqual(len(questions), 1)
        self.assertEqual(len(paths), 2)
