import unittest
import json

from receipt_model import (ReceiptStore, compact_json_length, cumulative_size_model,
                           compare_strategies, range_record, recover_query)


def result(value, evidence):
    return {"bytes": value, "source_version": "v1", "rights_ref": "rights-v1",
            "provenance_ref": "provenance-v1", "evidence_refs": [evidence],
            "full_object_sha256": None}

class ReceiptSizeTests(unittest.TestCase):
    def test_range_record_boundaries_without_payload_allocation(self):
        record = range_record(8, length=4, object_bytes=12)
        self.assertEqual(set(record), {"offset", "length", "status", "content_range", "sha256"})
        self.assertEqual(record["content_range"], "bytes 8-11/12")
        self.assertEqual(range_record(0, length=4 * 1024**2)["length"], 4 * 1024**2)
        for args in ((-1, 1, 12), (True, 1, 12), (0, 0, 12),
                     (0, 4 * 1024**2 + 1, 8 * 1024**2),
                     (9, 4, 12), (0.5, 1, 12)):
            with self.assertRaises(ValueError):
                range_record(args[0], args[1], args[2])

    def test_partial_records_never_claim_full_object_digest(self):
        store = ReceiptStore(version="v1")
        partial = result("bytes", "range-sha256")
        store.add("q", partial)
        store.checkpoint()
        snapshot = store.snapshot()
        self.assertIsNone(json.loads(snapshot["root"]["body"])["full_object_sha256"])
        self.assertIsNone(json.loads(store._checkpoint["body"])["full_object_sha256"])
        page_record = json.loads(snapshot["pages"][0]["body"])[0][1]
        self.assertIsNone(page_record["full_object_sha256"])
        self.assertNotIn("full_object_sha256", range_record(0))
        invalid = dict(partial, full_object_sha256="f" * 64)
        with self.assertRaises(ValueError):
            store.add("bad", invalid)

    def test_exact_expansion_uses_consecutive_contract_shaped_records(self):
        model = cumulative_size_model(windows=3, ranges_per_window=2,
                                      extra_entry_count=5)
        lengths = [compact_json_length(range_record(i * 4096)) for i in range(6)]
        receipts = [798 + sum(lengths[:2 * w]) + max(0, 2 * w - 1)
                    for w in range(1, 4)]
        self.assertEqual(model["record_bytes"], sum(lengths))
        self.assertEqual(model["last_receipt_bytes"], receipts[-1])
        self.assertEqual(model["cumulative_receipt_bytes"], sum(receipts))
        self.assertEqual(model["entries"], 12)
        self.assertEqual(model["extra_receipt_bytes"],
                         798 + sum(compact_json_length(range_record(i * 4096))
                                   for i in range(5)) + 4)
        self.assertIn("synthetic values, not historical trace", model["schema"])

    def test_full_and_11890_entry_targets_are_reported_without_tuning(self):
        model = cumulative_size_model()
        self.assertEqual(model["cumulative_receipt_bytes"], 879_434_274)
        self.assertEqual(model["last_receipt_bytes"], 1_762_650)
        self.assertEqual(model["extra_receipt_bytes"], 2_097_180)

    def test_reusable_pages_recover_exact_query_after_interruption(self):
        store = ReceiptStore(version="v1")
        store.add("q1", result("ab", "r1"))
        store.add("q2", result("cd", "r2"))
        store.add("q3", result("ef", "r3"))
        store.checkpoint()
        self.assertEqual(len(store.snapshot()["pages"]), 3)
        expected = store.query("q3")

        store.interrupt_next = "before_root"
        with self.assertRaises(InterruptedError):
            store.add("q4", result("gh", "r4"))
        self.assertEqual(store.query("q3"), expected)
        store.resume()
        store.add("q4", result("gh", "r4"))
        self.assertEqual(store.query("q4"), result("gh", "r4"))
    def test_corrupt_missing_stale_version_and_checkpoint_refusal(self):
        for broken in ("corrupt", "missing", "root"):
            store = ReceiptStore(version="v1")
            store.add("q", result("x", "r"))
            store.checkpoint()
            checkpoint = store._checkpoint["digest"]
            if broken == "corrupt":
                store.corrupt_page(0)
            elif broken == "missing":
                store.remove_page(0)
            else:
                store.corrupt_root()
            with self.assertRaises(ValueError):
                store.checkpoint()
            self.assertEqual(store._checkpoint["digest"], checkpoint)
            with self.assertRaises(ValueError):
                recover_query(store.snapshot(), "q", "v1")
        store = ReceiptStore(version="v1")
        store.add("q", result("x", "r"))
        snapshot, stale = store.stale_validator()
        with self.assertRaises(ValueError):
            recover_query(snapshot, "q", stale)
        with self.assertRaises(ValueError):
            recover_query(snapshot, "q", "v2")

    def test_repeated_request_is_idempotent(self):
        store = ReceiptStore(version="v1")
        record = result("x", "r")
        store.add("q", record)
        first = store.snapshot()
        store.add("q", record)
        self.assertEqual(store.snapshot(), first)
        with self.assertRaises(ValueError):
            store.add("q", result("different", "r"))

    def test_interruption_never_advances_verified_checkpoint(self):
        for phase in ("transfer", "proof", "before_root"):
            store = ReceiptStore(version="v1")
            stable = result("ok", "r0")
            store.add("stable", stable)
            store.checkpoint()
            checkpoint_digest = store._checkpoint["digest"]
            root_digest = store._root["digest"]
            store.interrupt_next = phase
            with self.assertRaises(InterruptedError):
                store.add("new", result("no", "r1"))
            self.assertEqual(store._checkpoint["digest"], checkpoint_digest)
            self.assertEqual(store._root["digest"], root_digest)
            store.resume()
            self.assertEqual(store.query("stable"), stable)
            with self.assertRaises(KeyError):
                store.query("new")
            store.add("new", result("no", "r1"))
            self.assertEqual(store.query("new"), result("no", "r1"))

    def test_incremental_counters_and_strategy_comparison(self):
        store = ReceiptStore(version="v1")
        store.add("q", result("x", "r"))
        store.checkpoint()
        store.query("q")
        stats = store.stats()
        self.assertEqual(stats["writes"], 3)
        self.assertEqual(stats["records_revalidated"], 1)
        self.assertEqual(stats["recovery_reads"], 2)
        self.assertIsNone(stats["physical_io_bytes"])
        indexed = compare_strategies(windows=2, ranges_per_window=2)[
            "immutable_batches_proof_root_checkpoint"]
        self.assertEqual(indexed["objects"], 6)
        self.assertEqual(indexed["writes"], 7)
        self.assertEqual(indexed["records_revalidated"], 4)
        self.assertGreater(indexed["bytes_generated"], indexed["batch_bytes"])
        self.assertGreater(indexed["update_amplification"], 1)


if __name__ == "__main__":
    unittest.main()
