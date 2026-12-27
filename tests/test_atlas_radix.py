import unittest
from itertools import product

from athena import atlas_radix as r


class RadixStudies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {topic: [r.evaluate(topic, arm) for arm in "AB"] for topic in r.TOPICS}

    def test_matched_exact_semantics(self):
        self.assertEqual(set(r.TOPICS), set(r.CONTRACTS))
        for topic, (a, b) in self.runs.items():
            with self.subTest(topic=topic):
                self.assertTrue(a["checks"] and b["checks"])
                self.assertEqual(a["source"], b["source"])
                self.assertEqual(a["output"], b["output"])
                self.assertGreater(a[r.TOPICS[topic][2]], 0)
                self.assertGreater(b[r.TOPICS[topic][2]], 0)
        for args in (("RAD-02", "AB"), ("RAD-42", "A")):
            with self.assertRaises(ValueError):
                r.evaluate(*args)

    def test_census_cost_by_independent_slot_calculation(self):
        widths = []
        for b in range(2, 257):
            places = next(i for i in range(1, 9) if b**i > 255)
            bits = next(i for i in range(1, 9) if (1 << i) >= b)
            widths.append(places*bits)
        self.assertEqual([b for b, w in enumerate(widths, 2) if w == 8], [2, 4, 16, 256])
        a, b = self.runs["RAD-01"]
        self.assertEqual(a["Bs"], 255*(256+8))
        self.assertEqual(b["Bs"], 255*8 + 32*sum(widths))
        self.assertEqual(b["details"]["pairs"], 65280)
        self.assertEqual(b["output"], [bytes(range(256)).hex()]*255)
        # 242 = 22222 in ternary. Each digit uses a two-bit slot.
        self.assertEqual(r._read_slots(r._frame(1, 2, 1, b"\x02\xaa")), b"\xf2")
        for data in (b"\x02\xab", b"\x06\xaa"):
            with self.assertRaises(ValueError):
                r._read_slots(r._frame(1, 2, 1, data))

    def test_all_signed_modes_and_ternary_spare_states(self):
        for mode in range(len(r._MODES)):
            for count in (1, 5, 7, 8, 255, 256):
                values = list(range(-128, -128+count))
                self.assertEqual(r._read_signed(r._signed(values, mode)), values)
        for value in range(-128, 128):
            negabinary = list(r._planes(value, 3))
            balanced = list(r._planes(value, 4))
            self.assertEqual(value, sum(d*(-2)**j for j, d in enumerate(negabinary)))
            self.assertEqual(value, sum((0, 1, -1)[d]*3**j for j, d in enumerate(balanced)))
        for code in range(243, 256):
            with self.assertRaises(ValueError):
                r._read_signed(r._frame(2, 4, 5, bytes([1, code])))

    def test_sparse_signed_winners_do_not_imply_aggregate_gain(self):
        a, b = self.runs["RAD-02"]
        self.assertEqual((a["Bs"], b["Bs"]), (19904, 20510))
        baseline, trial = (item["details"]["bytes_by_scale"] for item in (a, b))
        self.assertEqual((baseline[26], trial[26]), (169, 61))
        self.assertEqual((baseline[63], trial[63]), (73, 74))
        self.assertEqual(sum(x > y for x, y in zip(baseline, trial, strict=True)), 51)

    def test_paid_local_alphabet_and_high_cardinality_rejection(self):
        a, b = self.runs["RAD-14"]
        self.assertEqual(a["source"], self.runs["RAD-02"][0]["source"])
        self.assertEqual((a["Bs"], b["Bs"]), (18095, 8418))
        self.assertEqual(b["details"]["mode_counts"]["alphabet"], 122)
        self.assertEqual(b["details"]["alphabet_trial_bytes"]["full"], 521)
        self.assertEqual(b["details"]["witnesses"]["full"], ["raw", 264])
        self.assertEqual(b["details"]["witnesses"]["27"], ["balanced", 61])
        self.assertEqual(b["details"]["witnesses"]["64"], ["alphabet", 64])
        for cardinality in range(1, 257):
            entries = list(range(-128, cardinality-128))
            values = entries + entries[::-1] + [-128]
            data = r._alphabet(values)
            group = max((g for g in range(1, 9) if cardinality**g <= 256))
            size = 0 if cardinality == 1 else (len(values)+group-1)//group
            self.assertEqual(len(data), 1+cardinality+size)
            self.assertEqual(r._read_alphabet(data, len(values)), values)

    def test_invalid_alphabet_rejected_even_with_correct_crc(self):
        # Missing, repeated, unsorted, unreferenced or truncated entries,
        # noncanonical grouped ranks and trailing data.
        for data in ([], [1, 1, 1, 1], [1, 2, 1, 1], [1, 1, 2, 0],
                     [1, 1], [1, 1, 2, 4], [0, 1, 0]):
            with self.assertRaises(ValueError):
                r._read_signed(r._frame(2, 6, 2, bytes(data)))

    def test_known_mixed_ordinals_and_group_tail(self):
        fields = (3, 5, 7, 3, 2)
        rows = list(product(*map(range, fields)))
        for rank, row in enumerate(rows):
            self.assertEqual(r._rank(row, fields), rank)
            self.assertEqual(r._digits(rank, fields), row)
        for mode in range(3):
            for count in (1, 7, 8, 9, 630):
                self.assertEqual(r._read_mixed(r._mixed(0, rows[:count], mode)), rows[:count])
        a, b = self.runs["RAD-03"]
        self.assertEqual(a["details"]["mixed"]["selected"], 875)
        self.assertEqual(b["details"]["mixed"]["tried"], [796, 749])
        self.assertEqual(b["details"]["isolated"]["tried"], [10, 18])
        self.assertEqual(b["details"]["binary"]["tried"], [120, 120])
        for mode, payload in ((1, (630).to_bytes(2, "big")), (2, (1).to_bytes(10, "big"))):
            with self.assertRaises(ValueError):
                r._read_mixed(r._frame(3, mode, 1, payload))

    def test_corrupt_or_malformed_frames_are_rejected(self):
        for read, frame in ((r._read_slots, r._frame(1, 0, 1, b"A")),
                            (r._read_signed, r._signed([-1, 0, 1], 4)),
                            (r._read_mixed, r._mixed(0, [(0, 1, 2, 1, 1)], 2))):
            changed = bytes([frame[0] ^ 1]) + frame[1:]
            for invalid in (frame[:-1], changed, frame+b"\x00", b""):
                with self.assertRaises(ValueError):
                    read(invalid)
        for mode, data in ((4, b"\x01"), (4, b"\x80"), (5, b"\x01\x00\x01"), (6, b"")):
            with self.assertRaises(ValueError):
                r._read_signed(r._frame(2, mode, 1, data))

    def test_independent_gaussian_expansion_and_layout_reversal(self):
        for word in range(256):
            z = sum(((word >> i) & 1)*(-1+1j)**i for i in range(8))
            point = (int(z.real), int(z.imag))
            self.assertEqual(r.gaussian_point(word), point)
            self.assertEqual(r.gaussian_address(point), word)
        with self.assertRaises(ValueError):
            r.gaussian_point(256)
        with self.assertRaises(ValueError):
            r.gaussian_address((256, 0))
        a, b = self.runs["RAD-09"]
        self.assertEqual((a["touched"], b["touched"]), (443, 410))
        self.assertEqual([v["details"]["block_visits"]["64"] for v in (a, b)], [295, 314])
