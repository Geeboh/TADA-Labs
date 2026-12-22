import unittest

from benchmark import benchmark_outcome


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


if __name__ == "__main__":
    unittest.main()
