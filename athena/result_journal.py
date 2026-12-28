"""Partitioned, durable result spool (Linux, local lab-owned filesystem).

Each receipt is an immutable, independently published segment. No SQLite
transaction or shared Python mutex is needed to publish. SQLite remains the
authoritative scheduler and verified evidence projection. A segment is retired
only after FULL-synchronous projection, or an exact matching durable receipt.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile

from . import instrument, research, workspace

PARTITIONS = 48
MAX_RECORD = 8 << 20
# Leave room for all 64 executor threads to publish a maximum-sized receipt,
# in addition to the existing director's 512 MiB free-space reserve.
RESERVE = (512 << 20) + 64 * MAX_RECORD
DIRECTORY = "result-journal-v1"
FLAG = "ATHENA_RESULT_JOURNAL"
NAME = re.compile(r"[0-9a-f]{64}\.json")


class JournalError(RuntimeError):
    """Never mark a claim failed or requeue it on an ambiguous journal error."""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def digest(data):
    return sha256(data).hexdigest()


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022):
        raise JournalError("Unsafe journal directory")
    return path


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    def __init__(self, base):
        self.base = Path(base)
        self.root = private_directory(self.base / DIRECTORY)
        self.partitions = tuple(private_directory(self.root / f"{i:02d}")
                                for i in range(PARTITIONS))
        # Persist new directory entries before acknowledging any receipt.
        sync_directory(self.root)
        sync_directory(self.base)

    def path(self, key):
        if not isinstance(key, str) or not key or len(key) > 1024:
            raise JournalError("Invalid journal key")
        h = digest(key.encode("utf-8"))
        return self.partitions[int(h[:16], 16) % PARTITIONS] / (h + ".json")

    def read(self, path):
        """Bounded, canonical, checksummed immutable segment with route check."""
        path = Path(path)
        try:
            if path.parent not in self.partitions or not NAME.fullmatch(path.name):
                raise JournalError("Invalid journal segment path")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o022 or not 0 < info.st_size <= MAX_RECORD):
                    raise JournalError("Unsafe journal segment")
                raw = stream.read(MAX_RECORD + 1)
            if len(raw) != info.st_size or len(raw) > MAX_RECORD:
                raise JournalError("Changed journal segment")
            record = json.loads(raw)
            if (not isinstance(record, dict) or set(record) != {"version", "key", "body", "sha256"}
                    or record["version"] != 1 or self.path(record["key"]) != path
                    or raw != encode(record)
                    or record["sha256"] != digest(encode([1, record["key"], record["body"]]))):
                raise JournalError("Journal segment integrity or routing mismatch")
            return record
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise JournalError("Cannot verify journal segment") from exc

    def append(self, key, body):
        """Publish once, returning only after file and directory fsync."""
        path = self.path(key)
        temporary = None
        try:
            raw = encode(dict(version=1, key=key, body=body,
                              sha256=digest(encode([1, key, body]))))
            if len(raw) > MAX_RECORD:
                raise JournalError("Journal receipt exceeds bounded record size")
            if shutil.disk_usage(self.base).free < RESERVE + len(raw):
                raise JournalError("Journal free-space reserve reached")
            fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
            temporary = Path(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            # Hard-link publication is atomic and cannot overwrite existing
            # evidence, even if independent producers race for the same key.
            try:
                os.link(temporary, path, follow_symlinks=False)
            except FileExistsError:
                if encode(self.read(path)) != raw:
                    raise JournalError("Conflicting receipt for the same claim")
            temporary.unlink()
            temporary = None
            # One directory fsync persists the published name and removal of
            # the temporary name. No success is returned before this point.
            sync_directory(path.parent)
            return path
        except (OSError, ValueError, TypeError, UnicodeError) as exc:
            raise JournalError("Journal publication not acknowledged") from exc
        finally:
            if temporary is not None:
                # A killed process may leave an unacknowledged .pending file.
                # Never treat that as a published receipt.
                try:
                    temporary.unlink(missing_ok=True)
                    sync_directory(path.parent)
                except OSError as exc:
                    raise JournalError("Cannot clean temporary journal link") from exc

    def pending(self):
        """Only atomically published segments are eligible for replay."""
        for partition in self.partitions:
            for path in sorted(partition.iterdir()):
                if NAME.fullmatch(path.name):
                    yield path
                elif not path.name.startswith(".pending-"):
                    raise JournalError("Unexpected journal directory entry")

    def retire(self, path, record):
        """Remove a verified segment only after its sink acknowledges durability."""
        if self.read(path) != record:
            raise JournalError("Journal segment changed before acknowledgement")
        try:
            path.unlink()
            sync_directory(path.parent)
        except OSError as exc:
            raise JournalError("Cannot retire projected receipt") from exc


def open_existing(base):
    root = Path(base) / DIRECTORY
    enabled = os.environ.get(FLAG, "off")
    if enabled not in ("on", "off"):
        raise JournalError(f"{FLAG} must be on or off")
    # Even after disabling new writes, replay any pending prior receipts.
    return Journal(base) if enabled == "on" or root.exists() or root.is_symlink() else None


def claim_key(job):
    # ledger.claim returns the PRE-increment attempts counter.
    return f'trial:{job["id"]}:{job["attempts"] + 1}'


@instrument.measured("Result journal publication")
def publish(journal, job, engine, result):
    try:
        return journal.append(claim_key(job), dict(job=job, engine=engine,
                              runtime=workspace.ROOT.name, result=result))
    except JournalError:
        raise
    except Exception as exc:
        raise JournalError("Unacknowledged result publication") from exc


@instrument.measured("Result journal projection")
def project(journal, db, path, engine):
    """Project one receipt, including the crash-after-SQL-commit case.

    The caller exclusively owns the director. Keep the segment if SQL,
    validation, or acknowledgement fails; never force or overwrite a claim.
    """
    from . import ledger
    record = journal.read(path)
    body = record["body"]
    try:
        job, result = body["job"], body["result"]
        if (body["engine"] != engine or body["runtime"] != workspace.ROOT.name
                or record["key"] != claim_key(job)):
            raise JournalError("Receipt belongs to another engine, runtime or claim")
        row = db.execute("SELECT state,attempts,revision,lab,number,digest,result FROM trials WHERE id=?",
                         (job["id"],)).fetchone()
        if (row is None or (row["attempts"], row["revision"], row["lab"], row["number"])
                != (job["attempts"] + 1, job["revision"], job["lab"], job["number"])):
            raise JournalError("Stale or unknown journal claim")
        if db.execute("PRAGMA synchronous").fetchone()[0] < 2:
            raise JournalError("Journal projection requires FULL SQLite synchronous mode")
        if row["state"] == "running":
            ledger.finish(db, job, result)
        elif row["state"] == "done":
            if row["digest"] != research.digest(result) or row["result"] != research.dump(result):
                raise JournalError("Projected result does not match retained receipt")
        else:
            raise JournalError("Journal claim is no longer running or done")
        # Re-read the authoritative committed receipt even after a fresh finish.
        check = db.execute("SELECT state,digest,result FROM trials WHERE id=?", (job["id"],)).fetchone()
        if tuple(check) != ("done", research.digest(result), research.dump(result)):
            raise JournalError("Projection did not preserve exact evidence")
    except (JournalError, sqlite3.Error):
        raise
    except Exception as exc:
        raise JournalError("Invalid journal claim or result; receipt retained") from exc
    journal.retire(path, record)


def replay(journal, db, engine):
    """Must run before ledger.recover resets interrupted claims."""
    count = 0
    for path in journal.pending():
        project(journal, db, path, engine)
        count += 1
    return count
