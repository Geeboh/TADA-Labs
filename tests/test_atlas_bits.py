import unittest

from athena import atlas_bits as bits


class BitAtlas(unittest.TestCase):
    def test_all_comparisons_round_trip_and_charge_frames(self):
        self.assertEqual(bits.TOPICS.keys(), bits.CONTRACTS.keys())
        for topic in bits.TOPICS:
            a, b = (bits.evaluate(topic, arm) for arm in "AB")
            with self.subTest(topic=topic):
                self.assertEqual(a["source"], b["source"])
                for report in (a, b):
                    self.assertTrue(report["checks"])
                    self.assertEqual(report["source"], report["output"])
                    self.assertEqual(report["Bs"], sum(row["stored_bytes"]
                                                      for row in report["details"].values()))
                if topic == "BIT-04":
                    self.assertLess(a["Bs"], b["Bs"])
                else:
                    self.assertGreater(a["Bs"], b["Bs"])
        for arguments in (("BIT-02", "AB"), ("BIT-00", "A"), ("BIT-04", "")):
            with self.assertRaises(ValueError):
                bits.evaluate(*arguments)

    def test_independent_permutation_oracle_and_price(self):
        # Move each source bit by coordinates instead of rotating words.
        def action(x, code):
            value = 255 if code & 16 else 0
            for i in range(8):
                j = 7 - i if code & 8 else i
                value ^= ((x >> i) & 1) << ((j + code) % 8)
            return value

        hits = ties = 0
        orbits = set()
        for x in range(256):
            row = [action(x, code) for code in range(32)]
            self.assertEqual(row, list(bits._actions(x)))
            members = frozenset(row)
            orbits.add(members)
            hits += len(members)
            ties += sum(row.count(y) > 1 for y in members)
        self.assertEqual(sum(map(len, orbits)), 256)
        self.assertEqual(sum(len(o) ** 2 for o in orbits), hits)
        detail = bits.evaluate("BIT-04", "B")["details"]["pairs"]
        self.assertEqual((hits, ties), (4824, 2776))
        self.assertEqual((detail["transform_hits"], detail["tied_hits"]), (hits, ties))
        self.assertEqual(detail["stored_bytes"], 11 + (17 * 65536 - 3 * hits + 7) // 8)
        self.assertEqual([detail[s + "_classes"] for s in ("rotation", "reflection_rotation",
                          "complement_rotation", "full")], [36, 30, 20, len(orbits)])

    def test_pair_vectors_and_lowest_id_tie(self):
        # Seed 0xb2 reversed and complemented produce the same byte, 0x4d.
        # Reversal (8) precedes complement (16). The final two bits are padding.
        payload, _ = bits._pair_payload(bytes.fromhex("b24d"))
        self.assertEqual(payload, bytes.fromhex("b220"))
        for encoded in ("b220", "b240"):
            self.assertEqual(bits.decode(bits._frame(b"T", 2, bytes.fromhex(encoded))),
                             bytes.fromhex("b24d"))

    def test_all_shift_phases_and_negative_controls(self):
        a, b = (bits.evaluate("BIT-02", arm)["details"] for arm in "AB")
        # 11-byte wrapper, 256-byte prefix, 64 references of 9 or 12 bits.
        self.assertEqual(a["aligned"]["stored_bytes"], 11 + 256 + 64 * 9 // 8)
        self.assertEqual(b["aligned"]["stored_bytes"], 11 + 256 + 64 * 12 // 8)
        for report in (a, b):
            self.assertEqual(report["noise"]["mode"], "R")
            self.assertEqual(report["noise"]["stored_bytes"], 11 + 512)
        for i in range(1, 8):
            name = f"shift{i}"
            self.assertEqual(a[name]["mode"], "R")
            self.assertEqual(b[name]["attempted_copies"], 63)
            self.assertLess(b[name]["stored_bytes"], a[name]["stored_bytes"])

    def test_plane_tradeoffs_and_closed_form_sizes(self):
        a, b = (bits.evaluate("BIT-03", arm)["details"] for arm in "AB")
        self.assertEqual(a["carry"]["stored_bytes"], 11 + 2 + 128 * 3 // 8)
        self.assertEqual(b["carry"]["mode"], "R")
        self.assertEqual(a["scattered"]["mode"], "R")
        self.assertEqual(b["scattered"]["stored_bytes"], 11 + 2 + 128 * 2 // 8)
        for name in ("flat", "narrow", "noise"):
            self.assertEqual(a[name]["stored_bytes"], b[name]["stored_bytes"])

    def test_reject_bad_packets_even_with_recomputed_checksum(self):
        good = bits._frame(b"T", 2, bytes.fromhex("b220"))
        for packet in (
            good[:-1], good[:-1] + bytes((good[-1] ^ 1,)), b"X" + good[1:],
            bits._frame(b"X", 1, b"a"), bits._frame(b"R", 2, b"a"),
            bits._frame(b"T", 131074, b""), bits._frame(b"T", 1, b""),
            bits._frame(b"T", 2, bytes.fromhex("b2")),
            bits._frame(b"T", 2, bytes.fromhex("b221")),
            bits._frame(b"T", 2, bytes.fromhex("b22000")),
            bits._frame(b"A", 512, bytes(256) + b"\xff\x80"),
            bits._frame(b"B", 512, bytes(256) + b"\xff\xf0"),
            bits._frame(b"F", 128, bytes((0, 9))),
            bits._frame(b"F", 128, bytes((255, 1)) + b"\xff" * 16),
            bits._frame(b"P", 128, bytes((1, 1)) + bytes(16)),
        ):
            with self.subTest(header=packet[:7]), self.assertRaises(ValueError):
                bits.decode(packet)
