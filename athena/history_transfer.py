"""Offline operational history transfer. Never delete an original ledger.

This is deliberately distinct from scientific authority transfer: telemetry
and engineering lifecycle records are not scientific proof, but neither may
be discarded. The caller must hold the complete lifecycle drain fence.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
import os
import stat

from . import storage_transition

# Preserve rowid even where it is not an explicit column: readers use it to
# order equal timestamps and retention policies use it as an insertion order.
TABLES = {
    "instrument.db": {
        "measurements": ("time", "sample", "departments"),
        "notices": ("time", "kind", "detail"),
        "scans": ("time", "ms", "cpuMs", "bytes"),
        "daily": ("time", "jobs", "retries", "errors", "transactions", "samples"),
    },
    "engineering.db": {
        "jobs": ("id", "updated", "stage", "record"),
    },
}


def rows(db, table, columns):
    names = ",".join(storage_transition.quote(name) for name in ("rowid", *columns))
    return db.execute(f"SELECT {names} FROM {storage_transition.quote(table)} ORDER BY rowid")


def copy_source(path, sink):
    """Copy exact historical rows into a transactional sink, then read back.

    The sink must provide insert(table, columns, rows) and read(table,
    columns). It must not publish unless the entire transfer succeeds.
    Source is read-only, not immutable: committed SQLite WAL must be seen.
    """
    path = Path(path)
    if path.name not in TABLES or path.is_symlink():
        raise ValueError("Unknown or linked operational history")
    for candidate in (path,*(Path(str(path)+suffix) for suffix in ("-wal","-shm","-journal"))):
        if candidate.exists() or candidate.is_symlink():
            info=candidate.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                    or info.st_nlink!=1 or info.st_mode&0o022):
                raise ValueError("Unsafe operational history source or sidecar")
    expected = TABLES[path.name]
    result = {}
    if not path.exists():
        if any(Path(str(path)+suffix).exists() or Path(str(path)+suffix).is_symlink()
               for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError("Operational history missing with live sidecars")
        for table, columns in expected.items():
            result[table] = storage_transition.fingerprint(sink.read(table, columns))
            if result[table]["rows"]:
                raise ValueError("Nonempty target for absent source")
        return result
    with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Operational history integrity check failed")
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing != set(expected):
            raise ValueError("Unexpected operational history inventory")
        for table, columns in expected.items():
            actual = tuple(r[1] for r in db.execute(f"PRAGMA table_info({storage_transition.quote(table)})"))
            if actual != columns:
                raise ValueError("Unexpected operational history columns: "+table)
            sink.insert(table, columns, rows(db, table, columns))
            manifest = storage_transition.fingerprint(rows(db, table, columns))
            if manifest != storage_transition.fingerprint(sink.read(table, columns)):
                raise ValueError("Operational history readback mismatch: "+table)
            result[table] = manifest
    return result
