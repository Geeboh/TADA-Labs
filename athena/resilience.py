"""Recover transaction boundaries and isolate operational failures."""
from functools import wraps
from contextlib import closing, contextmanager, nullcontext
import re
import fcntl
import os
import stat
import sqlite3
import sys
import time
import traceback

from . import instrument, reflection, operating_policy


def busy(error):
    return (isinstance(error, sqlite3.OperationalError)
            and (getattr(error, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                 or str(error) in ("database is locked", "database table is locked", "database schema is locked")))


# Below the dashboard's 30-second response budget. Unlike ordinary research
# retries, priority controls keep their admission until they commit or expire.
CONTROL_SECONDS = 20
ADMISSION_SECONDS = CONTROL_SECONDS + 2


@contextmanager
def admission(path, *, priority, deadline):
    """Cross-process turnstile; no lock is held by ordinary writers in SQL.

    The short shared check prevents NEW cooperative write contexts beginning
    while a control waits for SQLite. Existing transactions drain normally.
    Kernel locks disappear on a crash, and the inode must never be replaced.
    """
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise RuntimeError("Unsafe control admission lock")
        while True:
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if priority else fcntl.LOCK_SH) | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise sqlite3.OperationalError("database is locked")
                time.sleep(min(.025, remaining))
        yield
    finally:
        os.close(fd)


class LedgerConnection(sqlite3.Connection):
    """Apply admission before write contexts, never while a transaction is open."""
    control_owner = False
    admission_seconds = ADMISSION_SECONDS

    def close(self):
        try: super().close()
        finally:
            fd=getattr(self,"authority_fd",None)
            if fd is not None:
                self.authority_fd=None
                os.close(fd)

    def __enter__(self):
        path = getattr(self, "control_path", None)
        if path is not None and not self.control_owner and not self.in_transaction:
            with admission(path, priority=False, deadline=time.monotonic()+self.admission_seconds):
                pass
        return super().__enter__()


def control_transaction(operation):
    """Durable priority admission and bounded whole-transaction contention retry."""
    @wraps(operation)
    def call(db, *args, **kwargs):
        if db.in_transaction:
            raise ValueError("nested transaction is not supported")
        began = time.monotonic()
        deadline = began + CONTROL_SECONDS
        timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
        success = contested = False
        attempts = 0
        path = getattr(db, "control_path", None)
        try:
            with admission(path, priority=True, deadline=deadline) if path is not None else nullcontext():
                if path is not None:
                    db.control_owner = True
                try:
                    while True:
                        remaining = deadline-time.monotonic()
                        if remaining <= 0:
                            raise sqlite3.OperationalError("database is locked")
                        # Do not let one SQLite wait exceed the remaining budget.
                        db.execute(f"PRAGMA busy_timeout={min(timeout,500,max(1,int(remaining*1000)))}")
                        try:
                            result = operation(db, *args, **kwargs)
                            success = True
                            return result
                        except sqlite3.OperationalError as error:
                            db.rollback()
                            if not busy(error):
                                raise
                            contested = True
                            remaining = deadline-time.monotonic()
                            if remaining <= 0:
                                raise
                            attempts += 1
                            time.sleep(min(.05,remaining))
                finally:
                    if path is not None:
                        db.control_owner = False
        except sqlite3.OperationalError as error:
            contested = contested or busy(error)
            raise
        finally:
            db.execute(f"PRAGMA busy_timeout={timeout}")
            instrument.emit(operation.__module__.split(".")[-1]+"."+operation.__name__,
                            time.monotonic()-began, error=not success, retries=attempts,
                            busy=contested, sql=True)
    return call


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
            db.admission_seconds = .05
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
