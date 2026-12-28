"""Disposable, matched direct-WAL vs partitioned-receipt publication screen.

Does not open an installed ATHENA ledger. Measures publication latency and
the separate cost of projecting and retiring every receipt, without claiming
that storage-device write amplification or useful science is measured.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time

from .result_journal import Journal, digest, encode


def connection(path):
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA synchronous=FULL")
    return db


def fixture(workers, records, size):
    from hashlib import shake_256
    return [[(f"{i:04d}:{k:04d}", {"payload": shake_256(f"{i}:{k}".encode()).hexdigest(size//2)})
             for k in range(records)] for i in range(workers)]


def quantiles(values):
    import math
    ordered = sorted(values)
    return {name: round(1000*ordered[max(0, math.ceil(p*len(ordered))-1)], 4)
            for name,p in (("p50", .5), ("p95", .95), ("p99", .99), ("max", 1))}


def arm(root, rows, candidate):
    base = root / ("journal" if candidate else "sqlite")
    base.mkdir()
    path = base / "fixture.db"
    journal = Journal(base) if candidate else None
    workers = len(rows)
    barrier = threading.Barrier(workers, timeout=20)
    with closing(connection(path)) as sink:
        if sink.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
            raise RuntimeError("WAL unavailable")
        with sink:
            sink.execute("CREATE TABLE evidence(key TEXT PRIMARY KEY, body TEXT NOT NULL)")
        def writer(batch):
            conn = None if candidate else connection(path)
            timings = []
            try:
                barrier.wait()
                for key, body in batch:
                    start = time.perf_counter()
                    if candidate:
                        journal.append(key, body)
                    else:
                        with conn:
                            conn.execute("INSERT INTO evidence VALUES(?,?)", (key, encode(body).decode()))
                    timings.append(time.perf_counter()-start)
            finally:
                if conn is not None:
                    conn.close()
            return timings
        start = time.perf_counter()
        cpu = time.process_time()
        with ThreadPoolExecutor(workers) as pool:
            latency = [x for batch in pool.map(writer, rows) for x in batch]
        published = time.perf_counter()-start
        publication_cpu = time.process_time()-cpu
        pending = list(journal.pending()) if candidate else []
        partitions = len({p.parent for p in pending})
        publication_bytes = sum(p.stat().st_size for p in base.rglob("*") if p.is_file())
        projection_start = time.perf_counter()
        for p in pending:
            item = journal.read(p)
            with sink:
                sink.execute("INSERT INTO evidence VALUES(?,?)",
                             (item["key"], encode(item["body"]).decode()))
            journal.retire(p, item)
        projection = time.perf_counter()-projection_start
        total = time.perf_counter()-start
        total_cpu = time.process_time()-cpu
        actual = sink.execute("SELECT key,body FROM evidence ORDER BY key").fetchall()
        expected = sorted((key, encode(body).decode()) for batch in rows for key,body in batch)
        if (actual != expected or sink.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or candidate and list(journal.pending())):
            raise RuntimeError("Exact recovery/projection check failed")
    return dict(arm="journal" if candidate else "sqlite", records=len(actual),
                publication_seconds=published, publication_records_per_second=len(actual)/published,
                publication_latency_ms=quantiles(latency), projection_seconds=projection,
                total_seconds=total, total_cpu_seconds=total_cpu,
                publication_cpu_seconds=publication_cpu, logical_file_bytes_after_publication=publication_bytes,
                partitions_used=partitions, output_sha256=digest(encode(actual)))


def run(workers=48, records=16, size=1024, scratch=None):
    if not (1 <= workers <= 64 and 1 <= records <= 256 and 2 <= size <= 16384 and size%2 == 0
            and workers*records*size <= 128 << 20):
        raise ValueError("Outside bounded benchmark workload")
    rows = fixture(workers, records, size)
    with tempfile.TemporaryDirectory(prefix="athena-journal-benchmark-", dir=scratch) as d:
        root = Path(d)
        arms = []
        for index, candidate in enumerate((False,True,True,False)):
            directory = root / str(index)
            directory.mkdir()
            arms.append(arm(directory, rows, candidate))
    if len({a["output_sha256"] for a in arms}) != 1:
        raise RuntimeError("Matched arms disagree")
    return dict(protocol="result-journal-screen-v1", workers=workers, records_per_worker=records,
                payload_hex_chars=size, order="ABBA", arms=arms,
                limitations=["Synthetic records, threads in one process, local disposable filesystem",
                             "Both paths acknowledge durable publication; journal projection measured separately",
                             "No production ledger, useful scientific throughput, power failure, ZFS or energy measurements",
                             "Logical file sizes are not physical bytes written; timings are host-specific"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=48)
    parser.add_argument("--records", type=int, default=16)
    parser.add_argument("--size", type=int, default=1024)
    parser.add_argument("--scratch", type=Path, help="Existing lab-owned scratch directory; never a shared source")
    args = parser.parse_args()
    print(json.dumps(run(args.workers, args.records, args.size, args.scratch), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
