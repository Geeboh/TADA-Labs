"""Independent mathematical/byte oracle for the closed fixture (not independent review)."""
import itertools
import unittest
import pilot

class Witness(unittest.TestCase):
    def test_layout_address_inverse(self):
        # Independent enumeration: the inverse of 5 mod 16 is 13.
        data = pilot.fixture(71)
        for mode in pilot.MODES:
            m,t,s = pilot.encode(data,mode)
            for physical, slot in enumerate(s[:16]):
                logical = (13*(physical-3))%16
                self.assertEqual(slot[-64:], data[logical])
                if mode.startswith("label"):
                    self.assertEqual(slot[0],logical)
            self.assertEqual(pilot.recover(m,t,s,mode),dict(enumerate(data)))

    def test_exact_erasure_bounds(self):
        data = pilot.fixture(97)
        for mode in pilot.MODES:
            m,t,s = pilot.encode(data,mode)
            for k in range(3):
                for lost in itertools.combinations(range(16),k):
                    expected = set(range(16)) - {(13*(p-3))%16 for p in lost}
                    if mode=="label-parity" and k==1:
                        expected=set(range(16))
                    got = pilot.recover(m,t,pilot.corrupt(s,erased=lost),mode)
                    self.assertEqual(got,{i:data[i] for i in expected})

    def test_missing_map_and_swaps(self):
        data = pilot.fixture(101)
        for mode in pilot.MODES:
            m,t,s = pilot.encode(data,mode)
            self.assertEqual(len(pilot.recover(m,None,s,mode)),0 if mode=="table" else 16)
            self.assertEqual(len(pilot.recover(m,t,pilot.corrupt(s,swapped=(0,1)),mode)),
                             16 if mode.startswith("label") else 14)

    def test_fail_closed(self):
        m,t,s = pilot.encode(pilot.fixture(7),"table")
        self.assertEqual(pilot.recover(m,bytes(16),s,"table"),{})
        with self.assertRaises(ValueError):
            pilot.recover(m[:-1],t,s,"table")
        with self.assertRaises(ValueError):
            pilot.recover(m,t,s[:-1],"table")
        with self.assertRaises(ValueError):
            pilot.recover(m,t,s,"formula")

    def test_parity_and_corrupt_tag(self):
        data = pilot.fixture(105)
        m,t,s = pilot.encode(data,"label-parity")
        damaged = list(s)
        damaged[0] = bytes([255])+s[0][1:]
        self.assertEqual(pilot.recover(m,t,damaged,"label-parity"),dict(enumerate(data)))
        damaged[-1] = bytes(x^1 for x in s[-1])
        got = pilot.recover(m,t,damaged,"label-parity")
        self.assertEqual(len(got),15)
        self.assertEqual(got,{i:data[i] for i in got})

    def test_cost(self):
        for case in pilot.experiment()["cases"]:
            b=case["bytes"]
            self.assertEqual(b["total"],sum(b[k] for k in ("payload","manifest","allocation_table","labels","parity")))

if __name__=="__main__":
    unittest.main()
