"""Synthetic fixture, read-only input and comparison contracts."""

import bz2
import hashlib
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from fra01 import benchmark, codec, corpus


class TestFixtures(unittest.TestCase):
    def test_pinned_splits(self):
        seen = set()
        for split, expected in {
            "discovery": "2c77f5abe40542480070deb17167f31419ec12d987ed63d94cc3a02e2d7ef9d7",
            "validation": "9df109345cd80c149493e3e9b089acdc7733053c20a8d775e79e8e44af7c8e2d",
            "test": "090889d7babe4bc78e06780ce84feee9ab9f05f43fd9086fc2b7fab9dbac3596",
        }.items():
            cases = corpus.samples(split)
            self.assertEqual(hashlib.sha256(b"".join(cases.values())).hexdigest(), expected)
            self.assertTrue(seen.isdisjoint(cases.values()))
            seen.update(cases.values())
        with self.assertRaises(ValueError):
            corpus.samples("unknown")

    def test_control_response(self):
        discovery = corpus.samples("discovery")["orbit-d"]
        validation = corpus.samples("validation")["orbit-v-with-errors"]
        for sample in [discovery, validation]:
            packet = codec.encode(sample, ids=(166,))
            self.assertLess(len(packet), len(codec.encode(sample, ids=(0, 1, 2))))
            self.assertEqual(codec.decode(packet), sample)


class TestManifest(unittest.TestCase):
    def setUp(self):
        runtime = Path(__file__).resolve().parents[3] / ".runtime" / "fra-01"
        runtime.mkdir(parents=True, exist_ok=True)
        tempdir = tempfile.TemporaryDirectory(dir=runtime)
        self.addCleanup(tempdir.cleanup)
        self.root = Path(tempdir.name)
        self.source = self.root / "fixture"
        self.data = b"sample"
        self.source.write_bytes(self.data)
        self.entry = {
            "id": "fixture", "path": "fixture", "size": len(self.data),
            "sha256": hashlib.sha256(self.data).hexdigest(),
            "provenance": "generated", "licence": "local test",
        }
        self.manifest = self.root / "manifest.json"
        self.write([self.entry])

    def write(self, entries):
        self.manifest.write_text(json.dumps({"schema": corpus.MANIFEST, "files": entries}))

    def test_valid_and_private(self):
        audit = []
        before = self.source.stat()
        with corpus.external(self.manifest, audit=audit.append) as cases:
            self.assertEqual(cases, {"fixture": self.data})
            report = json.dumps(benchmark.run(cases, (0,), repeats=1))
            self.assertNotIn(str(self.root), report)
            self.assertNotIn("local test", report)
        self.assertEqual(self.source.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual([row["phase"] for row in audit], ["before"] * 2 + ["after"] * 2)
        self.assertEqual(audit[-1]["observed_sha256"], self.entry["sha256"])

    def test_reject_untrusted_pin_and_paths(self):
        (self.root / "link").symlink_to(self.source)
        (self.root / "dirlink").symlink_to(self.root)
        for entries in [
            [self.entry, self.entry],
            *[[{**self.entry, key: value}] for key, value in [
                ("sha256", "a" * 64), ("size", False), ("size", 3), ("size", 7),
                ("licence", ""), ("provenance", " "), ("id", "local/file"),
                ("size", corpus.FILE_LIMIT + 1), ("path", "link"),
                ("path", "dirlink/fixture"), ("path", str(self.source)),
                ("path", "../fixture"), ("path", "missing"),
            ]],
        ]:
            with self.subTest(entries=entries), self.assertRaises((ValueError, OSError)):
                self.write(entries)
                with corpus.external(self.manifest):
                    self.fail("yielded unverified input")

    def test_source_changes_abort_and_recheck_all_inputs(self):
        # Simulate another writer on disposable Lab fixtures only.
        for item in (self.manifest, self.source):
            self.write([self.entry])
            audit = []
            with self.assertRaisesRegex(ValueError, "source changed"):
                with corpus.external(self.manifest, audit=audit.append):
                    item.write_bytes(b"update")
            self.assertEqual(len(audit), 4)
        self.source.write_bytes(self.data)
        audit = []
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            with corpus.external(self.manifest, audit=audit.append):
                raise RuntimeError("interrupted")
        self.assertEqual(len(audit), 4)


class TestBenchmark(unittest.TestCase):
    def test_complete_costs_replay_and_timing(self):
        cases = {"empty": b"", "case": b"a" * 1024 + b"xyz"}
        events = []
        report = benchmark.run(cases, (0, 1), trace=events.append)
        self.assertEqual(json.loads(json.dumps(report)), report)
        expected = {
            "raw": 1027,
            "zlib9": sum(len(zlib.compress(x, 9)) for x in cases.values()),
            "bz2_9": sum(len(bz2.compress(x, 9)) for x in cases.values()),
            "fra01": sum(len(codec.encode(x, ids=(0, 1))) for x in cases.values()),
        }
        if benchmark.zstandard is not None:
            zstd = benchmark.zstandard.ZstdCompressor(level=3, write_checksum=True)
            expected["zstd3"] = sum(len(zstd.compress(x)) for x in cases.values())
        self.assertEqual(report["totals"], expected)
        self.assertEqual([event["case"] for event in events], ["case", "case"])
        self.assertEqual(report["cases"]["empty"]["fra01"]["last_block"], None)
        measurement = report["cases"]["case"]["fra01"]
        self.assertTrue(measurement["exact"])
        for item in report["cases"].values():
            self.assertEqual(sum(item["fra01"]["byte_components"].values()), item["fra01"]["bytes"])
        self.assertEqual(measurement["last_block"]["decoded_bytes"], 3)
        for key in ("encode", "decode", "traced_encode_no_io", "last_block"):
            for clock in ("wall_ns", "cpu_ns"):
                self.assertEqual(len(measurement[key][clock]), 3)

    def test_without_optional_library(self):
        with patch.object(benchmark, "zstandard", None):
            report = benchmark.run({"case": b"a"}, (0,), repeats=1)
        self.assertNotIn("zstd3", report["totals"])
        self.assertIsNone(report["environment"]["zstandard"])

    def test_never_publish_partial_results(self):
        for cases in ({}, {"bad/path": b"content"}, {"bad": "content"}):
            with self.assertRaises(ValueError):
                benchmark.run(cases, (0,))
        for k in (False, 0, -1, 101):
            with self.assertRaises(ValueError):
                benchmark.run({"case": b"a"}, (0,), repeats=k)
        with patch.object(codec, "decode", return_value=b"other"):
            with self.assertRaisesRegex(ValueError, "round trip"):
                benchmark.run({"case": b"a"}, (0,))
