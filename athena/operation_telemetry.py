"""Bounded META observation of long operations outside the director.

Only a background observer touches diagnostic files or database statistics.
Telemetry is advisory, never an evidence proof or authority decision.
"""
from collections import deque
from contextlib import contextmanager
from types import SimpleNamespace
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import time

from . import diagnose, instrument, postgres_ledger, archive_publication

FILE = "meta-operation.json"
RETAIN = 24
STAGES = ("inventory", "metadata", "reference verification", "source COPY",
          "validation", "object lookup", "compression", "file sync",
          "readback", "directory sync", "registry COPY", "deduplicated verification",
          "commit", "activation", "restore", "relation rewrite", "complete")
PHASES = ("prepare trials", "prepare receipts", "activate trials", "activate receipts",
          "restore trials", "restore receipts", "reclaim", "prepare", "tier relocation", "startup archive")
FIELDS = ("at", "elapsed_seconds", "stage_seconds", "batch_rows", "batch_limit",
          "batch_bytes", "batch_byte_limit", "rows", "bytes", "phase_rows", "phase_bytes", "phase_elapsed_seconds", "rolling_rows_s", "rolling_bytes_s",
          "average_rows_s", "rolling_window_seconds", "started_at", "blocked_sessions", "database_io", "observer_errors", "group_limit", "group_rows", "group_bytes", "pending_segments",
          "pending_bytes", "publication_groups", "published_segments", "sync_workers")
HOST = ("logical_cpus", "load_1m", "runtime_free_bytes", "available_memory_bytes",
        "memory_headroom_bytes", "cpu_busy_pct", "cpu_iowait_pct",
        "cpu_some_avg10_pct", "cpu_full_avg10_pct", "io_some_avg10_pct",
        "io_full_avg10_pct", "memory_some_avg10_pct", "memory_full_avg10_pct")
DB = ("xact_commit", "xact_rollback", "blks_read", "blks_hit", "temp_files",
      "temp_bytes", "deadlocks", "blk_read_time", "blk_write_time", "reset_epoch")
WAL = ("wal_records", "wal_fpi", "wal_bytes", "wal_buffers_full", "reset_epoch")
CHECKPOINT = ("num_timed","num_requested","write_time","sync_time","buffers_written","reset_epoch")
TABLE = ("seq_scan", "seq_tup_read", "idx_scan", "idx_tup_fetch", "n_live_tup", "n_dead_tup")
CAUSES = ("observing", "database contention", "database I/O", "host I/O pressure",
          "memory pressure", "CPU pressure", "stage latency")


def public(row):
    if not isinstance(row, dict):
        return {}
    result = diagnose._metrics(row, FIELDS)
    for key, allowed in (("phase", PHASES), ("stage", STAGES), ("dominant_stage", STAGES), ("cause", CAUSES),
                         ("state", ("running", "completed", "failed")), ("storage_filesystem", archive_publication.FILESYSTEMS)):
        if row.get(key) in allowed:
            result[key] = row[key]
    for key, fields in (("host", HOST), ("database", DB), ("wal", WAL), ("checkpoint", CHECKPOINT), ("stage_ms", STAGES), ("interval_stage_ms", STAGES)):
        result[key] = diagnose._metrics(row.get(key), fields)
    tables = row.get("tables")
    if isinstance(tables, dict):
        result["tables"] = {k: diagnose._metrics(tables.get(k), TABLE)
                            for k in ("trials", "receipt_objects", "segments", "objects", "refs", "versions")}
    return result


def history(base):
    try:
        with os.fdopen(os.open(base/FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 131072:
                return []
            data = json.loads(stream.read(131072))
        return [public(row) for row in data[-RETAIN:]] if isinstance(data, list) else []
    except (OSError, ValueError, RecursionError):
        return []


def classify(row):
    host = row.get("host", {})
    if row.get("blocked_sessions"):
        return "database contention"
    if row.get("database_io"):
        return "database I/O"
    if host.get("io_full_avg10_pct", 0) >= 10:
        return "host I/O pressure"
    if host.get("memory_full_avg10_pct", 0) >= 5:
        return "memory pressure"
    if host.get("cpu_some_avg10_pct", 0) >= 30:
        return "CPU pressure"
    if row.get("stage_seconds", 0) >= 2:
        return "stage latency"
    return "observing"


class Batch:
    """Bounded throughput experiments; preserve the physical format limits.

    Only compare full, similarly sized batches. Try a smaller batch after
    repeated slow samples, keep it only if throughput improves (except
    memory pressure, which takes precedence), and periodically probe upward.
    No tuning result survives this operation.
    """
    def __init__(self, maximum=512, minimum=64, maximum_bytes=16<<20):
        self.maximum, self.minimum = maximum, min(minimum, maximum)
        self.maximum_bytes, self.minimum_bytes = maximum_bytes, min(2<<20,maximum_bytes)
        self.limit, self.byte_limit = maximum, maximum_bytes
        self.samples = deque(maxlen=3)
        self.baseline = None
        self.cooldown = 0

    @staticmethod
    def comparable(a,b):
        return .67 <= (a+1)/(b+1) <= 1.5

    def observe(self, rows, size, seconds, pressure=False):
        if pressure == "memory pressure":
            self.limit = max(self.minimum,self.limit//2)
            self.byte_limit = max(self.minimum_bytes,self.byte_limit//2)
            self.samples.clear()
            self.baseline = None
            self.cooldown = 8
            return
        row_full = rows == self.limit
        byte_full = size >= self.byte_limit*.75 and size <= self.byte_limit
        if not rows or not (row_full or byte_full) or seconds <= 0:
            return
        average = size/rows
        if self.samples and not self.comparable(self.samples[-1][0],average):
            self.samples.clear()
        self.samples.append((average,rows/seconds,seconds))
        if len(self.samples)<3:
            return
        if self.cooldown:
            self.cooldown-=1
            return
        rate=sum(r[1] for r in self.samples)/3
        latency=sum(r[2] for r in self.samples)/3
        if self.baseline is not None:
            old, old_bytes, old_size, old_rate = self.baseline
            if not self.comparable(old_size,average) or rate < old_rate*1.05:
                self.limit,self.byte_limit=old,old_bytes
            self.baseline=None
            self.cooldown=8
            self.samples.clear()
            return
        target, target_bytes=self.limit,self.byte_limit
        if latency>2:
            if not row_full and byte_full:
                target_bytes=max(self.minimum_bytes,self.byte_limit//2)
            elif self.limit>self.minimum:
                target=max(self.minimum,self.limit//2)
        elif latency<1:
            if row_full and self.limit<self.maximum:
                target=min(self.maximum,self.limit*2)
            elif self.byte_limit<self.maximum_bytes and byte_full:
                target_bytes=min(self.maximum_bytes,self.byte_limit*2)
        if (target,target_bytes)!=(self.limit,self.byte_limit):
            self.baseline=(self.limit,self.byte_limit,average,rate)
            self.limit,self.byte_limit=target,target_bytes
            self.samples.clear()


class Operation:
    def __init__(self, base, db, phase):
        self.base, self.schema, self.authority = Path(base), db.schema, db.authority_id
        self.phase = phase
        self.start = self.stage_start = time.monotonic()
        self.started_at = time.time()
        self.stage = "inventory"
        self.state = "running"
        self.rows = self.bytes = 0
        self.phase_start, self.phase_row_base, self.phase_byte_base = self.start, 0, 0
        self.batch_rows = self.batch_bytes = self.batch_limit = self.batch_byte_limit = 0
        self.storage_filesystem = "unknown"
        self.group_limit = self.group_rows = self.group_bytes = self.pending_segments = self.pending_bytes = 0
        self.publication_groups = self.published_segments = self.sync_workers = 0
        self.stage_ms = {}
        self.recent = deque([(self.start, 0, 0)], maxlen=16)
        self.stop = threading.Event()
        self.abandoned = threading.Event()
        self.errors = 0
        self.pressure = False
        self.samples = deque(history(self.base),maxlen=RETAIN)
        self.previous = None
        self.previous_stages = {}

    def mark(self, stage):
        now = time.monotonic()
        self.stage_ms[self.stage] = self.stage_ms.get(self.stage, 0)+(now-self.stage_start)*1000
        instrument.emit_stage("Operation · "+self.stage, now-self.stage_start)
        self.stage, self.stage_start = stage, now

    def attribute(self, source, target, seconds):
        ms=min(self.stage_ms.get(source,0),seconds*1000)
        self.stage_ms[source]-=ms
        self.stage_ms[target]=self.stage_ms.get(target,0)+ms

    def begin(self, phase):
        self.phase = phase
        self.group_limit = self.group_rows = self.group_bytes = self.pending_segments = self.pending_bytes = self.sync_workers = 0
        self.phase_start=time.monotonic()
        self.phase_row_base,self.phase_byte_base=self.rows,self.bytes
        self.recent=deque([(self.phase_start,self.rows,self.bytes)],maxlen=16)
        self.mark("inventory")

    def batch(self, rows, size, limit):
        self.rows += rows
        self.bytes += size
        self.batch_rows, self.batch_bytes, self.batch_limit = rows, size, limit
        self.recent.append((time.monotonic(), self.rows, self.bytes))

    def snapshot(self):
        now = time.monotonic()
        recent = list(self.recent.copy())
        first = next((r for r in recent if now-r[0] <= 15), recent[-1])
        duration = max(.001, now-first[0])
        return dict(at=time.time(), started_at=self.started_at, phase=self.phase, stage=self.stage, state=self.state,
                    elapsed_seconds=now-self.start, stage_seconds=now-self.stage_start,
                    rows=self.rows, bytes=self.bytes, phase_rows=self.rows-self.phase_row_base,
                    phase_bytes=self.bytes-self.phase_byte_base, phase_elapsed_seconds=now-self.phase_start, batch_rows=self.batch_rows,
                    batch_bytes=self.batch_bytes, batch_limit=self.batch_limit, batch_byte_limit=self.batch_byte_limit,
                    rolling_window_seconds=duration,
                    rolling_rows_s=(self.rows-first[1])/duration,
                    rolling_bytes_s=(self.bytes-first[2])/duration,
                    average_rows_s=(self.rows-self.phase_row_base)/max(.001,now-self.phase_start),
                    storage_filesystem=self.storage_filesystem, group_limit=self.group_limit, group_rows=self.group_rows,
                    group_bytes=self.group_bytes, pending_segments=self.pending_segments, pending_bytes=self.pending_bytes,
                    publication_groups=self.publication_groups, published_segments=self.published_segments,
                    sync_workers=self.sync_workers, stage_ms=dict(self.stage_ms), observer_errors=self.errors)

    def capture(self, row):
        from . import backend, pg_tuning
        row["host"], self.previous = diagnose._host(self.base, self.previous)
        # This observer does not claim shared authority during an offline
        # exclusive conversion. It reads only pg_catalog statistics.
        cfg = backend.configuration(self.base)
        if cfg["backend"] != "postgresql" or cfg["schema"] != self.schema or cfg["authority_id"] != self.authority:
            return
        with backend.driver(self.base).connect(cfg["dsn"], autocommit=True, connect_timeout=2) as raw:
            raw.execute("SET default_transaction_read_only=on")
            raw.execute("SET statement_timeout='500ms'")
            raw.execute("SET lock_timeout='100ms'")
            raw.execute("SET search_path TO "+postgres_ledger.schema_name(cfg["schema"])+",pg_catalog")
            waits = diagnose._waits(SimpleNamespace(raw=raw,schema=cfg["schema"]))
            row["blocked_sessions"] = sum(r["sessions"] for r in waits if r["wait"]=="Lock")
            row["database_io"] = sum(r["sessions"] for r in waits if r["wait"]=="IO")
            row["database"] = pg_tuning._database(raw)
            row["wal"] = pg_tuning._wal(raw)
            row["checkpoint"] = pg_tuning._checkpoints(raw)
            # Include the archive registry's growth, but no schema names,
            # identities, SQL, bind values, paths, or statement text.
            tables = raw.execute("""SELECT relname,seq_scan,seq_tup_read,idx_scan,idx_tup_fetch,n_live_tup,n_dead_tup
                 FROM pg_catalog.pg_stat_user_tables WHERE schemaname=ANY(%s) AND relname=ANY(%s)""",
                 ([cfg["schema"],cfg["schema"]+"_cold",cfg["schema"]+"_archive"],
                  ["trials","receipt_objects","segments","objects","refs","versions"]))
            row["tables"] = {r[0]:pg_tuning._safe_numbers(r[1:],TABLE) for r in tables}

    def watch(self):
        while not self.stop.wait(5):
            row = self.snapshot()
            stages=dict(row["stage_ms"])
            if row["state"]=="running":
                stages[row["stage"]]=stages.get(row["stage"],0)+row["stage_seconds"]*1000
            delta={k:max(0,v-self.previous_stages.get(k,0)) for k,v in stages.items()}
            self.previous_stages=stages
            row["interval_stage_ms"]=delta
            if delta:
                row["dominant_stage"]=max(delta,key=delta.get)
            try:
                self.capture(row)
            except Exception:
                self.errors += 1
                row["observer_errors"] = self.errors
            row["cause"] = classify(row)
            self.pressure = ("memory pressure" if row.get("host",{}).get("memory_full_avg10_pct",0)>=5 else row["cause"])
            if not self.stop.is_set():
                self.save(row)
        self.save(self.snapshot())

    def save(self, row):
        self.samples.append(public(row))
        try:
            # A private atomic advisory snapshot; no fsync or evidence authority.
            with tempfile.TemporaryDirectory(prefix=".meta-operation-",dir=self.base) as tmp:
                path=Path(tmp)/"sample"
                path.write_text(json.dumps(list(self.samples),allow_nan=False),encoding="ascii")
                path.chmod(0o600)
                if not self.abandoned.is_set():
                    path.replace(self.base/FILE)
        except (OSError, ValueError):
            self.errors += 1


@contextmanager
def observe(base, db, phase):
    operation = Operation(base, db, phase)
    thread = threading.Thread(target=operation.watch, name="athena-meta-operation", daemon=True)
    try:
        thread.start()
    except RuntimeError:
        # Thread/resource exhaustion must not stop verified work.
        operation.errors += 1
        thread = None
    try:
        yield operation
    except BaseException:
        operation.state = "failed"
        elapsed=time.monotonic()-operation.stage_start
        operation.stage_ms[operation.stage]=operation.stage_ms.get(operation.stage,0)+elapsed*1000
        instrument.emit_stage("Operation · "+operation.stage,elapsed,error=True)
        raise
    else:
        operation.state = "completed"
        operation.mark("complete")
    finally:
        operation.stop.set()
        # Diagnostics must not hold an authority lock during an outage.
        if thread is not None:
            thread.join(.25)
            if thread.is_alive():
                operation.abandoned.set()
