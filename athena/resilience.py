"""Recover transaction boundaries and isolate operational failures."""
from functools import wraps
from contextlib import closing
import sqlite3
import sys
import time
import traceback


def busy(error):
    return (isinstance(error, sqlite3.OperationalError)
            and (getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                 or str(error) in ("database is locked", "database table is locked", "database schema is locked")))


def transaction(operation):
    """Retry whole standalone transactions, never a statement on a stale snapshot."""
    @wraps(operation)
    def call(db, *args, **kwargs):
        if db.in_transaction:
            raise ValueError("nested transaction is not supported")
        timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
        db.execute(f"PRAGMA busy_timeout={min(timeout, 500)}")
        try:
            for attempt in range(6):
                try:
                    return operation(db, *args, **kwargs)
                except sqlite3.OperationalError as error:
                    db.rollback()
                    if not busy(error) or attempt == 5:
                        raise
                    time.sleep(min(.05 * 2**attempt, 1))
        finally:
            db.execute(f"PRAGMA busy_timeout={timeout}")
    return call


def incident(base, department, error):
    """Full traceback in the private service log, even if the ledger cannot write."""
    try:
        print(f"ATHENA operational failure · {department}", file=sys.stderr, flush=True)
        traceback.print_exception(error, file=sys.stderr)
    except OSError:
        pass
    from . import ledger
    try:
        with closing(ledger.connect(base)) as db:
            db.execute("PRAGMA busy_timeout=50")
            record(db, department, error)
    except Exception as logging_error:
        try:
            print(f"ATHENA incident ledger deferred · {logging_error}", file=sys.stderr, flush=True)
        except OSError:
            pass


def record(db, department, error):
    from . import ledger
    with db:
        db.execute("BEGIN IMMEDIATE")
        kind = "Database contention" if busy(error) else "Department error"
        ledger.event(db, f"{department} error · {type(error).__name__} · {str(error)[:300]}")
        db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,'open',NULL)",
                   (time.time(), department, "", kind,
                    "Review transaction timing and department recovery. Preserve completed evidence."))
