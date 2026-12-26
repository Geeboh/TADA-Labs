"""End-to-end CLI, split and evidence regression tests with no external data."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fra01 import analysis, codec, corpus, cycle, experiment
from fra01.cycle import DATA, PROJECT, RUNTIME, safe_directory


def cli(*args, ok=True):
    result = subprocess.run([sys.executable, "-B", "-S", "-m", "fra01", *args],
                            cwd=PROJECT, capture_output=True, text=True, timeout=30)
    if (result.returncode == 0) != ok:
        raise AssertionError(result)
    return [json.loads(line) for line in result.stdout.splitlines()]


class Replay(unittest.TestCase):
    def test_negative_evidence_and_concentration(self):
        raw = analysis.frozen_findings()
        self.assertEqual(raw, (DATA / "findings.json").read_bytes())
        summaries = json.loads(raw)
        self.assertEqual(summaries["repeated_identities"][0]["members"],
                         [["calgary", "pic"], ["canterbury", "ptt5"]])
        self.assertEqual(summaries["suites"]["calgary"]["without_largest_bytes_saved"], -4580)
        self.assertEqual(summaries["suites"]["canterbury"]["saved_over_initial"], 0)

    def test_clean_offline_start_and_files(self):
        root, builds, *scores = cli("start")
        d = Path(root["directory"])
        self.assertTrue(d.is_relative_to(RUNTIME / "runs"))
        self.assertEqual(builds["ids"], [0, 1, 2, 3, 4, 5, 166])
        self.assertEqual([next(iter(s)) for s in scores], list(experiment.SPLITS))
        for item in ("atlas.json", "search.json"):
            self.assertEqual((d / item).read_bytes(), (DATA / item).read_bytes())
        events = (d / "discovery-trials.jsonl").read_text().splitlines()
        self.assertEqual(len(events), 12)
        self.assertTrue(all(len(json.loads(e)["trials"]) == 197 for e in events))
        packet = Path(cli("pack", d / "example.bin")[-1]["path"])
        self.assertEqual(packet.read_bytes(), (d / "example.fra").read_bytes())
        restored = Path(cli("unpack", packet)[-1]["path"])
        self.assertEqual(restored.read_bytes(), (d / "example.bin").read_bytes())
        cli("unpack", restored, ok=False)

    def test_replay_detects_different_packet(self):
        result = experiment.measure({"case": bytes(range(256))}, (1,), 1)
        changed = json.loads(json.dumps(result))
        changed["cases"]["case"]["fra01"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "packet replay"):
            experiment.compare(result, changed)

    def test_corpus_pins_match_reports_and_known_overlap(self):
        suites = {}
        for name, count in (("calgary", 14), ("canterbury", 11)):
            pins = corpus._validate((DATA / "manifests" / (name + ".json")).read_bytes())
            report = json.loads((PROJECT / "evidence" / (name + ".json")).read_bytes())
            self.assertEqual(len(pins), count)
            suites[name] = {e["sha256"] for e in pins}
            self.assertEqual(set(report["cases"]), {e["id"] for e in pins})
            for entry in pins:
                record = report["cases"][entry["id"]]
                self.assertEqual(record["raw"], {"sha256": entry["sha256"], "bytes": entry["size"]})
                for method in ("fra01", "bz2_9", "zlib9", "zstd3"):
                    self.assertTrue(record[method]["exact"])
                self.assertEqual(record["fra01_initial_bytes"], record["fra01"]["bytes"])
            self.assertEqual(len(suites[name]), count)
        self.assertEqual(len(set.intersection(*suites.values())), 1)

    def test_all_accounting(self):
        for path in (PROJECT / "evidence").glob("*.json"):
            doc = json.loads(path.read_bytes())
            totals = Counter()
            blocks = transitions = edges = 0
            for row in doc["cases"].values():
                totals.update({m: row[m]["bytes"] for m in doc["totals"]})
                enc = row["fra01"]
                blocks += enc["blocks"]
                transitions += row["raw"]["bytes"] - enc["blocks"]
                edges += max(0, enc["blocks"] - 1)
                self.assertEqual(sum(enc["byte_components"].values()), enc["bytes"])
            self.assertEqual(dict(totals), doc["totals"])
            self.assertEqual(sum(doc["adjacent_winners"].values()), edges)
            self.assertEqual(set(doc["trials"]), set(map(str, cycle.frozen())))
            for trial in doc["trials"].values():
                self.assertEqual(trial["transitions"], transitions)
                self.assertEqual(sum(trial.get(k, 0) for k in ("winner", "tie", "larger")), blocks)

    def test_no_final_report_on_source_change(self):
        with tempfile.TemporaryDirectory(dir=safe_directory(RUNTIME)) as root:
            root = Path(root)
            src = root / "abc"
            src.write_bytes(b"abc")
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"schema": corpus.MANIFEST, "files": [dict(
                id="abc", path="abc", size=3, sha256=hashlib.sha256(b"abc").hexdigest(),
                provenance="test", licence="synthetic")]}))
            with patch.object(experiment, "measure", side_effect=lambda *_: src.write_bytes(b"def")):
                with self.assertRaisesRegex(ValueError, "source changed"):
                    experiment.evaluate(root, "external", (0,), manifest=manifest)
            self.assertFalse((root / "external.json").exists())
            self.assertEqual(len((root / "external-audit.jsonl").read_text().splitlines()), 4)

    def test_continuous_is_opt_in_interruptible_and_isolated(self):
        cli("cycle", "--generate", ok=False)
        cli("cycle", "--campaign", "../other", ok=False)
        campaign = "demo-" + uuid4().hex
        args = ["--campaign", campaign]
        cli("bench", "--split", "test", "--bank", "current", *args, ok=False)
        self.assertFalse((RUNTIME / "cycle" / campaign).exists())
        worker = subprocess.Popen([sys.executable, "-S", "-B", "-m", "fra01", "cycle",
                                   "--continuous", "--poll", "60", "--generate", *args],
                                  cwd=PROJECT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            state = RUNTIME / "cycle" / campaign
            for _ in range(200):
                if (state / "0001.json").exists():
                    break
                time.sleep(.05)
            self.assertTrue((state / "0001.json").is_file())
            worker.send_signal(signal.SIGTERM)
            stdout, stderr = worker.communicate(timeout=5)
            self.assertEqual(worker.returncode, 0, stderr)
            self.assertEqual(json.loads(stdout.splitlines()[-1])["reason"], "stopped")
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.communicate()
        original = corpus.samples("validation")["orbit-v-with-errors"]
        before = codec.encode(original, ids=cycle.history(state)[1])
        summary = cli("cycle", "--generate", *args)[-1]
        self.assertEqual(codec.decode(before), original)
        self.assertEqual(cli("status", *args)[-1]["records"], 2)
        self.assertEqual(cli("bench", "--split", "test", "--bank", "current", *args)[-1]["ids"],
                         summary["ids"])
        self.assertEqual(cli("bench", "--split", "test", *args)[-1]["ids"], list(cycle.frozen()))
