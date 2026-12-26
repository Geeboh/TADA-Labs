"""Independent checks of the full mask census, before and after renumbering."""

from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
from itertools import combinations
import json
from math import comb
import unittest

from fra01 import halfbyte as hb


MASKS = bytes(range(256))


def corner_oracle(mask):
    # Label grid components by coordinates, without shifts or flood-fill masks.
    occupied = {divmod(i, 4) for i, c in enumerate(f"{mask:08b}") if c == "1"}
    terminals = [(0, 0), (0, 3), (1, 0), (1, 3)]
    labels = {}
    while occupied:
        component = {occupied.pop()}
        todo = list(component)
        while todo:
            i, j = todo.pop()
            for cell in [(i+1, j), (i-1, j), (i, j+1), (i, j-1)]:
                if cell in occupied:
                    occupied.remove(cell)
                    component.add(cell)
                    todo.append(cell)
        corners = sum(bit for c, bit in zip(terminals, (128, 16, 8, 1)) if c in component)
        labels.update(dict.fromkeys(component, corners))
    return tuple(labels.get(c, 0) for c in terminals)


class HalfByteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = hb.run()
        cls.layouts = cls.report["layouts"]
        cls.decoders = {key: bytes.fromhex(v["decode_hex"]) for key, v in cls.layouts.items()}
        cls.queries = hb.query_tables()

    def test_trace_is_repeatable_json(self):
        self.assertEqual(self.report["schema"], "fra01.halfbyte/1")
        self.assertEqual(json.loads(json.dumps(self.report, allow_nan=False)), self.report)
        self.assertEqual(hb.run(), self.report)
        self.assertEqual(self.report["checks"]["round_trips"], 1280)
        self.assertEqual(self.report["checks"]["input_sha256"], sha256(MASKS).hexdigest())

    def test_map_semantics_and_inversion(self):
        for x in MASKS:
            c = corner_oracle(x)
            self.assertEqual(c, self.queries["corners"][x])
            self.assertEqual(bool((c[0] | c[2]) & 17), hb.crossing(x))
            self.assertEqual(self.queries["both"][x], (hb.crossing(x), f"{x:b}".count("1")))
        self.assertEqual(sum(self.queries["crossing"]), 41)
        self.assertEqual(len(set(self.queries["corners"])), 25)
        for name, decoder in self.decoders.items():
            self.assertEqual(hb.inverse(decoder), bytes(decoder.index(m) for m in MASKS))
            self.assertEqual(hb.inverse(hb.inverse(decoder)), decoder)
            self.assertEqual(sha256(decoder).hexdigest(), self.layouts[name]["decode_sha256"])
        self.assertEqual(self.decoders["raw"], MASKS)
        self.assertEqual(self.decoders["crossing_first"], bytes(sorted(MASKS, key=hb.crossing)))
        self.assertEqual(self.layouts["optimised"]["decode_sha256"],
                         "47ce61727b2ecb55aaa4af6d28ceeb037b3d60b0084c9a65c7aed30314cb9da7")

    def test_receiver_and_input_validation(self):
        decoder = self.decoders["optimised"]
        path = self.queries["crossing"]
        self.assertIsNone(hb.prefix_query(decoder, 13, 4, path))
        self.assertEqual(sum(map(hb.crossing, decoder[208:224])), 9)
        self.assertEqual(hb.prefix_query(decoder, 13, 4, self.queries["count"]), 5)
        self.assertIs(hb.prefix_query(decoder, 15, 4, path), True)
        self.assertIs(hb.prefix_query(decoder, 0, 4, path), False)
        self.assertIsNone(hb.prefix_query(decoder, 0, 0, path))
        for m in MASKS:
            self.assertEqual(hb.resolve(decoder, m, 255, path), path[decoder[m]])
            # Unknown locations are ignored even when they are not a suffix.
            seen = {path[decoder[x]] for x in MASKS if x & m == m}
            self.assertEqual(hb.resolve(decoder, 255, m, path), seen.pop() if len(seen) == 1 else None)
        for x in (-1, 256, True, 1.5):
            with self.assertRaises(ValueError):
                hb.crossing(x)
            with self.assertRaises(ValueError):
                hb.resolve(decoder, x, 0, path)
        for prefix, k in ((-1, 2), (0, -1), (8, 3), (0, 9), (0, True), (True, 1)):
            with self.assertRaises(ValueError):
                hb.prefix_query(decoder, prefix, k, path)
        for bad in (MASKS[:-1], bytes(256), MASKS + b"x"):
            with self.assertRaises(ValueError):
                hb.inverse(bad)
        for bad in (MASKS[:-1], [None] * 256):
            with self.assertRaises(ValueError):
                hb.prefix_bounds(bad)
            with self.assertRaises(ValueError):
                hb.resolve(decoder, 0, 0, bad)

    def test_bounds_and_prefix_histograms(self):
        for name, answers in self.queries.items():
            result = self.report["queries"][name]
            sizes = Counter(answers).values()
            self.assertEqual(result["sizes"], sorted(sizes))
            witness = hb.packed_layout(answers)
            self.assertEqual(sorted(witness), list(MASKS))
            for width in range(9):
                n = 1 << (8 - width)
                limit = n * sum(c // n for c in sizes)
                self.assertEqual(limit, result["bounds"][width])
                for key, decoder in [*self.decoders.items(), ("witness", witness)]:
                    score = n * sum(len({answers[x] for x in decoder[i:i+n]}) == 1
                                    for i in range(0, 256, n))
                    if key == "witness":
                        self.assertEqual(score, limit)
                        continue
                    prefix = self.layouts[key]["prefix"][name]
                    self.assertEqual(score, prefix["certain"][width])
                    self.assertEqual(score, sum(prefix["first"][:width+1]))
                    self.assertLessEqual(score, limit)
        joint = self.layouts["optimised"]["prefix"]
        self.assertEqual([joint[q]["certain"][4] for q in ("crossing", "count", "both")], [240, 192, 176])
        self.assertEqual(self.layouts["corners"]["prefix"]["corners"]["first"],
                         [0, 0, 0, 0, 112, 72, 44, 14, 14])
        self.assertEqual(hb.prefix_bounds([0] * 256), [256] * 9)
        self.assertEqual(hb.prefix_bounds(MASKS), [0] * 8 + [256])

    def test_direct_probes(self):
        # Crossing is monotone. Compare the all-closed and all-open completions
        # instead of enumerating every completion. Search each budget afresh.
        path = self.queries["crossing"]

        @cache
        def solve(lo, hi, budget):
            free = lo ^ hi
            if path[lo] == path[hi]:
                return 1 << free.bit_count()
            if not budget:
                return 0
            return max(solve(lo, hi ^ b, budget-1) + solve(lo | b, hi, budget-1)
                       for b in (1 << j for j in range(8)) if b & free)

        result = self.report["queries"]["crossing"]
        for k in range(9):
            fixed = {m: sum(path[x & m] == path[x | (255 ^ m)] for x in MASKS)
                     for m in MASKS if m.bit_count() == k}
            self.assertEqual(result["fixed"][k], max(fixed.values()))
            self.assertEqual(result["fixed"][k], fixed[result["fixed_witness_masks"][k]])
            self.assertEqual(result["adaptive"][k], solve(0, 255, k))
        self.assertEqual(result["fixed"][4], 144)
        self.assertEqual(result["adaptive"][4], 192)
        self.assertEqual(self.report["queries"]["corners"]["adaptive"][6], 224)
        self.assertEqual(self.report["queries"]["corners"]["fixed"][6], 172)

    def test_damage_all_distances_and_known_erasures(self):
        for key, decoder in self.decoders.items():
            hist = defaultdict(Counter)
            changes = defaultdict(Counter)
            erasures = defaultdict(Counter)
            for i, j in combinations(MASKS, 2):
                # Each unordered pair is reached by flipping its differing
                # code bits, once in either direction.
                w = (i ^ j).bit_count()
                x, y = decoder[i], decoder[j]
                hist[w][(x ^ y).bit_count()] += 2
                for q, table in self.queries.items():
                    changes[w][q] += 2 * (table[x] != table[y])
            for lost in range(1, 256):
                w = lost.bit_count()
                groups = defaultdict(list)
                for i, x in enumerate(decoder):
                    groups[i & ~lost].append(x)
                for q, table in self.queries.items():
                    erasures[w][q] += sum(len(g) for g in groups.values() if len({table[x] for x in g}) == 1)
            for w in range(1, 9):
                row = self.layouts[key]["damage"][str(w)]
                self.assertEqual(row["trials"], 256 * comb(8, w))
                self.assertEqual(row["cell_histogram"], [hist[w][i] for i in range(9)])
                self.assertEqual(row["changed_cells"], sum(k*v for k, v in hist[w].items()))
                self.assertEqual(row["flips"], dict(changes[w]))
                self.assertEqual(row["erasure_certain"], dict(erasures[w]))
        single = self.layouts["optimised"]["damage"]["1"]
        self.assertEqual(single["flips"]["crossing"], 248)
        self.assertEqual(single["erasure_certain"]["crossing"], 1800)
        self.assertEqual(single["changed_cells"], 5384)

    def test_replay_swaps_and_check_local_minimum(self):
        search = self.report["optimizer"]
        self.assertEqual(search["count_search"]["orders"], 17280)
        self.assertEqual(search["count_search"]["no"], [4, 2, 3, 1, 6, 0, 5])
        self.assertEqual(search["count_search"]["yes"], [5, 8, 7, 4, 6])
        self.assertEqual(search["history"], [7352, 5896, 5528, 5444, 5424, 5400, 5388, 5384])
        self.assertEqual(search["swaps"], 280)
        self.assertEqual(search["passes"][-1]["accepted"], 0)
        self.assertTrue(all(sum(row.values()) == 5463 for row in search["passes"]))
        p = bytearray(self.decoders["joint"])
        pair = self.queries["both"]
        edges = [(i, j) for i, j in combinations(MASKS, 2) if (i ^ j).bit_count() == 1]

        def distances():
            return [(p[i] ^ p[j]).bit_count() for i, j in edges]

        old = distances()
        for step, i, j, saved, lost in search["trace"]:
            self.assertEqual(pair[p[i]], pair[p[j]])
            p[i], p[j] = p[j], p[i]
            new = distances()
            diff = [2 * (a-b) for a, b in zip(old, new)]
            self.assertEqual((saved, lost), (sum(d for d in diff if d > 0), -sum(d for d in diff if d < 0)))
            self.assertGreater(saved, lost)
            old = new
        self.assertEqual(bytes(p), self.decoders["optimised"])
        for i, j in combinations(MASKS, 2):
            if pair[p[i]] != pair[p[j]]:
                continue
            # Express the cost change in terms of neighbours, excluding
            # their mutual edge, independent of the optimiser's recount.
            delta = sum((p[j] ^ p[x]).bit_count() - (p[i] ^ p[x]).bit_count()
                        for x in MASKS if x != j and (i ^ x).bit_count() == 1)
            delta += sum((p[i] ^ p[x]).bit_count() - (p[j] ^ p[x]).bit_count()
                         for x in MASKS if x != i and (j ^ x).bit_count() == 1)
            self.assertGreaterEqual(delta, 0)

    def test_rewrites_and_transfer_scope(self):
        for rewrite in self.report["rewrites"]:
            a, b = self.layouts[rewrite["from"]], self.layouts[rewrite["to"]]
            for q, diff in rewrite["first_bits_by_mask"].items():
                self.assertEqual(diff["saved"] - diff["lost"],
                                 a["prefix"][q]["total_bits"] - b["prefix"][q]["total_bits"])
            cells = rewrite["single_flip_cells_by_mask"]
            self.assertEqual(cells["saved"] - cells["lost"],
                             a["damage"]["1"]["changed_cells"] - b["damage"]["1"]["changed_cells"])
        swap = self.report["rewrites"][2]
        self.assertEqual(swap["identical_at_every_code"], ["crossing", "count", "both"])
        self.assertEqual(swap["single_flip_cells_by_mask"]["worse"], 7)
        for name, layout in self.layouts.items():
            self.assertEqual(layout["lookup_bytes_per_direction"], 0 if name == "raw" else 256)
            for q, cost in layout["transfer"].items():
                self.assertEqual(sum(cost["progressive_round_bits"]), layout["prefix"][q]["total_bits"])
        cost = self.layouts["optimised"]["transfer"]["crossing"]
        self.assertEqual(cost["independent_index_bytes"], 32)
        self.assertEqual(cost["four_bit_then_suffix_bytes"], 136)
        self.assertEqual(cost["progressive_padded_bytes"], 65)
