"""Media profile oracles, including damage and dependency failures."""
from itertools import product
import unittest
import zlib

from athena import uro_media as m


class MediaTests(unittest.TestCase):
    def test_modular_differences_preserve_wrap_and_endianness(self):
        data = b"\xff\xff\x00\x00\x02\x01\xff\xff"
        self.assertEqual(m._diff(data, 2), b"\xff\xff\x02\x00\x01\x01\xfb\xfd")
        for width in (1, 2):
            raw = bytes(range(256)) * 2
            words = [int.from_bytes(raw[i:i+width],"little") for i in range(0,512,width)]
            prev = [0,0] + words
            expected = b"".join(((x - 2*y + z) % (256**width)).to_bytes(width, "little")
                                for x,y,z in zip(words,prev[1:],prev))
            self.assertEqual(m._diff(raw,width),expected)
            self.assertEqual(m._diff(expected,width,True),raw)
        with self.assertRaises(ValueError):
            m._diff(b"\xff", 2)

    def test_forced_transform_and_fallback_with_negative_controls(self):
        for kind, mode in product((1,3,4,5), (0,1)):
            for name, data in m._fixtures(kind).items():
                with self.subTest(kind=kind, mode=mode, name=name):
                    body = m._transform(kind,mode,data)
                    self.assertEqual(m._transform(kind,mode,body,True),data)
                    packet = m._encode(kind,mode,data)
                    self.assertEqual(m._decode(kind,packet),data)
                    if name == "noise":
                        self.assertEqual((packet[1],len(packet)),(2,520))
                    for bad in (packet[:-1],packet+b"x",bytes([packet[0] ^ 1])+packet[1:]):
                        with self.assertRaises(ValueError):
                            m._decode(kind,bad)
        self.assertEqual(m._transform(4,1,m._fixtures(4)["shift"])[256:],bytes([7])+bytes(256))
        for body in (b"!", zlib.compress(bytes(513))[:-1], zlib.compress(bytes(513))+b"x",
                     zlib.compress(bytes(256)+b"\x10"+bytes(256)), zlib.compress(bytes(70000))):
            with self.assertRaises(ValueError):
                m._decode(4,m._frame(0xA4,1,512,body))

    def test_erasure_boundary_and_common_reader(self):
        control, candidate = (m._bursts(k) for k in (0,1))
        self.assertEqual(control["unrecovered"],236)
        self.assertEqual(candidate["unrecovered"],47)
        self.assertEqual(candidate["details"]["failed"]["8"],0)
        self.assertEqual(candidate["details"]["failed"]["9"],24)
        self.assertEqual(sum(33-k for k in range(1,11)),candidate["details"]["trials"])
        for k in (0,1):
            report = m._replicas(k)
            self.assertEqual(report["Bs"],272)
            self.assertTrue(report["checks"])
            failed = report["details"]["failed"]
            self.assertIn(["reader"],failed)
            self.assertEqual(["delta"] in failed, k == 0)
            self.assertEqual(["copy0","xor"] in failed, k == 1)
            self.assertIn(["copy0","copy1"],failed)
