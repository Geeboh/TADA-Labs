import unittest
from math import comb

from athena import atlas_algebra as a


class AlgebraTests(unittest.TestCase):
    def test_independent_rank_and_invalid_words(self):
        for k in range(9):
            words = [i for i in range(256) if i.bit_count()==k]
            for i,word in enumerate(words):
                self.assertEqual(a.rank_mask(word), (k,i))
                self.assertEqual(a.unrank_mask(k,i), word)
            with self.assertRaises(ValueError):
                a.unrank_mask(k,comb(8,k))
        for k,r in ((9,0),(-1,0),(4,-1),(False,1)):
            with self.assertRaises(ValueError):
                a.unrank_mask(k,r)
        self.assertEqual(a.masks(True)["Bs"],315)

    def test_boundary_and_backfire(self):
        baseline = a.detection(False)["details"]["by_weight"]
        candidate = a.detection(True)["details"]["by_weight"]
        for k in (1,2,3):
            self.assertEqual(candidate[str(k)]["flagged"],13*comb(8,k))
        self.assertEqual(baseline["1"]["flagged"],60)
        self.assertGreater(baseline["4"]["flagged"],candidate["4"]["flagged"])
        self.assertEqual(len(a.holes(True)),13)

    def test_gaussian_fraction_and_valuation_order(self):
        r = a.imaginary(True)
        self.assertEqual(r["Bs"],320)
        self.assertEqual(set(r["output"]),{(x,y) for x in range(-12,4) for y in range(-12,4)})
        self.assertEqual(r["details"]["odd_imaginary"],128)
        low = a.pages(True)
        high = a.pages(False)
        self.assertEqual(low["details"],{"prefix":1248,"residue":288})
        self.assertEqual(low["touched"],high["touched"])
        self.assertEqual(low["output"],high["output"])
        for x in range(256):
            self.assertEqual(a.reverse_key(a.reverse_key(x)),x)

    def test_tangents_do_not_interpolate_finite_steps(self):
        self.assertEqual(a.dual_product((0,1),(0,1)),(0,0))
        self.assertEqual(a.next_sample(True)["details"]["nonzero"],256)
        self.assertEqual(a.next_sample(False)["details"]["nonzero"],0)
        self.assertEqual(a.next_sample(True)["output"],a.next_sample(False)["output"])

    def test_training_veto_and_framing(self):
        for m in (0,1,2,3,5,9,13):
            for block in (bytes(range(128)),a.quadratic(199,7),bytes([255])*128):
                packet = a.packet(block,m)
                self.assertEqual(a.restore(packet),block)
                for bad in (packet[:-1],packet+b"x",packet[:-1]+bytes([packet[-1]^128])):
                    with self.assertRaises(ValueError):
                        a.restore(bad)
        control, challenger = a.transfer(False),a.transfer(True)
        self.assertEqual(challenger["details"]["bank"],[0,1,3,2])
        self.assertEqual(challenger["output"],control["output"])
        self.assertLess(challenger["Bs"],control["Bs"])
        for name in ("changed_step","arithmetic","runs"):
            self.assertEqual(challenger["details"]["sizes"][name],control["details"]["sizes"][name])
