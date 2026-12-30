"""Bounded group commit of immutable PostgreSQL receipts."""
from concurrent.futures import Future, TimeoutError
from contextlib import suppress
from queue import Queue, Empty
import sqlite3
import threading
import time

from . import instrument, resilience

MAX_BATCH = 32
MAX_BYTES = 16 << 20
COALESCE_SECONDS = .004
WAIT_SECONDS = 1
OUTAGE_COOLDOWN = 5


def supported(db):
    return getattr(db, "concurrent", False) and getattr(db, "receipt_objects", False)


def has_store(db):
    if hasattr(db, "columns"):
        return "receipt_objects" in db.columns
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='receipt_objects'").fetchone())


def availability(error,db=None):
    """Retry only recognised transient/uncertain outcomes, never integrity errors."""
    if resilience.busy(error):
        return True
    state = getattr(error, "sqlstate", None)
    cause = getattr(error, "__cause__", None)
    if not state and cause:
        state = getattr(cause, "sqlstate", None)
    if state:
        return state.startswith(("08", "53")) or state in (
            "55P03", "40001", "40P01", "57014", "57P01", "57P02", "57P03")
    if db is not None and isinstance(error if isinstance(error,db.driver.OperationalError) else cause,db.driver.OperationalError):
        if db.raw.closed or db.raw.broken:
            return True
    return isinstance(error, sqlite3.OperationalError) and str(error) in (
        "PostgreSQL connection unavailable",
        "Native commit failed; outcome may be uncertain")


def load(db, keys, *, lock=False):
    if not keys or not has_store(db):
        return {}
    sql = "SELECT key,sha256,record FROM receipt_objects WHERE key IN (" + ",".join("?" for _ in keys) + ")"
    if lock and supported(db):
        sql += ' ORDER BY key COLLATE "C" FOR SHARE'
    return {key: (checksum, text) for key, checksum, text in db.execute(sql, tuple(keys))}


@instrument.measured("Native receipt recovery lookup")
def pending(db, limit=32, *, after=None, authoritative=False):
    if not has_store(db):
        return []
    if getattr(db,"receipt_queue",False) and not authoritative:
        from . import pg_receipt_queue as q
        lower=" AND key>?" if after is not None else ""
        rows=db.execute("WITH pending_keys AS MATERIALIZED (SELECT key,receipt FROM "+q.table(db.schema)+
            " WHERE "+q.PREDICATE+lower+" ORDER BY key LIMIT ?) "+
            "SELECT p.key,r.sha256,r.record,p.receipt FROM pending_keys p LEFT JOIN receipt_objects r ON r.key=p.key ORDER BY p.key",
            (limit,) if after is None else (after,limit)).fetchall()
        if any(row[1] is None or row[1]!=row[3] for row in rows):
            raise ValueError("Native receipt obligations differ from source")
        return [row[:3] for row in rows]
    # Identify the bounded worklist using only receipt identities/digests.
    # Load wide evidence payloads after LIMIT; never hash or sort the corpus
    # of full receipt bodies on a restart or drain.
    # Recovery's drained keyset progresses across already-verified history
    # once, rather than repeating its prefix for every receipt batch.
    lower=" AND r.key>?" if after is not None else ""
    return db.execute("""WITH pending_keys AS MATERIALIZED (
        SELECT r.key FROM receipt_objects r
        LEFT JOIN projected_receipts ack ON ack.key=r.key
        LEFT JOIN projected_receipts marker ON marker.key='analysis-pending:'||r.key
        WHERE (ack.key IS NULL OR ack.sha256<>r.sha256 OR marker.key IS NOT NULL)"""+lower+"""
        ORDER BY r.key LIMIT ?)
        SELECT r.key,r.sha256,r.record FROM pending_keys p JOIN receipt_objects r ON r.key=p.key
        ORDER BY r.key""", (limit,) if after is None else (after,limit)).fetchall()


def _verify_session(db):
    if not supported(db) or db.in_transaction:
        raise ValueError("Direct receipt writer requires a qualified idle native session")
    db.verify_write_session()


def store(db, batch):
    """One short synchronous transaction. Retry of an exact record is a no-op."""
    from .result_journal import JournalError, decode_record
    started=time.perf_counter()
    wanted = {}
    for key,checksum,raw in batch:
        record = decode_record(raw,key)
        if checksum != record["sha256"]:
            raise JournalError("Direct receipt checksum changed before commit")
        value = (checksum,raw.decode("ascii"))
        if key in wanted and wanted[key] != value:
            raise JournalError("Conflicting direct receipt in batch")
        wanted[key] = value
    instrument.emit_stage("Receipt decode and validate",time.perf_counter()-started)
    with db:
        db.begin_receipts()
        entries = [(key,*value) for key,value in sorted(wanted.items())]
        began=time.perf_counter()
        db.execute("INSERT OR IGNORE INTO receipt_objects(key,sha256,record) VALUES "+
                   ",".join(["(?,?,?)"]*len(entries)),
                   [field for entry in entries for field in entry])
        instrument.emit_stage("Receipt insert",time.perf_counter()-began)
        began=time.perf_counter()
        if load(db,list(wanted),lock=True) != wanted:
            raise JournalError("Conflicting durable PostgreSQL receipt")
        instrument.emit_stage("Receipt exact readback",time.perf_counter()-began)
        began=time.perf_counter()
    instrument.emit_stage("Receipt durable commit",time.perf_counter()-began)


class Pool:
    """One bounded background writer, while callers retain worker slots.

    During a known outage, the caller uses the existing reserved local
    journal. No unacknowledged result is released as a durable receipt.
    """
    def __init__(self,base):
        self.base=base
        self.queue=Queue(maxsize=64)
        self.lock=threading.Lock()
        self.waiting={}
        self.phase="idle"
        self.since=time.monotonic()
        self.counts=dict(submitted=0,committed=0,fallback=0,failed=0,batches=0,
                         verification_ms=0.,commit_ms=0.,largest_batch=0)
        self.coalesce_seconds=COALESCE_SECONDS
        self.turn_ms=0.
        self.outage_until=0
        self.db=None
        self.thread=threading.Thread(target=self._run,name="athena-receipt-inbox")

    def mark(self,name):
        with self.lock:
            self.phase=name
            self.since=time.monotonic()

    def status(self):
        with self.lock:
            now=time.monotonic()
            return dict(**self.counts,stage=self.phase,stage_seconds=round(now-self.since,3),
                        pending=len(self.waiting),
                        oldest_seconds=round(max((now-at for at in self.waiting.values()),default=0),3),
                        retrying=now<self.outage_until,coalesce_ms=round(self.coalesce_seconds*1000,2),
                        mean_turn_ms=round(self.turn_ms,2),
                        mean_batch=round(self.counts["committed"]/max(1,self.counts["batches"]),3))

    def publish(self,key,checksum,raw):
        from .result_journal import JournalError
        result=Future()
        with self.lock:
            if not self.thread.is_alive() or len(self.waiting)>=64:
                raise JournalError("Native receipt inbox unavailable or at its worker bound")
            self.counts["submitted"]+=1
            self.waiting[result]=time.monotonic()
        self.queue.put((key,checksum,raw,result))
        try:
            while True:
                try:
                    return result.result(timeout=.5)
                except TimeoutError:
                    if not self.thread.is_alive():
                        raise JournalError("Native receipt inbox stopped before acknowledgement")
        finally:
            with self.lock:
                self.waiting.pop(result,None)

    def fallback(self):
        with self.lock:
            self.counts["fallback"]+=1

    def _finish(self,batch,ok,error=None):
        with self.lock:
            if ok:
                self.counts["committed"]+=len(batch)
            elif error is not None:
                self.counts["failed"]+=len(batch)
            for *_,future in batch:
                self.waiting.pop(future,None)
        for *_,future in batch:
            if error is not None:
                future.set_exception(error)
            else:
                future.set_result(ok)

    def _close(self):
        if self.db is not None:
            with suppress(Exception):
                self.db.close()
            self.db=None

    @instrument.measured("Native inbox commit")
    def _write(self,batch):
        from . import ledger
        started=time.monotonic()
        self.mark("verify native inbox session")
        if self.db is None:
            self.db=ledger.connect(self.base,timeout=WAIT_SECONDS,statement_timeout=5)
            self.db.admission_seconds=WAIT_SECONDS
        _verify_session(self.db)
        verified=time.monotonic()
        self.mark("commit native inbox")
        store(self.db,[item[:3] for item in batch])
        with self.lock:
            self.counts["batches"]+=1
            self.counts["verification_ms"]+=(verified-started)*1000
            self.counts["commit_ms"]+=(time.monotonic()-verified)*1000
            self.counts["largest_batch"]=max(self.counts["largest_batch"],len(batch))
            turn=(time.monotonic()-started)*1000
            self.turn_ms=turn if not self.turn_ms else .75*self.turn_ms+.25*turn

    def _apply(self,batch):
        from .result_journal import JournalError
        if time.monotonic()<self.outage_until:
            self._finish(batch,False)
            return
        # A fresh connection resolves uncertain COMMIT by comparing the
        # unique attempt key and exact record. Bounded retry avoids blocking
        # every research worker through a prolonged outage.
        for _ in range(2):
            try:
                self._write(batch)
            except Exception as exc:
                retryable=availability(exc,self.db)
                self._close()
                if not retryable:
                    self._finish(batch,False,JournalError("Native receipt integrity or authority failure"))
                    return
            else:
                self._finish(batch,True)
                return
        with self.lock:
            self.outage_until=time.monotonic()+OUTAGE_COOLDOWN
        instrument.emit("Native inbox unavailable",0,error=True)
        self._finish(batch,False)

    def _run(self):
        carry=None
        try:
            while True:
                self.mark("idle")
                item=carry if carry is not None else self.queue.get()
                carry=None
                if item is None:
                    break
                self.mark("coalesce native inbox")
                batch=[item]
                size=len(item[2])
                end=time.monotonic()+self.coalesce_seconds
                stopping=False
                while len(batch)<MAX_BATCH and size<MAX_BYTES:
                    try:
                        following=self.queue.get(timeout=max(0,end-time.monotonic()))
                    except Empty:
                        break
                    if following is None:
                        stopping=True
                        break
                    if size+len(following[2])>MAX_BYTES:
                        carry=following
                        break
                    size+=len(following[2])
                    batch.append(following)
                self._apply(batch)
                with self.lock:
                    # Bound batching latency; pay a few extra milliseconds
                    # only when arrivals can amortise a measured writer turn.
                    # Amortize expensive durable turns only when there is
                    # demand. Bound additional delay to 24 ms; fallback
                    # and acknowledgements remain unchanged.
                    target=min(.024,max(COALESCE_SECONDS,self.turn_ms/2000))
                    if (len(batch)>1 or not self.queue.empty()) and time.monotonic()>=self.outage_until:
                        self.coalesce_seconds=min(target,self.coalesce_seconds+.002)
                    else:
                        self.coalesce_seconds=max(COALESCE_SECONDS,self.coalesce_seconds-.002)
                if stopping:
                    break
        finally:
            self._close()

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self,*args):
        # The director has already joined every submitting worker.
        if self.thread.is_alive():
            self.queue.put(None)
        self.thread.join()
