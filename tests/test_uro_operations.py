"""Rebuild the operational controls independently of the study selectors."""
from itertools import combinations
from math import comb
import json
import unittest
import zlib

from athena import uro_operations as op


class OperationStudies(unittest.TestCase):
    def test_every_arm_and_negative_controls(self):
        self.assertEqual(op.TOPICS.keys(), op.CONTRACTS.keys())
        for topic in op.TOPICS:
            with self.subTest(topic=topic):
                a, b = (op.evaluate(topic, arm) for arm in "AB")
                self.assertEqual(a["source"], b["source"])
                self.assertEqual(a["output"], b["output"])
                for report in (a, b):
                    self.assertTrue(report["checks"])
                    self.assertEqual(json.loads(json.dumps(report)), report)
                    if topic != "URO-134":
                        self.assertEqual(report["source"], report["output"])
                        self.assertEqual(report["Bs"], sum(x["stored_bytes"] for x in report["details"].values()))
        for query in [("URO-00", "A"), ("URO-134", "AB"), ("URO-121", "")]:
            with self.assertRaises(ValueError):
                op.evaluate(*query)

    def test_exact_partition_minima_include_the_three_cuts(self):
        a, b = [op.evaluate("URO-61", arm)["details"] for arm in "AB"]
        for name, data in op._fixtures("URO-61").items():
            def size(cuts):
                edges = [0, *cuts, 256]
                cost = 8 + 3
                for i in range(4):
                    block = data[edges[i]:edges[i + 1]]
                    width = (max(block) - min(block)).bit_length()
                    cost += 2 + width * len(block) // 8
                return cost
            choices = [(size(c), list(c)) for c in combinations(range(16, 256, 16), 3)]
            self.assertEqual(len(choices), 455)
            self.assertEqual((b[name]["stored_bytes"], b[name]["cuts"]), min(choices))
        self.assertEqual(b["aligned"]["stored_bytes"], a["aligned"]["stored_bytes"] + 3)
        self.assertLess(b["offset"]["stored_bytes"], a["offset"]["stored_bytes"])

    def test_causal_inverse_preserves_signed_coefficients(self):
        # An isolated one is followed by a negative one in the inverse,
        # repeated at the width of the kernel. Opaque byte wrapping fails.
        data = bytes([1]) + bytes(18)
        packet, row = op._inverse(data, True)
        self.assertEqual(row["minimum"], -1)
        body = zlib.decompress(packet[4:-4]) if packet[1] >= 128 else packet[4:-4]
        self.assertEqual(body, (b"\x00\x01\xff\xff" + bytes(12))*2 + b"\x00\x01\xff\xff\x00\x00")
        self.assertEqual(op.decode(packet), data)
        a, b = [op.evaluate("URO-67", arm)["details"] for arm in "AB"]
        self.assertLess(b["matched"]["stored_bytes"], a["matched"]["stored_bytes"])
        self.assertGreater(b["mismatch"]["stored_bytes"], a["mismatch"]["stored_bytes"])

    def test_higher_order_seeds_and_search_cost(self):
        a, b = [op.evaluate("URO-116", arm)["details"] for arm in "AB"]
        for name, data in op._fixtures("URO-116").items():
            # Newton forward differences, no calls to the recursive encoder.
            def delta(i, d):
                return sum((-1)**(d-j)*comb(d, j)*data[i+j] for j in range(d+1)) % 256

            sizes = []
            for d in range(5):
                seeds = bytes(delta(0, k) for k in range(d))
                payload = seeds + bytes(delta(i, d) for i in range(len(data)-d))
                sizes.append(8 + min(len(payload), len(zlib.compress(payload, 9))))
                self.assertEqual(op.decode(op._frame(d, len(data), payload)), data)
            self.assertEqual(b[name]["tried_bytes"], sizes)
            self.assertEqual(b[name]["stored_bytes"], min(sizes))
            stop = next((i+1 for i in range(1, 5) if sizes[i] >= sizes[i-1]), 5)
            self.assertEqual(a[name]["tried_bytes"], sizes[:stop])
            self.assertEqual(a[name]["stored_bytes"], min(sizes[:stop]))
        self.assertGreater(a["degree_3"]["stored_bytes"], b["degree_3"]["stored_bytes"])

    def test_paid_reference_cannot_be_lost(self):
        packet, row = op._channels("URO-121", op._fixtures("URO-121")["complement"], True)
        self.assertEqual(row["scale"], 255)
        # A valid CRC around a truncated expression must still fail.
        body = zlib.decompress(packet[4:-4])
        self.assertEqual(body[:2], b"\xff\xff")
        self.assertEqual(body[258:], bytes(256))
        with self.assertRaisesRegex(ValueError, "length"):
            op.decode(op._frame(op._AFFINE, 512, body[:2] + body[258:]))
        with self.assertRaises(ValueError):
            op.decode(op._frame(op._AFFINE, 512, b"\0" + body[1:]))

    def test_lifting_all_byte_pairs_and_exact_shuffle(self):
        for x in range(256):
            data = bytes([x])*256 + bytes(range(256))
            lifted, _ = op._channels("URO-123", data, True)
            self.assertEqual(op.decode(lifted), data)
            body = zlib.decompress(lifted[4:-4]) if lifted[1] >= 128 else lifted[4:-4]
            delta = bytes((y-x) % 256 for y in range(256))
            signed = (int.from_bytes(bytes([v]), signed=True) for v in delta)
            self.assertEqual(body, bytes((x + d//2) % 256 for d in signed) + delta)
            interleaved, _ = op._channels("URO-124", data, True)
            self.assertEqual(op.decode(interleaved), data)
            body = zlib.decompress(interleaved[4:-4]) if interleaved[1] >= 128 else interleaved[4:-4]
            self.assertEqual(body, b"".join(bytes([x, y]) for y in range(256)))

    def test_reader_bounds_crc_and_structure(self):
        p = op._frame(0, 32, bytes(32))
        for bad in (p[:-1], p[:2]+b"\x01"+p[3:],
                    op._frame(99, 2, b"ab"), op._frame(op._ZIP, 3, b"abc"),
                    op._frame(op._ADAPTIVE, 256, b"\x10\x10\x30" + bytes(8)),
                    op._frame(op._FIXED, 256, bytes(9)),
                    op._frame(4, 3, b"abc"),
                    op._frame(128, 32, zlib.compress(bytes(65)), False),
                    op._frame(128, 32, zlib.compress(bytes(32))+b"x", False)):
            with self.assertRaises(ValueError):
                op.decode(bad)

    def test_fusion_counts_only_query_data_traffic(self):
        a, b = [op.evaluate("URO-134", arm) for arm in "AB"]
        for report in (a, b):
            self.assertEqual(report["output"]["ramp"], [128, sum(range(128, 256))])
        size = sum(len(bytes.fromhex(encoded)) for encoded in b["source"].values())
        self.assertEqual((a["touched"], b["touched"]), (3 * size, size))


if __name__ == "__main__":
    unittest.main()
