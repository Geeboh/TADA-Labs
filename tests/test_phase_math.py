import copy
import unittest

from athena import phase_math as m


class PhaseMath(unittest.TestCase):
    def test_every_approved_mathematical_work_package(self):
        self.assertEqual(set(m.TOPICS),{f"{p}-{i:02d}" for p in ("CE","ER") for i in range(1,9)})
        self.assertEqual(set(m.TOPICS),set(m.CONTRACTS))
        for topic in m.TOPICS:
            with self.subTest(topic=topic):
                a,b=m.probe(topic,"A"),m.probe(topic,"B")
                self.assertEqual(a["protocol"],b["protocol"])
                self.assertEqual(a["source"],b["source"])
                self.assertEqual(a["output"],b["output"])
                self.assertTrue(a["checks"])
                self.assertTrue(b["checks"])
                metric=m.TOPICS[topic][2]
                self.assertGreater(a["cost"].get(metric,a["work"].get(metric)),
                                   b["cost"].get(metric,b["work"].get(metric)))
                for report in (a,b):
                    self.assertEqual(set(report["cost"]),set(m.COSTS))
                    self.assertIsNone(report["cost"]["Bio"])
                    self.assertIsNone(report["cost"]["E"])
                    self.assertEqual(set(report["work"]),{"compute","touched"})
                self.assertIn("limits",b["contract"])

    def test_ce05_counts_key_hashes_against_direct_reference(self):
        a,b=(m.probe("CE-05",arm) for arm in "AB")
        self.assertEqual(a["work"]["compute"],192)
        self.assertEqual(b["work"]["compute"],32)
        self.assertEqual(a["output"],b["output"])

    def test_affine_replacement_and_invalid_archive(self):
        frame=bytes([1,1,131,2,126,1,135])
        a,b=m.compiled_affine(frame)
        for x in range(-128,128):
            self.assertEqual(a*x+b,m.independent_affine(frame,x))
        for invalid in (bytes([2,1,131]),bytes([1,1]),bytes([1,255,0]),b""):
            with self.assertRaises(ValueError):
                m.compiled_affine(invalid)
            with self.assertRaises(ValueError):
                m.independent_affine(invalid,0)

    def test_erasure_witness_ambiguity_and_contradiction(self):
        # An unknown independent residue cannot be filled in by assumption.
        self.assertEqual(len(m.candidates(0,None,True,{"compute":0})),16)
        self.assertEqual(len(m.candidates(None,None,True,{"compute":0})),256)
        self.assertEqual(m.candidates(15,16,True,{"compute":0}),[])
        self.assertEqual(m.candidates(15,0,True,{"compute":0}),[255])
        with self.assertRaises(ValueError):
            m.candidates(-1,0,True,{"compute":0})

    def test_compressed_query_rejects_invalid_runs(self):
        for compressed in (False,True):
            with self.assertRaises(ValueError):
                m.rle_query([(1,-1)],compressed,{"touched":0})
            with self.assertRaises(ValueError):
                m.rle_query([(1,129)],compressed,{"touched":0})

    def test_unknown_arm_or_topic_rejected(self):
        for topic,arm in (("CE-01",""),("ER-01","AB"),("CE-99","A")):
            with self.assertRaises(ValueError):
                m.probe(topic,arm)
