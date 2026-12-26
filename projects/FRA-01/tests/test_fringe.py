"""Replay checked inputs and try to falsify the proposed invariants."""
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fra01 import cycle, fringe, integer, invariants, purpose


class Numerical(unittest.TestCase):
    def test_ieee_reference_and_exact_bits(self):
        rng = random.Random(27)
        words = [0, 1, 0x80000000, 0x80000001, 0x7fffff, 0x800000,
                 0x7fc00001, 0x7fa12345, 0x7f800000, 0xff800000]
        words.extend(rng.getrandbits(32) for _ in range(10000))
        for word in words:
            units = integer.units(word)
            if units is None:
                self.assertTrue(word == 0x80000000 or (word >> 23) & 255 == 255)
                continue
            value = struct.unpack(">f", word.to_bytes(4, "big"))[0]
            n, d = value.as_integer_ratio()
            self.assertEqual(units * d, n << 149)
            self.assertEqual(integer.word_of(units), word)
        for case in (words, [0], [0xff800000], [0x7f000000], [0x80000000]*11):
            self.assertEqual(integer.decode(integer.encode(case)), case)

    def test_reject_bad_inputs(self):
        frame = integer.encode([1, 0x80000000, 2])
        for i in range(len(frame)):
            with self.assertRaises(ValueError):
                integer.decode(frame[:i])
        for bad in (frame+b'x', frame[:5]+b'\xff'+frame[6:], b'\x00'*10,
                    b'\x00\x01\x01\xff\x01\x00\x00'):
            with self.assertRaises(ValueError):
                integer.decode(bad)
        for bad in (1 << 277, (1 << 24)+1, True, 1.5):
            with self.assertRaises(ValueError):
                integer.word_of(bad)
        for bad in ([], [True], [-1], [1 << 32]):
            with self.assertRaises(ValueError):
                integer.encode(bad)


class Invariance(unittest.TestCase):
    def test_falsify_and_witness(self):
        args = dict(source="fixture", target="test", inputs={"a": 5, "b": 4},
                    operations={"size": int.bit_length, "same": int},
                    changes={"alternate": lambda x: x ^ 1})
        result = invariants.sweep(**args, expected={("same", "alternate"): "same",
                                                    ("size", "alternate"): "sensitive"})
        self.assertEqual(result["violations"], 2)
        self.assertEqual(result["rows"][0]["witness"]["case"], "a")
        with self.assertRaises(ValueError):
            invariants.sweep(**args, budget=2)
        with self.assertRaises(ValueError):
            invariants.sweep(**args, expected={("fake", "alternate"): "same"})
        args.update(inputs={"a": [1]}, operations={"pop": lambda x: x.pop()},
                    changes={"alternate": lambda x: [0]})
        with self.assertRaisesRegex(ValueError, "mutated"):
            invariants.sweep(**args)

    def test_changes_precede_program_and_observation(self):
        from fra01 import atlas
        maps = atlas.tables()
        result = invariants.run()
        for row in result["by_program"]:
            i = row["program"]
            for q, fn in (("popcount", int.bit_count), ("parity", lambda x: x & 1),
                          ("value", int), ("msb", lambda x: x >> 7)):
                values = tuple(map(fn, maps[i]))
                expect = [j for j in atlas.canonical_ids()
                          if all(values[x] == values[y] for x, y in enumerate(maps[j]))]
                self.assertEqual(expect, row["preserved_by"][q])

    def test_cycle(self):
        with tempfile.TemporaryDirectory(dir=cycle.safe_directory(cycle.RUNTIME/"runs")) as p:
            out = cycle.run(Path(p), generate=True, notify=lambda row: None)
            entries, ids, _ = cycle.history(Path(p))
            self.assertEqual(out["processed"], 1)
            self.assertEqual(entries[0]["invariance"], invariants.campaign_probes(ids))

    def test_shortest_prefix_and_strides(self):
        p = purpose.evaluate({"all": bytes(range(256)), "empty": b""}, bytes(range(256)))
        self.assertEqual(p["cases"]["all"]["queries"]["crossing"]["known_after_four"], 16)
        self.assertEqual(p["cases"]["empty"]["queries"]["count"]["logical_bits"], 0)
        self.assertEqual(purpose.structure(b"abcd"*2048)["chosen_stride"], 4)
        self.assertEqual(purpose.structure(b"a"*8191)["status"], "short")


class Research(unittest.TestCase):
    def test_checked_artifacts(self):
        manifest = json.loads(fringe.REFERENCE.read_bytes())
        for arm, entries in manifest["runs"].items():
            for label, pin in entries.items():
                raw = (cycle.PROJECT/"evidence"/"fringe"/(label+".json")).read_bytes()
                self.assertEqual(dict(sha256=cycle.digest(raw), bytes=len(raw)), pin)
                self.assertEqual(raw, cycle.canonical(json.loads(raw)))
                if label.startswith("purpose-") and arm != "synthetic":
                    base = json.loads((cycle.PROJECT/"evidence"/(arm+".json")).read_bytes())
                    for name, case in json.loads(raw)["cases"].items():
                        self.assertEqual(base["cases"][name]["fra01"]["bytes"], case["original_fra1"])
                        self.assertEqual(base["cases"][name]["raw"]["sha256"], case["sha256"])

    def test_clean_replay(self):
        result = subprocess.run([sys.executable, "-S", "-B", "-m", "fra01", "fringe", "--check"],
                                cwd=cycle.PROJECT, capture_output=True, timeout=90, check=True)
        d = Path(json.loads(result.stdout.splitlines()[0])["directory"])
        self.assertEqual(json.loads((d/"complete.json").read_bytes()),
                         json.loads(fringe.REFERENCE.read_bytes())["runs"]["synthetic"])
        self.assertTrue((d/"cost.json").exists())
        page = json.loads(result.stdout.splitlines()[1])
        self.assertEqual(Path(page["library"]), d/"discoveries/index.html")
        self.assertEqual(set(page["fresh"]), set(json.loads((d/"complete.json").read_bytes())))
        self.assertEqual((d/"discoveries/index.html").read_bytes(),
                         (cycle.PROJECT/"discoveries/index.html").read_bytes())

    def test_drift_fails_closed(self):
        with tempfile.TemporaryDirectory() as d, patch.object(fringe, "snapshot", side_effect=[{}, {"x": 1}]), \
                patch.object(fringe.halfbyte, "run", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(ValueError, "changed experiment"):
                fringe.execute(Path(d))
            self.assertFalse((Path(d)/"complete.json").exists())
            self.assertTrue((Path(d)/"audit.json").exists())
