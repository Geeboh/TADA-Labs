"""Contract between the ledger's completion order, dashboard links and paged exports."""
from itertools import chain
import json
import re
import unittest

from athena import documentation, editions, science, web


def trials(n):
    sample = science.run("LAB-001", 0)
    for i in range(n):
        yield dict(id=f"case-{i}", lab="LAB-001", case=i, revision="a"*40, engine="b"*64,
                   review="accepted", digest="c"*64, parent=None, result=sample)


class EditionTests(unittest.TestCase):
    def test_small_build_is_identical(self):
        for n in (0, 1, 256):
            self.assertEqual(dict(editions.emit(trials(n))), documentation.build(trials(n)))
        with self.assertRaises(ValueError):
            editions.page("lab", "question", "trial", 0, 256)

    def test_streaming_links_and_summary(self):
        consumed = []

        def feed():
            for i, item in enumerate(trials(513)):
                consumed.append(i)
                if i % 3 == 2:
                    item["result"] = dict(item["result"], question="Second <question>?")
                if i == 512:
                    item["parent"] = "case-0"
                yield item

        output = editions.emit(feed())
        first = next(output)
        self.assertEqual(len(consumed), 257)
        files = dict(chain([first], output))
        self.assertEqual(list(files)[-2:], ["register.json", "index.html"])
        self.assertIn(b"513 trials across 2 questions", files["index.html"])
        self.assertIn(b"Second &lt;question&gt;?", files["index.html"])
        register = json.loads(files["register.json"])
        self.assertEqual(len(register["records"]), 513)
        self.assertTrue(register["summary"])
        for row in register["records"]:
            url = editions.page(row["lab"], row["result"]["question"], row["id"], row["case"]+1, 513)
            self.assertEqual(url, row["page"])
            self.assertNotIn("measurements", row["result"])
            self.assertNotIn("cases", row["result"])
            self.assertIn("recipient", row["result"])
            if row["case"] == 512:
                self.assertEqual(row["parent"], "case-0")
        for name, data in files.items():
            self.assertTrue(web.LIBRARY.fullmatch("/library/" + name))
            self.assertLessEqual(data.count(b"<article "), 256)
            for url in re.findall(rb'(?:href|data-page)="(q-[^"]+)"', data):
                path, _, anchor = url.partition(b"#")
                target = files[path.decode()]
                if anchor:
                    self.assertIn(b'id="' + anchor + b'"', target)

    def test_review_filter_precedes_partitioning(self):
        rows = list(trials(258))
        rows[0].update(id="hidden", review="pending")
        rows[1].update(parent="hidden")
        files = dict(editions.emit(rows, reviewed=True))
        self.assertEqual(len(json.loads(files["register.json"])["records"]), 257)
        self.assertNotIn(b'"hidden"', files["register.json"])
        rows[1]["review"] = "rejected"
        self.assertEqual(dict(editions.emit(rows, reviewed=True)), documentation.build(rows, reviewed_only=True, interactive=True))

    def test_rejects_duplicate_across_volumes(self):
        with self.assertRaisesRegex(ValueError, "duplicate trial"):
            dict(editions.emit(chain(trials(256), trials(1))))
