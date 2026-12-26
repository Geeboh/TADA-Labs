"""Offline selection, data separation and durable campaign checks."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fra01 import atlas, corpus, cycle, learn


class TestSearch(unittest.TestCase):
    def test_replay_every_attempt(self):
        trace = []
        result = learn.first(trace.append)
        expected = json.loads((cycle.DATA / "search.json").read_bytes())
        self.assertEqual(result, expected)
        self.assertEqual(len(trace), result["blocks"])
        self.assertEqual({row["case"] for row in trace}, set(corpus.samples("discovery")))
        for row in trace:
            self.assertEqual(tuple(t["id"] for t in row["trials"]), atlas.canonical_ids())
        self.assertEqual(result["ids"], [0, 1, 2, 3, 4, 5, 166])
        accepted, *rejected = result["attempts"]
        self.assertEqual((accepted["id"], accepted["decision"]), (166, "accept"))
        self.assertEqual(accepted["saved_bytes"], {"discovery": 4092, "validation": 3915})
        self.assertEqual(len(rejected), 7)
        for attempt in rejected:
            self.assertEqual(attempt["decision"], "reject_no_validation_gain")
            self.assertGreater(attempt["saved_bytes"]["discovery"], 0)
            self.assertEqual(attempt["saved_bytes"]["validation"], 0)
        self.assertEqual(result["final_bytes"], accepted["bytes"])

    def test_input_and_bank_limits(self):
        for invalid in ({}, {"a": b""}, {"a": bytes(learn.MAX_INPUT + 1)},
                        {str(i): b"ok" for i in range(learn.MAX_CASES + 1)}):
            with self.assertRaises(ValueError):
                learn.fit(invalid, {"v": b"v"})
        for invalid in ((), (1, 1), (2, 1), (False,), (241,),
                        atlas.canonical_ids()[:learn.MAX_BANK + 1]):
            with self.assertRaises(ValueError):
                learn.verify_bank(invalid)
        with self.assertRaisesRegex(ValueError, "identical content"):
            learn.fit({"a": b"same"}, {"renamed": b"same"})


class TestCycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=cycle.safe_directory(cycle.RUNTIME))
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        self.inbox = cycle.safe_directory(self.state / "inbox")
        self.events = []

    def process(self, **kwargs):
        return cycle.run(self.state, notify=self.events.append, **kwargs)

    def queue(self, name, a, b):
        directory = self.inbox / (name + ".ready")
        directory.mkdir()
        for role, data in (("discovery", a), ("validation", b)):
            path = directory / (role + ".bin")
            path.write_bytes(data)
            item = {"id": name + "-" + role, "path": path.name, "size": len(data),
                    "sha256": cycle.digest(data), "licence": "test", "provenance": "generated"}
            (directory / (role + ".json")).write_bytes(cycle.canonical(
                {"schema": corpus.MANIFEST, "files": [item]}))
        return directory

    def test_idle_poll_stop_resume(self):
        self.assertEqual(self.process()["reason"], "idle")
        marker = self.state / "STOP"
        with patch.object(cycle.time, "sleep", side_effect=lambda _: marker.touch()) as sleep:
            self.assertEqual(self.process(limit=None, poll=1)["reason"], "stopped")
            sleep.assert_called_once_with(1)
        self.assertEqual(self.process(generate=True)["processed"], 0)
        marker.unlink()
        self.assertEqual(self.process(generate=True)["processed"], 1)
        first = (self.state / "0001.json").read_bytes()
        stopped = self.process(generate=True, stopped=lambda: True)
        self.assertEqual((stopped["processed"], stopped["reason"]), (0, "stopped"))
        self.assertEqual(self.process(generate=True)["processed"], 1)
        self.assertEqual((self.state / "0001.json").read_bytes(), first)
        entries, ids, _ = cycle.history(self.state)
        self.assertEqual([r["job"] for r in entries], ["probe-000", "probe-001"])
        self.assertEqual(entries[0]["search"]["ids"], entries[1]["search"]["initial_ids"])
        self.assertEqual(tuple(entries[1]["search"]["ids"]), ids)
        self.assertEqual([e["seq"] for e in self.events], [1, 2])

    def test_bad_job_then_real_manifest_and_restart(self):
        folder = self.inbox / "a.ready"
        folder.mkdir()
        (folder / "discovery.json").write_bytes(b"{")
        a, b = cycle._generated(0)
        valid = self.queue("b", a["orbit-a"], b["orbit-b"])
        before = {p.name: p.read_bytes() for p in valid.iterdir()}
        outcome = self.process(limit=3)
        self.assertEqual((outcome["processed"], outcome["failed"], outcome["reason"]), (2, 1, "idle"))
        records, ids, _ = cycle.history(self.state)
        self.assertIn("error", records[0])
        self.assertNotIn("search", records[0])
        self.assertEqual(tuple(records[1]["search"]["initial_ids"]), cycle.frozen())
        self.assertIn(6, ids)
        self.assertEqual([x["phase"] for x in records[1]["audit"]], ["before"] * 4 + ["after"] * 4)
        self.assertEqual({p.name: p.read_bytes() for p in valid.iterdir()}, before)
        self.assertEqual(self.process()["processed"], 0)

    def test_holdouts_and_reassigned_inputs(self):
        self.queue("a", b"dev-1", b"val-1")
        self.queue("b", b"dev-1", b"val-1")
        self.queue("c", b"val-1", b"val-2")
        self.queue("d", b"dev-2", b"dev-1")
        self.queue("e", b"dev-2", corpus.samples("test")["height-grid"])
        self.queue("f", corpus.samples("validation")["descending"], b"val-2")
        self.assertEqual(self.process(limit=6)["failed"], 5)
        records, ids, _ = cycle.history(self.state)
        self.assertEqual(ids, cycle.frozen())
        self.assertEqual([row["error"] for row in records[1:]], [
            "duplicate development pair", "development split reassignment",
            "development split reassignment", "reserved evaluation content",
            "development split reassignment",
        ])
        for filename in ("calgary.json", "canterbury.json"):
            pins = json.loads((cycle.DATA / "manifests" / filename).read_bytes())
            self.assertTrue({entry["sha256"] for entry in pins["files"]} <= cycle._protected())

    def test_capacity_and_early_budget_rejection(self):
        self.queue("a", bytes(learn.MAX_INPUT + 1), b"v")
        with patch.object(cycle, "MAX_JOBS", 1):
            result = self.process(generate=True)
            self.assertEqual(result["failed"], 1)
            self.assertEqual(self.process(generate=True)["reason"], "capacity")
        record = cycle.history(self.state)[0][0]
        self.assertIn("budget", record["error"])
        self.assertEqual([e["kind"] for e in record["audit"]], ["manifest", "manifest"])
        with patch.object(learn, "MAX_BANK", len(cycle.frozen())):
            self.assertEqual(self.process(generate=True)["reason"], "capacity")
        for options in ({"limit": 0}, {"limit": 129}, {"poll": 0}, {"poll": 3601}):
            with self.assertRaises(ValueError):
                self.process(**options)

    def test_single_writer_and_output_boundary(self):
        with cycle._writer(self.state):
            with self.assertRaises(BlockingIOError):
                self.process()
        self.assertEqual(self.process()["reason"], "idle")
        link = self.state / "link"
        link.symlink_to(self.inbox)
        for path in (link, cycle.RUNTIME.parent, self.state / ".."):
            with self.assertRaises(ValueError):
                cycle.safe_directory(path)

    def test_interrupted_publication_and_corruption(self):
        self.queue("a", b"abc", b"xyz")
        with patch.object(cycle.os, "link", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                self.process()
        self.assertEqual(cycle.history(self.state)[0], [])
        self.assertEqual(self.events, [])
        self.assertEqual(self.process()["processed"], 1)
        path = self.state / "0001.json"
        saved = path.read_bytes()
        with self.assertRaises(FileExistsError):
            cycle.publish(path, b"conflict")
        self.assertEqual(path.read_bytes(), saved)
        envelope = json.loads(saved)
        envelope["record"]["job"] = "changed"
        path.write_bytes(cycle.canonical(envelope))
        with self.assertRaisesRegex(ValueError, "checkpoint chain mismatch"):
            self.process()
        self.assertFalse((self.state / "0002.json").exists())

    def test_nonregular_or_missing_checkpoint(self):
        path = self.state / "0001.json"
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, "regular"):
            cycle.history(self.state)
        path.unlink()
        (self.state / "0002.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "sequence"):
            cycle.history(self.state)
