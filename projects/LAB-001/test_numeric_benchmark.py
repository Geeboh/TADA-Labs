import hashlib
import json
import struct
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path
from benchmark import URL
from unittest.mock import patch

import numeric_benchmark as benchmark_runner
from numeric_benchmark import (
    BenchmarkVerificationError,
    _atomic_json_write,
    _load_prepared_window,
    _persist_prepared_window,
    attempt_paths,
    classify_run,
    prepared_input_dir,
    promote_verified_result,
    validate_window_payload,
)
from numeric_screen import decode as decode_screen

class BenchmarkIdentityTests(unittest.TestCase):
    def setUp(self):
        self.head = {
            "status": 200, "url": URL, "etag": '"pinned"',
            "last_modified": "Wed, 29 Nov 2023 03:50:05 GMT", "content_length": "95158170064",
        }
        self.raw = struct.pack("<ffff", 1.0, 2.0, 3.0, -9999.0)
        self.mask = bytes((255, 255, 255, 0))
        self.expected = {
            "window": (10, 20, 2, 2),
            "expected_sample_sha256": hashlib.sha256(self.raw).hexdigest(),
            "expected_mask_sha256": hashlib.sha256(self.mask).hexdigest(),
            "expected_valid": 3, "expected_nodata": 1,
        }
        self.observed = {"window": (10, 20, 2, 2)}

    def test_prepared_window_persists_exact_hash_bound_bytes_and_unique_run_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = prepared_input_dir(root, "run-one")
            second = prepared_input_dir(root, "run-two")
            self.assertNotEqual(first, second)
            first.mkdir(parents=True)
            spec = {**self.expected, "name": "synthetic window"}
            validation = validate_window_payload(
                self.observed, spec, (100, 100), self.raw, self.mask
            )
            record = _persist_prepared_window(
                first, 0, spec, self.raw, self.mask, self.head,
                validation["sample_sha256"], validation["mask_sha256"],
            )
            self.assertEqual((first / record["sample_file"]).read_bytes(), self.raw)
            self.assertEqual((first / record["mask_file"]).read_bytes(), self.mask)
            loaded_raw, loaded_mask, checked = _load_prepared_window(
                first, record, spec, self.expected, (100, 100)
            )
            self.assertEqual((loaded_raw, loaded_mask), (self.raw, self.mask))
            self.assertEqual(checked["sample_sha256"], self.expected["expected_sample_sha256"])
            self.assertEqual(checked["mask_sha256"], self.expected["expected_mask_sha256"])
            self.assertEqual(record["sample_sha256"], self.expected["expected_sample_sha256"])
            self.assertEqual(record["mask_sha256"], self.expected["expected_mask_sha256"])
            self.assertEqual(record["source_version"]["etag"], self.head["etag"])
            self.assertEqual(json_load(first / "window-00.json"), record)
    def test_identical_missing_source_validators_are_prerequisite_failure(self):
        missing = {**self.head, "etag": None, "last_modified": None}
        result = classify_run(missing, dict(missing), 5, 5)
        self.assertEqual((result["status"], result["exit_code"]), ("missing_prerequisite", 1))

    def test_changed_source_identity_fields_fail_closed(self):
        for field, value in (("etag", '"changed"'), ("last_modified", "later"),
                             ("content_length", "95158170065")):
            with self.subTest(field=field):
                result = classify_run(self.head, {**self.head, field: value}, 5, 5)
                self.assertEqual((result["status"], result["exit_code"]), ("failed", 1))

    def test_intentional_smoke_is_incomplete_not_completed(self):
        result = classify_run(self.head, dict(self.head), 1, 5)
        self.assertEqual((result["status"], result["exit_code"]), ("incomplete", 2))
        self.assertEqual(classify_run(self.head, dict(self.head), 5, 5)["status"], "completed")
        self.assertEqual(classify_run(self.head, dict(self.head), 5, 5, checks_passed=False)["exit_code"], 1)

    def test_exact_range_sample_hash_mask_hash_and_counts_are_required(self):
        self.assertEqual(validate_window_payload(self.observed, self.expected, (100, 100),
                                                 self.raw, self.mask)["valid"], 3)
        with self.assertRaisesRegex(BenchmarkVerificationError, "range"):
            validate_window_payload({"window": (10, 21, 2, 2)}, self.expected,
                                    (100, 100), self.raw, self.mask)
        with self.assertRaisesRegex(BenchmarkVerificationError, "sample hash"):
            validate_window_payload(self.observed, self.expected, (100, 100), self.raw[:-1] + b"x", self.mask)
        with self.assertRaisesRegex(BenchmarkVerificationError, "mask hash"):
            validate_window_payload(self.observed, self.expected, (100, 100), self.raw,
                                    bytes((255, 255, 0, 255)))
        with self.assertRaisesRegex(BenchmarkVerificationError, "valid/nodata"):
            validate_window_payload(self.observed, {**self.expected, "expected_valid": 2},
                                    (100, 100), self.raw, self.mask)
        outside = (99, 99, 2, 2)
        with self.assertRaisesRegex(BenchmarkVerificationError, "outside source grid"):
            validate_window_payload({"window": outside}, {**self.expected, "window": outside},
                                    (100, 100), self.raw, self.mask)

    def test_failed_promotion_preserves_preliminary_checkpoint_and_uses_unique_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preliminary = root / "increment3-numeric-evidence.json"
            preliminary.write_bytes(b"preliminary checkpoint\n")
            run_id, attempt, evidence = attempt_paths(root, "one")
            other_run_id, other_attempt, other_evidence = attempt_paths(root, "two")
            self.assertEqual(evidence.name, "increment3-specialized-numeric-evidence.json")
            self.assertEqual(evidence.parent.name, "verified-results")
            self.assertNotEqual(evidence, preliminary)
            self.assertNotEqual(run_id, other_run_id)
            self.assertNotEqual(attempt, other_attempt)
            self.assertEqual(evidence, other_evidence)
            _atomic_json_write(attempt, {"status": "failed", "reason": "test"})
            for result in ({"status": "failed", "verified": False},
                           {"status": "incomplete", "verified": False}):
                with self.subTest(status=result["status"]):
                    with self.assertRaisesRegex(ValueError, "only a completed verified run"):
                        promote_verified_result(result, evidence, attempt.parent)
            self.assertEqual(preliminary.read_bytes(), b"preliminary checkpoint\n")
            self.assertFalse(evidence.exists())

    def test_successful_promotion_is_atomic_and_leaves_preliminary_checkpoint_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preliminary = root / "increment3-numeric-evidence.json"
            preliminary.write_bytes(b"preliminary checkpoint\n")
            _, attempt, evidence = attempt_paths(root, "verified")
            self.assertNotEqual(evidence, preliminary)
            complete = {
                "status": "completed", "verified": True, "run_id": "verified",
                "source_url": URL, "head_before": self.head, "head_after": self.head,
                "prepared_inputs_dir": str(prepared_input_dir(root, "verified")),
                "prepared_manifest_path": str(prepared_input_dir(root, "verified") / "manifest.json"),
                "worker_results_dir": str(prepared_input_dir(root, "verified") / "worker-results"),
                "gdal_version": "test", "environment_packages": {}, "block_sizes": [32],
                "trials_per_candidate_at_256": 3,
                "trials_for_selected_fixed_and_adaptive_methods_at_all_sizes": 3,
                "elapsed_seconds_including_window_reads_and_isolated_workers": 1.0,
                "worker_processes_per_window": 1,
                "candidate_configs": {"pco": {"wrapper": "pcodec.wrapped"}},
                "gtiff_baseline_predictor3_zstd_complete_bytes_from_increment2": 13,
                "windows": [{
                    "name": "synthetic", "window": [0, 0, 1, 1],
                    "sample_sha256": "a" * 64, "mask_sha256": "b" * 64,
                    "expected_valid": 1, "expected_nodata": 0,
                    "window_read_seconds_includes_gdal_vsi_io": 0.01,
                    "prepared_input_read_seconds": 0.02, "input_origin": "prepared-reuse",
                    "dataset_metadata_bytes": 99,
                    "prepared_inputs_dir": str(root / "raw"),
                    "candidates": {"pco": {
                        "peak_rss_kib": 1234, "peak_rss_scope": "one child",
                        "block_sizes": {"32": {
                            "block_count": 1, "complete_container_bytes": 500,
                            "container_layout": {"header_bytes": 10, "index_length": 28},
                            "warmup_verified_screen_pass": {
                                "encode_wall_seconds": 0.1, "encode_cpu_seconds": 0.2,
                                "pco_page_bytes": 100,
                            },
                            "timing_sample_kind": "three-trial median",
                            "three_trial_timing": {
                                "trials": 3, "encode_wall_seconds_median": 0.1,
                                "decode_wall_seconds_median": 0.02,
                                "encode_cpu_seconds_median": 0.1,
                                "decode_cpu_seconds_median": 0.02,
                            },
                            "pco_bitwise_accepted_blocks": 1, "pco_fallback_blocks": 0,
                            "fallback_reasons": {}, "fallback_candidate_counts": {},
                            "block_frame_bytes_by_index": [500] * 10000,
                            "selected_block_candidate_by_index": ["pco"] * 10000,
                        }},
                    }},
                }],
                "notes": [],
            }
            promoted = promote_verified_result(complete, evidence, attempt.parent)
            self.assertEqual(promoted["run_id"], "verified")
            self.assertTrue(json_load(evidence)["verified"])
            promoted_text = evidence.read_text()
            self.assertNotIn(str(root), promoted_text)
            for omitted in (
                "prepared_inputs_dir", "prepared_manifest_path", "worker_results_dir",
                "block_frame_bytes_by_index", "selected_block_candidate_by_index",
            ):
                self.assertNotIn(omitted, promoted_text)
            self.assertIn("complete_container_bytes", promoted_text)
            self.assertIn("encode_cpu_seconds_median", promoted_text)
            self.assertIn("pco_bitwise_accepted_blocks", promoted_text)
            self.assertLess(evidence.stat().st_size, 12_000)
            self.assertEqual(evidence.read_text().count("\n"), 1)
            self.assertEqual(preliminary.read_bytes(), b"preliminary checkpoint\n")

    def test_resume_aborts_before_source_read_when_head_version_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prepared_source = root / "prior.prepared"
            prepared_source.mkdir()
            (prepared_source / "manifest.json").write_text(json.dumps({
                "format": "lab001-prepared-float32-mask-v1",
                "run_id": "prior",
                "source_version": {
                    "url": URL, "etag": '"old"', "last_modified": self.head["last_modified"],
                    "content_length": self.head["content_length"],
                },
                "windows": [],
            }))
            prepared_output = root / "new.prepared"
            from osgeo import gdal
            with patch.object(benchmark_runner, "prepared_input_dir", return_value=prepared_output), \
                 patch.object(benchmark_runner, "candidate_configs", return_value={}), \
                 patch.object(benchmark_runner, "head", return_value=self.head), \
                 patch.object(gdal, "Open") as open_source, \
                 self.assertRaisesRegex(
                     BenchmarkVerificationError, "different source validators"
                 ):
                benchmark_runner._run_matrix(
                    [], "resume", prepared_source_dir=str(prepared_source)
                )
            open_source.assert_not_called()

    def test_resume_cli_forwards_prepared_dir_before_source_matrix_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prepared_dir = root / ".runtime" / "numeric-benchmark-attempts" / "prior.prepared"
            attempt = root / ".runtime" / "numeric-benchmark-attempts" / "resume.json"
            evidence = root / "increment3-specialized-numeric-evidence.json"
            complete = {
                "head_before": self.head, "head_after": self.head,
                "windows": [{} for _ in benchmark_runner.WINDOWS],
                "prepared_inputs_dir": str(prepared_dir),
                "prepared_manifest_path": str(prepared_dir / "manifest.json"),
                "notes": [],
            }
            with patch.object(benchmark_runner.sys, "argv", [
                "numeric_benchmark.py", f"--resume-prepared={prepared_dir}",
            ]), patch.object(
                benchmark_runner, "attempt_paths",
                return_value=("resume", attempt, evidence),
            ), patch.object(
                benchmark_runner, "_run_matrix", return_value=complete,
            ) as run_matrix, patch.object(
                benchmark_runner, "promote_verified_result",
            ):
                exit_code = benchmark_runner.main()
            self.assertEqual(exit_code, 0)
            run_matrix.assert_called_once_with(
                benchmark_runner.WINDOWS, "resume", prepared_source_dir=str(prepared_dir)
            )
            self.assertEqual(json_load(attempt)["status"], "completed")
            full_result = attempt.parent.parent / "verified-results" / "resume.full.json"
            self.assertTrue(full_result.exists())
            self.assertEqual(json_load(full_result)["prepared_inputs_dir"], str(prepared_dir))

    def test_adaptive_numeric_exact_choice_uses_exact_candidate_encoder(self):
        raw = struct.pack("<6f", 1.0, 1.5, 2.0, 2.5, 3.0, 3.5)
        mask = bytes([255]) * 6
        frame, reason, selected, _ = benchmark_runner._encode_one(
            benchmark_runner.ADAPTIVE_CANDIDATE, raw, mask, 3, 2,
            choice={"candidate": "numeric-exact", "fallback": "zlib"},
        )
        self.assertIsNone(reason)
        self.assertEqual(selected, "numeric-exact")
        self.assertEqual(decode_screen(frame)["sample"], raw)

    def test_system_python_import_does_not_resolve_codec_packages(self):
        project_dir = str(Path(benchmark_runner.__file__).resolve().parent)
        source = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import numeric_benchmark; assert len(numeric_benchmark.CODEC_CANDIDATES) == 12"
        )
        result = subprocess.run([sys.executable, "-S", "-c", source, project_dir],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_codec_dependency_creates_prerequisite_attempt_before_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempt = root / ".runtime" / "attempts" / "missing-codec.json"
            preliminary = root / "increment3-numeric-evidence.json"
            evidence = root / "increment3-specialized-numeric-evidence.json"
            preliminary.write_bytes(b"previous verified result\n")
            with patch.object(benchmark_runner.sys, "argv", ["numeric_benchmark.py"]), \
                 patch.object(benchmark_runner, "attempt_paths",
                              return_value=("missing-codec", attempt, evidence)), \
                 patch.object(benchmark_runner, "candidate_configs",
                              side_effect=ModuleNotFoundError("zstandard")), \
                 patch.object(benchmark_runner, "head") as head:
                exit_code = benchmark_runner.main()
            head.assert_not_called()
            self.assertEqual(exit_code, 1)
            record = json_load(attempt)
            self.assertEqual((record["status"], record["failure_kind"]),
                             ("missing_prerequisite", "missing_prerequisite"))
            self.assertIn("zstandard", record["reason"])
            self.assertEqual(preliminary.read_bytes(), b"previous verified result\n")
            self.assertFalse(evidence.exists())

    def test_keyboard_interrupt_records_stopped_attempt_and_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempts = root / ".runtime" / "attempts"
            attempt = attempts / "interrupted.json"
            preliminary = root / "increment3-numeric-evidence.json"
            evidence = root / "increment3-specialized-numeric-evidence.json"
            preliminary.write_bytes(b"previous verified result\n")
            with patch.object(benchmark_runner.sys, "argv", ["numeric_benchmark.py"]), \
                 patch.object(benchmark_runner, "attempt_paths",
                              return_value=("interrupted", attempt, evidence)), \
                 patch.object(benchmark_runner, "_run_matrix", side_effect=KeyboardInterrupt):
                exit_code = benchmark_runner.main()
            self.assertEqual(exit_code, 2)
            record = json_load(attempt)
            self.assertEqual((record["status"], record["failure_kind"], record["reason"]),
                             ("stopped", "interrupted", "KeyboardInterrupt"))
            self.assertEqual(preliminary.read_bytes(), b"previous verified result\n")
            self.assertFalse(evidence.exists())

    def test_pco_bitwise_mismatch_uses_exact_fallback_frame(self):
        raw = struct.pack("<6I", 0, 0x80000000, 1, 0x7FC12345, 0x7F800000, 0x3F800000)
        mask = bytes((255, 255, 255, 255, 255, 0))
        with patch.object(
            benchmark_runner, "decode",
            return_value={"sample": b"not-the-input", "mask": mask},
        ):
            frame, reason, selected, stages = benchmark_runner._encode_one(
                "pco", raw, mask, 3, 2, fallback="byte-shuffle+zstd"
            )
        self.assertEqual(selected, "byte-shuffle+zstd")
        self.assertIn("round-trip mismatch", reason)
        self.assertGreater(stages["roundtrip_validation_wall_seconds"], 0)
        decoded = decode_screen(frame)
        self.assertEqual(decoded["sample"], raw)
        self.assertEqual(decoded["mask"], mask)
def json_load(path):
    import json
    return json.loads(path.read_text())


if __name__ == "__main__":
    unittest.main()
