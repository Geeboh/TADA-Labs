"""Queue, applicability and dashboard contracts using disposable state."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from athena import next_phase as n, phase_atlas as atlas, phase_knowledge as knowledge, study_overview


class UroProtocol(unittest.TestCase):
    def test_all_registered_directions_have_bounded_identifiers(self):
        key = ("main","docs/URO-REGISTER.md")
        self.assertIn(key[1],knowledge._SOURCES["main"])
        ids = [f"URO-{i:02}" for i in range(1,141)]
        bad = ["URO-0","URO-00","URO-1","URO-001","URO-141","URO-02x"]
        table = "".join(f"| {k} | Test | Open | LAB-F01 | Test |\n" for k in ids+bad).encode()
        result = knowledge.inventory(None,captured=({key:dict(path=key[1])},{key:table}))
        rows = result["directions"]
        self.assertCountEqual([r["id"] for r in rows],ids)
        self.assertTrue(all(r["kind"] == "representation work package" for r in rows))

    def test_all_uro_comparisons_match_and_reject_relabelling(self):
        higher = {"URO-03","URO-27","URO-67","URO-124"}
        self.assertEqual(len(set(atlas.URO_IDS)),20)
        self.assertEqual(set(atlas.URO_IDS),{k for k in n.TOPICS if k.startswith("URO-")})
        for topic in atlas.URO_IDS:
            with self.subTest(topic=topic):
                arms = [n.probe(topic,a) for a in "ABBA"]
                decision = n.compare(topic,arms)
                self.assertIn("gain",decision)
                self.assertEqual(decision["supported"],topic not in higher)
                self.assertLess(len(json.dumps(arms).encode()),65536)
                self.assertIsNone(n.owner_lab(topic))
                for name in ("CE-01","BIT-02","URO-00"):
                    self.assertNotIn("gain", n.compare(name,arms))
                for key,value in (("profile",atlas.PROFILE),("topic","changed"),("details",{}),
                                  ("output","a"*64),("checks",False)):
                    changed = copy.deepcopy(arms)
                    changed[2][key] = value
                    self.assertNotIn("gain",n.compare(topic,changed))
                if topic in ("URO-13","URO-20"):
                    for item in arms:
                        item["work"]["unrecovered"] += 1
                    self.assertNotIn("gain",n.compare(topic,arms))

    def test_due_and_guarded_execution_with_private_records(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            start = time.time()-2000
            folder = n.w.private(base, "next-phase-research")
            for i, key in enumerate(("data-journal-isolation","data-batch-recovery","data-index-recovery","BIT-02","exact-reuse")):
                now = start + i*330
                self.assertEqual(n.due(base,now),key)
                row = dict(revision=n.w.ROOT.name, topic=key, time=now, arms=[], decision={})
                (folder/f"study-{i:019d}.json").write_text(json.dumps(row))
            self.assertEqual(n.due(base),"URO-01")
            with (patch.object(n.q,"live",return_value=True),
                  patch.object(n.memory_research,"resources"),
                  n.w.exclusive(base,"next-phase-research"),
                  n.w.exclusive(base,"qualification-study") as lock):
                n.run(base,"session",lock)
            report = n.history(base)[0]
            self.assertEqual(report["topic"],"URO-01")
            self.assertTrue(report["decision"]["supported"])
            self.assertIsNone(n.due(base))
            self.assertEqual(n.due(base,time.time()+301),"range-union")
            snap = study_overview.overview(base)
            rows = {r["topic"]:r for r in snap["atlas"]}
            self.assertEqual(rows["URO-01"]["status"],"Lower")
            self.assertEqual(rows["URO-26"]["status"],"Queued")
            self.assertEqual(n.evidence(base)[0]["topic"],"URO-01")
            report["implementation_revision"] = "different"
            with patch.object(n,"history",return_value=[report]):
                self.assertFalse(n.evidence(base))
                first = next(r for r in study_overview.overview(base)["atlas"] if r["topic"]=="URO-01")
                self.assertNotIn("values",first)
