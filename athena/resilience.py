"""Recover transaction boundaries and isolate operational failures."""
from functools import wraps
from contextlib import closing
import re
import sqlite3
import sys
import time
import traceback

from . import instrument, reflection, operating_policy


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
        began = time.perf_counter()
        timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
        db.execute(f"PRAGMA busy_timeout={min(timeout, 500)}")
        success = contested = False
        attempt = 0
        try:
            delays = operating_policy.delays(min(timeout, 500))
            for attempt in range(len(delays)+1):
                try:
                    result = operation(db, *args, **kwargs)
                    success = True
                    return result
                except sqlite3.OperationalError as error:
                    db.rollback()
                    contested = busy(error)
                    if not contested or attempt == len(delays):
                        raise
                    time.sleep(delays[attempt] / 1000)
        finally:
            db.execute(f"PRAGMA busy_timeout={timeout}")
            instrument.emit(operation.__module__.split(".")[-1]+"."+operation.__name__,
                            time.perf_counter()-began, error=not success, retries=attempt,
                            busy=contested, job=success and operation.__name__ == "finish", sql=True)
    return call


def sqlite_code(error):
    name = getattr(error,"sqlite_errorname","")
    return name if (isinstance(error,sqlite3.Error) and isinstance(name,str)
                    and re.fullmatch(r"SQLITE_[A-Z0-9_]{1,64}",name)) else ""


def diagnostic(base, department, error):
    """Full traceback and bounded trace even when the shared ledger cannot write."""
    try:
        print(f"ATHENA operational failure · {department}", file=sys.stderr, flush=True)
        traceback.print_exception(error, file=sys.stderr)
    except (OSError,ValueError):
        pass
    try:
        from . import engineering_diagnosis
        engineering_diagnosis.capture(base,department,error)
    except Exception:
        pass  # A diagnostic failure must never prevent a restart or ledger entry.


def incident(base, department, error):
    diagnostic(base,department,error)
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
        reflection.operational(db, department,
            "Review transaction timing and department recovery. Preserve completed evidence.", kind)
