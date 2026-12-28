"""Read-only director summary tests, using disposable private state."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from athena import next_phase as n, study_overview as view


class StudyOverviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base/"next-phase-research"
        self.now = 1800000000.5
        self.enterContext(patch.object(view.time, "time", return_value=self.now))
        self.resources = self.enterContext(patch.object(n.memory_research, "resources"))
        self.dashboard, self.evidence = n.dashboard, n.evidence
        for obj, name in [(n.w, "git"), (n.w, "exclusive"), (n, "dashboard"), (n, "evidence")]:
            self.enterContext(patch.object(obj, name, side_effect=AssertionError(name)))

    def save(self, name, row):
        self.folder.mkdir(exist_ok=True)
        (self.folder/name).write_text(json.dumps(row))

    def record(self, topic, age, *, revision=None, arms=None, mismatch=False):
        arms = arms or []
        row = dict(topic=topic, revision=revision or n.w.ROOT.name, time=self.now-age,
                   arms=arms, decision=n.compare(topic, arms))
        if mismatch:
            row["decision"]["reason"] = "sensitive local diagnostic"
        self.save(f'study-{int(row["time"]*1000)}.json', row)

    def test_empty_overview_is_read_only_and_reports_resource_gates(self):
        for failure, text in [(None, ""), (RuntimeError("Insufficient scratch space"), "576 MiB"),
                              (RuntimeError("Insufficient known memory headroom"), "832 MiB"),
                              (OSError("/private/path"), "unavailable")]:
            self.resources.side_effect = failure
            snap = view.overview(self.base)
            self.assertEqual(snap["next_topic"], "data-journal-isolation")
            self.assertEqual(snap["next_title"], n.TOPICS[snap["next_topic"]][1])
            self.assertEqual(snap["wait_seconds"], 0)
            self.assertEqual(len(snap["atlas"]), 40)
            self.assertTrue(all(r["status"] == "Queued" for r in snap["atlas"]))
            self.assertEqual(snap["latest"], {})
            self.assertIn(text, snap["deferred"])
            self.assertNotIn("/private/path", json.dumps(snap))
        self.assertEqual(list(self.base.iterdir()), [])

    def test_current_revision_only_without_global_delay_and_daily_repeat(self):
        self.record("BIT-02", 1.1, revision="other")
        self.record("data-index-recovery", 316)
        self.record("data-batch-recovery", 617)
        self.record("data-journal-isolation", 918)
        snap = view.overview(self.base)
        self.assertEqual(snap["next_topic"], "BIT-02")
        self.assertEqual(snap["wait_seconds"], 0)
        self.assertEqual(snap["latest"], {"topic":"data-index-recovery", "time":self.now-316})
        self.assertEqual(snap["atlas"][0]["status"], "Queued")
        self.resources.assert_called_once()
        # Unavailable branch work has no effect on the first daily repeat.
        for index, topic in enumerate(n.TOPICS):
            if not n.owner_lab(topic):
                self.record(topic, 1000+index)
        snap = view.overview(self.base)
        delay = snap["wait_seconds"]
        self.assertGreater(delay, 300)
        self.assertIsNone(n.due(self.base, self.now+delay-1))
        self.assertEqual(snap["next_topic"], n.due(self.base, self.now+delay))
        self.assertIsNotNone(snap["next_topic"])

    def test_real_matched_reports_omissions_and_tampering(self):
        topics = ("NUM-01", "NUM-02", "BIT-11", "NUM-03")
        for i, topic in enumerate(topics):
            self.record(topic, 301+i, arms=[n.probe(topic, arm) for arm in "ABBA"],
                        mismatch=topic=="NUM-03")
        self.record("BIT-02", 501, arms=[None])
        arms = [n.probe("CON-05", arm) for arm in "ABBA"]
        self.save("study-0.json", dict(topic="CON-05", time=self.now-601, revision=n.w.ROOT.name,
                                      implementation_revision="other", arms=arms, decision=n.compare("CON-05", arms)))
        snap = view.overview(self.base)
        self.assertNotIn("sensitive", json.dumps(snap))
        rows = {r["topic"]: r for r in snap["atlas"]}
        self.assertEqual([rows[t]["status"] for t in topics[:3]], ["Higher", "Equal", "Lower"])
        self.assertEqual(rows["BIT-11"]["values"], [1884, 1840])
        for topic in ("NUM-03", "BIT-02", "CON-05"):
            self.assertEqual(rows[topic]["status"], "Incomplete or inconsistent")
            self.assertNotIn("values", rows[topic])

    def test_progress_must_be_fresh_and_in_current_session(self):
        good = dict(topic="BIT-02", time=self.now-1, step=2, total=4)
        self.save("progress.json", good)
        self.assertFalse(view.overview(self.base)["progress"])
        marker = self.base/"dashboard.session"
        marker.write_text("private")
        os.utime(marker, (self.now-60,)*2)
        self.assertEqual(view.overview(self.base)["progress"], good)
        for wrong in (dict(step=True), dict(total=3), dict(topic=[]), dict(time=self.now+1),
                      dict(time=self.now-75), dict(time=self.now-121), dict(revision="other")):
            self.save("progress.json", good | wrong)
            self.assertFalse(view.overview(self.base)["progress"])
        self.save("progress.json", good)
        self.record("BIT-02", .5)
        self.assertFalse(view.overview(self.base)["progress"])

    def test_both_dashboards_reject_invalid_comparisons_and_keep_good_rows(self):
        from athena import research_department
        valid = [n.probe("BIT-11", arm) for arm in "ABBA"]
        rejected = [n.probe("CON-05", arm) for arm in "ABBA"]
        self.record("BIT-11", 100, arms=valid)
        self.record("BIT-02", 110, arms=[None])
        self.save("study-0.json", dict(id="study-0", topic="CON-05", time=self.now-120,
            arms=rejected, decision=n.compare("CON-05", rejected),
            revision=n.w.ROOT.name, implementation_revision="wrong"))
        snap = view.overview(self.base)
        with patch.object(n, "dashboard", new=self.dashboard), patch.object(n, "evidence", new=self.evidence):
            detail = research_department.dashboard(self.base)["next_phase"]
        self.assertEqual([r for r in detail["agenda"] if r.get("atlas")], snap["atlas"])
        rows = {r["topic"]:r for r in detail["studies"]}
        self.assertEqual(rows["BIT-11"]["arms"], valid)
        for topic in ("BIT-02","CON-05"):
            self.assertEqual(rows[topic]["arms"], [])
            self.assertNotIn("gain", rows[topic]["decision"])
        self.assertFalse(any(t["topic"] == "CON-05" for t in detail["transfers"]))
        self.assertEqual(n.history(self.base)[1]["arms"], [None])

    def test_malformed_or_linked_state_never_triggers_a_probe(self):
        self.folder.symlink_to(self.base, target_is_directory=True)
        self.assertIn("unavailable", view.overview(self.base)["deferred"])
        self.folder.unlink()
        self.record("BIT-02", -1000)
        self.assertTrue(view.detailed(self.base)["unavailable"])
        snap = view.overview(self.base)
        self.assertEqual(snap["next_topic"], None)
        self.assertIn("unavailable", snap["deferred"])
        self.resources.assert_not_called()
