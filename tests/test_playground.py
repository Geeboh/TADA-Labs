"""An example must let the reader compare measured cases without a server."""
from html.parser import HTMLParser
import json
import unittest

from athena import playground, research


class Options(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.cases = []
        self.tags = []
        self.selected = None
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        data = dict(attrs)
        if "data-comparison" in data:
            self.index = int(data["data-comparison"])
        if "data-cases" in data:
            self.cases = json.loads(data["data-cases"])
            self.selected = self.cases[self.index]


class PlaygroundTests(unittest.TestCase):
    def test_single_bit_has_both_states_and_exact_frames(self):
        result = research.investigate("FRA-01", 0)
        panel = playground.panel(dict(result=result))
        data = Options(panel)
        self.assertEqual(data.selected, data.cases[1])
        for case, row in zip(data.cases, result["measurements"], strict=True):
            self.assertEqual(case["costs"][0]["values"], [row["raw"], row["bytes"]])
        self.assertEqual(data.tags.count("button"), 2)
        self.assertNotIn("select", data.tags)
        self.assertIn("Try another case", panel)
        self.assertIn("picker.oninput", playground.SCRIPT)
        self.assertNotIn("script", data.tags)

    def test_slider_contains_each_adjacent_step_and_starts_at_largest_drop(self):
        result = research.investigate("LAB-001", research.sweep(16, 33))
        data = Options(playground.panel(dict(result=result)))
        self.assertIn("input", data.tags)
        self.assertIn("svg", data.tags)
        self.assertNotIn("select", data.tags)
        values = [row["bytes"] for row in result["measurements"]]
        pairs = [list(pair) for pair in zip(values, values[1:])]
        self.assertEqual([c["costs"][0]["values"] for c in data.cases[1:]], pairs)
        self.assertEqual(data.selected["costs"][0]["values"], max(pairs, key=lambda p: p[0]-p[1]))

    def test_row_boundary_never_invents_unmeasured_edits(self):
        result = research.investigate("INV-LAB-003", research.sweep(16, 33))
        data = Options(playground.panel(dict(result=result)))
        self.assertIn("svg", data.tags)
        self.assertNotIn("select", data.tags)
        sizes = {r["outliers"]: r["bytes"] for r in result["measurements"]}
        self.assertEqual([c["costs"][0]["values"] for c in data.cases],
                         [[sizes[0], sizes[k]] for k in sorted(sizes)])
        self.assertEqual(data.selected["costs"][0]["values"], [sizes[0], sizes[16]])
        panel = playground.panel(dict(result=result))
        self.assertEqual(panel.count('class="pg-point'), len(sizes))
        self.assertIn("Gaps mark untested counts.", panel)
        self.assertIn("M0.000,100.000 M23.438,", panel)
        self.assertIn("onpointermove", playground.SCRIPT)
        self.assertIn("onpointerdown", playground.SCRIPT)

    def test_constant_cost_has_a_visible_flat_line_and_distinct_ticks(self):
        result = research.investigate("LAB-001", research.sweep(4, 64))
        panel = playground.panel(dict(result=result))
        self.assertIn("Unchanged · 23 B", panel)
        self.assertIn('class="pg-top">24', panel)
        self.assertIn('class="pg-bottom">22', panel)
        self.assertIn("M0.000,50.000 L6.250,50.000", panel)
        self.assertNotIn("Largest drop", panel)

    def test_generated_rule_compares_with_best_measured_control(self):
        rows = [dict(label=label, raw=230, left=200, up=y, bytes=120)
                for label, y in (("Clean", 150), ("Noisy", 220))]
        data = Options(playground.panel(dict(lab="LAB-001", case=100001, result=dict(measurements=rows))))
        self.assertEqual([c["costs"][0]["values"] for c in data.cases], [[150, 120], [200, 120]])

    def test_summary_fallback_escapes_text_in_content_and_attributes(self):
        label = '"><img src=x onerror=alert(1)>'
        case = dict(label=label, before=label, after="measured", interpretation=label)
        panel = playground.panel(dict(result=dict(cases=[case, case])))
        self.assertNotIn("<img", panel)
        self.assertEqual(Options(panel).selected["note"], label)
        self.assertNotIn("innerHTML", playground.SCRIPT)
