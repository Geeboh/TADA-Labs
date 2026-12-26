"""Measured-layout comparisons in both the discovery library and trial reader."""
from html import unescape
import json
import re
import unittest

from athena import discoveries, documentation, editions, fieldwork, layout_graph, research


def record(lab, case=1976):
    result = fieldwork.run(lab, case)
    return dict(id=f"{lab}-{case:05d}", lab=lab, case=case, result=result, revision="f"*40,
                engine=fieldwork.engine(), review="accepted", digest=research.digest(result), parent=None)


class LayoutGraphTests(unittest.TestCase):
    def test_all_axes_and_values_match_measured_layouts(self):
        for lab, (a, b) in fieldwork.PAIRS.items():
            with self.subTest(lab=lab):
                row = record(lab)
                html = layout_graph.panel(row)
                self.assertNotIn("<select", html)
                self.assertIn("All measured values", html)
                data = json.loads(unescape(re.search('data-graph="([^"]+)"', html)[1]))
                self.assertEqual((data["x"], data["y"]), (layout_graph.LABELS[b], layout_graph.LABELS[a]))
                self.assertEqual(len(data["points"]), 9)
                for point, source in zip(data["points"], row["result"]["measurements"], strict=True):
                    self.assertEqual((point["x"], point["y"], point["n"]), (source[b], source[a], source["rows"]))
                    self.assertIn(source["fixture"], point["label"])
                i, j = data["pins"]
                first, second = data["points"][i], data["points"][j]
                self.assertEqual(first["s"], second["s"])
                if row["result"]["reversals"]:
                    self.assertLess(first["y"], second["y"])
                    self.assertGreater(first["x"], second["x"])

    def test_first_public_example_is_replayable_without_a_dropdown(self):
        row = record("FIELD-ACCESS-STORAGE")
        row["review"] = "pending"
        page = documentation.page(row["lab"], row["result"]["question"], row["id"])
        files = discoveries.build([row], public=True)
        for html in (files[page.split("#")[0]], discoveries.trial(row)):
            self.assertIn(b"data-graph=", html)
            self.assertNotIn(b"<select", html)
            self.assertIn(b"aria-pressed", html)
            self.assertIn(b"onmouseenter", html)
            self.assertIn(b"onfocus", html)
            self.assertIn(b"ResizeObserver", html)
            self.assertIn(b"Different inputs", html)
            self.assertNotIn(b"fetch(", html)
        self.assertIn(b"Preliminary", files["index.html"])
        self.assertEqual(json.loads(files["register.json"])["records"][0]["page"], page)

    def test_review_keeps_evidence_and_interactive_examples(self):
        rows = [record("FIELD-ACCESS-STORAGE", n) for n in (1976, 1977)]
        rows[0]["revision"] = None
        classic = documentation.build(rows, reviewed_only=True)
        files = dict(editions.emit(rows, reviewed=True))
        self.assertEqual(files["register.json"], classic["register.json"])
        name = next(k for k in files if k.startswith("q-"))
        self.assertEqual(files[name].count(b"data-graph="), 2)
        self.assertNotIn(b"<select", files[name])
        self.assertIn(b"Compare all", files[name])
        self.assertIn(b"Lab revision unrecorded", files[name])
        ids = re.findall(rb' id="([^"]+)"', files[name])
        self.assertEqual(len(ids), len(set(ids)))

    def test_rejects_untrusted_data_in_numeric_fields(self):
        row = record("FIELD-ACCESS-STORAGE")
        row["result"]["measurements"][0]["STORAGE"] = "42</script>"
        with self.assertRaises(ValueError):
            layout_graph.panel(row)
