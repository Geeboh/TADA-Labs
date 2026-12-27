from decimal import Decimal, localcontext
import unittest

from athena import atlas_constants as c


class ConstantTests(unittest.TestCase):
    def test_independent_decimal_digits_and_windows(self):
        # Compare all 1,024 bits to a separate decimal Gauss-Legendre oracle.
        with localcontext() as ctx:
            ctx.prec = 360
            a, b = Decimal(1), Decimal(1)/Decimal(2).sqrt()
            t = Decimal("0.25")
            for k in range(11):
                m = (a+b)/2
                t -= (a-m)**2 * (1 << k)
                a, b = m, (a*b).sqrt()
            values = ((a+b)**2/(4*t), Decimal(1).exp(), Decimal(2).sqrt(), (1+Decimal(5).sqrt())/2)
            expected = [int((x-int(x))*(1 << 1024)) for x in values]
        self.assertEqual(c.prefixes(), tuple(expected))
        for table, value in zip(c.dictionaries(), expected):
            bits = f"{value:01024b}"
            self.assertEqual(table, bytes(int(bits[i:i+8], 2) for i in range(1017)))
        with self.assertRaises(ArithmeticError):
            c._certify((1 << 32)-1, 1 << 32)

    def test_prefer_one_is_one_cycle_and_every_byte_occurs_once(self):
        table = c.successors()
        value = 0
        cycle = []
        for _ in range(256):
            cycle.append(value)
            value = table[value]
        self.assertEqual(value, 0)
        self.assertEqual(set(cycle), set(range(256)))
        bits = "".join(str(x >> 7) for x in cycle)
        wrapped = bits + bits[:7]
        self.assertEqual(cycle, [int(wrapped[i:i+8], 2) for i in range(256)])

    def test_matched_arms_expansion_and_stronger_control(self):
        expected = {"CON-02": (1060, 1441), "CON-05": (511, 263),
                    "CON-08": (1102, 954), "CON-09": (433, 954), "CON-12": (336, 276)}
        self.assertEqual(set(c.TOPICS), set(c.CONTRACTS))
        self.assertEqual(set(c.TOPICS), set(expected))
        for topic, sizes in expected.items():
            with self.subTest(topic=topic):
                a, b = (c.evaluate(topic, arm) for arm in "AB")
                self.assertTrue(a["checks"] and b["checks"])
                self.assertEqual(a["source"], b["source"])
                self.assertEqual(a["output"], b["output"])
                self.assertEqual((a["Bs"], b["Bs"]), sizes)
                if topic == "CON-02":
                    self.assertEqual([v["misses"] for v in b["details"].values()], [2, 5, 6, 4])
                elif topic == "CON-05":
                    self.assertEqual([v["mode"] for v in b["details"].values()], [5, 6, 7, 8, 0, 0, 0])
                elif topic == "CON-12":
                    self.assertEqual([v["mode"] for v in b["details"].values()], [5, 6, 7, 8, 12, 0, 0, 0])
                    self.assertEqual(a["details"]["near"]["bytes"], 73)
                    self.assertEqual(b["details"]["near"]["bytes"], 13)
                elif topic == "CON-08":
                    self.assertLess(a["details"]["ramp"]["bytes"], b["details"]["ramp"]["bytes"])
        for topic, arm in [("CON-03", "A"), ("CON-02", "AB")]:
            with self.assertRaises(ValueError):
                c.evaluate(topic, arm)

    def test_one_correction_both_endpoints_interiors_and_bad_packets(self):
        for index, table in enumerate(c.dictionaries()):
            source = table[7:7+3*256:3]
            for pos in (0, 127, 255):
                altered = source[:pos] + bytes([source[pos] ^ 0x81]) + source[pos+1:]
                packet = c.encode(altered, "patched")
                self.assertEqual(len(packet), 13)
                self.assertEqual(packet[2], 12+index)
                self.assertEqual(packet[7:9], bytes([pos, altered[pos]]))
                self.assertEqual(c.decode(packet), altered)
                for malformed in (packet[:7]+packet[9:], packet[:8]+packet[9:],
                                  packet[:8]+bytes([altered[pos] ^ 1])+packet[9:]):
                    with self.assertRaises(ValueError):
                        c.decode(malformed)
            # Give invalid position and no-op repairs an otherwise consistent checksum.
            for position in (0, 8):
                with self.assertRaisesRegex(ValueError, "invalid correction"):
                    c.decode(c._frame(12+index, table[:8], bytes([0, 0, position, table[0]])))
        self.assertEqual(c.encode(b"abcd", "patched")[2], 0)

    def test_first_addresses_and_literal_misses(self):
        for mode, table in enumerate(c.dictionaries(), 1):
            data = bytes(range(256))
            packet = c.encode(data, mode)
            bits = "".join(f"{byte:08b}" for byte in packet[5:-4])
            for value in data:
                expected = f"1{table.index(value):010b}" if value in table else f"0{value:08b}"
                self.assertTrue(bits.startswith(expected))
                bits = bits[len(expected):]
            self.assertLess(len(bits), 8)
            self.assertFalse(bits.strip("0"))

    def test_boundaries_truncation_padding_and_corruption(self):
        table = c.dictionaries()[0]
        for mode, data in [(0, b"x"), (1, bytes(range(256))), ("stride", table[-48::2]),
                           (9, bytes(range(256))), (10, table[:256]), (11, table[:256])]:
            packet = c.encode(data, mode)
            self.assertEqual(c.decode(packet), data)
            for bad in [packet[:-1], bytes([packet[0] ^ 1])+packet[1:], packet+b"\0",
                        packet[:-1]+bytes([packet[-1] ^ 1])]:
                with self.assertRaises(ValueError):
                    c.decode(bad)
        for mock in [c._frame(16, b"x", b"x"), c._frame(1, b"x", c._pack("1"*11)),
                     c._frame(1, b"x", b"\0"), c._frame(5, b"x", b"\0"),
                     c._frame(5, b"xy", (1016 << 3).to_bytes(2, "big")),
                     c._frame(9, b"xy", b"x\x81"), c._frame(9, b"xy", b"x\x80\0")]:
            with self.assertRaises(ValueError):
                c.decode(mock)
        for data, mode in [(b"", 0), (b"x"*257, 0), (b"x", 12)]:
            with self.assertRaises(ValueError):
                c.encode(data, mode)
