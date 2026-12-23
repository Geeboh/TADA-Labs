"""Offline receipt-size model and deterministic interruption-recovery fixture."""

import hashlib
import json


def compact_json_length(value):
    """Return UTF-8 byte length of canonical compact JSON."""
    return len(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def range_record(offset, length=4096, object_bytes=95158170064, digest="0" * 64):
    """Build a contract-shaped (not historical) strict HTTP range record."""
    if (type(offset) is not int or offset < 0 or type(length) is not int
            or not 0 < length <= 4 * 1024**2 or type(object_bytes) is not int
            or object_bytes <= 0 or offset + length > object_bytes):
        raise ValueError("invalid bounded range")
    return {"offset": offset, "length": length, "status": 206,
            "content_range": f"bytes {offset}-{offset + length - 1}/{object_bytes}",
            "sha256": digest}

def cumulative_size_model(windows=1000, ranges_per_window=10, *, offset_start=0,
                          range_bytes=4096, object_bytes=95158170064,
                          envelope_bytes=798, extra_entry_count=11890):
    """Count consecutive synthetic contract-shaped ranges without disk output.
    The supplied envelope includes the empty-array ``[]`` bytes. Replacing it
    with records adds record bytes and commas, but no extra delimiters.

    The 798-byte envelope and consecutive offsets are model assumptions, not
    historical receipt evidence.
    """
    if windows < 1 or ranges_per_window < 1 or range_bytes < 1 or extra_entry_count < 0:
        raise ValueError("counts and range_bytes must be positive")
    if offset_start < 0 or envelope_bytes < 0:
        raise ValueError("offset and envelope bytes must be nonnegative")
    count = windows * ranges_per_window
    records = [range_record(offset_start + i * range_bytes, range_bytes, object_bytes)
               for i in range(count)]
    lengths = [compact_json_length(record) for record in records]
    cumulative_bytes = 0
    cumulative = 0
    receipt_lengths = []
    for window in range(1, windows + 1):
        added = lengths[(window - 1) * ranges_per_window:window * ranges_per_window]
        cumulative_bytes += sum(added)
        entries = window * ranges_per_window
        receipt_length = envelope_bytes + cumulative_bytes + max(0, entries - 1)
        receipt_lengths.append(receipt_length)
        cumulative += receipt_length
    extra_records = [range_record(offset_start + i * range_bytes, range_bytes, object_bytes)
                     for i in range(extra_entry_count)]
    extra = envelope_bytes + sum(map(compact_json_length, extra_records)) + max(0, extra_entry_count - 1)
    return {
        "windows": windows, "ranges_per_window": ranges_per_window,
        "entries": windows * (windows + 1) // 2 * ranges_per_window,
        "modeled_records": count, "record_bytes": sum(lengths),
        "array_delimiter_bytes_per_receipt": 0,
        "array_commas_cumulative_bytes": sum(max(0, w * ranges_per_window - 1)
                                             for w in range(1, windows + 1)),
        "cumulative_receipt_bytes": cumulative,
        "last_receipt_bytes": receipt_lengths[-1],
        "extra_entry_count": extra_entry_count,
        "extra_receipt_bytes": extra,
        "synthetic_offset_start": offset_start, "synthetic_offset_step": range_bytes,
        "envelope_bytes_assumption": envelope_bytes,
        "schema": "tada.terrain-source-partial/v1 shape; synthetic values, not historical trace",
    }


def _digest(data):
    return hashlib.sha256(data).hexdigest()



def compare_strategies(windows=1000, ranges_per_window=10, *, offset_start=0,
                       range_bytes=4096, object_bytes=95158170064,
                       envelope_bytes=798):
    """Compare cumulative receipts with immutable batches, proof pages and root."""
    cumulative = cumulative_size_model(
        windows, ranges_per_window, offset_start=offset_start, range_bytes=range_bytes,
        object_bytes=object_bytes, envelope_bytes=envelope_bytes, extra_entry_count=0)
    batches, proof_pages, page_digests = [], [], []
    generated = writes = record_count = 0
    for window in range(windows):
        records = [range_record(offset_start + (window * ranges_per_window + n) * range_bytes,
                                range_bytes, object_bytes)
                   for n in range(ranges_per_window)]
        encoded = [json.dumps(r, sort_keys=True, separators=(",", ":")).encode()
                   for r in records]
        batch = b"[" + b",".join(encoded) + b"]"
        queries = {f"w{window:04d}-r{n:02d}": {
            "source_version": "synthetic-v1", "rights_ref": "rights-v1",
            "provenance_ref": "provenance-v1", "evidence_refs": [_digest(encoded[n])],
            "full_object_sha256": None} for n in range(ranges_per_window)}
        proof = json.dumps({"batch_sha256": _digest(batch), "queries": queries},
                           sort_keys=True, separators=(",", ":")).encode()
        batches.append(batch)
        proof_pages.append(proof)
        page_digests.append(_digest(proof))
        root = json.dumps({"version": "synthetic-v1", "pages": page_digests,
                           "full_object_sha256": None},
                          sort_keys=True, separators=(",", ":")).encode()
        generated += len(batch) + len(proof) + len(root)
        writes += 3
        record_count += len(records)
    checkpoint = json.dumps({"version": "synthetic-v1", "root_sha256": _digest(root),
                             "full_object_sha256": None},
                            sort_keys=True, separators=(",", ":")).encode()
    generated += len(checkpoint)
    writes += 1
    batch_bytes = sum(map(len, batches))
    retained = batch_bytes + sum(map(len, proof_pages)) + len(root) + len(checkpoint)
    object_count = len(batches) + len(proof_pages) + 2
    return {
        "cumulative_receipts": cumulative["cumulative_receipt_bytes"],
        "last_cumulative_receipt": cumulative["last_receipt_bytes"],
        "immutable_batches_proof_root_checkpoint": {
            "batch_bytes": batch_bytes, "bytes_generated": generated,
            "bytes_retained": retained, "objects": object_count,
            "records_revalidated": record_count, "writes": writes,
            "recovery_reads": object_count,
            "update_amplification": generated / max(1, batch_bytes),
            "physical_io_bytes": None,
            "assumption": "synthetic canonical JSON size; physical I/O unmeasured",
        },
    }


class ReceiptStore:
    """In-memory model with one immutable query record per page."""

    def __init__(self, version):
        self.version = version
        self._records = {}
        self._pages = []
        self._root = None
        self._checkpoint = None
        self.interrupt_next = None
        self.counters = {"bytes_generated": 0, "bytes_retained": 0,
                         "objects": 0, "records_revalidated": 0,
                         "writes": 0, "recovery_reads": 0}

    def add(self, query_id, result):
        required = {"source_version", "rights_ref", "provenance_ref",
                    "evidence_refs", "full_object_sha256"}
        if not isinstance(result, dict) or not required <= result.keys():
            raise ValueError("synthetic result needs source, rights, provenance and evidence refs")
        if result["full_object_sha256"] is not None:
            raise ValueError("partial evidence cannot claim a full-object digest")
        if result["source_version"] != self.version:
            raise ValueError("source version mismatch")
        old = self._records.get(query_id)
        if old is not None:
            if old != result:
                raise ValueError("repeated query differs")
            return
        phase = self.interrupt_next
        self.interrupt_next = None
        page_body = json.dumps([[query_id, result]], sort_keys=True,
                               separators=(",", ":")).encode()
        page = {"body": page_body, "digest": _digest(page_body)}
        root_pages = [p["digest"] for p in self._pages] + [page["digest"]]
        root_body = json.dumps({"version": self.version, "pages": root_pages,
                                "full_object_sha256": None},
                               sort_keys=True, separators=(",", ":")).encode()
        root = {"body": root_body, "digest": _digest(root_body)}
        self.counters["bytes_generated"] += len(page_body) + len(root_body)
        if phase == "transfer":
            raise InterruptedError("interrupted during transfer")
        if phase == "proof":
            raise InterruptedError("interrupted during proof")
        if phase == "before_root":
            raise InterruptedError("interrupted before root publication")
        self._pages.append(page)
        self._root = root
        self._records[query_id] = result
        self.counters["writes"] += 2
        self._update_retained()

    def _update_retained(self):
        checkpoint_bytes = len(self._checkpoint["body"]) if self._checkpoint else 0
        self.counters["bytes_retained"] = (sum(len(p["body"]) for p in self._pages)
                                           + len(self._root["body"]) + checkpoint_bytes)
        self.counters["objects"] = len(self._pages) + 1 + bool(self._checkpoint)

    def checkpoint(self):
        snapshot = self.snapshot()
        recover_query(snapshot, None, self.version)
        body = json.dumps({"version": self.version, "root_sha256": self._root["digest"],
                           "full_object_sha256": None},
                          sort_keys=True, separators=(",", ":")).encode()
        self.counters["bytes_generated"] += len(body)
        self._checkpoint = {"body": body, "digest": _digest(body), "snapshot": snapshot}
        self.counters["writes"] += 1
        self._update_retained()

    def resume(self):
        if self._checkpoint is None:
            raise ValueError("no verified checkpoint")
        checkpoint = self._checkpoint
        if _digest(checkpoint["body"]) != checkpoint["digest"]:
            raise ValueError("corrupt checkpoint")
        header = json.loads(checkpoint["body"])
        if header["version"] != self.version:
            raise ValueError("stale checkpoint version")
        restored = recover_query(checkpoint["snapshot"], None, self.version)
        if restored["root"]["digest"] != header["root_sha256"]:
            raise ValueError("checkpoint root mismatch")
        self.counters["recovery_reads"] += len(restored["pages"]) + 1
        self.counters["records_revalidated"] += sum(
            len(json.loads(page["body"])) for page in restored["pages"])
        self._records = restored["records"]
        self._pages, self._root = restored["pages"], restored["root"]
        self._update_retained()

    def snapshot(self):
        return {"version": self.version, "records": dict(self._records),
                "pages": [dict(p) for p in self._pages],
                "root": dict(self._root) if self._root else None}

    def query(self, query_id):
        self.counters["recovery_reads"] += len(self._pages) + 1
        self.counters["records_revalidated"] += len(self._pages)
        return recover_query(self.snapshot(), query_id, self.version)

    def stats(self):
        result = dict(self.counters)
        result["physical_io_bytes"] = None
        result["update_amplification"] = (
            result["bytes_generated"] / max(1, sum(len(p["body"]) for p in self._pages)))
        return result

    def corrupt_page(self, index):
        self._pages[index]["body"] += b"!"

    def remove_page(self, index):
        del self._pages[index]

    def corrupt_root(self):
        self._root["body"] += b"!"

    def stale_validator(self):
        return self.snapshot(), self.version + "-stale"


def recover_query(snapshot, query_id, version):
    """Verify root/version/pages and return exact query result plus evidence."""
    if snapshot["version"] != version:
        raise ValueError("stale validator or mismatched version")
    root = snapshot["root"]
    if root is None or _digest(root["body"]) != root["digest"]:
        raise ValueError("missing or corrupt root")
    header = json.loads(root["body"])
    if header["version"] != version:
        raise ValueError("root version mismatch")
    if header.get("full_object_sha256", "missing") is not None:
        raise ValueError("partial root must have no full-object digest")
    records = {}
    for page, digest in zip(snapshot["pages"], header["pages"]):
        if _digest(page["body"]) != page["digest"] or page["digest"] != digest:
            raise ValueError("missing or corrupt page")
        records.update(json.loads(page["body"]))
    if len(header["pages"]) != len(snapshot["pages"]):
        raise ValueError("missing page")
    if query_id is None:
        return {"records": records, "pages": snapshot["pages"], "root": root}
    if query_id not in records:
        raise KeyError(query_id)
    return records[query_id]
