import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from athena import next_phase as n, workspace as w
from athena.deep_dive import _save_json

class NextPhase(unittest.TestCase):
    def test_all_matched_pilots_and_tampering(self):
        for topic in n.TOPICS:
            with self.subTest(topic=topic):
                arms=[n.probe(topic,a) for a in "ABBA"]
                decision=n.compare(topic,arms)
                self.assertTrue(decision["supported"],decision)
                self.assertIn("E",decision["unknown"])
                self.assertIn("Bio",decision["unknown"])
                if topic=="exact-reuse":
                    self.assertEqual([a["work"]["compute"] for a in arms],[256,32,32,256])
                if topic=="applicability":
                    self.assertEqual([a["work"]["compute"] for a in arms],[128,8,8,128])
                bad=copy.deepcopy(arms)
                bad[1]["output"]="0"*64
                self.assertFalse(n.compare(topic,bad)["supported"])
                self.assertFalse(n.compare(topic,arms[:-1])["supported"])
                bad=copy.deepcopy(arms)
                bad[0]["checks"]=False
                self.assertFalse(n.compare(topic,bad)["supported"])
                bad=copy.deepcopy(arms)
                bad[1]["cost"]["M"]=float("nan")
                self.assertFalse(n.compare(topic,bad)["supported"])

    def test_schedule_and_transfer(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=w.private(base,"next-phase-research")
            self.assertEqual(n.due(base,1000),"exact-reuse")
            arms=[n.probe("exact-reuse",a) for a in "ABBA"]
            record=dict(id="study-1",topic="exact-reuse",time=1000,revision=w.ROOT.name,
                        arms=arms,decision=n.compare("exact-reuse",arms))
            _save_json(folder,"study-1.json",record)
            self.assertIsNone(n.due(base,1100))
            self.assertEqual(n.due(base,1301),"range-union")
            with patch.object(n.time,"time",return_value=1301):
                self.assertEqual(n.evidence(base)[0]["evidence_id"],"study-1")
            record["decision"]["gain"]=1
            _save_json(folder,"study-2.json",record)
            with patch.object(n.time,"time",return_value=1301):
                self.assertEqual(n.evidence(base),[])
            self.assertEqual([a["status"] for a in n.dashboard(base)["agenda"] if a["programme"]=="ASI"],
                             ["Awaiting branch","Awaiting branch"])

    def test_pin_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            with patch.object(n,"pin",return_value={"branch":"wrong","revision":"a"*40}):
                with self.assertRaises(ValueError):
                    n.checked_pin(base)

    def test_session_gate_and_priority(self):
        with patch.object(n.q,"live",return_value=False),patch.object(n,"due") as due:
            n.run(Path("/unused"),"session",None)
            due.assert_not_called()
