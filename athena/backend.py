"""One durable operational authority per ATHENA state directory.

The marker is fail-closed: a missing driver, inaccessible server or invalid
marker never selects the retained SQLite source. The marker contains secrets
and is never returned by status or telemetry.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

MARKER = "ledger-backend.json"
CONTRACT = 1
DRIVER = "storage-driver"


def lock(base, exclusive=False):
    fd = os.open(base/"ledger-authority.lock", os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC, 0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077:
            raise ValueError("Unsafe ledger authority lock")
        try:
            fcntl.flock(fd,(fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Ledger authority transition or active connections; drain first") from exc
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def transition(base):
    fd=lock(base,True)
    try: yield
    finally: os.close(fd)


def configuration(base):
    path=base/MARKER
    try: fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    except FileNotFoundError:
        if (base/"ledger-native-history").exists():
            raise RuntimeError("Missing ledger authority marker; restore it from the verified backup")
        return {"backend":"sqlite"}
    with os.fdopen(fd,"r",encoding="utf-8") as stream:
        s=os.fstat(stream.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_nlink!=1 or s.st_mode&0o077 or s.st_size>16384:
            raise ValueError("Unsafe ledger authority marker")
        cfg=json.load(stream)
    if (not isinstance(cfg,dict) or cfg.get("contract")!=CONTRACT or cfg.get("backend")!="postgresql"
            or not isinstance(cfg.get("dsn"),str) or not cfg["dsn"]
            or not isinstance(cfg.get("authority_id"),str) or not isinstance(cfg.get("schema"),str) or not isinstance(cfg.get("source_sha256"),str)):
        raise ValueError("Unsupported ledger authority marker")
    if cfg.get("phase","active") not in ("active","migration-prepared","rollback-prepared"):
        raise ValueError("Unknown ledger transition phase")
    return cfg


def name(base):
    return configuration(base)["backend"]


def driver(base):
    """-S/-I children use a private, explicitly installed dependency directory."""
    from . import environment
    managed=environment.storage_site(base)
    path=managed if managed is not None else base/DRIVER
    if path.exists() or path.is_symlink():
        s=path.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o022:
            raise ValueError("Unsafe private PostgreSQL driver directory")
        if str(path) not in sys.path: sys.path.insert(0,str(path))
    try: import psycopg
    except ImportError as exc:
        raise RuntimeError("Install the pinned PostgreSQL driver in the private storage-driver directory") from exc
    if managed is not None and (Path(psycopg.__file__).resolve().parent.parent!=managed.resolve()
                                or psycopg.__version__!=environment.VERSIONS["psycopg"]):
        raise ValueError("PostgreSQL driver does not belong to the pinned managed environment")
    return psycopg


def publish(base,cfg):
    """Caller holds exclusive authority and lifecycle locks."""
    from .result_journal import sync_directory
    fd,path=tempfile.mkstemp(prefix=".ledger-authority-",dir=base)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump(cfg,stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path,base/MARKER)
        sync_directory(base)
        # Record that a native authority has existed before the SQLite
        # source is archived, so accidental marker loss cannot create a
        # fresh empty SQLite ledger.
        history=os.open(base/"ledger-native-history",os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try: os.fsync(history)
        finally: os.close(history)
        sync_directory(base)
    finally:
        Path(path).unlink(missing_ok=True)


def clear(base):
    from .result_journal import sync_directory
    # Verified SQLite is installed and PG authority revoked by caller.
    (base/"ledger-native-history").unlink(missing_ok=True)
    sync_directory(base)
    (base/MARKER).unlink()
    sync_directory(base)


def has_receipt_objects(db):
    # Native sessions qualify either exact schema version. SQLite may still be
    # a frozen pre-upgrade snapshot open read-only for transfer/verification.
    if hasattr(db,"receipt_objects"):
        return db.receipt_objects
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipt_objects'").fetchone() is not None


def verify_receipt_record(key,checksum,raw):
    """Exact canonical verification shared by full and content-proof scans."""
    from . import result_journal as journal
    try:
        if not isinstance(raw,str) or not 0<len(raw)<=journal.MAX_RECORD:
            raise ValueError("Invalid direct receipt size")
        encoded=raw.encode("ascii")
        record=journal.decode_record(encoded,key)
        if (record["sha256"]!=checksum
                or journal.task_key(record["body"].get("kind","trial"),record["body"]["job"])!=key):
            raise ValueError("Direct receipt differs from durable identity")
    except (journal.JournalError,ValueError,TypeError,UnicodeError,KeyError,OverflowError,RecursionError,AttributeError) as exc:
        raise ValueError("Direct receipt integrity or acknowledgement differs") from exc
    return record,encoded


def verify_receipt_objects(db,*,allow_pending=False,progress=None):
    """Verify canonical direct receipts in a bounded stream.

    File-backed duplicates may exist after ambiguous commits and fallback;
    check both representations but count each unique evidence key once.
    """
    if not has_receipt_objects(db):
        return 0
    count=0
    scan=getattr(db,"stream",db.execute)
    # Session.stream enters a native snapshot if the caller hasn't already.
    # Restore its ordinary autocommit boundary in that case, including on
    # malformed evidence. Caller-held snapshots remain untouched.
    opened=hasattr(db,"stream") and not db.in_transaction
    try:
        for key,checksum,raw,ack,duplicate in scan("""SELECT r.key,r.sha256,r.record,p.sha256,e.key
                 FROM receipt_objects r LEFT JOIN projected_receipts p ON p.key=r.key
                 LEFT JOIN evidence_objects e ON e.key=r.key"""):
            verify_receipt_record(key,checksum,raw)
            if ack!=checksum and (ack is not None or not allow_pending):
                raise ValueError("Direct receipt integrity or acknowledgement differs")
            if progress is not None:
                progress()
            if duplicate is None:
                count+=1
    finally:
        if opened:
            db.rollback()
    return count


def verify_archive(base,db):
    from .evidence_store import Store
    store=None
    count=0
    for key,digest,ack in db.execute("SELECT e.key,e.object_sha256,p.sha256 FROM evidence_objects e LEFT JOIN projected_receipts p ON p.key=e.key"):
        if store is None: store=Store(base,read_only=True)
        from .result_journal import digest as receipt_digest, encode
        record=json.loads(store.get(digest))
        if not ack or record["key"]!=key or record["sha256"]!=ack or receipt_digest(encode([1,key,record["body"]]))!=ack:
            raise ValueError("Archived evidence disagrees with ledger")
        count+=1
    return count+verify_receipt_objects(db)
