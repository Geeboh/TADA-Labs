"""Check dynamic fields against independent layout costs and real byte round trips."""
import itertools
import json
from unittest import TestCase
from unittest.mock import patch
import zlib

from athena import fieldwork as f, research, science


LAB = "FIELD-ACCESS-STORAGE"


class FieldworkTests(TestCase):
    def test_canonical_identity_and_bounded_protocol(self):
        pairs = set(itertools.combinations(sorted(f.OBJECTIVES), 2))
        self.assertEqual(len(pairs), 6)
        self.assertEqual(set(f.PAIRS.values()), pairs)
        self.assertEqual(len({f.spec(lab)["branch"] for lab in f.PAIRS}), len(pairs))
        for lab in f.PAIRS:
            self.assertTrue(f.valid(lab))
            self.assertEqual(f.spec(lab)["mode"], "active")
            self.assertRegex(f.spec(lab)["branch"], r"^field/[a-z]+-[a-z]+$")
            self.assertIn("64 × 64", f.protocol(lab, research.sweep(64, 127))[0])
        for invalid in (None, [], 123, "FIELD-STORAGE-ACCESS", "FIELD-ACCESS-ACCESS",
                        LAB + "/..", LAB + "\n", LAB.lower(), "FIELD-ACCESS-UNKNOWN"):
            self.assertFalse(f.valid(invalid))
            with self.assertRaises(ValueError):
                f.spec(invalid)
        for bad in (True, -1, 1, 23, research.sweep(64, 127)+1):
            with self.assertRaises(ValueError):
                f.protocol(LAB, bad)

    def test_only_measured_axes_propose_fields_without_running_them(self):
        sweep = research.investigate("FRA-01", research.sweep(16, 1))
        small = research.investigate("LAB-001", research.sweep(4, 1))
        with patch.object(f, "run", side_effect=AssertionError("experiment at proposal time")):
            self.assertEqual(f.candidates({}), ())
            self.assertEqual(f.candidates({"measurements": [dict(width=4, bytes=6)]}), ())
            self.assertIn(LAB, f.candidates(small))
            self.assertFalse(any("DELIVERY" in item for item in f.candidates(small)))
            labs = f.candidates(sweep)
            self.assertIn("FIELD-DELIVERY-REWRITE", labs)
            self.assertTrue(all(f.valid(lab) for lab in labs))
            self.assertEqual(len(labs), len(set(labs)))

    def test_cost_oracle_for_partial_final_group_and_both_bands(self):
        n, step = 13, 7
        result = f.run(LAB, research.sweep(n, step))
        self.assertEqual(len(result["measurements"]), 9)
        for row in result["measurements"]:
            g = row["rows"]
            original, changed = (science._fixture(row["fixture"], n, step, k)[0] for k in (0, 1))
            # Identity-zlib frames have three header bytes and four checksum bytes.
            blocks = [original[i:i+n*g] for i in range(0, len(original), n*g)]
            frames = [7 + len(zlib.compress(block)) for block in blocks]
            directory = 3 + 2*len(frames)
            self.assertEqual(row["STORAGE"], directory + sum(frames))
            self.assertEqual(row["ACCESS"], directory + frames[step//g])
            self.assertEqual(row["REWRITE"], directory + 7 + len(zlib.compress(changed[-len(blocks[-1]):])))
            wire = [directory] + frames + [max(frames)]
            self.assertEqual(row["DELIVERY"], sum(70*len(range(0, b, 64)) for b in wire))

    def test_whole_input_and_all_single_rows_are_recoverable(self):
        data = science._fixture("LAB-003", 7, 5, 1)[0]
        index, frames = f._frames(data, 7, 4)
        self.assertEqual(f._decode(index, frames), data)
        rows = b"".join(f._decode(index, frames, row) for row in range(14))
        self.assertEqual(rows, data)
        for bad in (b"", bytes(len(index)), index[:-1], index + b"\xff"):
            with self.assertRaises(ValueError):
                f._decode(bad, frames)
        frames[-1] = frames[-1][:-1] + bytes([frames[-1][-1] ^ 1])
        with self.assertRaises(ValueError):
            f._decode(index, frames)

    def test_reversal_replay_and_cross_field_nomination(self):
        case = research.sweep(16, 33)
        data = f.run(LAB, case)
        card = data["cases"][0]
        self.assertIn("vs", card["label"])
        self.assertIn("different layout", card["interpretation"])
        self.assertEqual(data["outcome"], "Negative")
        self.assertGreater(data["reversals"], 0)
        self.assertEqual(data["agreements"] + data["ties"] + data["reversals"], 9)
        self.assertTrue(f.candidates(data))
        self.assertNotIn(LAB, f.candidates(data))
        for lab in f.candidates(data):
            self.assertGreater(f.run(lab, case)["reversals"], 0)
        self.assertTrue(data["next"])
        self.assertNotIn(case, data["next"])
        f.verify(LAB, case, json.loads(research.dump(data)))
        data["measurements"][0]["STORAGE"] += 1
        with self.assertRaisesRegex(ValueError, "differs from replay"):
            f.verify(LAB, case, data)

    def test_ties_are_neither_wins_nor_reversals(self):
        rows = [dict(fixture="a", x=1, y=8), dict(fixture="a", x=1, y=5),
                dict(fixture="b", x=2, y=3)]
        self.assertEqual(list(f._directions(rows, "x", "y")), [0])
        before = f.engine()
        with patch.object(research, "engine", return_value="changed"):
            self.assertNotEqual(f.engine(), before)
