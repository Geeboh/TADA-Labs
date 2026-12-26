"""Public index, active-state transitions and publication boundary."""
from collections import Counter
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from library import build, pages, research


class ResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.settings = json.loads((build.ROOT/"library/research.json").read_bytes())
        cls.programmes = {p:(build.ROOT.parent/p/"ROADMAP.md").read_text(encoding="utf8")
                          for p in research.PROJECTS}
        cls.files = build.build()
        cls.book = {r["slug"]:r["question"] for r in json.loads(cls.files["catalog.json"])["records"]}

    def test_totals_and_navigation(self):
        index = json.loads(self.files["research.json"])
        rows = index["directions"]
        self.assertEqual(Counter(r["project"] for r in rows), {"FRA-01":26,"LAB-F01":48})
        self.assertEqual(index["counts"], dict(tested=57, underway=0, todo=17))
        self.assertEqual(Counter(r["level"] for r in rows), dict(Measured=8, Pilot=49, Open=17))
        self.assertEqual(len({r["id"] for r in rows}), 74)
        for status in research.STATUSES:
            self.assertIn(f'href="research.html#{status}"'.encode(), self.files["index.html"])
        for row in rows:
            self.assertIn(f'id="{row["id"]}"'.encode(), self.files["research.html"])
            for slug in row["related"]:
                self.assertIn(f'href="{slug}.html"'.encode(), self.files["research.html"])
                self.assertIn(slug+".html",self.files)
        self.assertNotIn(b"CHARTER.md", self.files["research.json"])

    def test_active_work_is_explicit_and_never_double_counted(self):
        index = research.compile_index(self.programmes, dict(self.settings,underway={
            "F01-A":"Testing a fixture", "F01-B":"Running a new pilot"}), self.book)
        self.assertEqual(index["counts"],dict(tested=56, underway=2, todo=16))
        self.assertEqual([r["level"] for r in index["directions"] if r["status"]=="underway"],
                         ["Open","Pilot"])
        for change in [dict(underway={"F01-A":" "}), dict(underway={"F01-XX":"Unknown"}),
                       dict(related={"half-byte":"FRA-01ZZ"}),dict(related={"unknown":"F01-B"})]:
            with self.assertRaises(ValueError):
                research.compile_index(self.programmes,dict(self.settings,**change),self.book)

    def test_incomplete_or_mislabelled_register_is_rejected(self):
        src=self.programmes["FRA-01"]
        for changed in [src.replace("FRA-01A","FRA-01B"),src.replace("FRA-01A","missing"),
                        src.replace("**Measured.**","**Guessed.**")]:
            with self.assertRaises(ValueError):
                list(research.register("FRA-01",changed))

    def test_publication_is_explicit(self):
        snapshot=pages.snapshot()
        expected={"index.html","catalog.json","research.html","research.json",".nojekyll"}
        expected.update(k+".html" for k in self.book)
        self.assertEqual(set(snapshot),expected)
        for name, raw in snapshot.items():
            self.assertEqual(Path(name).name,name)
            for private in (b".runtime/",b"file://",b"/workspace/",b"/home/",b"/code/",b"/tmp/"):
                self.assertNotIn(private,raw)
        with (patch.object(pages,"build",return_value={**self.files,"index.html":b"unreviewed"}),
              patch.object(pages,"write")):
            with self.assertRaisesRegex(ValueError,"reviewed"):
                pages.snapshot()

