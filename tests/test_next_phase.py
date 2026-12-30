import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from athena import next_phase as n, workspace as w
from athena.deep_dive import _save_json

class NextPhase(unittest.TestCase):
    def test_all_matched_pilots_and_tampering(self):
        for topic in n.LEGACY_TOPICS:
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

    def test_extension_matrix_and_exact_replay_context(self):
        self.assertEqual({k for k in n.TOPICS if k.startswith("CE-")},{f"CE-{i:02}" for i in range(1,9)})
        self.assertEqual({k for k in n.TOPICS if k.startswith("ASI-")},{f"ASI-{i:02}" for i in range(1,9)})
        self.assertEqual({k for k in n.TOPICS if k.startswith("ER-")},{f"ER-{i:02}" for i in range(1,9)})
        # These original positive witnesses must still pass. Atlas comparisons
        # include deliberate falsifiers, tested separately with frozen outcomes.
        for topic in n.TOPICS.keys()-n.LEGACY_TOPICS.keys()-n.phase_atlas.TOPICS.keys()-n.phase_geometry.TOPICS.keys()-n.phase_reconstruction.TOPICS.keys():
            with self.subTest(topic=topic):
                arms=[n.probe(topic,a) for a in "ABBA"]
                decision=n.compare(topic,arms)
                self.assertTrue(decision.get("supported"),decision)
                row=dict(id="study-1",revision="a"*40,implementation_revision="b"*40,arms=arms)
                contract=n.phase_knowledge.applicability_contract(row,topic,decision,owner="fixture")
                context=n.phase_knowledge.replay_context(topic,arms[0],"b"*40,None)
                self.assertEqual(n.phase_knowledge.matching_leads([contract],context),[contract])
                context["implementation_revision"]="c"*40
                self.assertEqual(n.phase_knowledge.matching_leads([contract],context),[])
                altered=copy.deepcopy(arms)
                altered[0]["scope"]="changed"
                altered[0]["contract"]={"domain":"changed"}
                self.assertFalse(n.compare(topic,altered)["supported"])

    def test_schedule_and_transfer(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            folder=w.private(base,"next-phase-research")
            self.assertEqual(n.due(base,1000),"data-journal-isolation")
            arms=[n.probe("exact-reuse",a) for a in "ABBA"]
            record=dict(id="study-1",topic="exact-reuse",time=1000,revision=w.ROOT.name,
                        arms=arms,decision=n.compare("exact-reuse",arms))
            _save_json(folder,"study-1.json",record)
            self.assertIsNone(n.due(base,1100))
            self.assertEqual(n.due(base,1301),"data-journal-isolation")
            with patch.object(n.time,"time",return_value=1301):
                self.assertEqual(n.evidence(base)[0]["evidence_id"],"study-1")
            record["decision"]["gain"]=1
            _save_json(folder,"study-2.json",record)
            with patch.object(n.time,"time",return_value=1301):
                self.assertEqual(n.evidence(base),[])
            self.assertEqual([a["status"] for a in n.dashboard(base)["agenda"] if a["programme"]=="ASI"],
                             ["Awaiting branch"]*sum(v[0]=="ASI" for v in n.TOPICS.values()))

    def test_pin_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            with patch.object(n,"pin",return_value={"branch":"wrong","revision":"a"*40}):
                with self.assertRaises(ValueError):
                    n.checked_pin(base)

    def test_dashboard_uses_cached_background_pin_without_git(self):
        import time
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp); folder=w.private(base,"next-phase-research")
            pin={"branch":"research/lab-005","revision":"a"*40}
            _save_json(folder,"lab-005.json",pin)
            with patch.object(n,"checked_pin",side_effect=AssertionError("Git on dashboard")):
                self.assertEqual(n.dashboard(base)["lab_pins"]["LAB-005"]["status"],"Awaiting revalidation")
                snapshot={"LAB-005":dict(pin=pin,status="Pinned",time=time.time())}
                self.assertEqual(n.dashboard(base,snapshot)["lab_pins"]["LAB-005"]["status"],"Pinned")
                snapshot["LAB-005"]["time"]-=400
                self.assertEqual(n.dashboard(base,snapshot)["lab_pins"]["LAB-005"]["status"],"Awaiting revalidation")

    def test_session_gate_and_priority(self):
        with patch.object(n.q,"live",return_value=False),patch.object(n,"due") as due:
            n.run(Path("/unused"),"session",None)
            due.assert_not_called()
