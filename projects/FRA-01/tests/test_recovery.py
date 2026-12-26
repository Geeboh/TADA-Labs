"""Independent checks of the four synthetic recovery experiments."""

import json
import unittest
from collections import Counter
from itertools import product
from math import gcd

from fra01 import atlas, codec, recovery


class RecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.measurements = recovery.run()

    def test_strict_json(self):
        payload = json.dumps(self.measurements, allow_nan=False, sort_keys=True)
        self.assertEqual(json.loads(payload), self.measurements)

    def test_affine_by_direct_indexing(self):
        observed = self.measurements["affine"]
        units = [s for s in range(256) if gcd(256, s) == 1]
        # Every adjacent pair at position zero is a distinct block key.
        keys = {(a, (a+s) % 256) for a in range(256) for s in units}
        self.assertEqual(observed["blocks"], len(keys))
        self.assertEqual(observed["cyclic_pairs_recovered"], len(keys)*256)
        self.assertEqual(observed["parameter_bits"], 15)
        self.assertEqual(observed["arbitrary_permutation_rank_bits"], 1684)
        # Even positions project the step to 2*s. Adding start translates
        # the entire sequence without changing the step multiplicities.
        doubles = Counter((2*s) % 256 for s in units)
        self.assertEqual(set(doubles.values()), {observed["candidates_per_even_observation"]})
        self.assertEqual(observed["distinct_even_observations"], len(doubles)*256)
        for step in units:
            first = bytes((237 + i*step) % 256 for i in range(256))
            second = bytes((237 + i*(step+128)) % 256 for i in range(256))
            self.assertEqual(first[::2], second[::2])
            self.assertNotEqual(first[1::2], second[1::2])

    def test_aggregate_costs_and_damage_counts(self):
        observed = self.measurements["aggregates"]
        total, lines = observed["single_sum"], observed["line_sums"]
        self.assertEqual(total["packed_bits"], 20)
        self.assertEqual(total["known_single_erasures_repaired"], 4096)
        self.assertEqual(lines["packed_bits"], 224*8)
        self.assertEqual(lines["substitutions_repaired"], 4096)
        self.assertEqual(lines["whole_row_erasures_repaired"], 64)
        first, second = lines["corner_witnesses"]
        self.assertNotEqual(first, second)
        for i, j in ((0, 1), (2, 3), (0, 2), (1, 3)):
            self.assertEqual(first[i] + first[j], second[i] + second[j])

    def test_independent_line_sums_and_substitutions(self):
        tile = bytes(range(256)) * 16
        rows = [sum(range(i % 4 * 64, i % 4 * 64 + 64)) for i in range(64)]
        cols = [16 * sum(range(j, 256, 64)) for j in range(64)]
        self.assertEqual(recovery._sums(tile), (rows, cols))
        for index in (0, 64, 4095):
            for value in range(256):
                if value == tile[index]:
                    continue
                corrupt = bytearray(tile)
                corrupt[index] = value
                self.assertEqual(recovery._correct_one(corrupt, rows, cols), tile)
        with self.assertRaises(ValueError):
            recovery._correct_one(tile, rows, cols)
        corrupt = bytearray(tile)
        corrupt[0] += 1
        corrupt[65] += 1
        with self.assertRaises(ValueError):
            recovery._correct_one(corrupt, rows, cols)

    def test_aliases_and_controls(self):
        result = self.measurements["aliases"]
        self.assertEqual(result["atlas_class_size_counts"], {"1": 167, "2": 29, "16": 1})
        self.assertEqual(result["source_bytes"], 192)
        self.assertEqual(result["alias_bytes"], 41)
        self.assertEqual(result["canonical_bytes"], 41)
        self.assertEqual(result["canonical_plus_unprotected_xor_bytes"], 42)
        self.assertEqual(result["single_record_erasures_repaired"], 3*256)
        self.assertEqual(result["canonical_erasures_with_distinct_source_witness"], 3*256)
        self.assertEqual(result["double_erasure_attempts_rejected"], 3*256)
        self.assertEqual(result["wrong_after_normalization_if_profile_assumed"], 3*255)

    def test_independent_alias_packets(self):
        ids = [i for i, t in enumerate(atlas.tables()) if list(t) == list(range(256))]
        self.assertEqual(len(ids), 16)
        # Build protected packets using the normal encoder with a single
        # candidate per run. Copy the chosen record including its checksum.
        for a, b, c in product((0, 1, 127, 128, 240, 255), repeat=3):
            source = bytes([a])*64 + bytes([b])*64 + bytes([c])*64
            high, low = divmod(a ^ b ^ c, 16)
            records = []
            for i, symbol in enumerate((high, low, high ^ low)):
                single = codec.encode(source, block_size=64, ids=(ids[symbol],))
                records.append(single[14+9*i:23+9*i])
            packet = single[:14] + b"".join(records)
            self.assertEqual(recovery._spell((a, b, c)), packet)
            self.assertEqual(codec.decode(packet), source)
            for i in range(3):
                damaged = packet[:14+9*i] + b"?"*9 + packet[23+9*i:]
                self.assertEqual(recovery._restore_alias(damaged, i), packet)

    def test_bad_header_or_survivor_rejected(self):
        packet = recovery._spell((0, 41, 222))
        damaged = bytearray(recovery._erase(packet, 0))
        for i in range(41):
            if 14 <= i < 23:
                continue
            damaged[i] ^= 1
            with self.assertRaises(ValueError):
                recovery._restore_alias(bytes(damaged), 0)
            damaged[i] ^= 1
        with self.assertRaises(ValueError):
            recovery._restore_alias(packet[:-1], 0)
        unsuitable = codec.encode(bytes(range(192)), ids=(1,), block_size=64)
        with self.assertRaises(ValueError):
            recovery._restore_alias(unsuitable, 0)

    def test_normalization_witness(self):
        original = recovery._spell((5, 6, 7))
        normalized = codec.encode(codec.decode(original), block_size=64)
        self.assertNotEqual(normalized, original)
        self.assertEqual(codec.decode(normalized), codec.decode(original))
        guessed = recovery._restore_alias(recovery._erase(normalized, 0), 0)
        self.assertEqual(codec.decode(guessed)[:64], bytes([6 ^ 7])*64)
        self.assertNotEqual(codec.decode(guessed), codec.decode(original))

    def test_offset_invariance_requires_common_origin(self):
        observed = self.measurements["offset"]
        self.assertEqual(observed["admissible_offsets"], 256 - (3*7 + 7))
        self.assertEqual(observed["first_differences_per_field"], 2*8*7)
        self.assertEqual(observed["distinct_gradient_fields"], 1)
        self.assertEqual(observed["distinct_means"], 228)
        self.assertEqual(observed["count_at_least_128_range"], [0, 64])
        self.assertEqual(observed["worlds_restored_by_one_absolute_sample"], 228)
        self.assertEqual(observed["seam_difference_range_with_independent_left_tile_fixed"],
                         [-7, 220])
