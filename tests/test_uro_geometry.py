"""Independent cells, orientation, query and failure checks for the URO pilots."""
import json
import unittest

from athena import uro_geometry as g


class GeometryTests(unittest.TestCase):
    def test_matched_exact_comparisons_and_aggregate_cost(self):
        outcomes = {"URO-26": (619, 419), "URO-27": (288, 686), "URO-41": (1698, 1203),
                    "URO-82": (9784, 9288), "URO-89": (313, 239), "URO-95": (2048, 788)}
        self.assertEqual(outcomes.keys(), g.TOPICS.keys())
        self.assertEqual(outcomes.keys(), g.CONTRACTS.keys())
        for topic, costs in outcomes.items():
            with self.subTest(topic=topic):
                a, b = (g.evaluate(topic, arm) for arm in "AB")
                for key in ("source", "output"):
                    self.assertEqual(a[key], b[key])
                metric = g.TOPICS[topic][2]
                for result, cost in zip((a, b), costs):
                    self.assertTrue(result["checks"])
                    self.assertEqual(result[metric], cost)
                    json.dumps(result, allow_nan=False)
        for request in (("URO-26", "A!"), ("URO-00", "B")):
            with self.assertRaises(ValueError):
                g.evaluate(*request)

    def test_poses_by_single_pixel_coordinates(self):
        for y in range(8):
            for x in range(8):
                tile = (1 << (63-8*y-x)).to_bytes(8, "big")
                poses = []
                for k in range(8):
                    u, v = x, 7-y if k & 4 else y
                    for _ in range(k & 3):
                        u, v = 7-v, u
                    poses.append((1 << (63-8*v-u)).to_bytes(8, "big"))
                    self.assertEqual(g._pose(tile, k), poses[-1])
                self.assertEqual(g._shapes(g._dictionary(poses, True)), b"".join(poses))
        for mode in (True, False):
            self.assertEqual(g._shapes(g._dictionary([bytes(8)]*32, mode)), bytes(256))

    def test_boundaries_with_holes_and_right_edge(self):
        bits = bytes([1, 0, 0, 1] + [0]*27 + [1]) + bytes(480)
        body = bytes([5, 0, 1, 3, 4, 31]) + bytes(15)
        self.assertEqual(g._toggles(bits), body)
        self.assertEqual(g._cells(g._frame(27, 1, 512, body)), bits)
        d = g.evaluate("URO-27", "B")["details"]
        self.assertLess(d["ring"]["bytes"], 72)
        self.assertGreater(d["alternating"]["bytes"], 72)

    def test_all_strides_and_modular_wrap(self):
        for data in (bytes([0, 128, 127, 255])*128, bytes(range(256))*2, bytes(512)):
            for stride in (0, 1, 2, 4, 8, 16, 32, 64, 128, 256):
                self.assertEqual(g._unfold(g._predict(data, stride)), data)
        d = g.evaluate("URO-41", "B")["details"]
        self.assertEqual(d["period16"]["mode"], 5)
        self.assertEqual(d["period17"]["mode"], 0)

    def test_exception_cost_break_even(self):
        for k in range(257):
            bits = bytes([1])*k + bytes(256-k)
            record = g._mask(bits, True)
            self.assertEqual(len(record), 8 + min(32, 1+k, 257-k))
            self.assertEqual(g._restore_mask(record), bits)
            if k in (31, 225):
                self.assertEqual(record[1], 0)  # bitmap wins ties

    def test_graph_labels_and_isolated_vertices(self):
        # Vertex 0 is isolated. Remaining 15 vertices form a clique.
        record = g._frame(89, 1, 16, bytes([15, *range(1, 16)]))
        bits, degrees = g._graph(record)
        self.assertEqual(bits, bytes(15)+bytes([1])*105)
        self.assertEqual(degrees, [0]+[14]*15)
        self.assertEqual(g.evaluate("URO-89", "B")["details"]["path"]["bytes"], 114)

    def test_empty_support_is_distinct_from_valid_zero_and_uses_halo(self):
        centres = [0, 255]
        valid = [False]*256
        valid[17] = True
        for prune in (True, False):
            for hidden in (0, 255):
                data = [hidden]*256
                data[17] = 0
                values, calls = g._query(data, valid, centres, prune)
                self.assertEqual(values, [[0, 1], [0, 0]])
                self.assertEqual(calls, 6 if prune else 512)

    def test_truncated_damaged_and_malformed(self):
        for topic, decoder in (("URO-26", g._shapes), ("URO-27", g._cells), ("URO-41", g._unfold),
                               ("URO-82", g._restore_mask), ("URO-89", lambda packet: g._graph(packet)[0])):
            for candidate in (True, False):
                _, raw, record, _ = next(g._storage(topic, candidate))
                self.assertEqual(decoder(record), raw)
                for bad in (record[:-1], record + b"x", record[:-1] + bytes([record[-1] ^ 1])):
                    with self.assertRaises(ValueError):
                        decoder(bad)
        # Correct checksums cannot cure invalid fields.
        for decoder, args in ((g._shapes, (26, 1, 1, bytes([1]))),
                              (g._cells, (27, 1, 512, bytes([2, 7, 7])+bytes(15))),
                              (g._unfold, (41, 1, 512, bytes([0, 9]))),
                              (g._restore_mask, (82, 2, 256, bytes([2, 5, 5]))),
                              (g._graph, (89, 0, 16, bytes([1, 0x55])))):
            with self.assertRaises(ValueError):
                decoder(g._frame(*args))
