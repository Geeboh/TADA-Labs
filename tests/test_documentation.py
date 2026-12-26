"""Offline render contract. No persistent research workspace required."""
from html.parser import HTMLParser
import json
import unittest

from athena.documentation import build, page


def record(case, review, outcome, **extra):
    return dict(id=f"demo-{case}", case=case, review=review, lab="LAB-001",
                revision="a"*40, digest="b"*64, engine="c"*64, parent=None, **extra,
                result=dict(question="Is it smaller?", finding="Compare both widths.",
                            outcome=outcome, boundary="A narrow block can expand.",
                            why="Each block has a header.", maths="Add payload and header.",
                            transfer="Count complete bytes.", recipient="FRA-01", next=[2, 4],
                            cases=[dict(label="Wide", before="40 B", after="35 B", interpretation="Saved 5 B"),
                                   dict(label="Narrow", before="10 B", after="11 B", interpretation="Lost 1 B")]))


class Inspect(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.links, self.ids = [], []
        self.feed(content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "href" in attrs:
            self.links.append(attrs["href"])
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if {"src", "srcset", "action"} & attrs.keys():
            raise AssertionError("non-portable resource")


class DocumentationTests(unittest.TestCase):
    def test_empty_and_invalid(self):
        self.assertEqual(set(build([])), {"index.html", "register.json"})
        self.assertIn(b"No trials", build([])["index.html"])
        with self.assertRaises(ValueError):
            build([record(1, "unrecognised", "Mixed")])
        trial = record(1, "pending", "Mixed")
        with self.assertRaises(ValueError):
            build([trial, trial])

    def test_review_preserves_negative_result_and_omits_unaccepted_lineage(self):
        approved = record(0, "accepted", "Negative", assigned=["demo-1", "demo-2"])
        approved["parent"] = "demo-2"
        internal = [approved, record(1, "pending", "Positive"), record(2, "rejected", "Positive")]
        files = build(internal, reviewed_only=True)
        rows = json.loads(files["register.json"])["records"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["result"]["outcome"], "Negative")
        self.assertEqual(rows[0]["assigned"], [])
        self.assertIsNone(rows[0]["parent"])
        self.assertNotIn(b"demo-1", b"".join(files.values()))
        self.assertNotIn(b"demo-2", b"".join(files.values()))
        self.assertEqual(approved["assigned"], ["demo-1", "demo-2"])

    def test_stable_grouping_links_and_controls(self):
        rows = [record(0, "accepted", "Negative", assigned=["demo-1"]),
                record(1, "pending", "Mixed", reason="Change the width."),
                record(2, "rejected", "Positive")]
        rows[1]["parent"] = "demo-0"
        rows[2]["result"]["question"] = "A second question?"
        files = build(rows)
        self.assertEqual(files, build(rows[::-1]))
        self.assertEqual(len(files), 4)
        for name, data in files.items():
            if name.endswith(".html"):
                page = Inspect(data)
                self.assertEqual(len(page.ids), len(set(page.ids)))
                self.assertIn(b"Content-Security-Policy", data)
                for url in page.links:
                    if url != "https://geeboh.github.io/TADA-Labs/":
                        path, _, anchor = url.partition("#")
                        self.assertIn(path, files)
                        if anchor:
                            self.assertIn(anchor, Inspect(files[path]).ids)
        for r in json.loads(files["register.json"])["records"]:
            path, anchor = r["page"].split("#")
            self.assertIn(anchor, Inspect(files[path]).ids)
            for text in (r["digest"], f"python3 -m athena replay {r['id']}", "Try another case",
                         "Lost 1 B", "FRA-01", "Compare all trials"):
                self.assertIn(text.encode(), files[path])

    def test_streaming_summary_excludes_full_vectors(self):
        row = record(5, "pending", "Negative", assigned=["future"])
        row["result"]["measurements"] = ["full ledger only"]
        files = build(iter([row]))
        link = page(row["lab"], row["result"]["question"], row["id"])
        summary = json.loads(files["register.json"])["records"][0]
        self.assertEqual(summary["page"], link)
        self.assertEqual(summary["result"]["recipient"], "FRA-01")
        self.assertNotIn("measurements", summary["result"])
        self.assertIn(b"future", files[link.split("#")[0]])

    def test_untrusted_text_stays_inert(self):
        attack = '</script><img src=x onerror="alert(1)">'
        r = record(1, "pending", "Mixed", review_note=attack)
        r["result"]["question"] = r["result"]["cases"][0]["interpretation"] = attack
        for path, data in build([r]).items():
            if path.endswith(".html"):
                Inspect(data)
                self.assertEqual(data.count(b"</script>"), 1)
                self.assertNotIn(b"<img", data)
