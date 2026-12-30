"""Exact evidence validation with content-bound, disposable local proofs.

PostgreSQL hashes the actual bytes in one read-only snapshot. A proof only
avoids transferring and decoding identical bytes; it cannot authorize a new
or modified record or replace the current acknowledgement check.
"""
from contextlib import contextmanager, closing
import fcntl
import hashlib
import hmac
import inspect
import json
import os
import re
from pathlib import Path
import sqlite3
import stat
import sys
import time

from . import backend, research, result_journal, terminal_progress

PREFIX = "ATHENA · Doctor · "
MAX_AGE = 7 * 86400
MAX_BATCH_BYTES = 16 << 20
MAX_BATCH_ROWS = 128


def report(message):
    terminal_progress.direct_report(PREFIX + message)


def packed(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def verify_trial(identity, lab, number, raw, digest):
    result = json.loads(raw)
    if research.digest(result) != digest or (result["lab"], result["case"]) != (lab, number):
        raise ValueError(f"invalid evidence for {identity}")
    return result


def verify_receipt(key, checksum, raw):
    return backend.verify_receipt_record(key, checksum, raw)


def _proof_source(fn):
    # These exact, reviewed source versions only return data already validated.
    # Preserve prior proof identities for this return-only change; any other
    # edit (including a future validation change) invalidates the proofs.
    source = inspect.getsource(fn)
    equivalents = {
        "244484f9c7b52188428a8fdc9b3daad0fbaf40675cb98e0f06391ca057325002":
            ("    return result\n", ""),
        "0081cc5e5fcb5875444252853fcb2beda6d758f6433652327cc55d4d16ee4751":
            ("    return backend.verify_receipt_record", "    backend.verify_receipt_record"),
        "6ca69340d9d0d411b8b555b0074155049edb760e05ef172bd8a881dd693ecab0":
            ("    return record,encoded\n", ""),
    }
    change = equivalents.get(hashlib.sha256(source.encode()).hexdigest())
    return source.replace(*change) if change else source


def contract():
    # A change to evidence encoding, identity or validation invalidates
    # prior proofs without tying the cache to unrelated software releases.
    functions = (packed, verify_trial, verify_receipt, _native, backend.verify_receipt_record,
                 research.dump, research.digest, result_journal.encode,
                 result_journal.digest, result_journal.decode_record,
                 result_journal.task_key, result_journal.claim_key)
    return hashlib.sha256(packed(["doctor-proof-v1", list(sys.version_info[:2]),
                      [_proof_source(fn) for fn in functions]])).hexdigest()


def _safe_fd(path, flags, mode=0o600):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, mode)
    s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1 or s.st_mode & 0o077:
        os.close(fd)
        raise ValueError("Unsafe doctor proof artifact")
    return fd


@contextmanager
def proofs(base, db):
    """Local, owner-only derived cache; never write the research authority."""
    directory = Path(base) / "doctor-proofs-v1"
    directory.mkdir(mode=0o700, exist_ok=True)
    s = directory.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError("Unsafe doctor proof directory")
    lock = _safe_fd(directory / "lock", os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        key_path = directory / "key"
        try:
            fd = _safe_fd(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            with os.fdopen(_safe_fd(key_path, os.O_RDONLY), "rb") as key_file:
                secret = key_file.read(33)
        else:
            secret = os.urandom(32)
            with os.fdopen(fd, "wb") as key_file:
                key_file.write(secret)
                key_file.flush()
                os.fsync(key_file.fileno())
            result_journal.sync_directory(directory)
        if len(secret) != 32:
            raise ValueError("Invalid doctor proof key")
        path = directory / "proofs.db"
        os.close(_safe_fd(path, os.O_CREAT | os.O_RDWR))
        # The private directory also protects SQLite's recovery journal.
        # Reject unexpected sidecar links before opening/recovering it.
        for name in ("proofs.db-journal", "proofs.db-wal", "proofs.db-shm"):
            p = directory / name
            if p.exists() or p.is_symlink():
                os.close(_safe_fd(p, os.O_RDONLY))
        with closing(sqlite3.connect(path, timeout=1)) as cache:
            cache.execute("PRAGMA journal_mode=DELETE")
            cache.execute("PRAGMA synchronous=FULL")
            with cache:
                cache.execute("""CREATE TABLE IF NOT EXISTS proofs(
                    authority TEXT NOT NULL,kind TEXT NOT NULL,identity TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,checked INTEGER NOT NULL,mac TEXT NOT NULL,
                    PRIMARY KEY(authority,kind,identity)) WITHOUT ROWID""")
            authority = hashlib.sha256(packed([db.schema, db.authority_id,
                                             db.source_sha256, contract()])).hexdigest()
            yield Proofs(cache, secret, authority)
    finally:
        os.close(lock)


class Proofs:
    def __init__(self, db, secret, authority):
        self.db, self.secret, self.authority = db, secret, authority
        self.disabled = False

    def disable(self):
        if not self.disabled:
            report("Proof cache failed; using full verification for remaining evidence")
        self.disabled = True

    def mac(self, kind, identity, fingerprint, checked):
        return hmac.digest(self.secret, packed([self.authority, kind, identity, fingerprint, checked]), "sha256").hex()

    def hit(self, kind, identity, fingerprint):
        if self.disabled:
            return False
        try:
            row = self.db.execute("""SELECT fingerprint,checked,mac FROM proofs
                WHERE authority=? AND kind=? AND identity=?""", (self.authority, kind, identity)).fetchone()
        except sqlite3.Error:
            self.disable()
            return False
        if row is None:
            return False
        saved, checked, mac = row
        return (isinstance(saved, str) and type(checked) is int and isinstance(mac, str) and re.fullmatch(r"[0-9a-f]{64}",mac) is not None
                and saved == fingerprint and 0 <= time.time() - checked <= MAX_AGE
                and hmac.compare_digest(mac, self.mac(kind, identity, saved, checked)))

    def has(self, kind, identity):
        """Planning hint only: a subsequent authenticated hit is required."""
        if self.disabled:
            return False
        try:
            return self.db.execute("""SELECT 1 FROM proofs
                WHERE authority=? AND kind=? AND identity=?""",
                (self.authority,kind,identity)).fetchone() is not None
        except sqlite3.Error:
            self.disable()
            return False

    def count(self, kind):
        if self.disabled:
            return 0
        try:
            return self.db.execute("SELECT count(*) FROM proofs WHERE authority=? AND kind=?",
                                   (self.authority, kind)).fetchone()[0]
        except sqlite3.Error:
            self.disable()
            return 0

    def save(self, kind, entries):
        if not entries or self.disabled:
            return
        now = int(time.time())
        try:
            with self.db:
                self.db.executemany("""INSERT INTO proofs VALUES(?,?,?,?,?,?)
                    ON CONFLICT(authority,kind,identity) DO UPDATE SET
                    fingerprint=excluded.fingerprint,checked=excluded.checked,mac=excluded.mac""",
                    [(self.authority, kind, identity, fp, now, self.mac(kind, identity, fp, now))
                     for identity, fp in entries])
        except sqlite3.Error:
            self.disable()



class Progress:
    def __init__(self, label, total):
        self.label, self.total = label, total
        self.started = self.last = time.monotonic()
        self.count = self.reused = self.payload_bytes = 0
        self.last_count = 0
        self.emit()

    def advance(self, count=1, reused=0, payload_bytes=0):
        self.count += count
        self.reused += reused
        self.payload_bytes += payload_bytes
        if time.monotonic() - self.last >= 2:
            self.emit()

    def emit(self):
        now = time.monotonic()
        if self.count and self.count==self.last_count:
            return
        rate = self.count / max(.001, now - self.started)
        rolling=(self.count-self.last_count)/max(.001,now-self.last)
        eta = f" · ~{max(0, self.total-self.count)/rolling:.0f}s at recent rate" if rolling and self.count<self.total else ""
        volume = (f" · {self.payload_bytes/(1<<20):,.1f} MiB streamed"
                  if self.payload_bytes else "")
        report(f"{self.label} {self.count:,}/{self.total:,} · {self.reused:,} unchanged proofs · {rate:.0f}/s avg · {rolling:.0f}/s recent{eta}{volume}")
        self.last = now
        self.last_count = self.count


# Metadata is selected without transferring payloads. Built-in SHA-256
# hashes the actual uncompressed text, not the checksum claimed by a row.
_META = {
    "trials": """SELECT id,lab,number,digest,octet_length(convert_to(result,'UTF8')) AS bytes,
        pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(result,'UTF8')),'hex') AS content_hash
        FROM trials WHERE state='done'""",
    "receipts": """SELECT r.key,r.sha256,p.sha256 AS ack,e.key AS duplicate,
        octet_length(convert_to(r.record,'UTF8')) AS bytes,
        pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(r.record,'UTF8')),'hex') AS content_hash
        FROM receipt_objects r LEFT JOIN projected_receipts p ON p.key=r.key
        LEFT JOIN evidence_objects e ON e.key=r.key""",
}
_RAW = {
    "trials": "SELECT id,result FROM trials WHERE state='done' AND id IN (",
    "receipts": "SELECT key,record FROM receipt_objects WHERE key IN (",
}


def _native(db, kind, cache, progress, *, full):
    pending = []
    size = 0
    unique = 0

    def flush():
        nonlocal pending, size
        if not pending:
            return
        sql = _RAW[kind] + ",".join("?" for _ in pending) + ")"
        raw = dict(tuple(row) for row in db.execute(sql, [item[0][0] for item in pending]))
        entries = []
        for row, fp in pending:
            key = row[0]
            body = raw.get(key)
            if not isinstance(body, str) or hashlib.sha256(body.encode("utf8")).hexdigest() != row[-1]:
                raise ValueError("Evidence bytes changed or missing within verification snapshot")
            if kind == "trials":
                verify_trial(key, row[1], row[2], body, row[3])
            else:
                verify_receipt(key, row[1], body)
            entries.append((key, fp))
            progress.advance()
        if cache is not None:
            cache.save(kind, entries)
        pending, size = [], 0

    # Named cursor enumeration and point lookups use the same repeatable-read
    # transaction. No high-water mark can hide an older changed row.
    for record in db.stream(_META[kind], fetch_rows=128):
        row = tuple(record)
        key, length, content_hash = row[0], row[-2], row[-1]
        if not isinstance(key, str) or type(length) is not int or length <= 0 or not isinstance(content_hash, str):
            raise ValueError("Missing or malformed evidence")
        if kind == "receipts":
            checksum, ack, duplicate = row[1:4]
            if length > result_journal.MAX_RECORD or (ack is not None and ack != checksum):
                raise ValueError("Direct receipt integrity or acknowledgement differs")
            unique += duplicate is None
            # Ack and duplicate are checked in the current snapshot, never
            # trusted from a proof. Neither changes body canonicality.
            identity = [key, checksum, length, content_hash]
        else:
            unique += 1
            identity = row
        fp = hashlib.sha256(packed(identity)).hexdigest()
        if not full and cache is not None and cache.hit(kind, key, fp):
            progress.advance(reused=1)
            continue
        if pending and (size + length > MAX_BATCH_BYTES or len(pending) >= MAX_BATCH_ROWS):
            flush()
        pending.append((row, fp))
        size += length
    flush()
    progress.emit()
    if progress.count != progress.total:
        raise ValueError("Evidence inventory changed within verification snapshot")
    return unique


# A cold corpus should not be hashed by PostgreSQL and then fetched again
# in random primary-key batches. Stream each actual payload once and compute
# exactly the same fingerprint in Python. Keep _native and its verification
# contract unchanged so installations retain their already-authenticated proofs.
_COLD = {
    "trials": "SELECT id,lab,number,digest,result FROM trials WHERE state='done'",
    "receipts": """SELECT r.key,r.sha256,p.sha256,e.key,r.record
        FROM receipt_objects r LEFT JOIN projected_receipts p ON p.key=r.key
        LEFT JOIN evidence_objects e ON e.key=r.key""",
}


def _sequential(db, kind, cache, progress, *, full):
    pending = []
    unique = 0
    first = True
    saved = time.monotonic()
    reuse = not full and cache is not None and cache.count(kind)>0
    report(f"{progress.label}: sequential payload scan")
    for record in db.stream(_COLD[kind], fetch_rows=8):
        row = tuple(record)
        key, body = row[0], row[-1]
        if not isinstance(key, str) or not isinstance(body, str) or not body:
            raise ValueError("Missing or malformed evidence")
        encoded = body.encode("utf8")
        length, content_hash = len(encoded), hashlib.sha256(encoded).hexdigest()
        del encoded
        if kind == "receipts":
            checksum, ack, duplicate = row[1:4]
            if length > result_journal.MAX_RECORD or (ack is not None and ack != checksum):
                raise ValueError("Direct receipt integrity or acknowledgement differs")
            unique += duplicate is None
            identity = [key, checksum, length, content_hash]
        else:
            unique += 1
            identity = (*row[:-1], length, content_hash)
        fp = hashlib.sha256(packed(identity)).hexdigest()
        if reuse and cache.hit(kind, key, fp):
            progress.advance(reused=1,payload_bytes=length)
            continue
        if kind == "trials":
            verify_trial(key, row[1], row[2], body, row[3])
        else:
            verify_receipt(key, row[1], body)
        progress.advance(payload_bytes=length)
        if cache is not None:
            pending.append((key, fp))
            # Checkpoint the first 128, then amortize durable cache commits.
            # Only small fingerprints are retained, never payloads.
            if len(pending) >= (128 if first else 1024) or time.monotonic()-saved >= 5:
                cache.save(kind, pending)
                pending.clear()
                first = False
                saved = time.monotonic()
    if cache is not None:
        cache.save(kind, pending)
    progress.emit()
    if progress.count != progress.total:
        raise ValueError("Evidence inventory changed within verification snapshot")
    return unique


def _scan(db, kind, cache, progress, *, full):
    # Missing proofs: one sequential stream. Warm checks avoid transferring
    # all payload bytes, retaining the original exact server-side hash scan.
    if full or cache is None or cache.count(kind)*2 < progress.total:
        return _sequential(db, kind, cache, progress, full=full)
    return _native(db, kind, cache, progress, full=full)


def _check(db, cache, *, full):
    report("Counting current evidence inventory")
    trial_total = db.execute("SELECT count(*) FROM trials WHERE state='done'").fetchone()[0]
    receipt_total = (db.execute("SELECT count(*) FROM receipt_objects").fetchone()[0]
                     if backend.has_receipt_objects(db) else 0)
    trials, receipts = Progress("Trial evidence", trial_total), None
    if hasattr(db, "stream"):
        evidence = _scan(db, "trials", cache, trials, full=full)
        receipts = Progress("Direct receipts", receipt_total)
        unique = _scan(db, "receipts", cache, receipts, full=full) if backend.has_receipt_objects(db) else 0
        if not receipt_total:
            receipts.emit()
    else:
        for row in db.execute("SELECT id,lab,number,result,digest FROM trials WHERE state='done'"):
            verify_trial(*row)
            trials.advance()
        trials.emit()
        evidence = trials.count
        receipts = Progress("Direct receipts", receipt_total)
        unique = backend.verify_receipt_objects(db, allow_pending=True, progress=receipts.advance)
        receipts.emit()
    return evidence, unique, trials.reused + receipts.reused


def verify(base, db, *, full=False, cached=True):
    """Requires caller-held snapshot in read-only mode for native caching."""
    if hasattr(db,"stream") and not db.in_transaction:
        db.execute("BEGIN")
    if full and getattr(db,"receipt_queue",False):
        from . import pg_receipt_queue
        pg_receipt_queue.verify(db.raw,db.schema)
    if getattr(db,"parquet_ready",False):
        from . import cold_storage
        return cold_storage.verify(base,db,full=full or not cached or not getattr(db,"read_only",False))
    if not (hasattr(db, "stream") and cached and getattr(db,"read_only",False) and getattr(db,"_snapshot",False)):
        return _check(db, None, full=True)
    if not full and hasattr(db,"raw"):
        from . import evidence_conversion
        result=evidence_conversion.qualify(base,db)
        if result is not None:
            return result
    # Failure to open a private cache cannot authorize any record. Retain
    # ordinary full verification instead; do not repair/delete unsafe files.
    with closing_cache(base, db) as cache:
        return _check(db, cache, full=full)


@contextmanager
def closing_cache(base, db):
    from contextlib import ExitStack
    with ExitStack() as stack:
        try:
            cache = stack.enter_context(proofs(base, db))
        except (OSError, ValueError, sqlite3.Error):
            report("Proof cache unavailable; using full verification")
            cache = None
        yield cache
