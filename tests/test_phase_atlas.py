"""Exercise the real scheduler, rejection paths and every structural outcome."""
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

from athena import atlas_composition as layers, atlas_radix, atlas_replay, next_phase as n
from athena import phase_atlas as atlas, phase_knowledge as knowledge


class RepresentationStudies(unittest.TestCase):
    def test_all_decisions_and_applicability(self):
        lower = {"BIT-02","BIT-03","BIT-06","BIT-11","BIT-13","CON-05","CON-08","CON-12",
                 "RAD-03","RAD-09","RAD-14"}
        equal = {"NUM-02","NUM-03"}
        higher = {"RAD-01","RAD-02","RAD-08","NUM-01","BIT-04","CON-02","CON-09"}
        self.assertEqual(set(atlas.ORIGINAL_IDS),lower | higher | equal)
        self.assertEqual(atlas.TOPICS.keys(),atlas.CONTRACTS.keys())
        for topic in atlas.ORIGINAL_IDS:
            with self.subTest(topic=topic):
                arms = [n.probe(topic, arm) for arm in "ABBA"]
                d = n.compare(topic, arms)
                self.assertEqual(d["supported"], topic in lower)
                self.assertEqual(d["gain"]==0,topic in equal)
                self.assertEqual(d["gain"]<0,topic in higher)
                for a in arms:
                    self.assertLess(len(json.dumps(a).encode()),65536)
                    self.assertTrue(a["checks"])
                    for metric in ("E","Bio","R"):
                        self.assertIsNone(a["cost"][metric])
                row = dict(id="study-1",revision="a"*40,arms=arms)
                if topic in lower:
                    contract = knowledge.applicability_contract(row,topic,d,owner="test")
                    self.assertFalse(contract["production_admitted"])
                    context = knowledge.replay_context(topic,arms[0],"a"*40)
                    self.assertEqual(knowledge.matching_leads([contract],context),[contract])
                else:
                    with self.assertRaises(ValueError):
                        knowledge.applicability_contract(row,topic,d,owner="test")
                bad = copy.deepcopy(arms)
                bad[1]["contract"]["semantics"] = "weaker"
                self.assertNotIn("gain",n.compare(topic,bad))
                bad = copy.deepcopy(arms)
                bad[2]["details"]["unrepeated"] = 1
                self.assertNotIn("gain",n.compare(topic,bad))
                self.assertNotIn("gain",n.compare("CE-02",arms))
                self.assertNotIn("gain",n.compare(topic,arms[:3]))

    def test_deferred_resource_gate_then_scheduled_probes_and_dashboard(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            stamp = time.time()
            attempts = [dict(time=stamp-301, topic=k, revision=n.w.ROOT.name) for k in n.phase_database.TOPICS]
            with (patch.object(n,"history",return_value=attempts),
                  patch.object(n.q,"live",return_value=True),
                  patch.object(n.memory_research,"resources",side_effect=RuntimeError("headroom"))):
                self.assertEqual(n.due(base),"BIT-02")
                with self.assertRaisesRegex(RuntimeError,"headroom"):
                    n.run(base,"session",None)
            self.assertFalse(n.history(base))
            # Only session and hardware availability are simulated. Run the
            # four actual guarded subprocesses and persist to a private tree.
            with (patch.object(n.q,"live",return_value=True),
                  patch.object(n.memory_research,"resources"),
                  patch.object(n,"due",return_value="BIT-02"),
                  n.w.exclusive(base,"qualification-study") as lock):
                n.run(base,"session",lock)
            row, = n.history(base)
            self.assertTrue(row["decision"]["supported"],row["decision"])
            self.assertEqual(row["implementation_revision"],n.w.ROOT.name)
            self.assertIsNone(n.due(base))
            status = {x["topic"]:x for x in n.dashboard(base)["agenda"] if x.get("atlas")}
            self.assertEqual(status.keys(),atlas.TOPICS.keys())
            self.assertEqual(status["BIT-02"]["values"],[4523,3469])
            self.assertEqual(status["RAD-01"]["status"],"Queued")
            self.assertEqual(n.evidence(base)[0]["topic"],"BIT-02")
            row["revision"] = "old"
            with patch.object(n,"history",return_value=[row]):
                self.assertFalse(n.evidence(base))
                self.assertEqual(next(x for x in n.dashboard(base)["agenda"] if x["topic"]=="BIT-02")["status"],"Queued")

    def test_controls_and_corruption(self):
        b = layers.evaluate("BIT-06","B")["details"]
        self.assertEqual(b["shuffled"]["mode_counts"],[0,0,127,0])
        self.assertEqual(b["periodic"]["mode_counts"],[0,127,0,0])
        for values in ([2,3,1,3]*64, list(range(-128,128))):
            body = atlas_radix._alphabet(values)
            valid = zlib.compress(body,9)
            self.assertEqual(layers._decode(atlas_radix._frame(4,3,256,valid)),values)
            for broken in (valid[:-1],valid+b"x",zlib.compress(bytes(514)),b"!"):
                with self.assertRaises(ValueError):
                    layers._decode(atlas_radix._frame(4,3,256,broken))

    def test_offline_guard_inherits_qualification_lock(self):
        with tempfile.TemporaryFile() as lock, patch.object(atlas_replay.subprocess,"Popen") as run:
            guard = run.return_value.__enter__.return_value
            guard.communicate.return_value = (b"",None)
            guard.returncode = 1
            with self.assertRaisesRegex(RuntimeError,"BIT-11 arm A failed"):
                atlas_replay.measure("BIT-11",lock)
            self.assertTrue(run.call_args.kwargs["start_new_session"])
            self.assertEqual(run.call_args.kwargs["pass_fds"],(lock.fileno(),))
            guard.communicate.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                atlas_replay.measure("BIT-11",lock)
            guard.kill.assert_not_called()

    def test_inventory_and_changed_source_fail_closed(self):
        key = ("main","docs/ATHENA-REPRESENTATION.md")
        ids = [f"{family}-{i:02}" for family in ("BIT","RAD","NUM","CON")
               for i in range(1,17 if family=="CON" else 16)]
        table = ("".join(f"| {k} | Title | Open |\n" for k in ids)+"| CON-17 | invalid |\n").encode()
        records = knowledge.inventory(None,captured=({key:dict(path=key[1])},{key:table}))["directions"]
        self.assertEqual({r["id"] for r in records},set(ids))
        self.assertTrue(all(r["kind"]=="representation work package" for r in records))
        with patch.object(atlas_replay,"sources",side_effect=[{},{"changed":1}]):
            with self.assertRaisesRegex(RuntimeError,"Source changed"):
                atlas_replay.replay([],None)
