import unittest

from benchmark import analytical_status, benchmark_outcome, candidate_status, candidate_trial_status, codec_evidence


class BenchmarkOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.head = {"etag": '"source-v1"', "last_modified": "today", "content_length": "10"}

    def test_changed_final_source_validator_fails(self):
        after = {**self.head, "etag": '"source-v2"'}
        self.assertEqual(
            benchmark_outcome(self.head, after, False, 0, 0, True),
            (False, "failed", 1),
        )

    def test_unverified_derived_result_cannot_pass(self):
        self.assertEqual(
            benchmark_outcome(self.head, self.head, False, 0, 1, True),
            (True, "completed_unqualified", 2),
        )

    def test_missing_and_contradictory_codec_metadata_are_unverified(self):
        self.assertEqual(codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {}).get("status"), "missing")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC"}, {"COMPRESSION": "NONE"}).get("status"), "contradictory")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC"}, {"COMPRESSION": "LERC"}, {"COMPRESSION": "NONE"})["status"], "contradictory")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0"}, {"MAX_Z_ERROR": "0.1"})["status"], "contradictory")

    def test_lerc_zero_accepts_numeric_spellings_and_requires_zero(self):
        options = {"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0.0"})["status"], "matched")
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC", "MAX_Z_ERROR": 0.0})["status"], "matched")
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0.1"})["status"], "fallback")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0.1"}, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0.1"})["status"], "matched")
        nonzero = codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0.1"}, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0.1"})
        self.assertEqual(candidate_status(nonzero, False), "mismatch")

    def test_zstd_lerc_and_none_metadata(self):
        self.assertEqual(codec_evidence({"COMPRESS": "LERC_ZSTD", "MAX_Z_ERROR": "0"}, {"COMPRESSION": "LERC_ZSTD", "MAX_Z_ERROR": "0"})["status"], "matched")
        self.assertEqual(codec_evidence({"COMPRESS": "NONE"}, {"COMPRESSION": "NONE"})["status"], "matched")

    def test_unsupported_and_reconstruction_mismatch_never_qualify(self):
        evidence = codec_evidence({"COMPRESS": "LERC"}, {}, advertised=False)
        self.assertEqual(candidate_status(evidence, True), "unsupported")
        evidence = codec_evidence({"COMPRESS": "NONE"}, {"COMPRESSION": "NONE"})
        self.assertEqual(candidate_status(evidence, False), "mismatch")
        missing = codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {})
        self.assertEqual(candidate_status(missing, False), "mismatch")
        self.assertEqual(benchmark_outcome(self.head, self.head, False, 0, 0, True, unsupported_required=1), (True, "completed_unqualified", 2))
        self.assertEqual(benchmark_outcome(self.head, self.head, False, 1, 0, True), (True, "completed_unqualified", 2))

    def test_fallback_and_unknown_error_metadata_do_not_verify(self):
        self.assertEqual(codec_evidence({"COMPRESS": "LERC_ZSTD", "MAX_Z_ERROR": "0"}, {"COMPRESSION": "LERC"}, advertised={"COMPRESS": {"LERC", "LERC_ZSTD"}, "MAX_Z_ERROR": set()})["status"], "fallback")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "unknown"})["status"], "contradictory")
    def test_missing_error_and_numeric_failure_remain_unverified_or_contradictory(self):
        options = {"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC"})["status"], "missing")
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "nope"})["status"], "contradictory")
        self.assertEqual(codec_evidence(options, {"COMPRESSION": "LERC", "MAX_Z_ERROR": "-1"})["status"], "contradictory")

    def test_stored_tag_can_identify_compression_without_proving_error(self):
        result = codec_evidence({"COMPRESS": "NONE"}, {}, {"COMPRESSION": "NONE"})
        self.assertEqual(result["status"], "matched")
        self.assertEqual(codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {}, {"COMPRESSION": "LERC"})["status"], "missing")

    def test_fallback_is_distinct_and_never_qualifies(self):
        result = codec_evidence({"COMPRESS": "LERC_ZSTD", "MAX_Z_ERROR": "0"},
                                {"COMPRESSION": "LERC", "MAX_Z_ERROR": "0"},
                                advertised={"COMPRESS": {"LERC", "LERC_ZSTD"}, "MAX_Z_ERROR": set()})
        self.assertEqual(result["status"], "fallback")
        self.assertEqual(candidate_status(result, True), "fallback")

    def test_incomplete_analytical_validation_cannot_qualify(self):
        result = codec_evidence({"COMPRESS": "NONE"}, {"COMPRESSION": "NONE"})
        self.assertEqual(candidate_status(result, True, "incomplete"), "analytical_incomplete")
        self.assertEqual(benchmark_outcome(self.head, self.head, False, 0, 1, True), (True, "completed_unqualified", 2))

    def test_unsupported_required_candidate_cannot_qualify(self):
        result = codec_evidence({"COMPRESS": "LERC"}, {}, advertised=False)
        self.assertEqual(candidate_status(result, True), "unsupported")
        self.assertEqual(benchmark_outcome(self.head, self.head, False, 0, 0, True, 1), (True, "completed_unqualified", 2))

    def test_driver_capability_and_requested_value_stay_separate(self):
        advertised = {"COMPRESS": {"LERC"}, "MAX_Z_ERROR": set()}
        evidence = codec_evidence({"COMPRESS": "LERC", "MAX_Z_ERROR": "0"}, {"COMPRESSION": "LERC"}, advertised=advertised)
        self.assertEqual(evidence["requested_options"]["MAX_Z_ERROR"], "0")
        self.assertEqual(evidence["advertised_options"]["MAX_Z_ERROR"], [])
        self.assertEqual(evidence["status"], "missing")

    def test_tiff_compression_tag_identifies_uncompressed_output(self):
        self.assertEqual(codec_evidence({"COMPRESS": "NONE"}, {}, {"TIFFTAG_COMPRESSION": "1"})["status"], "matched")
        evidence = codec_evidence({"COMPRESS": "LERC"}, {}, {"TIFFTAG_COMPRESSION": "34887"})
        self.assertEqual(evidence["status"], "unverified")
        self.assertTrue(evidence["stored_compression_tag_unresolved"])

    def test_mask_or_block_size_mismatch_cannot_qualify(self):
        evidence = {"status": "matched"}
        checks = {"raw_values": True, "mask_values": False, "block_size": True}
        self.assertEqual(candidate_trial_status(evidence, checks), "candidate_failed")
        checks["mask_values"] = True
        checks["block_size"] = False
        self.assertEqual(candidate_trial_status(evidence, checks), "candidate_failed")
        self.assertEqual(benchmark_outcome(self.head, self.head, True, 0, 0, True), (True, "failed", 1))

    def test_predictor_is_verified_from_stored_metadata(self):
        options = {"COMPRESS": "ZSTD", "PREDICTOR": "3"}
        advertised = {"COMPRESS": {"ZSTD"}, "PREDICTOR": {"2", "3"}}
        missing = codec_evidence(options, {"COMPRESSION": "ZSTD"}, advertised=advertised)
        self.assertEqual(missing["status"], "missing")
        self.assertEqual(missing["predictor_verification"], "missing")
        mismatch = codec_evidence(options, {"COMPRESSION": "ZSTD", "PREDICTOR": "2"}, advertised=advertised)
        self.assertEqual(mismatch["status"], "fallback")
        exact = codec_evidence(options, {"COMPRESSION": "ZSTD", "PREDICTOR": "03"}, advertised=advertised)
        self.assertEqual(exact["status"], "matched")
        self.assertEqual(exact["predictor_verification"], "matched")

    def test_analytical_status_requires_all_products(self):
        exact = [{"status": "exact"}] * 3
        self.assertEqual(analytical_status(exact, 3), "exact")
        self.assertEqual(analytical_status(exact[:2], 3), "incomplete")
        self.assertEqual(analytical_status([*exact[:2], {"status": "mismatch"}], 3), "mismatch")
        self.assertEqual(analytical_status([{"status": "mismatch"}], 3), "mismatch")


if __name__ == "__main__":
    unittest.main()
