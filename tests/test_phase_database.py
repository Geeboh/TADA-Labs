import unittest
from athena import phase_database as d,phase_resources as r

class ResearchWitnessTests(unittest.TestCase):
    def test_crash_replay_each_candidate(self):
        for topic in d.TOPICS:
            with self.subTest(topic=topic):
                a,b=(d.probe(topic,arm) for arm in "AB")
                self.assertTrue(a["checks"] and b["checks"])
                self.assertEqual(a["output"],b["output"])
                self.assertLess(b["work"]["compute"],a["work"]["compute"])
                if topic=="data-journal-isolation":
                    self.assertEqual(a["recovery"]["denied_under_lock"],8)
                    self.assertEqual(b["recovery"]["published_under_lock"],8)
                    self.assertEqual(b["recovery"]["committed"],8)
                else:
                    self.assertEqual(b["recovery"]["committed"],25064)
                    self.assertTrue(b["recovery"]["uncommitted_tail_rejected"])

    def test_resource_studies(self):
        for topic,(_,_,metric,_) in r.TOPICS.items():
            a,b=(r.probe(topic,arm) for arm in "AB")
            self.assertTrue(a["checks"] and b["checks"])
            self.assertEqual(a["output"],b["output"])
            self.assertLess(b["work"][metric],a["work"][metric])
            self.assertIsNone(b["cost"]["E"])
